"""Tests of what links the public lists to the rest: co-organizer, received gifts, wishes, plans."""

from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs
from urllib.parse import urlsplit

import pytest
from django.core import mail
from django.test import Client
from django.urls import reverse

from gift_manager.models import ReceivedGift
from gift_manager.models import Relation
from gift_manager.public_lists.models import PublicList
from gift_manager.public_lists.models import PublicListItem
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PublicListFactory
from gift_manager.tests.factories import PublicListItemFactory
from gift_manager.tests.factories import PublicListReservationFactory
from gift_manager.tests.factories import UserFactory
from gift_manager.tests.factories import WishFactory

pytestmark = pytest.mark.django_db

LIST_DATA = {"kind": "birth", "title": "Baby Zoe"}


def url(name, *args):
    return reverse(f"gift_manager:public_list_{name}", args=args)


def html(response):
    return response.content.decode()


def logged_in(account):
    client = Client()
    client.force_login(account)
    return client


@pytest.fixture
def friend(user):
    friend = UserFactory(username="tom", first_name="Tom", last_name="Martin")
    user.profile.friends.add(friend.profile)
    return friend


@pytest.fixture
def public_list(user):
    return PublicListFactory(organizer=user, title="Baby Zoe", event_date=date(2027, 6, 12))


@pytest.fixture
def shared_list(public_list, friend):
    public_list.co_organizer = friend
    public_list.save()
    return public_list


@pytest.fixture
def bodysuits(public_list):
    return PublicListItemFactory(
        public_list=public_list,
        title="Bodysuits",
        quantity=5,
        price=10,
        url="https://shop.example/bodysuits",
    )


@pytest.fixture
def reservation(bodysuits):
    return PublicListReservationFactory(
        item=bodysuits, quantity=2, guest__name="Grandma Jeanne", message="Welcome!"
    )


def receive(client, reservation, received="1"):
    return client.post(
        url("mark_received", reservation.item.public_list.list_id, reservation.reservation_id),
        {"received": received},
        follow=True,
    )


class TestCoOrganizer:
    def test_organizer_chooses_a_friend(self, authenticated_client, public_list, friend):
        edit = url("edit", public_list.list_id)

        assert "Tom Martin" in html(authenticated_client.get(edit))
        authenticated_client.post(edit, {**LIST_DATA, "co_organizer": friend.pk})

        public_list.refresh_from_db()
        assert public_list.co_organizer == friend

    def test_only_a_friend_can_be_chosen(self, authenticated_client):
        stranger = UserFactory()

        response = authenticated_client.post(
            url("create"), {**LIST_DATA, "co_organizer": stranger.pk}
        )

        assert response.status_code == 200
        assert not PublicList.objects.exists()

    def test_manages_the_list_like_the_organizer(self, shared_list, friend, reservation):
        client = logged_in(friend)

        assert "Baby Zoe" in html(client.get(reverse("gift_manager:public_lists")))
        assert "Grandma Jeanne" in html(client.get(url("detail", shared_list.list_id)))
        client.post(url("item_add", shared_list.list_id), {"title": "Pram", "quantity": 1})
        assert shared_list.items.filter(title="Pram").exists()
        client.post(url("close", shared_list.list_id))
        shared_list.refresh_from_db()
        assert shared_list.is_closed

    def test_previews_a_draft_and_cannot_reserve(self, shared_list, friend, bodysuits):
        PublicList.objects.update(status=PublicList.Status.DRAFT)
        client = logged_in(friend)
        shared = url("shared", shared_list.token)

        assert "This is what your guests see." in html(client.get(shared))
        response = client.get(url("reserve", shared_list.token, bodysuits.item_id))
        assert response.url == shared
        assert Client().get(shared).status_code == 404

    def test_cannot_choose_another_one_nor_delete_the_list(self, shared_list, friend):
        client = logged_in(friend)
        edit = url("edit", shared_list.list_id)

        assert 'name="co_organizer"' not in html(client.get(edit))
        client.post(edit, {**LIST_DATA, "co_organizer": "", "title": "Zoe"})
        assert client.post(url("delete", shared_list.list_id)).status_code == 404

        shared_list.refresh_from_db()
        assert shared_list.title == "Zoe"
        assert shared_list.co_organizer == friend

    def test_surprise_hides_the_reservations_from_both(self, shared_list, friend, reservation):
        PublicList.objects.update(surprise=True)

        page = html(logged_in(friend).get(url("detail", shared_list.list_id)))

        assert "Grandma Jeanne" not in page

    def test_leaves_the_list(self, authenticated_client, shared_list, friend):
        leave = url("leave", shared_list.list_id)
        assert authenticated_client.post(leave).status_code == 404

        client = logged_in(friend)
        client.post(leave)

        assert client.get(url("detail", shared_list.list_id)).status_code == 404
        detail = url("detail", shared_list.list_id)
        assert authenticated_client.get(detail).status_code == 200

    @pytest.mark.parametrize("ended_by_organizer", [True, False])
    def test_end_of_the_friendship_ends_the_sharing(
        self, shared_list, user, friend, ended_by_organizer
    ):
        actor, other = (user, friend) if ended_by_organizer else (friend, user)

        logged_in(actor).post(reverse("gift_manager:remove_friend", args=[other.profile.pk]))

        shared_list.refresh_from_db()
        assert shared_list.co_organizer is None


