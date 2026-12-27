"""Tests for the per-recipient status list of one occurrence of an event."""

from datetime import UTC
from datetime import date
from datetime import datetime

import pytest
from django.utils import timezone

from gift_manager.expected_recipients import service
from gift_manager.expected_recipients.status import build_event_recipient_status
from gift_manager.models import Event
from gift_manager.models import Relation
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GroupRelationFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

TODAY = date(2026, 12, 16)
CHRISTMAS_2026 = date(2026, 12, 25)
CHRISTMAS_2025 = date(2025, 12, 25)


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    now = datetime(2026, 12, 16, 10, tzinfo=UTC)
    monkeypatch.setattr(timezone, "now", lambda: now)


@pytest.fixture
def user():
    return UserFactory()


@pytest.fixture
def christmas(user):
    return EventFactory(name="Christmas", date=date(2020, 12, 25), shared_with=[user])


def person(user, first_name, **kwargs):
    return PersonFactory(first_name=first_name, family_name="", shared_with=[user], **kwargs)


def plan(user, event, recipient=None, *, due=CHRISTMAS_2026, status="Planned", **kwargs):
    return RelationFactory(
        person=recipient,
        event=event,
        gift_date=due,
        status=RelationStatus[status.upper()],
        shared_with=[user],
        **kwargs,
    )


def row_states(status):
    return [(row.name, row.state) for row in status.rows]


def plan_ids(plans):
    return {item.pk for item in plans}


@pytest.mark.django_db
class TestRows:
    def test_expected_and_covered_rows(self, user, christmas):
        anna = person(user, "Anna")
        bob = person(user, "Bob")
        marie = person(user, "Marie")
        service.add_people(user, christmas, [anna, bob])
        bob_plan = plan(user, christmas, bob)
        plan(user, christmas, marie, due=date(2026, 12, 19))

        status = build_event_recipient_status(user, christmas, TODAY)

        assert status.occurrence == CHRISTMAS_2026
        assert row_states(status) == [
            ("Anna", "expected"),
            ("Bob", "covered"),
            ("Marie", "covered"),
        ]
        anna_row, bob_row, marie_row = status.rows
        assert anna_row.create_url
        assert plan_ids(bob_row.plans) == {bob_plan.pk}
        assert (anna_row.can_always_expect, bob_row.can_always_expect) == (False, False)
        assert marie_row.can_always_expect is True
        assert (status.covered_count, status.total_count) == (2, 3)

    def test_several_plans_for_one_person_share_one_row(self, user, christmas):
        claire = person(user, "Claire")
        first = plan(user, christmas, claire, due=date(2026, 12, 22))
        second = plan(user, christmas, claire, due=date(2026, 12, 28), status="Idea")

        status = build_event_recipient_status(user, christmas, TODAY)

        assert len(status.rows) == 1
        assert plan_ids(status.rows[0].plans) == {first.pk, second.pk}

    def test_group_plan_covers_its_members(self, user, christmas):
        kids = PersonGroupFactory(name="Dupont kids", shared_with=[user])
        hugo = person(user, "Hugo", groups=[kids])
        person(user, "Léa", groups=[kids])
        service.add_people(user, christmas, [hugo])
        group_plan = GroupRelationFactory(
            group=kids,
            event=christmas,
            gift_date=CHRISTMAS_2026,
            status=RelationStatus.PLANNED,
            shared_with=[user],
        )

        status = build_event_recipient_status(user, christmas, TODAY)

        assert row_states(status) == [
            ("Hugo", "covered"),
            ("Léa", "covered"),
            ("Dupont kids", "group"),
        ]
        hugo_row, lea_row, group_row = status.rows
        assert hugo_row.covering_groups == ["Dupont kids"]
        assert hugo_row.plans == []
        assert lea_row.can_always_expect is True
        assert plan_ids(group_row.plans) == {group_plan.pk}
        assert group_row.member_names == ["Hugo", "Léa"]
        assert (status.covered_count, status.total_count) == (2, 2)

    def test_hidden_group_covers_nobody_but_its_plan_stays_visible(self, user, christmas):
        hidden = PersonGroupFactory(name="Secret club")
        member = person(user, "Hugo", groups=[hidden])
        service.add_people(user, christmas, [member])
        group_plan = GroupRelationFactory(
            group=hidden,
            event=christmas,
            gift_date=CHRISTMAS_2026,
            status=RelationStatus.PLANNED,
            shared_with=[user],
        )

        status = build_event_recipient_status(user, christmas, TODAY)

        assert row_states(status) == [("Hugo", "expected"), ("Secret club", "group")]
        assert status.rows[1].group is None
        assert status.rows[1].member_names == []
        assert plan_ids(status.rows[1].plans) == {group_plan.pk}

    def test_recipient_the_user_cannot_see_keeps_a_row_without_link(self, user, christmas):
        hidden = PersonFactory(first_name="Hidden", family_name="")
        hidden_plan = plan(user, christmas, hidden)

        status = build_event_recipient_status(user, christmas, TODAY)

        (row,) = status.rows
        assert (row.name, row.state, row.person) == ("Hidden", "covered", None)
        assert row.can_always_expect is False
        assert plan_ids(row.plans) == {hidden_plan.pk}

    def test_plans_the_user_cannot_see_are_ignored(self, user, christmas):
        anna = person(user, "Anna")
        service.add_people(user, christmas, [anna])
        RelationFactory(person=anna, event=christmas, gift_date=CHRISTMAS_2026)

        status = build_event_recipient_status(user, christmas, TODAY)

        assert row_states(status) == [("Anna", "expected")]
        assert status.other_plans == []

    def test_one_time_event_has_no_always_expect(self, user):
        wedding = EventFactory(
            schedule_type=Event.ScheduleType.ONE_TIME,
            recurrence=None,
            date=date(2027, 6, 5),
            shared_with=[user],
        )
        plan(user, wedding, person(user, "Marie"), due=date(2027, 6, 1))

        status = build_event_recipient_status(user, wedding, TODAY)

        assert status.occurrence == date(2027, 6, 5)
        assert (status.previous_occurrence, status.next_occurrence) == (None, None)
        assert status.rows[0].can_always_expect is False


