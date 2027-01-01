"""Tests of the pages that the guests of a public list open without an account."""

from datetime import timedelta

import pytest
from allauth.account.models import EmailAddress
from django.core import mail
from django.core.mail import EmailMultiAlternatives
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from gift_manager.public_lists.models import PublicList
from gift_manager.public_lists.models import PublicListGuest
from gift_manager.public_lists.models import PublicListItem
from gift_manager.public_lists.models import PublicListReservation
from gift_manager.tests.factories import PublicListFactory
from gift_manager.tests.factories import PublicListGuestFactory
from gift_manager.tests.factories import PublicListItemFactory
from gift_manager.tests.factories import PublicListReservationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

ADDRESS = "jeanne@example.com"


@pytest.fixture
def public_list():
    return PublicListFactory(title="Baby Zoe")


def shared_url(public_list):
    return reverse("gift_manager:public_list_shared", args=[public_list.token])


def reserve_url(item):
    return reverse("gift_manager:public_list_reserve", args=[item.public_list.token, item.item_id])


def guest_url(guest, action="guest", *args):
    return reverse(f"gift_manager:public_list_{action}", args=[guest.token, *args])


def confirm(client, guest, name=None):
    return client.post(guest_url(guest, "confirm"), {"name": name or guest.name})


def reserve(client, item, **data):
    return client.post(
        reserve_url(item), {"quantity": 1, "name": "Jeanne", "email": ADDRESS, **data}
    )


def html(response):
    return response.content.decode()


def expire(reservation):
    reservation.held_until = timezone.now() - timedelta(minutes=1)
    reservation.save()


class TestSharedList:
    def test_shows_what_is_left_but_not_who_took_it(self, client, public_list):
        item = PublicListItemFactory(public_list=public_list, title="Bodysuits", quantity=5)
        taken = PublicListItemFactory(public_list=public_list, title="Pram")
        PublicListReservationFactory(item=item, quantity=2, guest__name="Aunt Paula")
        PublicListReservationFactory(item=taken, message="A secret word")

        response = client.get(shared_url(public_list))

        page = html(response)
        assert "3 left out of 5" in page
        assert reserve_url(item) in page
        assert reserve_url(taken) not in page
        assert "Aunt Paula" not in page
        assert "A secret word" not in page

    def test_is_private(self, client, public_list):
        response = client.get(shared_url(public_list))

        assert response["Cache-Control"] == "private, no-store"
        assert response["X-Robots-Tag"] == "noindex, nofollow"
        assert response["Referrer-Policy"] == "strict-origin"

    def test_delivery_address_is_not_shown(self, client):
        public_list = PublicListFactory(delivery_address="1 Main Street")

        assert "1 Main Street" not in html(client.get(shared_url(public_list)))

    def test_only_the_organizer_sees_a_draft(self, client):
        draft = PublicListFactory(status=PublicList.Status.DRAFT)
        organizer = Client()
        organizer.force_login(draft.organizer)

        assert client.get(shared_url(draft)).status_code == 404
        assert organizer.get(shared_url(draft)).status_code == 200

    def test_organizer_who_wants_a_surprise_does_not_see_what_is_taken(self, client):
        public_list = PublicListFactory(surprise=True)
        item = PublicListItemFactory(public_list=public_list, quantity=5)
        PublicListReservationFactory(item=item, quantity=2)
        PublicListReservationFactory(item=PublicListItemFactory(public_list=public_list))
        client.force_login(public_list.organizer)

        page = html(client.get(shared_url(public_list)))

        assert "Quantity: 5" in page
        assert "left out of" not in page
        assert "Already reserved" not in page

    def test_unknown_link_or_inactive_organizer(self, client, public_list):
        public_list.organizer.is_active = False
        public_list.organizer.save()

        assert client.get(shared_url(public_list)).status_code == 404
        url = reverse("gift_manager:public_list_shared", args=["nope"])
        assert client.get(url).status_code == 404

    def test_a_script_link_is_never_rendered(self, client, public_list):
        PublicListItemFactory(public_list=public_list, url="javascript:alert(1)")

        assert "javascript:" not in html(client.get(shared_url(public_list)))


