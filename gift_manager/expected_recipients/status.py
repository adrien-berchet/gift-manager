"""The per-recipient status list of one occurrence of an event (the event detail page).

One row per person concerned by the occurrence: each expected person without a covering plan
("Plan expected") and everyone with a covering plan ("Covered"), expected or not, plus one row
per group that is expected or has a covering plan. An expected group is covered by a plan
addressed to it only; the plans of its members do not cover it. Plans that fall under no
occurrence are listed apart, so every plan the user can see stays reachable. Coverage comes from
``gift_manager.event_coverage``, the rule the reminder email and the dashboard use too.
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
from gift_manager.name_ordering import name_sort_key
from gift_manager.plan_ordering import by_plan_date
from gift_manager.plan_ordering import by_status_then_plan_date
from gift_manager.services import PermissionService
from gift_manager.statuses import is_abandoned_status

EXPECTED = "expected"
COVERED = "covered"
# A group with a covering plan that is not expected: shown, but not counted (its members are)
GROUP = "group"
COUNTED_STATES = (EXPECTED, COVERED)


@dataclass
class RecipientRow:
    """One row of the status list: a person, or a group expected or with a covering plan."""

    name: str
    state: str
    is_group: bool = False
    # The person or group, when the user can see it (rows link to it then)
    person: Person | None = None
    group: PersonGroup | None = None
    plans: list[Relation] = field(default_factory=list)
    # Names of the groups whose plans cover this person
    covering_groups: list[str] = field(default_factory=list)
    # Visible members of a group row
    member_names: list[str] = field(default_factory=list)
    is_expected: bool = False
    # Whether the summary counts it: no for someone covered only by an expected group's plan,
    # who counts within that group
    counted: bool = True
    can_always_expect: bool = False
    create_url: str | None = None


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
    expected_groups: list[PersonGroup]
    dashboard_window_days: int

    @property
    def create_url(self) -> str | None:
        """The form for a plan at this occurrence, for anyone (None for the Birthday event)."""
        if not service.supports_expected_recipients(self.event):
            return None
        return service.expected_plan_url(None, self.event, self.occurrence)

    @property
    def counted_rows(self) -> list[RecipientRow]:
        """Rows of the summary: the people (see ``RecipientRow.counted``) and expected groups."""
        return [row for row in self.rows if row.state in COUNTED_STATES and row.counted]

    @property
    def expected_count(self) -> int:
        """How many people and groups the user expects (and can see)."""
        return len(self.expected_people) + len(self.expected_groups)

    @property
    def total_count(self) -> int:
        return len(self.counted_rows)

    @property
    def covered_count(self) -> int:
        return sum(1 for row in self.counted_rows if row.state == COVERED)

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
    """Return the event's plans the user can see, by status, then newest first.

    With ``with_actions``, each plan also carries its edit flag and delete mode, which only the
    plan actions of the event page need.
    """
    plans = (
        Relation.objects.accessible_by(user)
        .filter(event=event)
        .select_related("person", "group", "gift", "event", "status")
        .order_by("pk")
    )
    if not with_actions:
        return by_status_then_plan_date(plans)
    return by_status_then_plan_date(
        PermissionService.with_delete_modes(user, plans.with_edit_flag(user), "relation_id")
    )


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
    others = by_plan_date(others)

    can_manage = service.supports_expected_recipients(event)
    expected = service.expected_people(user, event) if can_manage else []
    groups = service.expected_groups(user, event) if can_manage else []
    rows = _build_rows(
        user,
        event,
        occurrence,
        covering,
        Expected(people=expected, groups=groups),
        can_manage=can_manage,
    )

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
        expected_groups=groups,
        dashboard_window_days=(
            service.dashboard_window_days(user, event) if can_manage and with_actions else 0
        ),
    )


@dataclass(frozen=True)
class Expected:
    """The people and groups the user expects at the event."""

    people: list[Person]
    groups: list[PersonGroup]


def _build_rows(user, event, occurrence, covering, expected, *, can_manage) -> list[RecipientRow]:
    expected_ids = {person.pk for person in expected.people}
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

    group_rows = _group_rows(user, event, occurrence, covering, expected.groups)
    counted_through_groups = _cover_group_members(user, group_rows, person_row)
    for row in group_rows.values():
        row.can_always_expect = (
            can_manage and event.is_recurring and row.state == GROUP and row.group is not None
        )

    for person in expected.people:
        if person.pk not in person_rows:
            person_rows[person.pk] = RecipientRow(
                name=str(person),
                state=EXPECTED,
                person=person,
                create_url=service.expected_plan_url(person, event, occurrence),
            )
    for pk, row in person_rows.items():
        row.is_expected = pk in expected_ids
        row.counted = row.is_expected or bool(row.plans) or pk in counted_through_groups
        row.covering_groups.sort(key=name_sort_key)
        row.can_always_expect = (
            can_manage
            and event.is_recurring
            and row.state == COVERED
            and not row.is_expected
            and row.person is not None
        )

    def row_key(row: RecipientRow) -> tuple:
        return name_sort_key(row.name)

    rows = [*person_rows.values(), *group_rows.values()]
    return [
        *sorted((row for row in rows if row.state == EXPECTED), key=row_key),
        *sorted((row for row in person_rows.values() if row.state == COVERED), key=row_key),
        *sorted((row for row in group_rows.values() if row.state != EXPECTED), key=row_key),
    ]


def _cover_group_members(user, group_rows, person_row) -> set[int]:
    """Name the members of each group row and mark those its plans cover.

    Return the people covered by the plan of a group that is not expected: they count on their
    own, while those covered only by an expected group count within it.
    """
    members = visible_group_members(user, list(group_rows))
    member_people = Person.objects.in_bulk({pk for pks in members.values() for pk in pks})
    counted_through_groups = set()
    for group_id, row in group_rows.items():
        names = []
        for pk in members.get(group_id, ()):
            member = member_people[pk]
            names.append(str(member))
            # Only a plan covers members: an expected group without one covers nobody
            if row.state != EXPECTED:
                person_row(pk, str(member), member).covering_groups.append(row.name)
                if not row.is_expected:
                    counted_through_groups.add(pk)
        row.member_names = sorted(names, key=name_sort_key)
    return counted_through_groups


def _group_rows(user, event, occurrence, covering, expected_groups) -> dict[int, RecipientRow]:
    """Return one row per group with a covering plan or expected, keyed by group pk."""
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
            rows[plan.group_id] = RecipientRow(
                name=plan.recipient_name, state=GROUP, is_group=True, group=visible
            )
        rows[plan.group_id].plans.append(plan)
    for group in expected_groups:
        if group.pk in rows:
            rows[group.pk].state = COVERED
            rows[group.pk].is_expected = True
        else:
            rows[group.pk] = RecipientRow(
                name=group.name,
                state=EXPECTED,
                is_group=True,
                group=group,
                is_expected=True,
                create_url=service.expected_plan_url(group, event, occurrence),
            )
    return rows
