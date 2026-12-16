"""Business rules for a user's expected recipients of an event.

A list belongs to its owner only, so every function takes the user and reads or changes that
user's list alone. People are always read through ``Person.objects.accessible_by``: someone the
user can no longer see drops out without their entry being deleted. Callers look the event up
through ``Event.objects.accessible_by``. The global Birthday event never gets a list.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlencode

from django.db import transaction
from django.urls import reverse

from gift_manager.event_coverage import visible_group_members
from gift_manager.expected_recipients.models import DEFAULT_DASHBOARD_WINDOW_DAYS
from gift_manager.expected_recipients.models import ExpectedRecipient
from gift_manager.expected_recipients.models import ExpectedRecipientList
from gift_manager.models import Event
from gift_manager.models import Person
from gift_manager.models import PersonGroup

# Query parameters of the gift plan form shortcut (see RelationCreateView)
EXPECTED_FOR_PARAM = "expected_for"
FOR_EVENT_PARAM = "for_event"
OCCURRENCE_PARAM = "occurrence"


class ExpectedRecipientsUnavailableError(Exception):
    """Raised when changing the expected recipients of an event that cannot have any."""


def supports_expected_recipients(event: Event) -> bool:
    """Return whether an event can have expected recipients (never the Birthday event)."""
    return not event.is_birthday


def recipient_list_for(user, event: Event) -> ExpectedRecipientList | None:
    """Return the user's list for an event, or None when they have none."""
    return ExpectedRecipientList.objects.filter(owner=user, event=event).first()


def expected_people(user, event: Event) -> list[Person]:
    """Return the people the user expects at an event and can still see, sorted by name."""
    people = Person.objects.accessible_by(user).filter(
        expected_entries__recipient_list__owner=user,
        expected_entries__recipient_list__event=event,
    )
    return sorted(people, key=person_sort_key)


def person_sort_key(person: Person) -> tuple:
    """Return the sort key of a person by displayed name."""
    return (str(person).casefold(), person.pk)


def dashboard_window_days(user, event: Event) -> int:
    """Return the dashboard window of the user's list (the default when there is none)."""
    recipient_list = recipient_list_for(user, event)
    return recipient_list.dashboard_window_days if recipient_list else DEFAULT_DASHBOARD_WINDOW_DAYS


def _list_to_change(user, event: Event) -> ExpectedRecipientList:
    if not supports_expected_recipients(event):
        raise ExpectedRecipientsUnavailableError
    recipient_list, _ = ExpectedRecipientList.objects.get_or_create(owner=user, event=event)
    return recipient_list


@transaction.atomic
def add_people(user, event: Event, people) -> int:
    """Add people the user can see to their list; return how many were not expected yet."""
    recipient_list = _list_to_change(user, event)
    person_ids = set(
        Person.objects.accessible_by(user)
        .filter(pk__in=[person.pk for person in people])
        .values_list("pk", flat=True)
    )
    already = set(recipient_list.entries.values_list("person_id", flat=True))
    new_ids = person_ids - already
    ExpectedRecipient.objects.bulk_create(
        [ExpectedRecipient(recipient_list=recipient_list, person_id=pk) for pk in new_ids],
        ignore_conflicts=True,
    )
    return len(new_ids)


def add_group_members(user, event: Event, group: PersonGroup) -> int:
    """Add the group's current members (subgroups included) once; the group is not kept.

    Members are those a plan for the group would cover: see ``visible_group_members``.
    """
    member_ids = visible_group_members(user, [group.pk]).get(group.pk, set())
    return add_people(user, event, Person.objects.filter(pk__in=member_ids))


def remove_person(user, event: Event, person: Person) -> bool:
    """Stop expecting a person; gift plans are never changed. Return whether they were expected."""
    deleted, _ = ExpectedRecipient.objects.filter(
        recipient_list__owner=user, recipient_list__event=event, person=person
    ).delete()
    return bool(deleted)


@transaction.atomic
def set_window(user, event: Event, days: int) -> ExpectedRecipientList:
    """Change the dashboard window of the user's list (validated, 1 to 365 days)."""
    recipient_list = _list_to_change(user, event)
    recipient_list.dashboard_window_days = days
    recipient_list.full_clean()
    recipient_list.save(update_fields=["dashboard_window_days"])
    return recipient_list


def parse_occurrence(raw) -> date | None:
    """Return the date of an ``occurrence`` query value, or None when it is not a valid date."""
    try:
        return date.fromisoformat(raw) if raw else None
    except (TypeError, ValueError):
        return None


def expected_plan_url(person: Person, event: Event, occurrence: date | None) -> str:
    """Return the gift plan creation URL pre-filled for a person at an occurrence of an event."""
    params = {EXPECTED_FOR_PARAM: person.person_id, FOR_EVENT_PARAM: event.event_id}
    if occurrence is not None:
        params[OCCURRENCE_PARAM] = occurrence.isoformat()
    return f"{reverse('gift_manager:relation_create')}?{urlencode(params)}"
