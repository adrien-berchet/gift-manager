"""Tests of the contributions: a guest gives an amount instead of buying a gift."""

from decimal import Decimal

import pytest
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from gift_manager.public_lists.models import PublicList
from gift_manager.public_lists.models import PublicListGuest
from gift_manager.public_lists.models import PublicListReservation
from gift_manager.tests.factories import PublicListFactory
from gift_manager.tests.factories import PublicListGuestFactory
from gift_manager.tests.factories import PublicListItemFactory
from gift_manager.tests.factories import PublicListReservationFactory

pytestmark = pytest.mark.django_db

# The example of the ISO 13616 standard
IBAN = "GB82WEST12345698765432"
GROUPED_IBAN = "GB82 WEST 1234 5698 7654 32"
PAYMENT = {"iban": IBAN, "account_holder": "Alice Martin"}
LIST_DATA = {"kind": "birth", "title": "Baby Zoe"}


@pytest.fixture
def public_list(user):
    return PublicListFactory(organizer=user, title="Baby Zoe", **PAYMENT)


@pytest.fixture
def pram(public_list):
    return PublicListItemFactory(
        public_list=public_list, title="Pram", price=450, accepts_contributions=True
    )


@pytest.fixture
def guest(public_list):
    return PublicListGuestFactory(public_list=public_list, name="Jeanne")


@pytest.fixture
def guest_client(client, guest):
    """Return the browser of a guest who already confirmed their address."""
    client.get(guest_url(guest))
    return client


def url(name, *args):
    return reverse(f"gift_manager:public_list_{name}", args=args)


def shared_url(item):
    return url("shared", item.public_list.token)


def item_url(item, action="contribute"):
    return url(action, item.public_list.token, item.item_id)


def link(item, action):
    """Return the start of a link: the address of one action begins like the one of the other."""
    return f'href="{item_url(item, action)}"'


def guest_url(guest, action="guest", *args):
    return url(action, guest.token, *args)


def own_url(reservation, action):
    return guest_url(reservation.guest, action, reservation.reservation_id)


def organizer_url(reservation, action):
    return url(action, reservation.item.public_list.list_id, reservation.reservation_id)


def html(response):
    return response.content.decode()


def contribution(item, amount, **fields):
    return PublicListReservationFactory(item=item, quantity=0, amount=amount, **fields)


class TestPaymentDetails:
    def save(self, client, public_list, **data):
        return client.post(url("edit", public_list.list_id), {**LIST_DATA, **data})

    def test_are_checked_and_stored_encoded(self, authenticated_client, user):
        public_list = PublicListFactory(organizer=user)
        payment_url = "https://pay.example.com/alice"

        self.save(
            authenticated_client,
            public_list,
            iban="gb82 west 1234 5698 7654 32",
            account_holder="Alice Martin",
            payment_url=payment_url,
        )

        public_list.refresh_from_db()
        assert (public_list.iban, public_list.account_holder) == (IBAN, "Alice Martin")
        assert public_list.payment_url == payment_url
        stored = PublicList.objects.values_list(
            "encoded_iban", "encoded_account_holder", "encoded_payment_url"
        ).get()
        assert not {IBAN, "Alice Martin", payment_url} & set(stored)
        assert "Alice Martin" in html(authenticated_client.get(url("edit", public_list.list_id)))

    @pytest.mark.parametrize(
        "data",
        [
            {"iban": IBAN},
            {"iban": IBAN[:-1] + "3", "account_holder": "Alice"},
            {"iban": "not an IBAN", "account_holder": "Alice"},
            {"payment_url": "ftp://pay.example.com/"},
        ],
        ids=["no holder", "typing error", "not an IBAN", "not a web link"],
    )
    def test_mistakes_are_refused(self, authenticated_client, user, data):
        public_list = PublicListFactory(organizer=user)

        assert self.save(authenticated_client, public_list, **data).status_code == 200
        public_list.refresh_from_db()
        assert not public_list.has_payment_details

    def test_guests_see_them_only_once_confirmed(self, client, pram, guest):
        contribution(pram, 50, guest=guest)
        waiting = contribution(
            pram, 50, confirmed_at=None, guest__confirmed_at=None, guest__name="Paul"
        )

        for page in (shared_url(pram), item_url(pram), guest_url(waiting.guest)):
            assert GROUPED_IBAN not in html(client.get(page))
        assert GROUPED_IBAN in html(client.get(guest_url(guest)))

    def test_organizer_is_told_when_they_miss(self, authenticated_client, user):
        item = PublicListItemFactory(public_list__organizer=user, accepts_contributions=True)
        detail = url("detail", item.public_list.list_id)

        assert "guests cannot contribute yet" in html(authenticated_client.get(detail))
        page = html(Client().get(shared_url(item)))
        assert "Contributions to this gift are not possible for now" in page
        assert item_url(item) not in page
        assert Client().get(item_url(item)).url == shared_url(item)


