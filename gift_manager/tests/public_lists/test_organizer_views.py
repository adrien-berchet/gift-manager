"""Tests of the pages where an organizer manages their public lists."""

from datetime import timedelta

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from gift_manager.public_lists.models import MAX_ITEM_QUANTITY
from gift_manager.public_lists.models import PublicList
from gift_manager.public_lists.models import PublicListItem
from gift_manager.tests.factories import PublicListFactory
from gift_manager.tests.factories import PublicListItemFactory
from gift_manager.tests.factories import PublicListReservationFactory

pytestmark = pytest.mark.django_db


def url(name, *objects):
    ids = [getattr(obj, "item_id", None) or obj.list_id for obj in objects]
    return reverse(f"gift_manager:public_list_{name}", args=ids)


def html(response):
    return response.content.decode()


@pytest.fixture
def public_list(user):
    return PublicListFactory(organizer=user, title="Baby Zoe")


@pytest.fixture
def reserved_item(public_list):
    item = PublicListItemFactory(public_list=public_list, title="Bodysuits", quantity=5)
    PublicListReservationFactory(
        item=item, quantity=3, guest__name="Aunt Paula", message="Welcome!"
    )
    return item


LIST_DATA = {"kind": "birth", "title": "Baby Zoe"}


class TestLists:
    def test_create_opens_as_a_draft(self, authenticated_client, user):
        response = authenticated_client.post(
            url("create"), {**LIST_DATA, "delivery_address": "1 Main Street"}
        )

        public_list = PublicList.objects.get()
        assert response.url == url("detail", public_list)
        assert public_list.organizer == user
        assert public_list.is_draft
        assert public_list.currency == user.profile.currency
        assert public_list.delivery_address == "1 Main Street"
        assert "Main" not in public_list.encoded_delivery_address
        assert "Baby Zoe" in html(authenticated_client.get(reverse("gift_manager:public_lists")))

    def test_edit_keeps_the_address_unless_it_changes(self, authenticated_client, public_list):
        public_list.delivery_address = "1 Main Street"
        public_list.save()

        page = html(authenticated_client.get(url("edit", public_list)))

        assert "1 Main Street" in page
        authenticated_client.post(url("edit", public_list), LIST_DATA)
        public_list.refresh_from_db()
        assert public_list.delivery_address == ""

    def test_open_close_and_change_the_link(self, authenticated_client, public_list):
        token = public_list.token

        authenticated_client.post(url("close", public_list))
        public_list.refresh_from_db()
        assert public_list.is_closed
        assert public_list.closed_at

        authenticated_client.post(url("open", public_list))
        public_list.refresh_from_db()
        assert public_list.is_open
        assert public_list.closed_at is None

        authenticated_client.post(url("regenerate_link", public_list))
        public_list.refresh_from_db()
        assert public_list.token != token

    def test_delete(self, authenticated_client, reserved_item):
        authenticated_client.post(url("delete", reserved_item.public_list))

        assert not PublicList.objects.exists()

    def test_someone_else_gets_a_404(self, authenticated_client):
        item = PublicListItemFactory()
        public_list = item.public_list

        for name in ("detail", "edit", "item_add"):
            assert authenticated_client.get(url(name, public_list)).status_code == 404
        for name in ("open", "close", "regenerate_link", "delete"):
            assert authenticated_client.post(url(name, public_list)).status_code == 404
        for name in ("item_edit", "item_remove"):
            address = url(name, public_list, item)
            assert authenticated_client.post(address).status_code == 404

    def test_login_is_required(self, client, public_list):
        assert "/login/" in client.get(url("detail", public_list)).url


