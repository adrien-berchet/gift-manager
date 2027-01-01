"""Public gift list business rules: publish a list, reserve its items, change a reservation.

Every reservation change locks the row of its item, so two guests cannot take the last one. Errors
meant for the visitor are raised as ``PublicListError`` with a translated message; nothing is saved
then.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import ngettext

from gift_manager.email_encoding import encode_email
from gift_manager.public_lists.models import PublicList
from gift_manager.public_lists.models import PublicListEmail
from gift_manager.public_lists.models import PublicListGuest
from gift_manager.public_lists.models import PublicListItem
from gift_manager.public_lists.models import PublicListReservation
from gift_manager.public_lists.models import new_token
from gift_manager.public_lists.models import private_digest

if TYPE_CHECKING:
    from django.contrib.auth.models import User
    from django.db.models import QuerySet

HOLD_DURATION = timedelta(hours=24)
# How long after the closing of a list the email addresses of its guests are kept
GUEST_EMAIL_RETENTION = timedelta(days=183)
EMAIL_LIMIT_WINDOW = timedelta(days=1)


class PublicListError(Exception):
    """A refused change; ``message`` is translated and meant for the visitor."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


# ---------------------------------------------------------------------------
# Organizer
# ---------------------------------------------------------------------------


def organized_by(user: User) -> QuerySet[PublicList]:
    """Return the lists the user organizes; the only way organizer pages look a list up."""
    return PublicList.objects.filter(organizer=user)


def open_list(public_list: PublicList) -> None:
    """Make the link of a draft or closed list work."""
    public_list.status = PublicList.Status.OPEN
    public_list.closed_at = None
    public_list.save(update_fields=["status", "closed_at"])


def close_list(public_list: PublicList) -> None:
    """Stop the reservations; the guests keep their personal page."""
    public_list.status = PublicList.Status.CLOSED
    public_list.closed_at = timezone.now()
    public_list.save(update_fields=["status", "closed_at"])


def regenerate_link(public_list: PublicList) -> None:
    """Replace the link of the list; the personal pages of its guests keep theirs."""
    public_list.token = new_token()
    public_list.save(update_fields=["token"])


def update_item(item: PublicListItem) -> bool:
    """Save an edited item; return whether fewer are now wanted than what guests reserved."""
    with transaction.atomic():
        previous = PublicListItem.objects.select_for_update().get(pk=item.pk)
        item.save()
        return item.quantity < previous.quantity and (
            item.reservations.holding().total() > item.quantity
        )


def remove_item(item: PublicListItem) -> None:
    """Take an item off the list; it stays on the page of the guests who reserved it."""
    with transaction.atomic():
        PublicListItem.objects.select_for_update().get(pk=item.pk)
        if item.reservations.exists():
            item.removed = True
            item.save(update_fields=["removed"])
        else:
            item.delete()


# ---------------------------------------------------------------------------
# Guests
# ---------------------------------------------------------------------------


def _check_open(public_list: PublicList) -> None:
    if not public_list.is_open:
        raise PublicListError(gettext("This list is closed."))


def _lock_item(item: PublicListItem) -> PublicListItem:
    """Lock the item for the current transaction and return its fresh state and list."""
    locked = (
        PublicListItem.objects.select_for_update(of=("self",))
        .select_related("public_list")
        .filter(pk=item.pk)
        .first()
    )
    if locked is None:
        raise PublicListError(gettext("This gift is no longer in the list."))
    return locked


def _available(item: PublicListItem, *, besides: PublicListReservation | None = None) -> int:
    """Return how many of a locked item a guest can take, besides their own reservation."""
    if item.removed:
        return 0
    holding = item.reservations.holding()
    if besides is not None:
        holding = holding.exclude(pk=besides.pk)
    return max(item.quantity - holding.total(), 0)


def _check_available(
    item: PublicListItem, quantity: int, *, besides: PublicListReservation | None = None
) -> None:
    if item.removed:
        raise PublicListError(gettext("This gift is no longer in the list."))
    available = _available(item, besides=besides)
    if quantity <= available:
        return
    if available == 0:
        # The hint is for a guest who comes back from another browser. Everyone gets it: who
        # reserved stays private
        raise PublicListError(
            gettext(
                "Someone already takes care of this gift. If it is you, look for the email we "
                "sent you."
            )
        )
    raise PublicListError(
        ngettext(
            "Only %(count)d is left.",
            "Only %(count)d are left.",
            available,
        )
        % {"count": available}
    )


def find_guest(public_list: PublicList, email: str) -> PublicListGuest | None:
    return public_list.guests.filter(email_digest=private_digest(email)).first()


