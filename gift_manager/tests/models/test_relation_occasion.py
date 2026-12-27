"""A gift plan keeps the occasion it is for and the day the gift is given consistent."""

from datetime import UTC
from datetime import date
from datetime import datetime

import pytest
from django.utils import timezone

from gift_manager.gift_plan_actions import set_relation_quick_action_plan
from gift_manager.models import Event
from gift_manager.models import Relation
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory

pytestmark = pytest.mark.django_db

CHRISTMAS_2026 = date(2026, 12, 25)
CHRISTMAS_2027 = date(2027, 12, 25)


def _set_today(monkeypatch, day):
    now = datetime(day.year, day.month, day.day, 10, tzinfo=UTC)
    monkeypatch.setattr(timezone, "now", lambda: now)


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    _set_today(monkeypatch, date(2026, 12, 13))


@pytest.fixture
def christmas():
    return EventFactory(
        name="Christmas", schedule_type="recurring", recurrence="yearly", date=date(2020, 12, 25)
    )


@pytest.fixture
def wedding():
    return EventFactory(name="Wedding", schedule_type="one_time", date=date(2026, 6, 13))


def _plan(event=None, **kwargs):
    kwargs.setdefault("person", PersonFactory())
    return Relation.objects.create(gift=GiftFactory(), event=event, **kwargs)


def _dates(plan):
    plan = Relation.objects.get(pk=plan.pk)
    return plan.occasion_date, plan.gift_date


def test_a_new_plan_takes_the_next_occasion_and_its_day(christmas):
    assert _dates(_plan(christmas)) == (CHRISTMAS_2026, CHRISTMAS_2026)


def test_a_gift_given_after_the_occasion_is_still_for_it(christmas):
    day = date(2026, 12, 28)

    assert _dates(_plan(christmas, gift_date=day)) == (CHRISTMAS_2026, day)


def test_a_chosen_occasion_is_kept_with_another_day(christmas):
    plan = _plan(christmas, occasion_date=CHRISTMAS_2027, gift_date=date(2026, 12, 28))

    assert _dates(plan) == (CHRISTMAS_2027, date(2026, 12, 28))


def test_a_date_that_is_not_an_occasion_is_replaced(christmas):
    plan = _plan(christmas, occasion_date=date(2026, 12, 24))

    assert _dates(plan) == (CHRISTMAS_2026, CHRISTMAS_2026)


def test_a_plan_without_event_only_has_an_optional_day():
    assert _dates(_plan()) == (None, None)
    assert _dates(_plan(occasion_date=CHRISTMAS_2026, gift_date=CHRISTMAS_2026)) == (
        None,
        CHRISTMAS_2026,
    )


def test_a_one_time_event_gives_its_date_even_when_past(wedding):
    assert _dates(_plan(wedding)) == (wedding.date, wedding.date)


def test_a_birthday_plan_is_for_the_birthday_of_the_person():
    event = Event.objects.get_birthday_event()
    person = PersonFactory(birthday_day=3, birthday_month=4)

    plan = _plan(event, person=person)
    assert _dates(plan) == (date(2027, 4, 3), date(2027, 4, 3))

    plan.person = PersonFactory(birthday_day=5, birthday_month=6)
    plan.save()
    assert _dates(plan) == (date(2027, 6, 5), date(2027, 6, 5))


@pytest.mark.parametrize(
    ("day", "expected_day"),
    [(None, CHRISTMAS_2027), (date(2026, 12, 28), date(2026, 12, 28))],
)
def test_the_gift_day_follows_a_new_occasion_unless_it_was_chosen(christmas, day, expected_day):
    plan = Relation.objects.get(pk=_plan(christmas, gift_date=day).pk)

    plan.occasion_date = CHRISTMAS_2027
    plan.save()

    assert _dates(plan) == (CHRISTMAS_2027, expected_day)


def test_changing_the_event_forgets_the_previous_occasion(christmas, wedding):
    plan = Relation.objects.get(pk=_plan(wedding).pk)

    plan.event = christmas
    plan.save(update_fields=["event"])
    assert _dates(plan) == (CHRISTMAS_2026, CHRISTMAS_2026)

    plan.event = None
    plan.save()
    assert _dates(plan) == (None, CHRISTMAS_2026)


def test_a_given_plan_moved_to_another_event_stays_in_its_time(christmas):
    day = date(2025, 12, 25)
    plan = _plan(christmas, status=RelationStatus.GIVEN, occasion_date=day, gift_date=day)
    plan.event = EventFactory(name="New Year", recurrence="yearly", date=date(2020, 1, 1))
    plan.save()

    assert _dates(plan) == (date(2026, 1, 1), day)


def test_planning_an_old_idea_moves_it_to_the_occasion_of_the_chosen_day(christmas, user):
    day = date(2025, 12, 25)
    christmas.shared_with.add(user)
    plan = _plan(christmas, occasion_date=day, gift_date=day)

    set_relation_quick_action_plan(
        plan, user, event_id=christmas.event_id, gift_date_value="2026-12-28"
    )

    assert _dates(plan) == (CHRISTMAS_2026, date(2026, 12, 28))


def test_planning_an_idea_keeps_the_occasion_to_come_it_was_for(christmas, user):
    christmas.shared_with.add(user)
    plan = _plan(christmas)

    set_relation_quick_action_plan(
        plan, user, event_id=christmas.event_id, gift_date_value="2027-02-20"
    )

    assert _dates(plan) == (CHRISTMAS_2026, date(2027, 2, 20))


