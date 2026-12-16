"""The per-recipient status list of one occurrence of an event (the event detail page).

One row per person concerned by the occurrence: each expected person without a covering plan
("Plan expected") and everyone with a covering plan ("Covered"), expected or not, plus one row
per group with a covering plan. Plans that fall under no occurrence are listed apart, so every
plan the user can see stays reachable. Coverage comes from ``gift_manager.event_coverage``, the
rule the reminder email and the dashboard use too.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from datetime import date
from datetime import timedelta

from gift_manager.event_coverage import plan_covers
from gift_manager.event_coverage import plan_occurrence
from gift_manager.event_coverage import visible_group_members
from gift_manager.expected_recipients import service
from gift_manager.models import Event
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Relation
from gift_manager.services import PermissionService
from gift_manager.statuses import is_abandoned_status

EXPECTED = "expected"
COVERED = "covered"
GROUP = "group"


@dataclass
class RecipientRow:
    """One row of the status list: a person, or a group with a covering plan."""

    name: str
    state: str
    # The person or group, when the user can see it (rows link to it then)
    person: Person | None = None
    group: PersonGroup | None = None
    plans: list[Relation] = field(default_factory=list)
    # Names of the groups whose plans cover this person
    covering_groups: list[str] = field(default_factory=list)
    # Visible members of a group row
    member_names: list[str] = field(default_factory=list)
    is_expected: bool = False
    can_always_expect: bool = False
    create_url: str | None = None

    @property
    def is_group(self) -> bool:
        return self.state == GROUP


@dataclass
class EventRecipientStatus:
    """What the event detail page shows about one occurrence of an event."""

    event: Event
    today: date
    occurrence: date | None
    previous_occurrence: date | None
    next_occurrence: date | None
    rows: list[RecipientRow]
    other_plans: list[Relation]
    can_manage: bool
    expected_people: list[Person]
    dashboard_window_days: int

    @property
    def person_rows(self) -> list[RecipientRow]:
        return [row for row in self.rows if not row.is_group]

    @property
    def total_count(self) -> int:
        return len(self.person_rows)

    @property
    def covered_count(self) -> int:
        return sum(1 for row in self.person_rows if row.state == COVERED)

    @property
    def missing_count(self) -> int:
        return self.total_count - self.covered_count

    @property
    def covered_percent(self) -> int:
        return round(100 * self.covered_count / self.total_count) if self.total_count else 0

    @property
    def days_until(self) -> int | None:
        return None if self.occurrence is None else (self.occurrence - self.today).days

    @property
    def days_since(self) -> int | None:
        return None if self.occurrence is None else (self.today - self.occurrence).days


def resolve_occurrence(event: Event, requested: date | None, today: date) -> date | None:
    """Return the occurrence to show: the requested one if it is an occurrence, else the next.

    A one-time event always shows its date, past or not; unscheduled events have none.
    """
    if not event.is_scheduled:
        return None
    if requested is not None and event.next_occurrence(requested) == requested:
        return requested
    return event.next_occurrence(today) or event.date


def event_plans(user, event: Event, *, with_actions: bool = True) -> list[Relation]:
    """Return the event's plans the user can see.

    With ``with_actions``, each plan also carries its edit flag and delete mode, which only the
    plan actions of the event page need.
    """
    plans = (
        Relation.objects.accessible_by(user)
        .filter(event=event)
        .select_related("person", "group", "gift", "event", "status")
        .order_by("due_date", "gift__name", "pk")
    )
    if not with_actions:
        return list(plans)
    return PermissionService.with_delete_modes(user, plans.with_edit_flag(user), "relation_id")


def build_event_recipient_status(
    user,
    event: Event,
    today: date,
    occurrence: date | None = None,
    *,
    with_actions: bool = True,
) -> EventRecipientStatus:
    """Return the status list of one occurrence of an event (the next one by default).

    Without ``with_actions`` (the dashboard), plans carry no edit flag or delete mode and the
    dashboard window is not read, which saves their queries.
    """
    occurrence = resolve_occurrence(event, occurrence, today)
    plans = event_plans(user, event, with_actions=with_actions)
    covering = [plan for plan in plans if plan_covers(event, plan, occurrence, today)]
    if event.is_scheduled:
        others = [plan for plan in plans if plan_occurrence(event, plan, today) is None]
    else:
        others = [plan for plan in plans if is_abandoned_status(plan.status)]

    can_manage = service.supports_expected_recipients(event)
    expected = service.expected_people(user, event) if can_manage else []
    rows = _build_rows(user, event, occurrence, covering, expected, can_manage=can_manage)

    previous = next_one = None
    if occurrence is not None:
        previous = event.previous_occurrence(occurrence)
        next_one = event.next_occurrence(occurrence + timedelta(days=1))
    return EventRecipientStatus(
        event=event,
        today=today,
        occurrence=occurrence,
        previous_occurrence=previous,
        next_occurrence=next_one,
        rows=rows,
        other_plans=others,
        can_manage=can_manage,
        expected_people=expected,
        dashboard_window_days=(
            service.dashboard_window_days(user, event) if can_manage and with_actions else 0
        ),
    )


def _build_rows(user, event, occurrence, covering, expected, *, can_manage) -> list[RecipientRow]:
    expected_ids = {person.pk for person in expected}
    visible_ids = set(
        Person.objects.accessible_by(user)
        .filter(pk__in=[plan.person_id for plan in covering if plan.person_id])
        .values_list("pk", flat=True)
    )
    person_rows: dict[int, RecipientRow] = {}

    def person_row(pk: int, name: str, visible_person: Person | None) -> RecipientRow:
        if pk not in person_rows:
            person_rows[pk] = RecipientRow(name=name, state=COVERED, person=visible_person)
        return person_rows[pk]

    for plan in covering:
        if plan.person_id:
            visible = plan.person if plan.person_id in visible_ids else None
            person_row(plan.person_id, plan.recipient_name, visible).plans.append(plan)

    group_rows = _group_rows(user, covering)
    members = visible_group_members(user, list(group_rows))
    member_people = Person.objects.in_bulk({pk for pks in members.values() for pk in pks})
    for group_id, row in group_rows.items():
        names = []
        for pk in members.get(group_id, ()):
            member = member_people[pk]
            names.append(str(member))
            person_row(pk, str(member), member).covering_groups.append(row.name)
        row.member_names = sorted(names, key=str.casefold)

    for person in expected:
        if person.pk not in person_rows:
            person_rows[person.pk] = RecipientRow(
                name=str(person),
                state=EXPECTED,
                person=person,
                create_url=service.expected_plan_url(person, event, occurrence),
            )
    for pk, row in person_rows.items():
        row.is_expected = pk in expected_ids
        row.covering_groups.sort(key=str.casefold)
        row.can_always_expect = (
            can_manage
            and event.is_recurring
            and row.state == COVERED
            and not row.is_expected
            and row.person is not None
        )

    def by_name(row: RecipientRow) -> tuple:
        return (row.name.casefold(), row.name)

    return [
        *sorted((row for row in person_rows.values() if row.state == EXPECTED), key=by_name),
        *sorted((row for row in person_rows.values() if row.state == COVERED), key=by_name),
        *sorted(group_rows.values(), key=by_name),
    ]


def _group_rows(user, covering) -> dict[int, RecipientRow]:
    """Return one row per group with a covering plan, keyed by group pk."""
    group_plans = [plan for plan in covering if plan.group_id]
    visible_ids = set(
        PersonGroup.objects.accessible_by(user)
        .filter(pk__in=[plan.group_id for plan in group_plans])
        .values_list("pk", flat=True)
    )
    rows: dict[int, RecipientRow] = {}
    for plan in group_plans:
        if plan.group_id not in rows:
            visible = plan.group if plan.group_id in visible_ids else None
            rows[plan.group_id] = RecipientRow(name=plan.recipient_name, state=GROUP, group=visible)
        rows[plan.group_id].plans.append(plan)
    return rows