class TestReceiving:
    def test_gift_joins_the_received_gifts(self, authenticated_client, user, reservation):
        receive(authenticated_client, reservation)
        # A double click
        page = html(receive(authenticated_client, reservation))

        gift = ReceivedGift.objects.get()
        assert gift.recipient_user == user
        assert gift.title == "Bodysuits (2)"
        assert gift.url == "https://shop.example/bodysuits"
        assert gift.occasion_text == "Baby Zoe"
        assert gift.giver_label == "Grandma Jeanne"
        assert gift.giver_note == "Welcome!"
        assert not gift.thank_you_sent
        assert "received, thank-you to send" in page
        assert gift.get_absolute_url() in page

    def test_contribution_joins_them_with_its_amount(self, authenticated_client, bodysuits):
        promise = PublicListReservationFactory(item=bodysuits, quantity=0, amount=50)

        receive(authenticated_client, promise)

        assert ReceivedGift.objects.get().title == "Bodysuits (contribution of €50.00)"

    def test_link_of_an_example_is_not_kept(self, authenticated_client, reservation):
        PublicListItem.objects.update(link_is_example=True)

        receive(authenticated_client, reservation)

        assert ReceivedGift.objects.get().url == ""

    def test_both_organizers_follow_the_thank_you(
        self, authenticated_client, shared_list, friend, reservation
    ):
        client = logged_in(friend)
        receive(client, reservation)
        gift = ReceivedGift.objects.get(recipient_user=friend)

        client.post(reverse("gift_manager:received_gift_thanked", args=[gift.received_gift_id]))

        page = html(authenticated_client.get(url("detail", shared_list.list_id)))
        assert "received, thank-you sent" in page
        # The log of the other one is private
        assert gift.get_absolute_url() not in page

    def test_can_be_undone(self, authenticated_client, reservation):
        receive(authenticated_client, reservation)

        receive(authenticated_client, reservation, "0")

        reservation.refresh_from_db()
        assert not reservation.received
        assert not ReceivedGift.objects.exists()

    def test_entry_of_the_other_organizer_is_kept(
        self, authenticated_client, shared_list, friend, reservation
    ):
        receive(logged_in(friend), reservation)

        page = html(receive(authenticated_client, reservation, "0"))

        assert "in the received gifts of the other organizer" in page
        assert "Not received yet" not in page
        reservation.refresh_from_db()
        assert reservation.received

    def test_entry_is_private_again_once_its_owner_left(
        self, authenticated_client, shared_list, friend, reservation
    ):
        client = logged_in(friend)
        receive(client, reservation)
        client.post(url("leave", shared_list.list_id))

        page = html(authenticated_client.get(url("detail", shared_list.list_id)))
        assert "thank-you to send" not in page
        receive(authenticated_client, reservation, "0")

        reservation.refresh_from_db()
        assert not reservation.received
        assert ReceivedGift.objects.filter(recipient_user=friend).exists()

    def test_surprise_refuses_it(self, authenticated_client, reservation):
        PublicList.objects.update(surprise=True)

        assert receive(authenticated_client, reservation).status_code == 404

    @pytest.mark.parametrize(
        "answer", [{"thank_you_sent": True}, {"reaction_rating": 5}, {"reaction_note": "Cute"}]
    )
    def test_cannot_be_undone_once_answered(self, authenticated_client, reservation, answer):
        receive(authenticated_client, reservation)
        ReceivedGift.objects.update(**answer)

        page = html(receive(authenticated_client, reservation, "0"))

        assert "already has a thank-you or a reaction" in page
        assert "Not received yet" not in page
        assert ReceivedGift.objects.exists()

    def test_stays_received_without_its_entry(self, authenticated_client, reservation):
        receive(authenticated_client, reservation)

        ReceivedGift.objects.get().delete()

        reservation.refresh_from_db()
        assert reservation.received

    def test_guest_can_no_longer_change_it(self, authenticated_client, client, reservation):
        receive(authenticated_client, reservation)
        token = reservation.guest.token

        page = html(client.get(url("guest", token)))
        assert "The organizer received it. Thank you!" in page
        assert "I bought it" not in page
        for action in ("cancel", "change_offer"):
            response = client.post(url(action, token, reservation.reservation_id), {"quantity": 1})
            assert response.status_code == 400
            assert "The organizer already received this gift." in html(response)
        client.post(url("mark_bought", token, reservation.reservation_id), {"bought": "1"})
        reservation.refresh_from_db()
        assert reservation.quantity == 2
        assert not reservation.bought

    def test_guest_can_offer_more_once_received(self, authenticated_client, client, reservation):
        receive(authenticated_client, reservation)
        item = reservation.item
        client.get(url("guest", reservation.guest.token))

        client.post(url("reserve", item.public_list.token, item.item_id), {"quantity": 1})

        assert sorted(r.quantity for r in item.reservations.all()) == [1, 2]

    def test_removed_gift_is_not_announced_once_received(
        self, authenticated_client, client, reservation
    ):
        receive(authenticated_client, reservation)
        item = reservation.item

        authenticated_client.post(url("item_remove", item.public_list.list_id, item.item_id))

        assert mail.outbox == []
        guest_page = html(client.get(url("guest", reservation.guest.token)))
        assert "no longer in the list" not in guest_page

    def test_bought_gift_is_not_cancelled_by_the_organizer(self, authenticated_client, reservation):
        response = authenticated_client.post(
            url(
                "cancel_promise",
                reservation.item.public_list.list_id,
                reservation.reservation_id,
            )
        )

        assert response.status_code == 404