def test_planning_for_another_event_keeps_the_day_sent_with_it(christmas, user):
    christmas.shared_with.add(user)
    day = date(2027, 1, 10)
    plan = Relation.objects.get(
        pk=_plan(EventFactory(schedule_type="one_time", recurrence=None, date=day)).pk
    )

    set_relation_quick_action_plan(
        plan, user, event_id=christmas.event_id, gift_date_value=day.isoformat()
    )

    assert _dates(plan) == (CHRISTMAS_2026, day)


def test_an_emptied_gift_day_goes_back_to_the_occasion(christmas):
    plan = Relation.objects.get(pk=_plan(christmas, gift_date=date(2026, 12, 28)).pk)

    plan.gift_date = None
    plan.save(update_fields=["gift_date"])

    assert _dates(plan) == (CHRISTMAS_2026, CHRISTMAS_2026)


def test_time_passing_does_not_move_a_plan(christmas, monkeypatch):
    plan = _plan(christmas)

    _set_today(monkeypatch, date(2026, 12, 27))
    plan = Relation.objects.get(pk=plan.pk)
    plan.comment = "Wrapped"
    plan.save()

    assert _dates(plan) == (CHRISTMAS_2026, CHRISTMAS_2026)


@pytest.mark.parametrize(
    ("planned", "given_on"),
    [
        (CHRISTMAS_2026, date(2026, 12, 13)),
        (date(2026, 12, 10), date(2026, 12, 10)),
    ],
)
def test_marking_as_given_keeps_a_past_day_and_the_occasion(christmas, planned, given_on):
    """A gift given early is given today, and is still for the occasion it was planned for."""
    plan = _plan(christmas, gift_date=planned, status=RelationStatus.PURCHASED)

    plan.status = RelationStatus.GIVEN
    plan.save(update_fields=["status"])

    assert _dates(plan) == (CHRISTMAS_2026, given_on)


def test_marking_a_plan_without_a_day_as_given_uses_today():
    plan = _plan(status=RelationStatus.PURCHASED)

    plan.status = RelationStatus.GIVEN
    plan.save()

    assert _dates(plan) == (None, date(2026, 12, 13))


def test_recording_a_gift_given_for_a_past_occasion_uses_its_date(christmas):
    plan = _plan(christmas, occasion_date=date(2024, 12, 25), status=RelationStatus.GIVEN)

    assert _dates(plan) == (date(2024, 12, 25), date(2024, 12, 25))


class TestEventDatesChange:
    def _move(self, event, **values):
        event = Event.objects.get(pk=event.pk)
        for name, value in values.items():
            setattr(event, name, value)
        event.save()

    def test_a_repeating_event_moves_its_upcoming_plans_only(self, christmas):
        past = _plan(christmas, occasion_date=date(2025, 12, 25))
        upcoming = _plan(christmas)
        chosen_day = _plan(christmas, gift_date=date(2026, 12, 28))

        self._move(christmas, date=date(2020, 12, 24))

        assert _dates(past) == (date(2025, 12, 25), date(2025, 12, 25))
        assert _dates(upcoming) == (date(2026, 12, 24), date(2026, 12, 24))
        assert _dates(chosen_day) == (date(2026, 12, 24), date(2026, 12, 28))

    def test_a_past_occasion_that_moved_since_is_kept_on_edit(self, christmas):
        plan = _plan(christmas, occasion_date=date(2025, 12, 25))
        self._move(christmas, date=date(2020, 12, 24))

        plan = Relation.objects.get(pk=plan.pk)
        plan.gift_date = date(2025, 12, 30)
        plan.save()

        assert _dates(plan) == (date(2025, 12, 25), date(2025, 12, 30))

    def test_a_one_time_event_moves_all_its_plans_but_not_the_day_of_given_ones(self, wedding):
        live = _plan(wedding)
        given = _plan(wedding, gift_date=wedding.date, status=RelationStatus.GIVEN)
        new_date = date(2026, 9, 5)

        self._move(wedding, date=new_date)

        assert _dates(live) == (new_date, new_date)
        assert _dates(given) == (new_date, wedding.date)

    def test_a_first_date_is_given_to_the_plans(self):
        event = EventFactory(schedule_type="unscheduled", date=None)
        plan = _plan(event)
        assert _dates(plan) == (None, None)

        self._move(event, schedule_type="one_time", date=date(2027, 5, 1))

        assert _dates(plan) == (date(2027, 5, 1), date(2027, 5, 1))

    def test_removing_the_date_keeps_the_gift_day(self, christmas):
        plan = _plan(christmas)

        self._move(christmas, schedule_type="unscheduled", date=None, recurrence=None)

        assert _dates(plan) == (None, CHRISTMAS_2026)

    def test_a_corrected_birthday_moves_the_birthday_plans(self):
        person = PersonFactory(birthday_day=3, birthday_month=4)
        plan = _plan(Event.objects.get_birthday_event(), person=person)
        other = _plan(person=person, gift_date=date(2027, 4, 3))
        person = type(person).objects.get(pk=person.pk)

        person.birthday_day = 13
        person.save()

        assert _dates(plan) == (date(2027, 4, 13), date(2027, 4, 13))
        assert _dates(other) == (None, date(2027, 4, 3))