def get_guest(
    public_list: PublicList, *, name: str, email: str, confirmed: bool = False
) -> PublicListGuest:
    """Return the guest of this address, created if needed.

    ``confirmed`` says that the address is already known to belong to the visitor. The name of a
    confirmed guest is not changed: anyone may type their address.
    """
    guest, created = PublicListGuest.objects.get_or_create(
        public_list=public_list,
        email_digest=private_digest(email),
        defaults={"name": name, "email_address": encode_email(email)},
    )
    if guest.confirmed_at is None:
        if not created:
            guest.name = name
        if confirmed:
            guest.confirmed_at = timezone.now()
        guest.save(update_fields=["name", "confirmed_at"])
    return guest


def reserve(
    item: PublicListItem,
    guest: PublicListGuest,
    *,
    quantity: int,
    message: str = "",
    confirmed: bool,
    replaces: PublicListReservation | None = None,
) -> PublicListReservation:
    """Reserve an item, at once or until the guest confirms.

    ``replaces`` is a request of the same visitor that still waits for a confirmation: they can ask
    again with another address. The caller must know that it is theirs, and not rely on the address
    they typed: the answer would tell who reserved.

    Asking again once confirmed, such as with a double click, changes nothing: the quantity changes
    on the page of the guest.
    """
    with transaction.atomic():
        item = _lock_item(item)
        _check_open(item.public_list)
        now = timezone.now()
        if confirmed:
            done = guest.reservations.filter(item=item, confirmed_at__isnull=False).first()
            if done is not None:
                return done
        if replaces is not None:
            # It may have been confirmed while this waited for the item
            replaces = item.reservations.filter(pk=replaces.pk, confirmed_at__isnull=True).first()
        _check_available(item, quantity, besides=replaces)
        if replaces is not None:
            replaces.delete()
        return PublicListReservation.objects.create(
            guest=guest,
            item=item,
            quantity=quantity,
            message=message,
            held_until=now + HOLD_DURATION,
            confirmed_at=now if confirmed else None,
        )


def confirm(guest: PublicListGuest, *, name: str) -> list[PublicListItem]:
    """Confirm the guest and what they reserved; return the items they can no longer have.

    ``name`` is kept the first time only: until then, anyone may have typed the address and another
    name.
    """
    _check_open(guest.public_list)
    gone = []
    confirmed_items = set()
    with transaction.atomic():
        # A second click waits for the first one. Without a key lock, which would block a
        # reservation that holds the item and needs the guest
        PublicListGuest.objects.select_for_update(no_key=True).get(pk=guest.pk)
        # Always in the same order, so that two guests never wait for each other
        pending = guest.reservations.filter(confirmed_at__isnull=True)
        for waiting in pending.select_related("item").order_by("item_id", "-pk"):
            item = _lock_item(waiting.item)
            # It may have been cancelled or replaced while this waited for the item
            reservation = pending.select_for_update().filter(pk=waiting.pk).first()
            if reservation is None:
                continue
            # The same request twice comes from a guest who asked again from another browser
            pending.filter(item=item, quantity=reservation.quantity).exclude(
                pk=reservation.pk
            ).delete()
            if reservation.quantity <= _available(item, besides=reservation):
                reservation.confirmed_at = timezone.now()
                reservation.save(update_fields=["confirmed_at"])
                confirmed_items.add(item.pk)
            else:
                reservation.delete()
                if item.pk not in confirmed_items:
                    gone.append(item)
        if guest.confirmed_at is None:
            guest.name = name
            guest.confirmed_at = timezone.now()
            guest.save(update_fields=["name", "confirmed_at"])
    return gone


def change_quantity(reservation: PublicListReservation, quantity: int) -> None:
    """Change a confirmed reservation; taking fewer is possible even on a removed item."""
    with transaction.atomic():
        item = _lock_item(reservation.item)
        _check_open(item.public_list)
        reservation.refresh_from_db(
            fields=["quantity"], from_queryset=PublicListReservation.objects.select_for_update()
        )
        if quantity > reservation.quantity:
            _check_available(item, quantity, besides=reservation)
        reservation.quantity = quantity
        reservation.save(update_fields=["quantity"])


def erase_old_addresses() -> None:
    """Erase the guest addresses of the lists closed long ago, and what the email limits counted."""
    now = timezone.now()
    PublicListGuest.objects.filter(
        public_list__status=PublicList.Status.CLOSED,
        public_list__closed_at__lt=now - GUEST_EMAIL_RETENTION,
    ).exclude(email_address="").update(email_address="", email_digest="")
    PublicListEmail.objects.filter(sent_at__lt=now - EMAIL_LIMIT_WINDOW).delete()
