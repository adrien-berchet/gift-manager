"""Reminder digest: what needs a user's attention in the coming days.

The digest reuses the dashboard rules instead of re-implementing urgency: overdue and
due-soon gift plans come from ``build_gift_plan_action_groups`` (with the user's lookahead
as the "due soon" window) and birthdays from ``build_upcoming_birthdays``. Everything is read
through ``accessible_by(user)`` at build time, so nothing the user lost access to can leak.
"""

from dataclasses import dataclass
from dataclasses import field
from datetime import date
from datetime import datetime
from datetime import time
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.exceptions import ImproperlyConfigured
from django.urls import reverse
from django.utils import timezone

from gift_manager.birthdays import build_upcoming_birthdays
from gift_manager.event_coverage import plan_covers
from gift_manager.gift_plan_cards import build_gift_plan_action_groups
from gift_manager.models import Event
from gift_manager.models import Profile
from gift_manager.models import Relation
from gift_manager.name_ordering import name_sort_key
from gift_manager.news import NEWS_MAX_AGE
from gift_manager.news import NewsItem
from gift_manager.news import build_news

UNSUBSCRIBE_SALT = "gift_manager.digest_unsubscribe"
# Daily, weekly and monthly events would show up in every digest: only the ones that really
# are occasions (one-time, yearly) are listed. The calendar feed carries all of them.
DIGEST_EVENT_RECURRENCES = frozenset({"yearly"})

# The dates that the digest can report, on a person, an event and a gift plan
DATE_FIELDS = ("birthday_day", "date", "gift_date")


@dataclass
class Digest:
    """Content of one reminder email."""

    today: date
    lookahead_days: int
    overdue: list[Relation] = field(default_factory=list)
    to_confirm: list[Relation] = field(default_factory=list)
    due_soon: list[Relation] = field(default_factory=list)
    birthdays: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    news: list[NewsItem] = field(default_factory=list)

    @property
    def attention_count(self) -> int:
        """Return how many things to prepare there are.

        News are not among them: the reminders promise no email when there is nothing to prepare,
        so news wait for the next one that is sent.
        """
        sections = (self.overdue, self.to_confirm, self.due_soon, self.birthdays, self.events)
        return sum(len(section) for section in sections)

    @property
    def is_empty(self) -> bool:
        return self.attention_count == 0


def offer_reminders(user, *saved_objects) -> None:
    """Offer the reminder emails to a user who has just saved a date, once and for all.

    Users who chose their reminders before, or have no address to send them to, get no offer.
    """
    if not user.email or not any(
        getattr(saved, name, None) for saved in saved_objects for name in DATE_FIELDS
    ):
        return
    Profile.objects.filter(
        user=user,
        reminder_offer_open__isnull=True,
        digest_frequency=Profile.DIGEST_OFF,
        last_digest_sent_on__isnull=True,
    ).update(reminder_offer_open=True)


def absolute_url(path: str) -> str:
    """Return an absolute URL for a path, from ``SITE_BASE_URL``."""
    if not settings.SITE_BASE_URL:
        msg = "SITE_BASE_URL must be set to build absolute links outside a request."
        raise ImproperlyConfigured(msg)
    return f"{settings.SITE_BASE_URL}{path}"


def make_unsubscribe_token(user) -> str:
    """Return the signed token embedded in the digest unsubscribe link."""
    return signing.dumps(user.pk, salt=UNSUBSCRIBE_SALT)


def read_unsubscribe_token(token: str) -> int | None:
    """Return the user id held by an unsubscribe token, or None when it is not valid."""
    try:
        user_id = signing.loads(token, salt=UNSUBSCRIBE_SALT)
    except signing.BadSignature:
        return None
    return user_id if isinstance(user_id, int) else None


def unsubscribe_url(user) -> str:
    """Return the absolute unsubscribe URL for a user."""
    path = reverse("gift_manager:digest_unsubscribe", args=[make_unsubscribe_token(user)])
    return absolute_url(path)


def build_unplanned_events(user, today: date, lookahead_days: int) -> list[dict]:
    """Return the events happening within the window that have no gift plan yet.

    Only the next occurrence of an event is considered, never the ones after it, and only
    one-time and yearly events. Events the user cannot access are never listed.
    """
    horizon = today + timedelta(days=lookahead_days)
    candidates = []
    for event in Event.objects.accessible_by(user).filter(date__isnull=False):
        if not event.is_scheduled:
            continue
        if event.is_recurring and event.recurrence not in DIGEST_EVENT_RECURRENCES:
            continue
        occurrence = event.next_occurrence(today)
        if occurrence is not None and occurrence <= horizon:
            candidates.append((occurrence, event))
    if not candidates:
        return []

    plans = (
        Relation.objects.accessible_by(user)
        .filter(event__in=[event.pk for _, event in candidates])
        .select_related("person")
    )
    plans_by_event: dict[int, list[Relation]] = {}
    for plan in plans:
        plans_by_event.setdefault(plan.event_id, []).append(plan)

    items = [
        {
            "event": event,
            "date": occurrence,
            "days_until": (occurrence - today).days,
            "url": reverse("gift_manager:event_detail", kwargs={"pk": event.event_id}),
        }
        for occurrence, event in candidates
        if not any(
            plan_covers(event, plan, occurrence) for plan in plans_by_event.get(event.pk, [])
        )
    ]
    return sorted(items, key=lambda item: (item["date"], name_sort_key(item["event"].name)))


def _build_digest_news(user, today: date) -> list[NewsItem]:
    """Return the news of the whole days since the last digest, so that none is sent twice."""
    last_sent_on = user.profile.last_digest_sent_on or today - timedelta(days=7)
    start_of_today = timezone.make_aware(datetime.combine(today, time.min))
    since = max(
        timezone.make_aware(datetime.combine(last_sent_on, time.min)),
        start_of_today - NEWS_MAX_AGE,
    )
    return build_news(user, since=since, until=start_of_today)


def build_digest(user, today: date | None = None, lookahead_days: int | None = None) -> Digest:
    """Build the digest of a user, with the lookahead of their profile by default.

    Call it with the recipient's language active so labels are translated for them.
    """
    today = today or timezone.localdate()
    if lookahead_days is None:
        lookahead_days = user.profile.digest_lookahead_days
    now = timezone.now()

    plans = list(Relation.objects.accessible_by(user).with_related_objects().order_by_gift_day())
    groups = {
        group["key"]: [item["relation"] for item in group["items"]]
        for group in build_gift_plan_action_groups(
            plans, user=user, today=today, now=now, due_soon_days=lookahead_days
        )
    }
    overdue = groups.get("overdue", [])
    to_confirm = groups.get("to_confirm", [])
    due_soon = groups.get("upcoming", [])
    # Their lines already give the name and the day of the birthday
    planned_birthdays = {
        (plan.person_id, plan.occasion_date)
        for plan in (*overdue, *to_confirm, *due_soon)
        if plan.event is not None
        and plan.event.is_birthday
        and plan.gift_date == plan.occasion_date
    }
    return Digest(
        today=today,
        lookahead_days=lookahead_days,
        overdue=overdue,
        to_confirm=to_confirm,
        due_soon=due_soon,
        birthdays=[
            item
            for item in build_upcoming_birthdays(user, today, window_days=lookahead_days)
            if (item["person"].pk, item["date"]) not in planned_birthdays
        ],
        events=build_unplanned_events(user, today, lookahead_days),
        news=_build_digest_news(user, today),
    )
