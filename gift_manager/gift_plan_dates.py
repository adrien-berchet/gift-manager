"""What the gift plan form offers for the occasion and the gift day of an event."""

from calendar import Calendar
from dataclasses import dataclass
from dataclasses import field
from datetime import date
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from django.core.exceptions import ValidationError
from django.utils import formats
from django.utils import timezone
from django.utils.dates import WEEKDAYS_ABBR
from django.utils.translation import gettext
from django.utils.translation import ngettext

from gift_manager.gift_plan_cards import gift_plan_gift_date_display
from gift_manager.models import Event
from gift_manager.models import Person

# Value of the choice that opens the other dates of the event
OTHER_OCCASION = "other"
YEARS_PER_PAGE = 12
# Years a plan can be for: a birthday has no first or last occurrence
PLAN_YEARS = range(1900, 2100)


def occasion_choices(
    event: Event, person: Person | None, selected: date | None = None
) -> list[tuple[str, str]]:
    """Return the occasions a plan can be for, oldest first, as ISO dates with their label.

    The previous one, the next one and the one after, plus the ``selected`` one, then a choice that
    leads to all the others (see ``occasion_page``). An event with a single date, or without any
    for this person, leaves nothing to choose.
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
    choices = [(day.isoformat(), _choice_label(event, day)) for day in sorted(days - {None})]
    return [*choices, (OTHER_OCCASION, gettext("Other date…"))]


@dataclass
class OccasionCell:
    """One year, month or day of an ``OccasionPage``."""

    label: str
    # The date a plan can be for, or None when the event has none there
    day: date | None = None


@dataclass
class OccasionPage:
    """A page of the dates of an event: years, the months of a year or the days of a month."""

    kind: str
    title: str
    cells: list[OccasionCell]
    previous: date | None
    following: date | None
    weekdays: list[str] = field(default_factory=list)


def occasion_page(event: Event, person: Person | None, day: date | None) -> OccasionPage:
    """Return the page of the dates of ``event`` around ``day``."""
    if day is None or day.year not in PLAN_YEARS:
        day = timezone.localdate()
    if event.has_yearly_occasions:
        kind, step = "years", relativedelta(years=1)
        # The first page has as many past years as coming ones
        first_year = timezone.localdate().year - YEARS_PER_PAGE // 2
        start = date(day.year - (day.year - first_year) % YEARS_PER_PAGE, 1, 1)
        length = relativedelta(years=YEARS_PER_PAGE)
        title = gettext("%(first)s to %(last)s") % {
            "first": start.year,
            "last": start.year + YEARS_PER_PAGE - 1,
        }
    elif event.recurrence == "monthly":
        kind, step = "months", relativedelta(months=1)
        start = date(day.year, 1, 1)
        length = relativedelta(years=1)
        title = str(day.year)
    else:
        kind, step = "days", relativedelta(days=1)
        start = day.replace(day=1)
        length = relativedelta(months=1)
        title = formats.date_format(day, "YEAR_MONTH_FORMAT")

    end = start + length
    cells = []
    cell_start = start
    while cell_start < end:
        next_start = cell_start + step
        occasion = event.next_occasion(person, cell_start)
        if occasion is not None and occasion >= next_start:
            occasion = None
        if kind == "years":
            label = str(cell_start.year)
        elif kind == "days":
            label = str(cell_start.day)
        elif occasion:
            label = gift_plan_gift_date_display(occasion, occasion)
        else:
            label = formats.date_format(cell_start, "N")
        cells.append(OccasionCell(label, occasion))
        cell_start = next_start

    weekdays = []
    if kind == "days":
        first_weekday = (formats.get_format("FIRST_DAY_OF_WEEK") - 1) % 7
        week = Calendar(first_weekday).iterweekdays()
        weekdays = [str(WEEKDAYS_ABBR[weekday]) for weekday in week]
        blanks = (start.weekday() - first_weekday) % 7
        cells = [OccasionCell("") for _ in range(blanks)] + cells
    has_previous = event.previous_occasion(person, start) is not None
    return OccasionPage(
        kind=kind,
        title=title,
        cells=cells,
        previous=_page_start(start - length) if has_previous else None,
        following=_page_start(end),
        weekdays=weekdays,
    )


def _page_start(day: date) -> date | None:
    return day if day.year in PLAN_YEARS else None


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


def chosen_occasion(values, name: str = "occasion_date") -> str | None:
    """Return the submitted occasion.

    Without JavaScript, the choice of another date comes with a field to type it in.
    """
    occasion = values.get(name)
    return values.get(f"other_{name}") or occasion if occasion == OTHER_OCCASION else occasion


def chosen_gift_day(values) -> str | None:
    """Return the submitted gift day, or "" when it was only filled in from the occasion."""
    gift_day = values.get("gift_date")
    return "" if gift_day == values.get("offered_occasion") else gift_day


def parse_day(value) -> date | None:
    """Return a form value as a date, or None when it is empty or not a date a plan can have."""
    try:
        day = value if isinstance(value, date) else date.fromisoformat(value or "")
        validate_year(day)
    except (ValueError, ValidationError):
        return None
    return day


def validate_year(day: date) -> None:
    """Refuse the dates whose neighbouring occasions may not exist, such as in the year 9999."""
    if day.year not in PLAN_YEARS:
        raise ValidationError(
            gettext("Enter a date between %(first)s and %(last)s."),
            params={"first": PLAN_YEARS[0], "last": PLAN_YEARS[-1]},
        )
