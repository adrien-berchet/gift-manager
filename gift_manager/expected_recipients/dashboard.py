"""Dashboard entries and person page list of a user's expected recipients.

The dashboard reuses the event page's status builder, so both always agree on who is
covered: an event is listed while its next occurrence is within the user's window for it and
some of their expected people or groups have no covering plan.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db.models import Q

from gift_manager.expected_recipients.models import ExpectedRecipientList
from gift_manager.expected_recipients.service import supports_expected_recipients
from gift_manager.expected_recipients.status import EXPECTED
from gift_manager.expected_recipients.status import build_event_recipient_status
from gift_manager.models import Event
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.name_ordering import by_name
from gift_manager.name_ordering import name_sort_key

if TYPE_CHECKING:
    from datetime import date

    from gift_manager.expected_recipients.status import RecipientRow


# How many missing people a dashboard event card shows at a time; its pager shows the rest
MISSING_PAGE_SIZE = 3


@dataclass(frozen=True)
class UpcomingExpectedEvent:
    """An event coming up with expected people or groups still missing a gift plan."""

    event: Event
    occurrence: date
    days_until: int
    missing: list[RecipientRow]
    covered_count: int
    total_count: int

    @property
    def page_size(self) -> int:
        return MISSING_PAGE_SIZE

    @property
    def is_paginated(self) -> bool:
        """Whether the card needs its pager to show every missing person."""
        return len(self.missing) > MISSING_PAGE_SIZE

    @property
    def page_key(self) -> str:
        """Name of the card's page, kept by the dashboard script across its refreshes."""
        return f"expected-{self.event.event_id}-{self.occurrence.isoformat()}"


def build_upcoming_expected_events(user, today: date) -> list[UpcomingExpectedEvent]:
    """Return the user's events coming up within their window that still miss gift plans.

    Sorted by date, then event name. Unscheduled events, past occurrences and the Birthday
    event never appear.
    """
    lists = (
        ExpectedRecipientList.objects.filter(
            owner=user,
            event__in=Event.objects.accessible_by(user),
        )
        .filter(
            Q(entries__person__in=Person.objects.accessible_by(user))
            | Q(entries__group__in=PersonGroup.objects.accessible_by(user))
        )
        .select_related("event")
        .distinct()
    )
    entries = []
    for recipient_list in lists:
        event = recipient_list.event
        if not event.is_scheduled or not supports_expected_recipients(event):
            continue
        occurrence = event.next_occurrence(today)
        if occurrence is None:
            continue
        days_until = (occurrence - today).days
        if days_until > recipient_list.dashboard_window_days:
            continue
        status = build_event_recipient_status(user, event, today, occurrence, with_actions=False)
        missing = [row for row in status.rows if row.state == EXPECTED]
        if missing:
            entries.append(
                UpcomingExpectedEvent(
                    event=event,
                    occurrence=occurrence,
                    days_until=days_until,
                    missing=missing,
                    covered_count=status.covered_count,
                    total_count=status.total_count,
                )
            )
    return sorted(entries, key=lambda entry: (entry.occurrence, name_sort_key(entry.event.name)))


def expected_events_for(user, person: Person) -> list[Event]:
    """Return the events the user can see where they expect a gift plan for the person."""
    return list(
        Event.objects.accessible_by(user)
        .filter(
            expected_recipient_lists__owner=user,
            expected_recipient_lists__entries__person=person,
        )
        .distinct()
        .order_by(by_name("name"))
    )