class TestItemForm:
    def add(self, client, public_list, **data):
        return client.post(
            url("item_add", public_list.list_id),
            {"title": "Pram", "quantity": 1, "accepts_contributions": "on", **data},
        )

    def test_contributions_need_a_quantity_of_one(self, authenticated_client, public_list):
        assert self.add(authenticated_client, public_list, quantity=2).status_code == 200
        assert self.add(authenticated_client, public_list, price=0).status_code == 200
        assert not public_list.items.exists()

        self.add(authenticated_client, public_list, price=450)
        assert public_list.items.get().accepts_contributions


class TestContributing:
    def test_promise_is_confirmed_from_the_email(self, client, pram):
        response = client.post(
            item_url(pram), {"amount": "50", "name": "Jeanne", "email": "jeanne@example.com"}
        )

        assert response.url == f"{shared_url(pram)}?check_email=1"
        assert "You want to contribute to" in mail.outbox[0].body
        promise = PublicListReservation.objects.get()
        assert promise.confirmed_at is None
        # The link that asks for another email leads back to the same form
        assert item_url(pram) in html(client.get(shared_url(pram)))

        response = client.post(guest_url(promise.guest, "confirm"), {"name": "Jeanne"})

        promise.refresh_from_db()
        assert promise.confirmed_at
        assert promise.amount == 50
        page = html(client.get(response.url))
        assert GROUPED_IBAN in page
        assert "Alice Martin" in page
        assert promise.reference in page

    def test_known_guest_needs_no_email(self, guest_client, pram, guest):
        assert guest_client.post(item_url(pram), {"amount": "50.50"}).url == guest_url(guest)
        assert guest.reservations.get().amount == Decimal("50.50")
        assert not mail.outbox

    @pytest.mark.parametrize("amount", ["", "0", "-5", "0.001", "450.01"])
    def test_wrong_amounts_are_refused(self, guest_client, pram, amount):
        assert guest_client.post(item_url(pram), {"amount": amount}).status_code == 400
        assert not PublicListReservation.objects.exists()

    def test_never_more_than_what_is_left(self, guest_client, pram):
        contribution(pram, 400)

        response = guest_client.post(item_url(pram), {"amount": "60"})

        assert response.status_code == 400
        assert "Only €50.00 is left to fund." in html(response)
        assert guest_client.post(item_url(pram), {"amount": "50"}).status_code == 303
        page = html(Client().get(shared_url(pram)))
        assert "Fully funded" in page
        assert item_url(pram) not in page
        assert "already funded" in html(Client().get(item_url(pram)))

    def test_a_gift_is_bought_or_funded_but_never_both(self, guest_client, public_list, pram):
        page = html(guest_client.get(shared_url(pram)))
        assert item_url(pram) in page
        assert link(pram, "reserve") in page

        contribution(pram, 50)
        bought = PublicListItemFactory(
            public_list=public_list, price=100, accepts_contributions=True
        )
        PublicListReservationFactory(item=bought)

        page = html(guest_client.get(shared_url(pram)))
        assert item_url(pram) in page
        assert link(pram, "reserve") not in page
        assert item_url(bought) not in page
        refused = guest_client.post(item_url(pram, "reserve"), {"quantity": 1})
        assert "it cannot be reserved" in html(refused)
        assert guest_client.post(item_url(bought), {"amount": "10"}).status_code == 400

    def test_a_pot_takes_any_amount_and_is_never_bought(self, guest_client, public_list):
        pot = PublicListItemFactory(public_list=public_list, accepts_contributions=True)
        contribution(pot, 5000)

        page = html(guest_client.get(shared_url(pot)))
        assert "Pot: any amount" in page
        assert "left to fund" not in page
        assert link(pot, "reserve") not in page
        refused = guest_client.post(item_url(pot, "reserve"), {"quantity": 1})
        assert refused.status_code == 400
        assert guest_client.post(item_url(pot), {"amount": "9000"}).status_code == 303

    def test_a_gift_without_contributions_refuses_them(self, guest_client, public_list):
        item = PublicListItemFactory(public_list=public_list, price=100)

        assert guest_client.post(item_url(item), {"amount": "10"}).status_code == 400
        assert item_url(item) not in html(guest_client.get(shared_url(item)))

    def test_another_contribution_once_the_first_one_is_sent(self, guest_client, pram, guest):
        first = contribution(pram, 50, guest=guest)
        assert guest_client.get(item_url(pram)).url == guest_url(guest)

        guest_client.post(own_url(first, "mark_bought"), {"bought": "1"})

        assert guest_client.post(item_url(pram), {"amount": "20"}).url == guest_url(guest)
        assert guest.reservations.promised() == 70

    def test_lapsed_promise_is_lost_when_the_gift_was_funded_meanwhile(self, client, pram):
        late = contribution(
            pram, 100, confirmed_at=None, held_until=timezone.now(), guest__confirmed_at=None
        )
        contribution(pram, 400)

        response = client.post(guest_url(late.guest, "confirm"), {"name": "Paul"})

        assert "No longer available: Pram" in html(response)
        assert not late.guest.reservations.exists()

    def test_promise_is_lost_when_the_payment_details_were_removed(self, client, pram):
        waiting = contribution(pram, 50, confirmed_at=None, guest__confirmed_at=None)
        PublicList.objects.update(encoded_iban="")

        response = client.post(guest_url(waiting.guest, "confirm"), {"name": "Paul"})

        assert "No longer available: Pram" in html(response)
        assert not waiting.guest.reservations.exists()

    def test_lapsed_reservation_is_lost_when_someone_contributed_meanwhile(self, client, pram):
        late = PublicListReservationFactory(
            item=pram, confirmed_at=None, held_until=timezone.now(), guest__confirmed_at=None
        )
        contribution(pram, 10)

        response = client.post(guest_url(late.guest, "confirm"), {"name": "Paul"})

        assert "No longer available: Pram" in html(response)
        assert not late.guest.reservations.exists()


