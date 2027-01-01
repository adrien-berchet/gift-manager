"""Secret Santa emails: the personal link of each participant, with a stop link.

Emails go to addresses typed by the organizer, so they hold only the name, date and budget of
the exchange, the organizer's name, the participant's name and the two links; never the guidelines
nor who the participant drew. Every organizer has a quota of emails per window. Sending happens
after the draw is committed: one failing recipient does not stop the others, and is reported.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from dataclasses import field
from datetime import timedelta
from typing import TYPE_CHECKING

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.core.mail import EmailMultiAlternatives
from django.core.mail import mailers
from django.db.models import Exists
from django.db.models import OuterRef
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils import translation
from django.utils.translation import gettext

from gift_manager.email_layout import layout_context
from gift_manager.secret_santa.models import Exchange
from gift_manager.secret_santa.models import ExchangeParticipant
from gift_manager.secret_santa.service import ExchangeError

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterable
    from datetime import date
    from datetime import datetime

    from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger(__name__)

STOP_SALT = "gift_manager.secret_santa.stop"


@dataclass
class SendReport:
    """What happened to each participant of one sending."""

    sent: list[ExchangeParticipant] = field(default_factory=list)
    no_email: list[ExchangeParticipant] = field(default_factory=list)
    stopped: list[ExchangeParticipant] = field(default_factory=list)
    failed: list[ExchangeParticipant] = field(default_factory=list)
    over_limit: list[ExchangeParticipant] = field(default_factory=list)


def organizer_name(exchange: Exchange) -> str:
    organizer = exchange.organizer
    return organizer.get_full_name().strip() or organizer.username


def participant_path(participant: ExchangeParticipant) -> str:
    """Return the path of the personal page, under the organizer's language prefix."""
    with translation.override(participant.exchange.organizer.profile.language):
        return reverse("gift_manager:secret_santa_participant", args=[participant.token])


def make_stop_token(participant: ExchangeParticipant) -> str:
    """Return the signed token of the "stop emails for this exchange" link."""
    return signing.dumps(participant.pk, salt=STOP_SALT)


def read_stop_token(token: str) -> int | None:
    """Return the participant id held by a stop token, or None when it is not valid."""
    try:
        participant_id = signing.loads(token, salt=STOP_SALT)
    except signing.BadSignature:
        return None
    return participant_id if isinstance(participant_id, int) else None


def stop_path(participant: ExchangeParticipant) -> str:
    with translation.override(participant.exchange.organizer.profile.language):
        return reverse("gift_manager:secret_santa_stop_emails", args=[make_stop_token(participant)])


def _quota_key(exchange: Exchange) -> str:
    return f"gift_manager:secret-santa-emails:{exchange.organizer_id}"


def _reserve_quota(exchange: Exchange) -> bool:
    """Count one email for the organizer; False once the quota of the window is used up.

    The window starts with the first email and lasts ``SECRET_SANTA_EMAIL_WINDOW_SECONDS``.
    """
    limit = settings.SECRET_SANTA_EMAIL_LIMIT
    window = settings.SECRET_SANTA_EMAIL_WINDOW_SECONDS
    key = _quota_key(exchange)
    if cache.add(key, 1, window):
        return limit >= 1
    try:
        count = cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, window)
        count = 1
    return count <= limit


def _language(participant: ExchangeParticipant) -> str:
    account = participant.linked_account
    if account is not None and account.is_active:
        return account.profile.language
    return participant.exchange.organizer.profile.language


ASSIGNMENT = "assignment"
INVITATION = "invitation"
WISHES_CHANGED = "wishes_changed"


def _subject(kind: str, exchange: Exchange, participant: ExchangeParticipant) -> str:
    values = {"exchange": exchange.name, "participant": participant.name}
    if kind == INVITATION:
        return gettext('Secret Santa "%(exchange)s": your page, %(participant)s') % values
    if kind == WISHES_CHANGED:
        return gettext('Secret Santa "%(exchange)s": new wishes to see, %(participant)s') % values
    return gettext('Secret Santa "%(exchange)s": your link, %(participant)s') % values


