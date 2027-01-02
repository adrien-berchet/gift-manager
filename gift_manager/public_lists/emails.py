"""Public gift list emails: the link that confirms a reservation, and the changes of a gift.

Anyone who has the link of a list can make an email leave, to any address. So the emails hold
nothing that the visitor typed, and are limited per list, per address and per visitor. The limits
are counted in the database: without Redis, the cache is local to each process.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext

from gift_manager.email_layout import layout_context
from gift_manager.public_lists.models import PublicListEmail
from gift_manager.public_lists.models import private_digest
from gift_manager.public_lists.service import EMAIL_LIMIT_WINDOW
from gift_manager.public_lists.service import PublicListError

if TYPE_CHECKING:
    from collections.abc import Callable

    from gift_manager.public_lists.models import PublicListGuest
    from gift_manager.public_lists.models import PublicListItem
    from gift_manager.public_lists.models import PublicListReservation

logger = logging.getLogger(__name__)

CONFIRM = "confirm"
ITEM_CHANGED = "item_changed"
PROMISE_CANCELLED = "promise_cancelled"


def count_email(guest: PublicListGuest, visitor: str) -> None:
    """Count one email that a visitor makes leave, or refuse it once a daily limit is reached."""
    sent = PublicListEmail.objects.filter(sent_at__gte=timezone.now() - EMAIL_LIMIT_WINDOW)
    visitor_digest = private_digest(visitor)
    limits = [
        (sent.filter(public_list=guest.public_list), settings.PUBLIC_LIST_EMAILS_PER_LIST),
        (sent.filter(address_digest=guest.email_digest), settings.PUBLIC_LIST_EMAILS_PER_ADDRESS),
        (sent.filter(visitor_digest=visitor_digest), settings.PUBLIC_LIST_EMAILS_PER_VISITOR),
    ]
    if any(emails.count() >= limit for emails, limit in limits):
        raise PublicListError(gettext("Too many emails were sent today. Try again tomorrow."))
    PublicListEmail.objects.create(
        public_list=guest.public_list,
        address_digest=guest.email_digest,
        visitor_digest=visitor_digest,
    )


def _send(
    reservation: PublicListReservation,
    kind: str,
    subject: str,
    build_absolute_uri: Callable[[str], str],
) -> bool:
    """Send one email about a reservation, in the active language; return whether it left.

    ``subject`` takes the title of the list as ``%(list)s``.
    """
    guest = reservation.guest
    context = {
        **layout_context(build_absolute_uri),
        "public_list": guest.public_list,
        "reservation": reservation,
        "item": reservation.item,
        "personal_url": build_absolute_uri(
            reverse("gift_manager:public_list_guest", args=[guest.token])
        ),
    }
    template = f"gift_manager/email/public_list_{kind}"
    message = EmailMultiAlternatives(
        # Titles are typed on one line, but a header must never hold a line break
        subject=" ".join((subject % {"list": guest.public_list.title}).split()),
        body=render_to_string(f"{template}.txt", context),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[guest.email],
    )
    message.attach_alternative(render_to_string(f"{template}.html", context), "text/html")
    try:
        message.send()
    except Exception:
        logger.exception("Could not send a public list email to guest %s", guest.pk)
        return False
    return True


def send_confirmation(
    reservation: PublicListReservation, build_absolute_uri: Callable[[str], str]
) -> bool:
    """Email the link that confirms a reservation; return whether it left."""
    if reservation.is_contribution:
        subject = gettext('"%(list)s": confirm your contribution')
    else:
        subject = gettext('"%(list)s": confirm your reservation')
    return _send(reservation, CONFIRM, subject, build_absolute_uri)


def tell_item_changed(item: PublicListItem, build_absolute_uri: Callable[[str], str]) -> int:
    """Tell the guests who reserved an item that it was reduced or removed; return how many.

    These emails are not limited: they only go to confirmed guests, and a stranger who used the
    limits up must not keep them from leaving.
    """
    # Nothing changes for a gift that already arrived
    reservations = item.reservations.filter(confirmed_at__isnull=False, received=False).exclude(
        guest__email_address=""
    )
    # One email for each guest, even if they contributed twice
    by_guest = {
        reservation.guest_id: reservation
        for reservation in reservations.select_related("guest__public_list", "item")
    }
    return sum(
        _send(
            reservation,
            ITEM_CHANGED,
            gettext('"%(list)s": a gift you reserved has changed'),
            build_absolute_uri,
        )
        for reservation in by_guest.values()
    )


def tell_promise_cancelled(
    reservation: PublicListReservation, build_absolute_uri: Callable[[str], str]
) -> bool:
    """Tell a guest that the organizer cancelled their contribution; return whether it left."""
    return bool(reservation.guest.email_address) and _send(
        reservation,
        PROMISE_CANCELLED,
        gettext('"%(list)s": your contribution was cancelled'),
        build_absolute_uri,
    )