class TestPersonalPage:
    def test_changes_the_amount_within_what_is_left(self, client, pram, guest):
        promise = contribution(pram, 50, guest=guest)
        contribution(pram, 300)
        change = own_url(promise, "change_offer")

        assert client.post(change, {"amount": "151"}).status_code == 400
        assert client.post(change, {"amount": "150"}).status_code == 303
        promise.refresh_from_db()
        assert promise.amount == 150

        PublicList.objects.update(status=PublicList.Status.CLOSED)
        assert client.post(change, {"amount": "10"}).status_code == 400

    @pytest.mark.parametrize("state", ["bought", "received"])
    def test_sent_money_cannot_be_changed_nor_cancelled(self, client, pram, guest, state):
        promise = contribution(pram, 50, guest=guest, **{state: True})

        assert client.post(own_url(promise, "change_offer"), {"amount": "5"}).status_code == 400
        assert client.post(own_url(promise, "cancel")).status_code == 400
        promise.refresh_from_db()
        assert promise.amount == 50
        assert GROUPED_IBAN not in html(client.get(guest_url(guest)))

    def test_guest_cannot_take_back_what_the_organizer_received(self, client, pram, guest):
        promise = contribution(pram, 50, guest=guest, bought=True, received=True)

        client.post(own_url(promise, "mark_bought"), {"bought": "0"})

        promise.refresh_from_db()
        assert promise.bought
        assert "The organizer received it" in html(client.get(guest_url(guest)))

    def test_payment_details_stay_after_the_closing(self, client, pram, guest):
        contribution(pram, 50, guest=guest)
        PublicList.objects.update(status=PublicList.Status.CLOSED)

        assert GROUPED_IBAN in html(client.get(guest_url(guest)))

        PublicList.objects.update(encoded_iban="")
        assert "ask them how to send the money" in html(client.get(guest_url(guest)))