class TestFillingAList:
    PRODUCT = "title=Pram&url=https%3A%2F%2Fshop.example%2Fpram&price=450.00&description=Blue"

    def test_wish_fills_in_the_form(self, authenticated_client, user, public_list):
        wish = WishFactory(
            wisher=user, title="Sling", notes="Cotton", price_hint=Decimal(59), priority=3
        )

        response = authenticated_client.get(f"{url('choose')}?wish={wish.wish_id}", follow=True)

        assert response.redirect_chain[-1][0].startswith(url("item_add", public_list.list_id))
        form = response.context["form"]
        assert form["title"].value() == "Sling"
        assert form["description"].value() == "Cotton"
        assert form["price"].value() == Decimal(59)
        assert form["priority"].value() == 3
        assert not public_list.items.exists()

    @pytest.mark.parametrize("exists", [True, False])
    def test_wish_of_someone_else_is_ignored(self, authenticated_client, public_list, exists):
        wish = WishFactory(title="Private telescope")
        value = wish.wish_id if exists else "nonsense"

        response = authenticated_client.get(f"{url('item_add', public_list.list_id)}?wish={value}")

        assert response.status_code == 200
        assert "Private telescope" not in html(response)

    def test_price_in_another_currency_is_left_out(self, authenticated_client, user):
        public_list = PublicListFactory(organizer=user, currency="USD")

        response = authenticated_client.get(
            f"{url('item_add', public_list.list_id)}?{self.PRODUCT}"
        )

        assert response.context["form"]["title"].value() == "Pram"
        assert not response.context["form"]["price"].value()

    def test_list_is_chosen_among_those_still_in_use(
        self, authenticated_client, user, public_list, friend
    ):
        other = PublicListFactory(organizer=friend, co_organizer=user, title="Wedding")
        PublicListFactory(organizer=user, title="Old one", status=PublicList.Status.CLOSED)

        page = html(authenticated_client.get(f"{url('choose')}?title=Pram"))

        for chosen in (public_list, other):
            assert f"{url('item_add', chosen.list_id)}?title=Pram" in page
        assert "Old one" not in page

    def test_product_follows_to_a_new_list(self, authenticated_client):
        page = html(authenticated_client.get(f"{url('choose')}?title=Pram"))
        create = f"{url('create')}?title=Pram"
        assert create in page

        response = authenticated_client.post(create, LIST_DATA, follow=True)

        assert response.context["form"]["title"].value() == "Pram"

    def test_wishlist_offers_the_copy(self, authenticated_client, user):
        wish = WishFactory(wisher=user)

        page = html(authenticated_client.get(reverse("gift_manager:wishlist_list")))

        assert f"{url('choose')}?wish={wish.wish_id}" in page