class TestReserve:
    def test_holds_the_gift_and_emails_a_link(self, client, public_list):
        item = PublicListItemFactory(public_list=public_list, title="Pram")

        response = reserve(client, item)

        assert response.status_code == 303
        assert "confirm from the email" in html(client.get(response.url))
        assert "Already reserved" in html(Client().get(shared_url(public_list)))
        guest = PublicListGuest.objects.get()
        assert guest.confirmed_at is None
        assert ADDRESS not in guest.email_address
        [message] = mail.outbox
        assert message.to == [ADDRESS]
        assert guest_url(guest) in message.body
        assert guest_url(guest) in message.alternatives[0].content

    def test_email_repeats_nothing_the_visitor_typed(self, client, public_list):
        item = PublicListItemFactory(public_list=public_list)

        reserve(client, item, name="http://evil.example", message="http://evil.example")

        [message] = mail.outbox
        assert "evil" not in message.subject + message.body + message.alternatives[0].content

    def test_hold_lapses_after_a_day(self, client, public_list):
        item = PublicListItemFactory(public_list=public_list)
        reserve(client, item)
        expire(PublicListReservation.objects.get())

        assert reserve_url(item) in html(client.get(shared_url(public_list)))

    @pytest.mark.parametrize("quantity", [0, -1, 4, 1000, "x"])
    def test_cannot_take_more_than_what_is_left(self, client, public_list, quantity):
        item = PublicListItemFactory(public_list=public_list, quantity=5)
        PublicListReservationFactory(item=item, quantity=2)

        response = reserve(client, item, quantity=quantity)

        assert response.status_code == 400
        assert PublicListReservation.objects.count() == 1
        assert PublicListGuest.objects.count() == 1
        assert not mail.outbox

    def test_gift_already_taken(self, client, public_list):
        item = PublicListItemFactory(public_list=public_list)
        PublicListReservationFactory(item=item)

        response = reserve(client, item)

        assert response.status_code == 400
        assert "Someone already takes care of this gift. If it is you" in html(response)

    def test_lapsed_request_can_be_made_again_as_new(self, client, public_list):
        reserve(client, PublicListItemFactory(public_list=public_list))
        PublicListReservation.objects.update(held_until=timezone.now() - timedelta(hours=1))

        content = html(client.get(shared_url(public_list)))

        assert "I take care of it" in content
        assert "Waiting for you to confirm" not in content

    def test_quantity_stops_at_what_is_left(self, client, public_list):
        """What this browser asked for does not count: asking again replaces it."""
        item = PublicListItemFactory(public_list=public_list, quantity=5)
        reserve(client, item, quantity=2)

        assert 'max="5"' in html(client.get(reserve_url(item)))
        assert 'max="3"' in html(Client().get(reserve_url(item)))

    def test_guest_who_mistyped_their_address_asks_again(self, client, public_list):
        item = PublicListItemFactory(public_list=public_list)
        reserve(client, item, email="typo@example.com")
        assert reserve_url(item) in html(client.get(shared_url(public_list)))
        assert 'name="email"' in html(client.get(reserve_url(item)))

        assert reserve(client, item).status_code == 303

        assert PublicListReservation.objects.get().guest.email == ADDRESS
        assert mail.outbox[-1].to == [ADDRESS]

    def test_answer_does_not_tell_who_holds_a_gift(self, client, public_list):
        """Typing the address of the guest who holds the gift is refused like any other."""
        item = PublicListItemFactory(public_list=public_list)
        reserve(client, item)

        response = reserve(Client(), item)

        assert "Someone already takes care of this gift. If it is you" in html(response)
        assert len(mail.outbox) == 1

    def test_stranger_does_not_change_the_request_of_a_guest(self, client, public_list):
        item = PublicListItemFactory(public_list=public_list, quantity=5)
        reserve(client, item, quantity=2, message="Mine")

        reserve(Client(), item, quantity=1, message="Not mine")

        guest = PublicListGuest.objects.get()
        assert [r.quantity for r in guest.reservations.all()] == [2, 1]
        # The guest sees what they are about to confirm, and can cancel it
        assert "Not mine" in html(client.get(guest_url(guest)))

    def test_known_address_is_not_revealed_nor_trusted(self, client, public_list):
        """A stranger who types the address of a guest gets the same answer as anyone."""
        guest = PublicListGuestFactory(public_list=public_list, email=ADDRESS, name="Jeanne")
        item = PublicListItemFactory(public_list=public_list)

        response = reserve(client, item, name="Stranger", email=ADDRESS.upper())

        assert response.url.endswith("?check_email=1")
        guest.refresh_from_db()
        assert guest.name == "Jeanne"
        assert guest.reservations.get().confirmed_at is None
        assert guest.token not in html(client.get(response.url))

    def test_closed_list(self, client):
        item = PublicListItemFactory(public_list__status=PublicList.Status.CLOSED)

        response = reserve(client, item)

        assert response.status_code == 400
        assert not PublicListReservation.objects.exists()
        assert "nothing can be reserved any more" in html(client.get(reserve_url(item)))

    def test_item_of_another_list_or_removed(self, client, public_list):
        other = PublicListItemFactory()
        removed = PublicListItemFactory(public_list=public_list, removed=True)
        url = reverse("gift_manager:public_list_reserve", args=[public_list.token, other.item_id])

        assert client.get(url).status_code == 404
        assert client.get(reserve_url(removed)).status_code == 404

    def test_email_that_does_not_leave_frees_the_gift(self, client, public_list, monkeypatch):
        def fail(self):
            raise OSError

        monkeypatch.setattr(EmailMultiAlternatives, "send", fail)
        item = PublicListItemFactory(public_list=public_list)

        response = reserve(client, item)

        assert response.status_code == 400
        assert "could not be sent" in html(response)
        assert not PublicListReservation.objects.exists()


