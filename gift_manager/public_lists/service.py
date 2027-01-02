"""Public gift list business rules: publish a list, reserve its items, change a reservation.

Every reservation change locks the row of its item, so two guests cannot take the last one. Errors
meant for the visitor are raised as ``PublicListError`` with a translated message; nothing is saved
then.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import ngettext

from gift_manager.email_encoding import encode_email
from gift_manager.models import Person
from gift_manager.models import ReceivedGift
from gift_manager.public_lists.models import PublicList
from gift_manager.public_lists.models import PublicListEmail
from gift_manager.public_lists.models import PublicListGuest
from gift_manager.public_lists.models import PublicListItem
from gift_manager.public_lists.models import PublicListReservation
from gift_manager.public_lists.models import new_token
from gift_manager.public_lists.models import private_digest
from gift_manager.services import PermissionService
from gift_manager.templatetags.custom_filters import format_price

if TYPE_CHECKING:
    from decimal import Decimal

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


def managed_by(user: User) -> QuerySet[PublicList]:
    """Return the lists the user organizes, alone or not; the way organizer pages find a list."""
    return PublicList.objects.filter(Q(organizer=user) | Q(co_organizer=user))


def stop_sharing_after_unfriending(user: User, former_friend: User) -> None:
    """Former friends no longer manage the lists of each other."""
    PublicList.objects.filter(
        Q(organizer=user, co_organizer=former_friend)
        | Q(organizer=former_friend, co_organizer=user)
    ).update(co_organizer=None)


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


def offer_title(reservation: PublicListReservation) -> str:
    """Return the gift and how much of it a guest offers, as a title outside of the list."""
    title = reservation.item.title
    if reservation.is_contribution:
        return gettext("%(gift)s (contribution of %(amount)s)") % {
            "gift": title,
            "amount": format_price(reservation.amount, reservation.item.public_list.currency),
        }
    return f"{title} ({reservation.quantity})" if reservation.quantity > 1 else title


def receive(reservation: PublicListReservation, user: User) -> None:
    """Record that a gift or its money arrived, and add it to the received gifts of ``user``.

    The thank-you is then followed there, like for any other received gift.
    """
    with transaction.atomic():
        reservation = _lock_for_organizer(reservation)
        if reservation.received:
            return
        item = reservation.item
        occasion_length = ReceivedGift._meta.get_field("occasion_text").max_length  # noqa: SLF001
        reservation.received = True
        reservation.received_gift = ReceivedGift.objects.create(
            recipient_user=user,
            title=offer_title(reservation),
            description=item.description,
            # An example is not what the guest bought
            url="" if item.link_is_example else item.url,
            occasion_text=item.public_list.title[:occasion_length],
            giver_label=reservation.guest.name,
            giver_note=reservation.message,
        )
        reservation.save(update_fields=["received", "received_gift"])


def undo_receive(reservation: PublicListReservation, user: User) -> None:
    """Take a reception back, with its entry in the received gifts of ``user``.

    Refused when it would lose a thank-you or a reaction, or change the log of the other organizer.
    """
    with transaction.atomic():
        reservation = _lock_for_organizer(reservation)
        gift = reservation.followed_gift
        if gift is not None and gift.recipient_user_id != user.pk:
            raise PublicListError(
                gettext("This gift is in the received gifts of the other organizer.")
            )
        if reservation.is_answered:
            raise PublicListError(
                gettext("This gift already has a thank-you or a reaction in the received gifts.")
            )
        reservation.received = False
        reservation.received_gift = None
        reservation.save(update_fields=["received", "received_gift"])
        if gift is not None:
            gift.delete()


def _lock_for_organizer(reservation: PublicListReservation) -> PublicListReservation:
    return PublicListReservation.objects.select_for_update().get(pk=reservation.pk)


def cancel_promise(reservation: PublicListReservation) -> None:
    """Cancel a contribution whose money never arrived."""
    with transaction.atomic():
        reservation = _lock_for_organizer(reservation)
        if reservation.received:
            raise PublicListError(gettext("You already received this contribution."))
        reservation.delete()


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


def _refusal(
    item: PublicListItem,
    *,
    quantity: int,
    amount: Decimal | None,
    besides: PublicListReservation | None = None,
) -> str:
    """Return why a guest cannot offer this of a locked item, or nothing when they can.

    ``besides`` is the reservation of this guest, which must not count against them.
    """
    if item.removed:
        return gettext("This gift is no longer in the list.")
    others = item.reservations.holding()
    if besides is not None:
        others = others.exclude(pk=besides.pk)
    available = max(item.quantity - others.total(), 0)
    # Never both bought and funded
    if available == 0 or (amount is not None and others.total()):
        # The hint is for a guest who comes back from another browser. Everyone gets it: who
        # reserved stays private
        return gettext(
            "Someone already takes care of this gift. If it is you, look for the email we sent you."
        )
    promised = others.promised()
    if amount is not None:
        return _amount_refusal(item, amount, promised)
    if item.is_pot or promised:
        return gettext("Guests contribute to this gift: it cannot be reserved.")
    if quantity > available:
        return ngettext(
            "Only %(count)d is left.",
            "Only %(count)d are left.",
            available,
        ) % {"count": available}
    return ""


def _amount_refusal(item: PublicListItem, amount: Decimal, promised: Decimal) -> str:
    if not (item.accepts_contributions and item.public_list.has_payment_details):
        return gettext("Contributions to this gift are not possible for now.")
    if item.price is None or promised + amount <= item.price:
        return ""
    if promised >= item.price:
        return gettext("This gift is already funded.")
    return gettext("Only %(amount)s is left to fund.") % {
        "amount": format_price(item.price - promised, item.public_list.currency)
    }


def _check_available(item: PublicListItem, **offer) -> None:
    if refusal := _refusal(item, **offer):
        raise PublicListError(refusal)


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
    quantity: int = 0,
    amount: Decimal | None = None,
    message: str = "",
    confirmed: bool,
    replaces: PublicListReservation | None = None,
) -> PublicListReservation:
    """Reserve a number of an item or contribute an amount, at once or until the guest confirms.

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
            done = guest.reservations.ongoing().filter(item=item).first()
            if done is not None:
                return done
        if replaces is not None:
            # It may have been confirmed while this waited for the item
            replaces = item.reservations.filter(pk=replaces.pk, confirmed_at__isnull=True).first()
        _check_available(item, quantity=quantity, amount=amount, besides=replaces)
        if replaces is not None:
            replaces.delete()
        return PublicListReservation.objects.create(
            guest=guest,
            item=item,
            quantity=quantity,
            amount=amount,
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
            offer = {"quantity": reservation.quantity, "amount": reservation.amount}
            pending.filter(item=item, **offer).exclude(pk=reservation.pk).delete()
            if not _refusal(item, **offer, besides=reservation):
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


def _lock_reservation(reservation: PublicListReservation) -> None:
    """Lock and refresh a reservation that its guest changes, unless it is final."""
    reservation.refresh_from_db(from_queryset=PublicListReservation.objects.select_for_update())
    if reservation.is_final:
        raise PublicListError(
            gettext("This contribution is already paid.")
            if reservation.is_contribution
            else gettext("The organizer already received this gift.")
        )


def change_offer(reservation: PublicListReservation, value: int | Decimal) -> None:
    """Change the quantity or the amount; offering less is possible even on a removed item."""
    field = "amount" if reservation.is_contribution else "quantity"
    with transaction.atomic():
        item = _lock_item(reservation.item)
        _check_open(item.public_list)
        _lock_reservation(reservation)
        offer = {"quantity": reservation.quantity, "amount": reservation.amount, field: value}
        if value > getattr(reservation, field):
            _check_available(item, **offer, besides=reservation)
        setattr(reservation, field, value)
        reservation.save(update_fields=[field])


def cancel(reservation: PublicListReservation) -> None:
    """Cancel what a guest offers, at their request."""
    with transaction.atomic():
        _lock_reservation(reservation)
        reservation.delete()


def plan_recipient(user: User, public_list: PublicList) -> dict[str, str]:
    """Return the fields that name the organizer in a new gift plan of ``user``.

    They stay empty when the organizer is neither a contact nor a friend: the link of a list must
    not tell whose account it belongs to.
    """
    organizer = public_list.organizer
    contact = Person.objects.accessible_by(user).filter(account=organizer).first()
    if contact is not None:
        return {"recipient": f"person:{contact.person_id}"}
    if PermissionService.users_are_friends(user, organizer):
        return {
            "new_person-first_name": organizer.first_name or organizer.username,
            "new_person-family_name": organizer.last_name,
        }
    return {}


def erase_old_addresses() -> None:
    """Erase the guest addresses of the lists closed long ago, and what the email limits counted."""
    now = timezone.now()
    PublicListGuest.objects.filter(
        public_list__status=PublicList.Status.CLOSED,
        public_list__closed_at__lt=now - GUEST_EMAIL_RETENTION,
    ).exclude(email_address="").update(email_address="", email_digest="")
    PublicListEmail.objects.filter(sent_at__lt=now - EMAIL_LIMIT_WINDOW).delete()
