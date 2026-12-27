"""Tests for the shared rule deciding which occurrence of an event a gift plan covers."""

from datetime import date

import pytest

from gift_manager.event_coverage import plan_covers
from gift_manager.event_coverage import plan_occurrence
from gift_manager.event_coverage import visible_group_members
from gift_manager.models import Event
from gift_manager.models import Relation
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import UserFactory


def recurring(start: date, recurrence: str) -> Event:
    return Event(
        name="Event", schedule_type=Event.ScheduleType.RECURRING, date=start, recurrence=recurrence
    )


def one_time(day: date) -> Event:
    return Event(name="Wedding", schedule_type=Event.ScheduleType.ONE_TIME, date=day)


def unscheduled() -> Event:
    return Event(name="Someday", schedule_type=Event.ScheduleType.UNSCHEDULED)


def plan(occasion: date | None, status: str = "Planned") -> Relation:
    return Relation(occasion_date=occasion, status=RelationStatus[status.upper()])


CHRISTMAS = recurring(date(2020, 12, 25), "yearly")
CHRISTMAS_2025 = date(2025, 12, 25)
CHRISTMAS_2026 = date(2026, 12, 25)


class TestScheduledEvents:
    @pytest.mark.parametrize("status", ["Idea", "Planned", "Purchased", "Given"])
    def test_a_live_plan_covers_its_occasion_only(self, status):
        last_year = plan(CHRISTMAS_2025, status)

        assert plan_covers(CHRISTMAS, last_year, CHRISTMAS_2025)
        assert not plan_covers(CHRISTMAS, last_year, CHRISTMAS_2026)

    def test_the_day_the_gift_is_given_does_not_matter(self):
        late = plan(CHRISTMAS_2026)
        late.gift_date = date(2027, 2, 1)

        assert plan_occurrence(CHRISTMAS, late) == CHRISTMAS_2026

    def test_one_time(self):
        assert plan_covers(one_time(date(2026, 7, 4)), plan(date(2026, 7, 4)), date(2026, 7, 4))

    @pytest.mark.parametrize(
        "uncovering",
        [
            plan(CHRISTMAS_2026, "Abandoned"),
            plan(None, "Given"),
            plan(date(2026, 12, 24)),  # the event has moved since
        ],
    )
    def test_plans_that_fall_under_no_occurrence(self, uncovering):
        assert plan_occurrence(CHRISTMAS, uncovering) is None
        assert not plan_covers(CHRISTMAS, uncovering, CHRISTMAS_2026)


class TestUnscheduledEvents:
    def test_plans_fall_under_no_occurrence(self):
        assert plan_occurrence(unscheduled(), plan(CHRISTMAS_2026)) is None

    @pytest.mark.parametrize("status", ["Idea", "Given"])
    def test_live_plans_cover_the_event(self, status):
        assert plan_covers(unscheduled(), plan(None, status), None)

    def test_abandoned_plans_do_not_cover_the_event(self):
        assert not plan_covers(unscheduled(), plan(None, "Abandoned"), None)


@pytest.mark.django_db
class TestVisibleGroupMembers:
    def test_members_of_the_group_and_its_subgroups(self):
        user = UserFactory()
        family = PersonGroupFactory(shared_with=[user])
        kids = PersonGroupFactory(shared_with=[user])
        kids.parent_groups.add(family)
        parent = PersonFactory(groups=[family], shared_with=[user])
        child = PersonFactory(groups=[kids], shared_with=[user])
        PersonFactory(shared_with=[user])  # outside the group

        members = visible_group_members(user, [family.pk, kids.pk])

        assert members == {family.pk: {parent.pk, child.pk}, kids.pk: {child.pk}}

    def test_people_the_user_cannot_see_are_left_out(self):
        user = UserFactory()
        family = PersonGroupFactory(shared_with=[user])
        visible = PersonFactory(groups=[family], shared_with=[user])
        PersonFactory(groups=[family])

        assert visible_group_members(user, [family.pk]) == {family.pk: {visible.pk}}

    def test_a_group_the_user_cannot_see_covers_nobody(self):
        user = UserFactory()
        hidden = PersonGroupFactory()
        PersonFactory(groups=[hidden], shared_with=[user])

        assert visible_group_members(user, [hidden.pk]) == {hidden.pk: set()}

    def test_membership_through_a_hidden_subgroup_is_not_revealed(self):
        user = UserFactory()
        family = PersonGroupFactory(shared_with=[user])
        hidden = PersonGroupFactory()
        hidden.parent_groups.add(family)
        PersonFactory(groups=[hidden], shared_with=[user])

        assert visible_group_members(user, [family.pk]) == {family.pk: set()}

    def test_no_group(self):
        assert visible_group_members(UserFactory(), []) == {}