class TestEmailLimits:
    """A stranger must not be able to flood an address, a list or the mail server."""

    def refused(self, client, item, **data):
        response = reserve(client, item, **data)
        return response.status_code == 400 and "Too many emails" in html(response)

    def test_per_address_across_lists(self, client, settings):
        settings.PUBLIC_LIST_EMAILS_PER_ADDRESS = 2
        for _ in range(2):
            assert reserve(client, PublicListItemFactory()).status_code == 303
        item = PublicListItemFactory()

        assert self.refused(client, item)
        assert len(mail.outbox) == 2
        assert not item.reservations.exists()
        assert not self.refused(client, item, email="someone.else@example.com")

    def test_per_list(self, client, settings, public_list):
        settings.PUBLIC_LIST_EMAILS_PER_LIST = 1
        item = PublicListItemFactory(public_list=public_list, quantity=5)
        reserve(client, item)

        assert self.refused(client, item, email="someone.else@example.com")

    def test_per_visitor(self, settings):
        settings.PUBLIC_LIST_EMAILS_PER_VISITOR = 1
        visitor, other = (Client(headers={"X-Real-IP": ip}) for ip in ("192.0.2.1", "192.0.2.2"))
        reserve(visitor, PublicListItemFactory())

        item = PublicListItemFactory()
        assert self.refused(visitor, item, email="someone.else@example.com")
        assert not self.refused(other, item, email="someone.else@example.com")

    def test_limit_ends_after_a_day(self, client, settings, public_list, monkeypatch):
        settings.PUBLIC_LIST_EMAILS_PER_ADDRESS = 1
        item = PublicListItemFactory(public_list=public_list)
        reserve(client, item)
        assert self.refused(client, item)

        tomorrow = timezone.now() + timedelta(days=1, minutes=1)
        monkeypatch.setattr("django.utils.timezone.now", lambda: tomorrow)
        assert not self.refused(client, item)


