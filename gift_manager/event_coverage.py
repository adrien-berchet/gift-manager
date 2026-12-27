"""Which occurrence of an event a gift plan belongs to, and whether it covers it.

One rule shared by the reminder email, the event page and the dashboard, so they always agree:

- an abandoned plan never covers an occurrence;
- a dated plan belongs to the first occurrence on or after its gift day (so after the previous
  one), when it is due at most ``PLAN_COVERAGE_DAYS`` before it: a daily, weekly or monthly plan
  therefore covers one occurrence only;
- an undated plan covers the event's next occurrence while it is still open.

An unscheduled event has no occurrence: every live plan covers it.
"""

from datetime import date

from gift_manager.birthdays import PLAN_COVERAGE_DAYS
from gift_manager.models import Event
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Relation
from gift_manager.statuses import is_abandoned_status
from gift_manager.statuses import is_terminal_status


def plan_occurrence(event: Event, plan: Relation, today: date) -> date | None:
    """Return the occurrence of ``event`` that ``plan`` covers, or None when it covers none.

    Unscheduled events have no occurrence: see ``plan_covers``.
    """
    if not event.is_scheduled or is_abandoned_status(plan.status):
        return None
    if plan.gift_date is None:
        return None if is_terminal_status(plan.status) else event.next_occurrence(today)
    occurrence = event.next_occurrence(plan.gift_date)
    if occurrence is None or (occurrence - plan.gift_date).days > PLAN_COVERAGE_DAYS:
        return None
    return occurrence


def plan_covers(event: Event, plan: Relation, occurrence: date | None, today: date) -> bool:
    """Return whether ``plan`` covers ``occurrence`` of ``event`` (None for unscheduled events)."""
    if not event.is_scheduled:
        return occurrence is None and not is_abandoned_status(plan.status)
    return occurrence is not None and plan_occurrence(event, plan, today) == occurrence


def visible_group_members(user, group_ids) -> dict[int, set[int]]:
    """Return, per group pk, the pks of the people a plan for that group covers for ``user``.

    They are the people the user can see whose direct group is that group or one of its
    subgroups, when the user can see that direct group: a group they cannot see covers nobody, so
    it never reveals who is in it (the rule of the person page). One recursive query per group,
    never one per node of the hierarchy.
    """
    if not group_ids:
        return {}
    visible_groups = PersonGroup.objects.accessible_by(user).values("pk")
    visible_people = Person.objects.accessible_by(user)
    group_ids = list(dict.fromkeys(group_ids))
    accessible_ids = set(
        PersonGroup.objects.filter(pk__in=group_ids)
        .filter(pk__in=visible_groups)
        .values_list("pk", flat=True)
    )
    members: dict[int, set[int]] = {}
    for group_id in group_ids:
        if group_id not in accessible_ids:
            members[group_id] = set()
            continue
        reached = PersonGroup.objects.filter(
            pk__in=PersonGroup.hierarchy_subquery(
                PersonGroup.objects.filter(pk=group_id).values("pk"), include_start=True
            )
        ).filter(pk__in=visible_groups)
        members[group_id] = set(
            visible_people.filter(groups__in=reached).values_list("pk", flat=True).distinct()
        )
    return members
