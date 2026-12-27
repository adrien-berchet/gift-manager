"""What the gift plan form offers for the occasion and the gift day of an event."""

from datetime import date
from datetime import timedelta

from django.utils import formats
from django.utils.translation import ngettext

from gift_manager.models import Event
from gift_manager.models import Person


def occasion_choices(
    event: Event, person: Person | None, selected: date | None = None
) -> list[tuple[str, str]]:
    """Return the occasions a plan can be for, oldest first, as ISO dates with their label.

    The previous one, the next one and the one after, plus the ``selected`` one. An event with a
    single date, or without any for this person, leaves nothing to choose.
    """
    upcoming = event.next_occasion(person)
    if event.is_one_time or upcoming is None:
        return []
    days = {
        event.previous_occasion(person, upcoming),
        upcoming,
        event.next_occasion(person, upcoming + timedelta(days=1)),
        selected,
    }
    return [(day.isoformat(), _choice_label(event, day)) for day in sorted(days - {None})]


def _choice_label(event: Event, day: date) -> str:
    if event.has_yearly_occasions:
        month_day = formats.date_format(day, "MONTH_DAY_FORMAT")
        return f"{event.occasion_label(day)} ({month_day})"
    return formats.date_format(day, "DATE_FORMAT")


def gift_day_distance(event: Event, occasion: date, gift_day: date) -> str:
    """Return how far the gift day is from the occasion, or "" when it is the same day."""
    days = (gift_day - occasion).days
    if days == 0:
        return ""
    values = {"days": abs(days), "occasion": event.occasion_label(occasion)}
    if days > 0:
        text = ngettext(
            "%(days)s day after %(occasion)s.", "%(days)s days after %(occasion)s.", days
        )
    else:
        text = ngettext(
            "%(days)s day before %(occasion)s.", "%(days)s days before %(occasion)s.", -days
        )
    return text % values


def chosen_gift_day(values) -> str | None:
    """Return the submitted gift day, or "" when it was only filled in from the occasion."""
    gift_day = values.get("gift_date")
    return "" if gift_day == values.get("offered_occasion") else gift_day


def parse_day(value) -> date | None:
    """Return a form value as a date, or None when it is empty or not a date."""
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value or "")
    except ValueError:
        return None