class TestConfirm:
    def test_opening_the_link_does_not_confirm(self, client, public_list):
        """Some mail services open the links they receive."""
        reserve(client, PublicListItemFactory(public_list=public_list))
        guest = PublicListGuest.objects.get()

        page = html(Client().get(guest_url(guest)))

        assert "Do you confirm?" in page
        guest.refresh_from_db()
        assert guest.confirmed_at is None

    def test_button_confirms_everything_pending(self, client, public_list):
        for _ in range(2):
            reserve(client, PublicListItemFactory(public_list=public_list))
        guest = PublicListGuest.objects.get()

        response = confirm(client, guest)

        assert response.status_code == 303
        guest.refresh_from_db()
        assert guest.confirmed_at
        assert not guest.reservations.filter(confirmed_at__isnull=True).exists()
        assert "Do you confirm?" not in html(client.get(guest_url(guest)))

    def test_late_confirmation_works_while_the_gift_is_free(self, client, public_list):
        reserve(client, PublicListItemFactory(public_list=public_list))
        reservation = PublicListReservation.objects.get()
        expire(reservation)

        confirm(client, reservation.guest)

        reservation.refresh_from_db()
        assert reservation.confirmed_at

    def test_late_confirmation_of_a_gift_someone_took(self, client, public_list):
        item = PublicListItemFactory(public_list=public_list, title="Pram")
        reserve(client, item)
        reservation = PublicListReservation.objects.get()
        expire(reservation)
        PublicListReservationFactory(item=item)

        response = confirm(client, reservation.guest)

        assert "No longer available: Pram." in html(response)
        assert not reservation.guest.reservations.exists()

    def test_guest_corrects_the_name_typed_with_their_address(self, client, public_list):
        reserve(Client(), PublicListItemFactory(public_list=public_list), name="Rude name")
        guest = PublicListGuest.objects.get()
        assert 'value="Rude name"' in html(client.get(guest_url(guest)))

        confirm(client, guest, name="Jeanne")

        guest.refresh_from_db()
        assert guest.name == "Jeanne"

    def test_request_repeated_from_another_browser_counts_once(self, client, public_list):
        reserve(client, PublicListItemFactory(public_list=public_list))
        PublicListReservation.objects.update(held_until=timezone.now() - timedelta(hours=1))
        reserve(Client(), PublicListItem.objects.get())

        response = confirm(client, PublicListGuest.objects.get())

        assert "It is confirmed" in html(client.get(response.url))
        assert PublicListReservation.objects.get().confirmed_at

    def test_lapsed_request_is_replaced_by_the_new_one(self, client, public_list):
        item = PublicListItemFactory(public_list=public_list, quantity=3)
        reserve(client, item, quantity=2)
        PublicListReservation.objects.update(held_until=timezone.now() - timedelta(hours=1))
        reserve(client, item, quantity=1)

        confirm(client, PublicListGuest.objects.get())

        assert PublicListReservation.objects.get().quantity == 1

    def test_repeated_request_still_fits_a_reduced_quantity(self, client, public_list):
        """The copy of a request does not take the gift from the request itself."""
        item = PublicListItemFactory(public_list=public_list, quantity=4)
        for browser in (client, Client()):
            reserve(browser, item, quantity=2)
        PublicListItem.objects.update(quantity=2)

        response = confirm(client, PublicListGuest.objects.get())

        assert response.status_code == 303
        assert PublicListReservation.objects.get().confirmed_at

    def test_guest_is_told_that_they_cannot_have_more(self, client, public_list):
        item = PublicListItemFactory(public_list=public_list, title="Bodysuits", quantity=5)
        reserve(client, item)
        confirm(client, PublicListGuest.objects.get())
        reserve(Client(), item, quantity=2)
        PublicListItem.objects.update(quantity=2)

        response = confirm(client, PublicListGuest.objects.get())

        assert "No longer available: Bodysuits." in html(response)
        assert PublicListReservation.objects.get().quantity == 1

    def test_quantity_reduced_before_the_confirmation(self, client, public_list):
        item = PublicListItemFactory(public_list=public_list, title="Pram", quantity=3)
        reserve(client, item, quantity=3)
        PublicListItem.objects.update(quantity=1)

        response = confirm(client, PublicListGuest.objects.get())

        assert "No longer available: Pram." in html(response)
        assert not PublicListReservation.objects.exists()

    def test_gift_removed_before_the_confirmation(self, client, public_list):
        reserve(client, PublicListItemFactory(public_list=public_list, title="Pram"))
        PublicListItem.objects.update(removed=True)
        guest = PublicListGuest.objects.get()

        assert "No longer available: Pram." in html(confirm(client, guest))

    def test_same_browser_then_reserves_without_an_email(self, client, public_list):
        reserve(client, PublicListItemFactory(public_list=public_list))
        guest = PublicListGuest.objects.get()
        confirm(client, guest)
        mail.outbox.clear()
        item = PublicListItemFactory(public_list=public_list)

        assert 'name="email"' not in html(client.get(reserve_url(item)))
        response = client.post(reserve_url(item), {"quantity": 1})

        assert response.url == guest_url(guest)
        assert guest.reservations.get(item=item).confirmed_at
        assert not mail.outbox

    def test_reserving_twice_leads_to_the_personal_page(self, client, public_list):
        guest = PublicListGuestFactory(public_list=public_list)
        item = PublicListItemFactory(public_list=public_list)
        client.get(guest_url(guest))

        for _ in range(2):
            assert client.post(reserve_url(item), {"quantity": 1}).url == guest_url(guest)

        assert guest.reservations.count() == 1

    def test_browser_that_only_typed_the_address_is_not_trusted(self, client, public_list):
        """The guest confirms elsewhere: the browser that asked still has to confirm by email."""
        reserve(client, PublicListItemFactory(public_list=public_list))
        confirm(Client(), PublicListGuest.objects.get())

        page = html(client.get(reserve_url(PublicListItemFactory(public_list=public_list))))

        assert 'name="email"' in page

    def test_someone_else_can_use_the_browser(self, client, public_list):
        client.get(guest_url(PublicListGuestFactory(public_list=public_list)))
        item = PublicListItemFactory(public_list=public_list)

        client.post(reverse("gift_manager:public_list_forget_guest", args=[public_list.token]))

        assert 'name="email"' in html(client.get(reserve_url(item)))