class TestGuestPlans:
    @pytest.fixture
    def account(self):
        return UserFactory()

    def plan_fields(self, account, reservation):
        response = logged_in(account).get(url("guest", reservation.guest.token))
        [shown] = response.context["reservations"]
        assert "Add to my gift plans" in html(response)
        return {k: v for k, [v] in parse_qs(urlsplit(shown.plan_url).query).items()}

    def test_plan_is_filled_in(self, account, user, reservation):
        contact = PersonFactory(account=user, owner=account)

        fields = self.plan_fields(account, reservation)

        assert fields == {
            "recipient": f"person:{contact.person_id}",
            "new_gift-name": "Bodysuits (2)",
            "new_gift-url": "https://shop.example/bodysuits",
            "new_gift-price": "20.00",
            "gift_date": "2027-06-12",
        }

    def test_plan_is_saved_from_the_form(self, account, user, reservation):
        user.first_name = "Alice"
        user.save()
        account.profile.friends.add(user.profile)
        client = logged_in(account)
        page = client.get(url("guest", reservation.guest.token))

        form = client.get(page.context["reservations"][0].plan_url).context["form"]
        data = {
            "new_person-first_name": form.new_person["first_name"].value(),
            "new_gift-name": form.new_gift["name"].value(),
            "gift_date": form["gift_date"].value(),
            "status": form["status"].value(),
        }
        client.post(reverse("gift_manager:relation_create"), data)

        plan = Relation.objects.get()
        assert plan.recipient_name == "Alice"
        assert plan.gift.name == "Bodysuits (2)"
        assert plan.gift_date == date(2027, 6, 12)

    def test_organizer_is_not_named_to_a_stranger(self, account, user, reservation):
        fields = self.plan_fields(account, reservation)

        assert not [name for name in fields if "person" in name or name == "recipient"]

    def test_only_offered_to_a_guest_with_an_account(
        self, client, authenticated_client, reservation
    ):
        guest_page = url("guest", reservation.guest.token)

        assert "Add to my gift plans" not in html(client.get(guest_page))
        assert "Add to my gift plans" not in html(authenticated_client.get(guest_page))