def group_plan(user, event, group, *, due=CHRISTMAS_2026, status="Planned"):
    return GroupRelationFactory(
        group=group,
        event=event,
        gift_date=due,
        status=RelationStatus[status.upper()],
        shared_with=[user],
    )


@pytest.mark.django_db
class TestExpectedGroups:
    def test_expected_group_without_a_plan(self, user, christmas):
        family = PersonGroupFactory(name="Family", shared_with=[user])
        person(user, "Hugo", groups=[family])
        anna = person(user, "Anna")
        service.add_people(user, christmas, [anna])
        service.add_groups(user, christmas, [family])

        status = build_event_recipient_status(user, christmas, TODAY)

        # The group is expected, not its members
        assert row_states(status) == [("Anna", "expected"), ("Family", "expected")]
        group_row = status.rows[1]
        assert group_row.is_group is True
        assert group_row.group == family
        assert group_row.is_expected is True
        assert group_row.member_names == ["Hugo"]
        assert group_row.create_url == service.expected_plan_url(family, christmas, CHRISTMAS_2026)
        assert (status.covered_count, status.total_count) == (0, 2)
        assert status.expected_groups == [family]

    def test_expected_group_covered_by_its_plan(self, user, christmas):
        family = PersonGroupFactory(name="Family", shared_with=[user])
        person(user, "Hugo", groups=[family])
        service.add_groups(user, christmas, [family])
        covering = group_plan(user, christmas, family)

        status = build_event_recipient_status(user, christmas, TODAY)

        assert row_states(status) == [("Hugo", "covered"), ("Family", "covered")]
        group_row = status.rows[1]
        assert group_row.is_group is True
        assert plan_ids(group_row.plans) == {covering.pk}
        assert group_row.create_url is None
        assert group_row.can_always_expect is False
        # Hugo is covered by the group's plan, and counts within the group, not on his own
        assert (status.covered_count, status.total_count) == (1, 1)

    def test_members_count_on_their_own_when_expected_or_with_their_own_plan(self, user, christmas):
        family = PersonGroupFactory(name="Family", shared_with=[user])
        hugo = person(user, "Hugo", groups=[family])
        lea = person(user, "Léa", groups=[family])
        person(user, "Zoé", groups=[family])
        service.add_groups(user, christmas, [family])
        service.add_people(user, christmas, [hugo])
        plan(user, christmas, lea)
        group_plan(user, christmas, family)

        status = build_event_recipient_status(user, christmas, TODAY)

        assert [row.name for row in status.counted_rows] == ["Hugo", "Léa", "Family"]
        assert (status.covered_count, status.total_count) == (3, 3)

    def test_members_still_count_through_a_group_that_is_not_expected(self, user, christmas):
        family = PersonGroupFactory(name="Family", shared_with=[user])
        friends = PersonGroupFactory(name="Friends", shared_with=[user])
        person(user, "Hugo", groups=[family, friends])
        service.add_groups(user, christmas, [family])
        group_plan(user, christmas, family)
        group_plan(user, christmas, friends)

        status = build_event_recipient_status(user, christmas, TODAY)

        assert [row.name for row in status.counted_rows] == ["Hugo", "Family"]

    def test_plans_for_every_member_do_not_cover_the_group(self, user, christmas):
        family = PersonGroupFactory(name="Family", shared_with=[user])
        hugo = person(user, "Hugo", groups=[family])
        service.add_groups(user, christmas, [family])
        plan(user, christmas, hugo)

        status = build_event_recipient_status(user, christmas, TODAY)

        assert row_states(status) == [("Family", "expected"), ("Hugo", "covered")]

    def test_a_plan_on_another_date_does_not_cover_the_group(self, user, christmas):
        family = PersonGroupFactory(name="Family", shared_with=[user])
        service.add_groups(user, christmas, [family])
        group_plan(user, christmas, family, due=date(2025, 12, 20), status="Given")

        assert row_states(build_event_recipient_status(user, christmas, TODAY)) == [
            ("Family", "expected")
        ]
        previous = build_event_recipient_status(user, christmas, TODAY, CHRISTMAS_2025)
        assert row_states(previous) == [("Family", "covered")]

    def test_covered_group_not_expected_can_be_always_expected(self, user, christmas):
        family = PersonGroupFactory(name="Family", shared_with=[user])
        group_plan(user, christmas, family)

        (group_row,) = build_event_recipient_status(user, christmas, TODAY).rows

        assert (group_row.state, group_row.can_always_expect) == ("group", True)

    def test_hidden_covered_group_cannot_be_always_expected(self, user, christmas):
        hidden = PersonGroupFactory(name="Secret club")
        group_plan(user, christmas, hidden)

        (group_row,) = build_event_recipient_status(user, christmas, TODAY).rows

        assert group_row.can_always_expect is False