class TestLoggedInGuest:
    def test_verified_address_needs_no_email(self, client, public_list):
        user = UserFactory()
        EmailAddress.objects.create(user=user, email=ADDRESS, verified=True, primary=True)
        client.force_login(user)
        item = PublicListItemFactory(public_list=public_list)

        assert 'name="email"' not in html(client.get(reserve_url(item)))
        response = client.post(reserve_url(item), {"quantity": 1, "name": "Jeanne"})

        guest = PublicListGuest.objects.get()
        assert response.url == guest_url(guest)
        assert guest.email == ADDRESS
        assert guest.reservations.get().confirmed_at
        assert not mail.outbox
        # Also from another device, where only the account is known
        assert guest_url(guest) in html(client.get(shared_url(public_list)))

    def test_name_typed_by_a_stranger_is_not_kept(self, client, public_list):
        reserve(Client(), PublicListItemFactory(public_list=public_list), name="Rude name")
        user = UserFactory()
        EmailAddress.objects.create(user=user, email=ADDRESS, verified=True, primary=True)
        client.force_login(user)
        item = PublicListItemFactory(public_list=public_list)

        assert "Rude name" not in html(client.get(reserve_url(item)))
        client.post(reserve_url(item), {"quantity": 1, "name": "Jeanne"})

        assert PublicListGuest.objects.get().name == "Jeanne"

    def test_unverified_address_is_confirmed_like_any_other(self, client, public_list):
        user = UserFactory()
        EmailAddress.objects.create(user=user, email=ADDRESS, verified=False, primary=True)
        client.force_login(user)
        item = PublicListItemFactory(public_list=public_list)

        reserve(client, item)

        assert PublicListReservation.objects.get().confirmed_at is None
        assert len(mail.outbox) == 1