def _build_message(
    participant: ExchangeParticipant,
    recipient: str,
    build_absolute_uri: Callable[[str], str],
    kind: str = ASSIGNMENT,
) -> EmailMultiAlternatives:
    exchange = participant.exchange
    personal_url = build_absolute_uri(participant_path(participant))
    stop_url = build_absolute_uri(stop_path(participant))
    with translation.override(_language(participant)):
        context = {
            **layout_context(build_absolute_uri),
            "participant_name": participant.name,
            "exchange": exchange,
            "organizer_name": organizer_name(exchange),
            "personal_url": personal_url,
            "stop_url": stop_url,
        }
        template = f"gift_manager/email/secret_santa_{kind}"
        message = EmailMultiAlternatives(
            subject=_subject(kind, exchange, participant),
            body=render_to_string(f"{template}.txt", context),
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[recipient],
            headers={
                "List-Unsubscribe": f"<{stop_url}>",
                "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            },
        )
        message.attach_alternative(
            render_to_string(f"{template}.html", context),
            "text/html",
        )
    return message


def _sort_out(
    exchange: Exchange, participants: Iterable[ExchangeParticipant], report: SendReport
) -> list[tuple[ExchangeParticipant, str]]:
    """Report the participants who get no email; return the others with their address."""
    wanted = [participant.pk for participant in participants]
    rows = {
        participant.pk: participant
        for participant in ExchangeParticipant.objects.filter(
            exchange=exchange, pk__in=wanted, declined=False
        )
        .select_related("exchange__organizer__profile", "linked_account__profile")
        .defer("gives_to", "note_for_santa")
    }
    eligible: list[tuple[ExchangeParticipant, str]] = []
    for participant in (rows[pk] for pk in dict.fromkeys(wanted) if pk in rows):
        address = participant.email
        if not address:
            report.no_email.append(participant)
        elif participant.emails_stopped:
            report.stopped.append(participant)
        else:
            eligible.append((participant, address))
    return eligible


def _send_each(
    exchange: Exchange,
    eligible: list[tuple[ExchangeParticipant, str]],
    build_absolute_uri: Callable[[str], str],
    connection,
    report: SendReport,
    kind: str,
) -> None:
    for index, (participant, address) in enumerate(eligible):
        if not _reserve_quota(exchange):
            report.over_limit.extend(rest for rest, _ in eligible[index:])
            return
        try:
            message = _build_message(participant, address, build_absolute_uri, kind)
            connection.send_messages([message])
        except Exception:
            # One broken recipient must not stop the emails of the others
            logger.exception("Could not send the Secret Santa email to %s", participant.pk)
            report.failed.append(participant)
        else:
            report.sent.append(participant)


def send_assignments(
    exchange: Exchange,
    participants: Iterable[ExchangeParticipant],
    build_absolute_uri: Callable[[str], str],
) -> SendReport:
    """Email each participant their personal link; return what happened to each of them."""
    return _send(exchange, participants, build_absolute_uri, ASSIGNMENT)


def send_invitations(exchange: Exchange, build_absolute_uri: Callable[[str], str]) -> SendReport:
    """Before the draw, email their personal link to the participants not invited yet.

    Declined participants are left out. Each participant reached is marked as invited.
    """
    if exchange.status != Exchange.Status.DRAFT:
        raise ExchangeError(gettext("The draw is done: the personal links were already sent."))
    participants = exchange.participants.filter(declined=False, invited_at__isnull=True).only("pk")
    report = _send(exchange, list(participants), build_absolute_uri, INVITATION)
    sent = [participant.pk for participant in report.sent]
    ExchangeParticipant.objects.filter(pk__in=sent, invited_at__isnull=True).update(
        invited_at=timezone.now()
    )
    return report


def _mail_connection() -> BaseEmailBackend:
    """Return a new connection of the default mailer, opened once for a whole batch."""
    return mailers.default


def _send(
    exchange: Exchange,
    participants: Iterable[ExchangeParticipant],
    build_absolute_uri: Callable[[str], str],
    kind: str,
) -> SendReport:
    report = SendReport()
    eligible = _sort_out(exchange, participants, report)
    if not eligible:
        return report

    connection = _mail_connection()
    try:
        connection.open()
    except Exception:
        logger.exception("Could not open the mail connection for Secret Santa %s", exchange.pk)
        report.failed.extend(participant for participant, _ in eligible)
        return report
    try:
        _send_each(exchange, eligible, build_absolute_uri, connection, report, kind)
    finally:
        try:
            connection.close()
        except Exception:
            logger.exception("Could not close the mail connection")

    now = timezone.now()
    ExchangeParticipant.objects.filter(pk__in=[p.pk for p in report.sent]).update(
        last_emailed_at=now
    )
    for participant in report.sent:
        participant.last_emailed_at = now
    return report


def _claim_update(santa: ExchangeParticipant, today: date) -> bool:
    """Record that ``santa`` is told today; False when there is nothing to tell any more."""
    claimed = (
        ExchangeParticipant.objects.filter(
            # A redraw may have given them another Santa since the run started. Not a join: it
            # would put the other conditions in a subquery, and two runs could both claim.
            Exists(ExchangeParticipant.objects.filter(pk=santa.pk, gives_to=OuterRef("pk"))),
            pk=santa.gives_to_id,
            santa_to_tell=True,
        )
        .exclude(santa_told_on=today)
        .update(santa_to_tell=False, santa_told_on=today)
    )
    return bool(claimed)


def send_wish_updates(
    build_absolute_uri: Callable[[str], str], *, dry_run: bool = False
) -> SendReport:
    """Tell each Santa, at most once a day, that their recipient changed their wishes or note.

    Meant for a daily run, so that several changes make one email. ``last_emailed_at`` is left
    alone: the organizer sees its effects, and could guess from them who drew whom.
    """
    today = timezone.localdate()
    changed = ExchangeParticipant.objects.filter(
        santa_to_tell=True,
        exchange__status=Exchange.Status.DRAWN,
        exchange__exchange_date__gte=today,
        exchange__organizer__is_active=True,
    ).exclude(santa_told_on=today)
    santas = (
        ExchangeParticipant.objects.filter(gives_to__in=changed, emails_stopped=False)
        .select_related("exchange__organizer__profile", "linked_account__profile")
        .defer("note_for_santa")
    )
    report = SendReport()
    for santa in santas:
        address = santa.email
        if not address:
            continue
        if dry_run:
            report.sent.append(santa)
            continue
        if not _claim_update(santa, today):
            continue
        try:
            if _reserve_quota(santa.exchange):
                _build_message(santa, address, build_absolute_uri, WISHES_CHANGED).send()
                report.sent.append(santa)
                continue
            logger.warning("Email quota used up: no Secret Santa update to %s", santa.pk)
            report.over_limit.append(santa)
        except Exception:
            # One broken recipient must not stop the emails of the others
            logger.exception("Could not send the Secret Santa update to %s", santa.pk)
            report.failed.append(santa)
        # Not told after all: the next run tries again
        ExchangeParticipant.objects.filter(pk=santa.gives_to_id).update(
            santa_to_tell=True, santa_told_on=None
        )
    return report


def can_send_again(participant: ExchangeParticipant, now: datetime | None = None) -> bool:
    """Return whether the "Send again" cooldown of this participant is over."""
    if participant.last_emailed_at is None:
        return True
    cooldown = timedelta(seconds=settings.SECRET_SANTA_RESEND_COOLDOWN_SECONDS)
    return (now or timezone.now()) - participant.last_emailed_at >= cooldown


def send_again(
    participant: ExchangeParticipant, build_absolute_uri: Callable[[str], str]
) -> SendReport:
    """Send a participant's email again, outside the cooldown.

    After the draw it is the assignment email; before it, the invitation, and only to a
    participant who was already invited.
    """
    exchange = participant.exchange
    if exchange.status == Exchange.Status.CLOSED:
        raise ExchangeError(gettext("This exchange is closed."))
    if participant.declined:
        raise ExchangeError(gettext("This participant does not take part."))
    if exchange.status == Exchange.Status.DRAFT and participant.invited_at is None:
        raise ExchangeError(gettext("Send the invitations first."))
    if not can_send_again(participant):
        raise ExchangeError(gettext("Wait a few minutes before sending this email again."))
    kind = INVITATION if exchange.status == Exchange.Status.DRAFT else ASSIGNMENT
    return _send(exchange, [participant], build_absolute_uri, kind)
