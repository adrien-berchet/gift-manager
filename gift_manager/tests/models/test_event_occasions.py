"""The dates of an event that gift plans can be for."""

from datetime import date

import pytest

from gift_manager.models import Event
from gift_manager.models import Person


def _event(recurrence="yearly", day=date(2020, 12, 25), name="Christmas"):
    return Event(name=name, schedule_type="recurring", recurrence=recurrence, date=day)


def _one_time(day=date(2026, 6, 13)):
    return Event(name="Wedding", schedule_type="one_time", date=day)


@pytest.mark.parametrize(
    ("gift_day", "expected"),
    [
        (date(2026, 11, 1), date(2026, 12, 25)),
        (date(2026, 12, 25), date(2026, 12, 25)),
        (date(2026, 12, 28), date(2026, 12, 25)),
        (date(2027, 1, 24), date(2026, 12, 25)),
        (date(2027, 1, 25), date(2027, 12, 25)),
        (date(2019, 12, 28), date(2020, 12, 25)),
    ],
)
def test_a_gift_can_be_given_a_little_after_the_occasion(gift_day, expected):
    assert _event().occasion_for_gift_day(None, gift_day) == expected


def test_a_late_gift_of_a_frequent_event_stays_close_to_its_occasion():
    weekly = _event("weekly", date(2026, 12, 1), "Dinner")

    assert weekly.occasion_for_gift_day(None, date(2026, 12, 10)) == date(2026, 12, 8)
    assert weekly.occasion_for_gift_day(None, date(2026, 12, 13)) == date(2026, 12, 15)


@pytest.mark.parametrize("day", [date(2026, 1, 1), date(2027, 1, 1)])
def test_a_one_time_event_has_a_single_occasion(day):
    event = _one_time()

    assert event.next_occasion(None, day) == event.date
    assert event.occasion_for_gift_day(None, day) == event.date
    assert event.nearest_occasion(None, day) == event.date


def test_an_event_without_a_date_has_no_occasion():
    event = Event(name="Someday", schedule_type="unscheduled")

    assert event.next_occasion(None) is None
    assert event.occasion_for_gift_day(None, date(2026, 1, 1)) is None


def test_the_birthday_event_uses_the_birthday_of_the_person():
    birthday = Event(name="Birthday", is_birthday=True)
    person = Person(first_name="Ada", birthday_day=29, birthday_month=2)

    assert birthday.next_occasion(person, date(2026, 12, 27)) == date(2027, 2, 28)
    assert birthday.previous_occasion(person, date(2029, 2, 28)) == date(2028, 2, 29)
    assert birthday.previous_occasion(person, date(2028, 2, 29)) == date(2027, 2, 28)
    assert birthday.occasion_for_gift_day(person, date(2028, 3, 5)) == date(2028, 2, 29)
    assert birthday.next_occasion(None) is None
    assert birthday.next_occasion(Person(first_name="No birthday")) is None


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2027, 6, 1), date(2026, 12, 25)),
        (date(2027, 8, 1), date(2027, 12, 25)),
    ],
)
def test_nearest_occasion(day, expected):
    assert _event().nearest_occasion(None, day) == expected


def test_labels():
    day = date(2026, 12, 25)

    assert _event().occasion_label(day) == "Christmas 2026"
    assert _event("monthly", name="Dinner").occasion_label(day) == "Dinner · Dec. 25, 2026"
    assert _one_time().occasion_label(date(2026, 6, 13)) == "Wedding"
