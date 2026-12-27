"""Tests for the dashboard entries and the person page list of expected recipients."""

from datetime import date

import pytest

from gift_manager.expected_recipients import service
from gift_manager.expected_recipients.dashboard import MISSING_PAGE_SIZE
from gift_manager.expected_recipients.dashboard import build_upcoming_expected_events
from gift_manager.expected_recipients.dashboard import expected_events_for
from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GroupRelationFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 16)


@pytest.fixture
def user():
    return UserFactory()


@pytest.fixture
def christmas(user):
    return EventFactory(name="Christmas", date=date(2020, 12, 25), shared_with=[user])


def person(user, first_name):
    return PersonFactory(first_name=first_name, family_name="", shared_with=[user])


def missing_names(entry):
    return [row.name for row in entry.missing]


class TestUpcomingExpectedEvents:
    def test_lists_the_people_still_missing_a_plan(self, user, christmas):
        anna = person(user, "Anna")
        bob = person(user, "Bob")
        service.add_people(user, christmas, [anna, bob])
        RelationFactory(
            person=bob, event=christmas, gift_date=date(2026, 12, 20), shared_with=[user]
        )

        entries = build_upcoming_expected_events(user, TODAY)

        assert len(entries) == 1
        entry = entries[0]
        assert entry.event == christmas
        assert entry.occurrence == date(2026, 12, 25)
        assert entry.days_until == 9
        assert missing_names(entry) == ["Anna"]
        assert entry.missing[0].create_url == service.expected_plan_url(
            anna, christmas, date(2026, 12, 25)
        )
        assert (entry.covered_count, entry.total_count) == (1, 2)

    def test_event_leaves_once_everyone_is_covered(self, user, christmas):
        anna = person(user, "Anna")
        service.add_people(user, christmas, [anna])
        RelationFactory(
            person=anna, event=christmas, gift_date=date(2026, 12, 28), shared_with=[user]
        )

        assert build_upcoming_expected_events(user, TODAY) == []

    def test_group_plan_covers_its_members(self, user, christmas):
        kids = PersonGroupFactory(shared_with=[user])
        lea = PersonFactory(groups=[kids], shared_with=[user])
        service.add_people(user, christmas, [lea])
        GroupRelationFactory(
            group=kids, event=christmas, gift_date=date(2026, 12, 28), shared_with=[user]
        )

        assert build_upcoming_expected_events(user, TODAY) == []

    def test_lists_an_expected_group_still_missing_its_plan(self, user, christmas):
        family = PersonGroupFactory(name="Family", shared_with=[user])
        service.add_groups(user, christmas, [family])

        (entry,) = build_upcoming_expected_events(user, TODAY)

        assert missing_names(entry) == ["Family"]
        assert entry.missing[0].is_group is True
        assert entry.missing[0].create_url == service.expected_plan_url(
            family, christmas, date(2026, 12, 25)
        )
        assert (entry.covered_count, entry.total_count) == (0, 1)

    def test_expected_group_leaves_once_its_plan_exists(self, user, christmas):
        family = PersonGroupFactory(shared_with=[user])
        service.add_groups(user, christmas, [family])
        GroupRelationFactory(
            group=family, event=christmas, gift_date=date(2026, 12, 28), shared_with=[user]
        )

        assert build_upcoming_expected_events(user, TODAY) == []

    def test_hidden_expected_group_is_not_listed(self, user, christmas):
        family = PersonGroupFactory(shared_with=[user])
        service.add_groups(user, christmas, [family])
        family.persongrouppermission_set.all().delete()

        assert build_upcoming_expected_events(user, TODAY) == []

    @pytest.mark.parametrize(("window", "listed"), [(9, True), (8, False), (30, True), (1, False)])
    def test_window(self, user, christmas, window, listed):
        service.add_people(user, christmas, [person(user, "Anna")])
        service.set_window(user, christmas, window)

        assert bool(build_upcoming_expected_events(user, TODAY)) is listed

    def test_occurrence_today_is_listed(self, user):
        party = EventFactory(
            schedule_type=Event.ScheduleType.ONE_TIME,
            recurrence=None,
            date=TODAY,
            shared_with=[user],
        )
        service.add_people(user, party, [person(user, "Anna")])

        entries = build_upcoming_expected_events(user, TODAY)

        assert [entry.days_until for entry in entries] == [0]

    def test_past_one_time_event_is_not_listed(self, user):
        party = EventFactory(
            schedule_type=Event.ScheduleType.ONE_TIME,
            recurrence=None,
            date=date(2026, 12, 1),
            shared_with=[user],
        )
        service.add_people(user, party, [person(user, "Anna")])

        assert build_upcoming_expected_events(user, TODAY) == []

    def test_unscheduled_event_never_appears(self, user):
        someday = EventFactory(
            schedule_type=Event.ScheduleType.UNSCHEDULED,
            date=None,
            recurrence=None,
            shared_with=[user],
        )
        service.add_people(user, someday, [person(user, "Anna")])

        assert build_upcoming_expected_events(user, TODAY) == []

    def test_sorted_by_date_then_name(self, user, christmas):
        eve = EventFactory(name="Christmas Eve", date=date(2020, 12, 24), shared_with=[user])
        noel = EventFactory(name="Noël", date=date(2020, 12, 25), shared_with=[user])
        anna = person(user, "Anna")
        for event in (christmas, eve, noel):
            service.add_people(user, event, [anna])

        entries = build_upcoming_expected_events(user, TODAY)

        assert [entry.event.name for entry in entries] == ["Christmas Eve", "Christmas", "Noël"]

    def test_other_users_lists_are_ignored(self, user, christmas):
        other = UserFactory()
        PermissionService.create_or_update_permission(
            other, christmas, permission_level=PermissionLevel.VIEWER
        )
        anna = PersonFactory(shared_with=[user, other])
        service.add_people(other, christmas, [anna])

        assert build_upcoming_expected_events(user, TODAY) == []
        assert len(build_upcoming_expected_events(other, TODAY)) == 1

    def test_person_no_longer_visible_is_dropped(self, user, christmas):
        anna = person(user, "Anna")
        service.add_people(user, christmas, [anna])
        anna.personpermission_set.all().delete()

        assert build_upcoming_expected_events(user, TODAY) == []

    def test_event_no_longer_visible_is_dropped(self, user, christmas):
        service.add_people(user, christmas, [person(user, "Anna")])
        christmas.eventpermission_set.all().delete()

        assert build_upcoming_expected_events(user, TODAY) == []

    def test_no_lists(self, user):
        assert build_upcoming_expected_events(user, TODAY) == []

    @pytest.mark.parametrize(("count", "paginated"), [(3, False), (4, True)])
    def test_card_pages_beyond_three_missing_people(self, user, christmas, count, paginated):
        people = [person(user, name) for name in ("Anna", "Bob", "Chloe", "Dan")[:count]]
        service.add_people(user, christmas, people)

        (entry,) = build_upcoming_expected_events(user, TODAY)

        assert MISSING_PAGE_SIZE == 3
        assert entry.page_size == MISSING_PAGE_SIZE
        assert len(entry.missing) == count
        assert entry.is_paginated is paginated

    def test_page_key_names_the_event_and_its_occurrence(self, user, christmas):
        service.add_people(user, christmas, [person(user, "Anna")])

        (entry,) = build_upcoming_expected_events(user, TODAY)

        assert entry.page_key == f"expected-{christmas.event_id}-2026-12-25"


class TestExpectedEventsFor:
    def test_events_where_the_person_is_expected(self, user, christmas):
        anna = person(user, "Anna")
        bob = person(user, "Bob")
        eve = EventFactory(name="Christmas Eve", date=date(2020, 12, 24), shared_with=[user])
        service.add_people(user, christmas, [anna, bob])
        service.add_people(user, eve, [anna])

        assert expected_events_for(user, anna) == [christmas, eve]
        assert expected_events_for(user, bob) == [christmas]

    def test_only_the_users_own_lists(self, user, christmas):
        other = UserFactory()
        PermissionService.create_or_update_permission(
            other, christmas, permission_level=PermissionLevel.VIEWER
        )
        anna = PersonFactory(shared_with=[user, other])
        service.add_people(other, christmas, [anna])

        assert expected_events_for(user, anna) == []

    def test_event_no_longer_visible_is_dropped(self, user, christmas):
        anna = person(user, "Anna")
        service.add_people(user, christmas, [anna])
        christmas.eventpermission_set.all().delete()

        assert expected_events_for(user, anna) == []