@pytest.mark.django_db
class TestOccurrences:
    def test_navigation_between_occurrences(self, user, christmas):
        claire = person(user, "Claire")
        last_year = plan(user, christmas, claire, due=date(2025, 12, 20), status="Given")
        service.add_people(user, christmas, [claire])

        status = build_event_recipient_status(user, christmas, TODAY)

        assert row_states(status) == [("Claire", "expected")]
        assert (status.previous_occurrence, status.next_occurrence) == (
            CHRISTMAS_2025,
            date(2027, 12, 25),
        )

        previous = build_event_recipient_status(user, christmas, TODAY, CHRISTMAS_2025)

        assert row_states(previous) == [("Claire", "covered")]
        assert plan_ids(previous.rows[0].plans) == {last_year.pk}

    @pytest.mark.parametrize("requested", [date(2026, 12, 24), date(1999, 12, 25), None])
    def test_a_date_that_is_not_an_occurrence_opens_the_next_one(self, user, christmas, requested):
        status = build_event_recipient_status(user, christmas, TODAY, requested)

        assert status.occurrence == CHRISTMAS_2026

    def test_first_occurrence_has_no_previous_one(self, user, christmas):
        status = build_event_recipient_status(user, christmas, TODAY, date(2020, 12, 25))

        assert status.previous_occurrence is None

    def test_weekly_plan_covers_a_single_occurrence(self, user):
        weekly = EventFactory(date=date(2026, 12, 1), recurrence="weekly", shared_with=[user])
        anna = person(user, "Anna")
        service.add_people(user, weekly, [anna])
        plan(user, weekly, anna, due=date(2026, 12, 21))

        assert row_states(build_event_recipient_status(user, weekly, TODAY)) == [
            ("Anna", "covered")
        ]
        following = build_event_recipient_status(user, weekly, TODAY, date(2026, 12, 29))
        assert row_states(following) == [("Anna", "expected")]

    def test_plan_given_after_the_occurrence_covers_that_one_only(self, user, christmas):
        paul = person(user, "Paul")
        plan(user, christmas, paul, due=date(2025, 12, 28), status="Idea")

        last_year = build_event_recipient_status(user, christmas, TODAY, CHRISTMAS_2025)
        assert row_states(last_year) == [("Paul", "covered")]
        assert build_event_recipient_status(user, christmas, TODAY).rows == []