class TestOrganizer:
    def test_follows_what_is_promised_and_received(
        self, authenticated_client, public_list, pram, guest
    ):
        promise = contribution(pram, 100, guest=guest, message="Welcome!")
        contribution(pram, 50, received=True)
        detail = url("detail", public_list.list_id)

        page = html(authenticated_client.get(detail))
        assert "€150.00 promised, of which €50.00 received" in page
        assert "€300.00 left to fund" in page
        assert promise.reference in page

        authenticated_client.post(organizer_url(promise, "mark_received"), {"received": "1"})
        page = html(authenticated_client.get(detail))
        assert "€150.00 promised, of which €150.00 received" in page
        assert "of which €150.00 received" in html(Client().get(shared_url(pram)))

        authenticated_client.post(organizer_url(promise, "mark_received"), {"received": "0"})
        promise.refresh_from_db()
        assert not promise.received

    def test_cancels_a_promise_that_was_never_paid(self, authenticated_client, pram, guest):
        promise = contribution(pram, 100, guest=guest, bought=True)

        authenticated_client.post(organizer_url(promise, "cancel_promise"))

        assert not PublicListReservation.objects.exists()
        [email] = mail.outbox
        assert email.to == [guest.email]
        assert "The organizer cancelled your contribution of €100.00" in email.body

    def test_cannot_cancel_what_they_received(self, authenticated_client, pram):
        promise = contribution(pram, 100, received=True)

        response = authenticated_client.post(organizer_url(promise, "cancel_promise"), follow=True)

        assert "You already received this contribution." in html(response)
        assert PublicListReservation.objects.exists()
        assert not mail.outbox

    def test_cancelling_works_once_the_address_is_erased(self, authenticated_client, pram, guest):
        promise = contribution(pram, 100, guest=guest)
        PublicListGuest.objects.update(email_address="")

        authenticated_client.post(organizer_url(promise, "cancel_promise"))

        assert not PublicListReservation.objects.exists()
        assert not mail.outbox

    def test_surprise_hides_the_contributions(self, authenticated_client, public_list, pram):
        PublicList.objects.update(surprise=True)
        promise = contribution(pram, 100, guest__name="Aunt Paula", received=True)

        for address in (url("detail", public_list.list_id), shared_url(pram)):
            page = html(authenticated_client.get(address))
            assert "€100.00" not in page
            assert "Aunt Paula" not in page
        for action in ("mark_received", "cancel_promise"):
            response = authenticated_client.post(organizer_url(promise, action))
            assert response.status_code == 404
        # The guests know what is promised, not what arrived: the organizer may open their link
        page = html(Client().get(shared_url(pram)))
        assert "€100.00 promised" in page
        assert "received" not in page

    def test_edited_gift_keeps_its_promises(self, authenticated_client, pram, guest):
        contribution(pram, 100, guest=guest)
        edit = url("item_edit", pram.public_list.list_id, pram.item_id)

        authenticated_client.post(
            edit, {"title": "Pram", "quantity": 1, "price": 80, "accepts_contributions": "on"}
        )
        assert "Fully funded" in html(Client().get(shared_url(pram)))

        authenticated_client.post(edit, {"title": "Pram", "quantity": 2, "price": 450})
        page = html(Client().get(shared_url(pram)))
        assert "€100.00 promised" in page
        assert "Contributions to this gift are not possible for now" in page
        assert item_url(pram) not in page
        assert "You offer" not in html(Client().get(guest_url(guest)))

    def test_cannot_act_on_a_promise_that_is_not_confirmed(self, authenticated_client, pram):
        promise = contribution(pram, 100, confirmed_at=None)

        for action in ("mark_received", "cancel_promise"):
            response = authenticated_client.post(organizer_url(promise, action))
            assert response.status_code == 404

    def test_someone_else_gets_a_404(self, authenticated_client):
        promise = contribution(PublicListItemFactory(accepts_contributions=True), 10)

        for action in ("mark_received", "cancel_promise"):
            response = authenticated_client.post(organizer_url(promise, action))
            assert response.status_code == 404

    def test_removed_gift_keeps_its_contributions(self, authenticated_client, pram, guest):
        contribution(pram, 100, guest=guest)
        contribution(pram, 20, guest=guest, received=True)

        authenticated_client.post(
            url("item_remove", pram.public_list.list_id, pram.item_id), follow=True
        )

        [email] = mail.outbox
        assert "to which you contribute" in email.body
        detail = html(authenticated_client.get(url("detail", pram.public_list.list_id)))
        assert "€120.00 promised" in detail