class TestPersonalPage:
    def test_shows_the_delivery_address_once_confirmed(self, client):
        public_list = PublicListFactory(delivery_address="1 Main Street")
        confirmed = PublicListGuestFactory(public_list=public_list)
        waiting = PublicListGuestFactory(public_list=public_list, confirmed_at=None)

        assert "1 Main Street" in html(client.get(guest_url(confirmed)))
        assert "1 Main Street" not in html(client.get(guest_url(waiting)))

    def change(self, client, reservation, quantity):
        url = guest_url(reservation.guest, "change_quantity", reservation.reservation_id)
        response = client.post(url, {"quantity": quantity})
        reservation.refresh_from_db()
        return response

    def test_changes_the_quantity_within_what_is_left(self, client):
        reservation = PublicListReservationFactory(item__quantity=5, quantity=2)
        PublicListReservationFactory(item=reservation.item, quantity=1)

        assert self.change(client, reservation, 4).status_code == 303
        assert reservation.quantity == 4
        assert self.change(client, reservation, 5).status_code == 400
        assert self.change(client, reservation, 0).status_code == 400
        assert reservation.quantity == 4

    def test_can_take_fewer_when_the_organizer_reduced_the_gift(self, client):
        reservation = PublicListReservationFactory(item__quantity=1, quantity=5)
        assert 'name="quantity"' in html(client.get(guest_url(reservation.guest)))

        assert self.change(client, reservation, 4).status_code == 303
        assert reservation.quantity == 4

    def test_cancel_frees_the_gift(self, client):
        reservation = PublicListReservationFactory()
        item = reservation.item

        client.post(guest_url(reservation.guest, "cancel", reservation.reservation_id))

        assert reserve_url(item) in html(Client().get(shared_url(item.public_list)))

    def test_bought_and_back(self, client):
        reservation = PublicListReservationFactory()
        url = guest_url(reservation.guest, "mark_bought", reservation.reservation_id)

        client.post(url, {"bought": "1"})
        reservation.refresh_from_db()
        assert reservation.bought
        client.post(url, {"bought": "0"})
        reservation.refresh_from_db()
        assert not reservation.bought

    def test_cannot_touch_the_reservation_of_someone_else(self, client):
        reservation = PublicListReservationFactory()
        other = PublicListGuestFactory(public_list=reservation.item.public_list)

        for action in ("cancel", "mark_bought", "change_quantity"):
            url = guest_url(other, action, reservation.reservation_id)
            assert client.post(url, {"quantity": 1, "bought": "1"}).status_code == 404
        reservation.refresh_from_db()
        assert not reservation.bought

    def test_after_the_closing_only_cancelling_and_buying_remain(self, client):
        reservation = PublicListReservationFactory(
            item__quantity=5, item__public_list__status=PublicList.Status.CLOSED
        )

        assert self.change(client, reservation, 2).status_code == 400
        url = guest_url(reservation.guest, "mark_bought", reservation.reservation_id)
        assert client.post(url, {"bought": "1"}).status_code == 303

    def test_get_changes_nothing(self, client):
        reservation = PublicListReservationFactory()

        url = guest_url(reservation.guest, "cancel", reservation.reservation_id)
        assert client.get(url).status_code == 405
