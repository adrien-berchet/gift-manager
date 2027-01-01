"""Tests of the public list rules that no page shows."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from gift_manager.public_lists import service
from gift_manager.public_lists.models import PublicList
from gift_manager.public_lists.models import PublicListEmail
from gift_manager.tests.factories import PublicListGuestFactory
from gift_manager.tests.factories import PublicListItemFactory
from gift_manager.tests.factories import PublicListReservationFactory


@pytest.mark.django_db
def test_daily_run_erases_old_guest_addresses(settings):
    """Only the lists closed for more than six months are concerned."""
    settings.SITE_BASE_URL = "https://gifts.example.com"
    now = timezone.now()
    old, recent, still_open = (
        PublicListGuestFactory(public_list__status=status, public_list__closed_at=closed_at)
        for status, closed_at in (
            (PublicList.Status.CLOSED, now - timedelta(days=200)),
            (PublicList.Status.CLOSED, now - timedelta(days=100)),
            (PublicList.Status.OPEN, None),
        )
    )

    old_email, recent_email = (
        PublicListEmail.objects.create(address_digest="address", visitor_digest="visitor")
        for _ in range(2)
    )
    PublicListEmail.objects.filter(pk=old_email.pk).update(sent_at=now - timedelta(days=2))

    call_command("send_gift_digest", "--dry-run")
    old.refresh_from_db()
    assert old.email

    call_command("send_gift_digest")
    for guest in (old, recent, still_open):
        guest.refresh_from_db()
    assert (old.email, old.email_digest) == ("", "")
    assert recent.email
    assert still_open.email
    assert PublicListEmail.objects.get() == recent_email


@pytest.mark.django_db
def test_confirming_uses_what_the_reservation_became(monkeypatch):
    """A request replaced or cancelled while the confirmation waits for the gift is left out."""
    waiting = PublicListReservationFactory(confirmed_at=None)
    lock_item = service._lock_item

    def lock_after_a_cancellation(item):
        waiting.delete()
        return lock_item(item)

    monkeypatch.setattr(service, "_lock_item", lock_after_a_cancellation)

    assert service.confirm(waiting.guest, name="Jeanne") == []
    assert not waiting.guest.reservations.exists()


@pytest.mark.skipif(connection.vendor != "postgresql", reason="Row locks need PostgreSQL")
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ("fields", "offer"),
    [
        ({"quantity": 3}, {"quantity": 1}),
        (
            {
                "price": 35,
                "accepts_contributions": True,
                "public_list__payment_url": "https://pay.example.com/",
            },
            {"amount": 10},
        ),
    ],
    ids=["quantity", "contribution"],
)
def test_guests_together_never_offer_more_than_wanted(fields, offer):
    """Reservations that start together are served one after the other."""
    item = PublicListItemFactory(**fields)
    guests = [PublicListGuestFactory(public_list=item.public_list) for _ in range(8)]
    start = Barrier(len(guests))

    def reserve(guest):
        try:
            start.wait(timeout=10)
            service.reserve(item, guest, **offer, confirmed=True)
        except service.PublicListError:
            return False
        finally:
            connection.close()
        return True

    with ThreadPoolExecutor(max_workers=len(guests)) as executor:
        reserved = list(executor.map(reserve, guests))

    assert sum(reserved) == 3
    assert item.reservations.count() == 3
