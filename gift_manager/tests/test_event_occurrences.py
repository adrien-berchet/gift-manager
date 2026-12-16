"""Tests for moving between the occurrences of an event (``Event.previous_occurrence``)."""

from datetime import date
from datetime import timedelta

import pytest

from gift_manager.models import Event


def recurring(start: date, recurrence: str) -> Event:
    return Event(
        name="Event",
        schedule_type=Event.ScheduleType.RECURRING,
        date=start,
        recurrence=recurrence,
    )


class TestPreviousOccurrence:
    @pytest.mark.parametrize(
        ("before", "expected"),
        [
            (date(2026, 12, 26), date(2026, 12, 25)),
            (date(2026, 12, 25), date(2025, 12, 25)),
            (date(2026, 6, 1), date(2025, 12, 25)),
            (date(2020, 12, 26), date(2020, 12, 25)),
        ],
    )
    def test_yearly(self, before, expected):
        event = recurring(date(2020, 12, 25), "yearly")

        assert event.previous_occurrence(before) == expected

    def test_nothing_before_the_first_occurrence(self):
        event = recurring(date(2020, 12, 25), "yearly")

        assert event.previous_occurrence(date(2020, 12, 25)) is None
        assert event.previous_occurrence(date(2019, 1, 1)) is None

    def test_yearly_leap_day_falls_on_february_28_in_other_years(self):
        event = recurring(date(2024, 2, 29), "yearly")

        assert event.previous_occurrence(date(2026, 3, 1)) == date(2026, 2, 28)
        assert event.previous_occurrence(date(2026, 2, 28)) == date(2025, 2, 28)
        assert event.previous_occurrence(date(2028, 3, 1)) == date(2028, 2, 29)

    def test_monthly(self):
        event = recurring(date(2026, 1, 15), "monthly")

        assert event.previous_occurrence(date(2026, 5, 20)) == date(2026, 5, 15)
        assert event.previous_occurrence(date(2026, 5, 15)) == date(2026, 4, 15)
        assert event.previous_occurrence(date(2026, 1, 1)) is None

    def test_monthly_month_end_is_clamped(self):
        event = recurring(date(2026, 1, 31), "monthly")

        assert event.previous_occurrence(date(2026, 3, 15)) == date(2026, 2, 28)
        assert event.previous_occurrence(date(2026, 3, 31)) == date(2026, 2, 28)
        assert event.previous_occurrence(date(2026, 4, 1)) == date(2026, 3, 31)
        assert event.previous_occurrence(date(2026, 1, 15)) is None

    def test_monthly_across_the_new_year(self):
        event = recurring(date(2025, 6, 10), "monthly")

        assert event.previous_occurrence(date(2026, 1, 5)) == date(2025, 12, 10)

    def test_weekly(self):
        event = recurring(date(2026, 12, 1), "weekly")  # a Tuesday

        assert event.previous_occurrence(date(2026, 12, 16)) == date(2026, 12, 15)
        assert event.previous_occurrence(date(2026, 12, 15)) == date(2026, 12, 8)
        assert event.previous_occurrence(date(2026, 12, 2)) == date(2026, 12, 1)
        assert event.previous_occurrence(date(2026, 12, 1)) is None

    def test_daily(self):
        event = recurring(date(2026, 12, 1), "daily")

        assert event.previous_occurrence(date(2026, 12, 16)) == date(2026, 12, 15)
        assert event.previous_occurrence(date(2026, 12, 1)) is None

    def test_one_time(self):
        event = Event(
            name="Wedding", schedule_type=Event.ScheduleType.ONE_TIME, date=date(2026, 7, 4)
        )

        assert event.previous_occurrence(date(2026, 7, 5)) == date(2026, 7, 4)
        assert event.previous_occurrence(date(2026, 7, 4)) is None

    def test_unscheduled(self):
        event = Event(name="Someday", schedule_type=Event.ScheduleType.UNSCHEDULED)

        assert event.previous_occurrence(date(2026, 7, 5)) is None

    @pytest.mark.parametrize("recurrence", ["daily", "weekly", "monthly", "yearly"])
    def test_previous_and_next_are_inverse(self, recurrence):
        """Stepping back from an occurrence then forward again lands on the same date."""
        event = recurring(date(2024, 1, 31), recurrence)
        occurrence = event.next_occurrence(date(2026, 12, 16))
        steps = 0
        while (previous := event.previous_occurrence(occurrence)) is not None and steps < 40:
            steps += 1
            assert previous < occurrence
            assert event.next_occurrence(previous) == previous
            # Nothing between two consecutive occurrences
            assert event.next_occurrence(previous + timedelta(days=1)) == occurrence
            occurrence = previous
        # Stepping back always ends on the first occurrence
        if previous is None:
            assert occurrence == event.date