class TestItems:
    def test_quantity_is_one_by_default(self, authenticated_client, public_list):
        page = authenticated_client.get(url("item_add", public_list))

        assert page.context["form"]["quantity"].value() == 1

    def test_add_an_idea_then_an_example(self, authenticated_client, public_list):
        for data in (
            {"title": "Bodysuits", "quantity": 5},
            {
                "title": "Lamp",
                "quantity": 1,
                "url": "https://shop.example/lamp",
                "link_is_example": "True",
            },
        ):
            authenticated_client.post(url("item_add", public_list), data)

        idea, example = PublicListItem.objects.all()
        assert idea.quantity == 5
        assert not idea.url
        assert example.link_is_example

    @pytest.mark.parametrize("bad", [{"quantity": 0}, {"url": "javascript:alert(1)"}])
    def test_refuses_bad_values(self, authenticated_client, public_list, bad):
        data = {"title": "Lamp", "quantity": 1, **bad}

        assert authenticated_client.post(url("item_add", public_list), data).status_code == 200
        assert not PublicListItem.objects.exists()

    def edit(self, client, item, **data):
        address = url("item_edit", item.public_list, item)
        return client.post(address, {"title": item.title, **data}, follow=True)

    def test_reducing_below_what_is_reserved_tells_the_guests(
        self, authenticated_client, reserved_item
    ):
        page = html(self.edit(authenticated_client, reserved_item, quantity=2))

        assert "1 guest who reserved this gift was told by email." in page
        [message] = mail.outbox
        assert reserved_item.reservations.get().quantity == 3
        assert "2 in all" in message.body

    def test_other_changes_tell_nobody(self, authenticated_client, reserved_item):
        self.edit(authenticated_client, reserved_item, quantity=3)
        self.edit(authenticated_client, reserved_item, quantity=3, description="Any colour")

        assert not mail.outbox

    def test_removing_a_reserved_gift_keeps_the_reservation(
        self, authenticated_client, client, reserved_item
    ):
        address = url("item_remove", reserved_item.public_list, reserved_item)

        page = html(authenticated_client.post(address, follow=True))

        assert "Removed from the list" in page
        assert "Aunt Paula" in page
        assert "no longer in the list" in mail.outbox[0].body
        reservation = reserved_item.reservations.get()
        guest_page = reverse("gift_manager:public_list_guest", args=[reservation.guest.token])
        assert "Bodysuits" in html(client.get(guest_page))

    def test_quantity_field_has_the_limits_of_the_gift(self, authenticated_client, public_list):
        response = authenticated_client.get(url("item_add", public_list))

        assert f'min="1" max="{MAX_ITEM_QUANTITY}"' in html(response)

    def test_removing_a_free_gift_deletes_it(self, authenticated_client, public_list):
        item = PublicListItemFactory(public_list=public_list)

        authenticated_client.post(url("item_remove", public_list, item))

        assert not PublicListItem.objects.exists()
        assert not mail.outbox


class TestTracking:
    def test_shows_who_offers_what_but_not_the_address(self, authenticated_client, reserved_item):
        page = html(authenticated_client.get(url("detail", reserved_item.public_list)))

        assert "3 reserved out of 5" in page
        assert "Aunt Paula" in page
        assert "Welcome!" in page
        assert reserved_item.reservations.get().guest.email not in page

    def test_message_waits_for_the_confirmation(self, authenticated_client, reserved_item):
        reserved_item.reservations.update(confirmed_at=None)

        page = html(authenticated_client.get(url("detail", reserved_item.public_list)))

        assert "waiting for the guest to confirm" in page
        assert "Welcome!" not in page


class TestSurprise:
    @pytest.fixture(autouse=True)
    def surprise(self, public_list):
        public_list.surprise = True
        public_list.save()

    def sees_reservations(self, client, public_list):
        response = client.get(url("detail", public_list))
        page = html(response)
        assert ("reserved out of" in page) == ("Aunt Paula" in page)
        return "Aunt Paula" in page

    def test_until_the_list_is_closed(self, authenticated_client, reserved_item):
        public_list = reserved_item.public_list
        assert not self.sees_reservations(authenticated_client, public_list)

        authenticated_client.post(url("close", public_list))

        assert self.sees_reservations(authenticated_client, public_list)

    def test_until_a_date(self, authenticated_client, reserved_item):
        public_list = reserved_item.public_list
        today = timezone.localdate()
        PublicList.objects.update(surprise_until=today + timedelta(days=1))
        assert not self.sees_reservations(authenticated_client, public_list)

        PublicList.objects.update(surprise_until=today)
        assert self.sees_reservations(authenticated_client, public_list)

    def test_changing_a_reserved_gift_reveals_nothing(self, authenticated_client, reserved_item):
        """The guests are told, and the organizer sees the same page as for a free gift."""
        public_list = reserved_item.public_list
        free = PublicListItemFactory(public_list=public_list, title="Free", quantity=5)
        for name, data in (("item_edit", {"title": "X", "quantity": 1}), ("item_remove", {})):
            shown = [
                [str(message) for message in response.context["messages"]]
                for response in (
                    authenticated_client.post(url(name, public_list, item), data, follow=True)
                    for item in (reserved_item, free)
                )
            ]
            assert shown[0] == shown[1]

        assert len(mail.outbox) == 2
        assert not self.sees_reservations(authenticated_client, public_list)
