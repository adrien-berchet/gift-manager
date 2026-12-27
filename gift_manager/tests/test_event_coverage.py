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

TODAY = date(2026, 12, 16)


def recurring(start: date, recurrence: str) -> Event:
    return Event(
        name="Event", schedule_type=Event.ScheduleType.RECURRING, date=start, recurrence=recurrence
    )


def one_time(day: date) -> Event:
    return Event(name="Wedding", schedule_type=Event.ScheduleType.ONE_TIME, date=day)


def unscheduled() -> Event:
    return Event(name="Someday", schedule_type=Event.ScheduleType.UNSCHEDULED)


def plan(gift_date: date | None, status: str = "Planned") -> Relation:
    return Relation(gift_date=gift_date, status=RelationStatus[status.upper()])


CHRISTMAS = recurring(date(2020, 12, 25), "yearly")


class TestDatedPlans:
    @pytest.mark.parametrize(
        ("gift_date", "expected"),
        [
            (date(2026, 12, 25), date(2026, 12, 25)),
            (date(2026, 10, 26), date(2026, 12, 25)),  # 60 days before
            (date(2026, 10, 25), None),  # 61 days before
            (date(2025, 12, 20), date(2025, 12, 25)),  # last year's plan
            (date(2026, 12, 26), None),  # after the occurrence, far from the next one
            (date(2020, 11, 1), date(2020, 12, 25)),  # before the first occurrence
            (date(2020, 10, 1), None),
        ],
    )
    def test_yearly(self, gift_date, expected):
        assert plan_occurrence(CHRISTMAS, plan(gift_date), TODAY) == expected

    def test_last_years_plan_does_not_cover_this_year(self):
        last_year = plan(date(2025, 12, 20), "Given")

        assert not plan_covers(CHRISTMAS, last_year, date(2026, 12, 25), TODAY)
        assert plan_covers(CHRISTMAS, last_year, date(2025, 12, 25), TODAY)

    def test_monthly_plan_covers_only_the_first_occurrence_on_or_after_its_gift_date(self):
        event = recurring(date(2026, 1, 15), "monthly")
        monthly_plan = plan(date(2026, 3, 1))

        assert plan_occurrence(event, monthly_plan, TODAY) == date(2026, 3, 15)
        assert not plan_covers(event, monthly_plan, date(2026, 4, 15), TODAY)
        assert not plan_covers(event, monthly_plan, date(2026, 2, 15), TODAY)

    def test_monthly_month_end(self):
        event = recurring(date(2026, 1, 31), "monthly")

        assert plan_occurrence(event, plan(date(2026, 2, 20)), TODAY) == date(2026, 2, 28)
        assert plan_occurrence(event, plan(date(2026, 3, 1)), TODAY) == date(2026, 3, 31)

    def test_weekly_plan_covers_one_occurrence(self):
        event = recurring(date(2026, 12, 1), "weekly")  # Tuesdays

        assert plan_occurrence(event, plan(date(2026, 12, 9)), TODAY) == date(2026, 12, 15)
        assert plan_occurrence(event, plan(date(2026, 12, 15)), TODAY) == date(2026, 12, 15)
        assert not plan_covers(event, plan(date(2026, 12, 9)), date(2026, 12, 22), TODAY)

    def test_daily_plan_covers_its_own_day(self):
        event = recurring(date(2026, 12, 1), "daily")

        assert plan_occurrence(event, plan(date(2026, 12, 10)), TODAY) == date(2026, 12, 10)

    def test_one_time(self):
        event = one_time(date(2026, 7, 4))

        assert plan_occurrence(event, plan(date(2026, 6, 1)), TODAY) == date(2026, 7, 4)
        assert plan_occurrence(event, plan(date(2026, 7, 5)), TODAY) is None
        assert plan_occurrence(event, plan(date(2026, 4, 1)), TODAY) is None

    def test_given_plan_still_covers(self):
        assert plan_covers(CHRISTMAS, plan(date(2026, 12, 20), "Given"), date(2026, 12, 25), TODAY)

    def test_abandoned_plan_never_falls_under_an_occurrence(self):
        abandoned = plan(date(2026, 12, 20), "Abandoned")

        assert plan_occurrence(CHRISTMAS, abandoned, TODAY) is None
        assert not plan_covers(CHRISTMAS, abandoned, date(2026, 12, 25), TODAY)


class TestUndatedPlans:
    @pytest.mark.parametrize("status", ["Idea", "Planned", "Purchased"])
    def test_open_plan_covers_the_next_occurrence(self, status):
        assert plan_occurrence(CHRISTMAS, plan(None, status), TODAY) == date(2026, 12, 25)

    @pytest.mark.parametrize("status", ["Given", "Abandoned"])
    def test_finished_plan_falls_under_no_occurrence(self, status):
        assert plan_occurrence(CHRISTMAS, plan(None, status), TODAY) is None

    def test_open_plan_of_a_past_one_time_event_falls_under_no_occurrence(self):
        assert plan_occurrence(one_time(date(2026, 7, 4)), plan(None), TODAY) is None

    def test_next_occurrence_moves_with_today(self):
        assert plan_occurrence(CHRISTMAS, plan(None), date(2026, 12, 26)) == date(2027, 12, 25)


class TestUnscheduledEvents:
    def test_plans_fall_under_no_occurrence(self):
        assert plan_occurrence(unscheduled(), plan(date(2026, 12, 20)), TODAY) is None

    @pytest.mark.parametrize("status", ["Idea", "Given"])
    def test_live_plans_cover_the_event(self, status):
        assert plan_covers(unscheduled(), plan(None, status), None, TODAY)
        assert plan_covers(unscheduled(), plan(date(2020, 1, 1), status), None, TODAY)

    def test_abandoned_plans_do_not_cover_the_event(self):
        assert not plan_covers(unscheduled(), plan(None, "Abandoned"), None, TODAY)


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