@pytest.mark.django_db
class TestOtherGiftPlans:
    def test_plans_under_no_occurrence(self, user, christmas):
        claire = person(user, "Claire")
        moved = plan(user, christmas, claire, status="Given")
        # The event had another date when this plan was made
        Relation.objects.filter(pk=moved.pk).update(occasion_date=date(2024, 12, 24))
        abandoned = plan(user, christmas, claire, status="Abandoned")
        covering = plan(user, christmas, claire)

        status = build_event_recipient_status(user, christmas, TODAY)

        assert plan_ids(status.other_plans) == {moved.pk, abandoned.pk}
        assert plan_ids(status.rows[0].plans) == {covering.pk}

    def test_every_visible_plan_is_reachable(self, user, christmas):
        anna = person(user, "Anna")
        plans = [
            plan(user, christmas, anna, due=due, status=state)
            for due in (
                None,
                date(2024, 12, 1),
                date(2025, 12, 25),
                CHRISTMAS_2026,
                date(2026, 1, 1),
            )
            for state in ("Idea", "Given", "Abandoned")
        ]

        reached = set()
        status = build_event_recipient_status(user, christmas, TODAY)
        reached |= plan_ids(status.other_plans)
        for occurrence in (date(2024, 12, 25), CHRISTMAS_2025, CHRISTMAS_2026):
            current = build_event_recipient_status(user, christmas, TODAY, occurrence)
            for row in current.rows:
                reached |= plan_ids(row.plans)

        assert reached == plan_ids(plans)

    def test_plans_carry_their_delete_mode_and_edit_flag(self, user, christmas):
        plan(user, christmas, person(user, "Anna"))

        (row,) = build_event_recipient_status(user, christmas, TODAY).rows

        assert row.plans[0].delete_mode
        assert row.plans[0].can_edit is False


@pytest.mark.django_db
class TestUnscheduledEvents:
    def test_all_plans_at_once(self, user):
        someday = EventFactory(
            schedule_type=Event.ScheduleType.UNSCHEDULED,
            recurrence=None,
            date=None,
            shared_with=[user],
        )
        anna = person(user, "Anna")
        bob = person(user, "Bob")
        service.add_people(user, someday, [bob])
        old = plan(user, someday, anna, due=date(2019, 1, 1), status="Given")
        abandoned = plan(user, someday, bob, due=None, status="Abandoned")

        status = build_event_recipient_status(user, someday, TODAY, date(2026, 12, 25))

        assert status.occurrence is None
        assert (status.previous_occurrence, status.next_occurrence) == (None, None)
        assert row_states(status) == [("Bob", "expected"), ("Anna", "covered")]
        assert plan_ids(status.rows[1].plans) == {old.pk}
        assert plan_ids(status.other_plans) == {abandoned.pk}
        assert status.rows[1].can_always_expect is False


@pytest.mark.django_db
class TestManaging:
    def test_birthday_event_cannot_be_managed(self, user):
        status = build_event_recipient_status(user, Event.objects.get_birthday_event(), TODAY)

        assert status.can_manage is False

    def test_expected_people_and_window(self, user, christmas):
        anna = person(user, "Anna")
        service.add_people(user, christmas, [anna])
        service.set_window(user, christmas, 10)

        status = build_event_recipient_status(user, christmas, TODAY)

        assert status.can_manage is True
        assert status.expected_people == [anna]
        assert status.dashboard_window_days == 10
