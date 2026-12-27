"""Computed birthday occasions.

Birthdays are never stored as ``Event`` rows: they are derived from the optional birthday
of each ``Person`` the user can view, so the number of events does not grow with the
number of people or years. Gift plans created for a birthday point at the global
Birthday event (``Event.objects.get_birthday_event``) and use the next birthday as gift day.
"""

from datetime import date
from datetime import timedelta
from urllib.parse import urlencode

from django.db.models import Q
from django.urls import reverse

from gift_manager.models import Person
from gift_manager.models import Relation
from gift_manager.name_ordering import name_sort_key
from gift_manager.statuses import is_abandoned_status

UPCOMING_BIRTHDAYS_DAYS = 30
BIRTHDAY_FOR_PARAM = "birthday_for"


def birthday_plan_url(person: Person) -> str:
    """Return the gift plan creation URL pre-filled for a person's next birthday."""
    query = urlencode({BIRTHDAY_FOR_PARAM: person.person_id})
    return f"{reverse('gift_manager:relation_create')}?{query}"


def _covered_dates(user, people: list[Person], since: date, until: date) -> dict[int, set[date]]:
    """Return, per person pk, the dates their live plans are for.

    The occasion of a plan that uses the Birthday event, whatever day the gift is given, and the
    gift day of any plan: a gift given on the birthday covers it. Only plans the user can see
    count, and abandoned plans never cover a birthday.
    """
    window = (since, until)
    plans = (
        Relation.objects.accessible_by(user)
        .filter(person_id__in=[person.pk for person in people])
        .filter(
            Q(event__is_birthday=True, occasion_date__range=window) | Q(gift_date__range=window)
        )
        .select_related("event")
    )
    covered: dict[int, set[date]] = {}
    for plan in plans:
        if is_abandoned_status(plan.status):
            continue
        dates = covered.setdefault(plan.person_id, set())
        dates.add(plan.gift_date)
        if plan.event is not None and plan.event.is_birthday:
            dates.add(plan.occasion_date)
    return covered


def build_upcoming_birthdays(
    user, today: date, *, window_days: int = UPCOMING_BIRTHDAYS_DAYS
) -> list[dict]:
    """Return the birthdays of people the user can view within the coming window.

    Items are ordered by next occurrence (today included), then by name. Each item tells
    whether a gift plan already covers that birthday: a live (not abandoned) plan for the
    person, visible to the user, that uses the Birthday event for that birthday or is given on
    it. Plans addressed to a group the person belongs to are not counted.
    """
    horizon = today + timedelta(days=window_days)
    people = (
        Person.objects.accessible_by(user)
        .filter(birthday_day__isnull=False, birthday_month__isnull=False)
        .only(
            "person_id",
            "first_name",
            "family_name",
            "birthday_day",
            "birthday_month",
            "birthday_year",
        )
    )
    upcoming = []
    for person in people:
        occurrence = person.next_birthday(today)
        if occurrence <= horizon:
            upcoming.append((occurrence, person))
    if not upcoming:
        return []

    covered = _covered_dates(user, [person for _, person in upcoming], since=today, until=horizon)

    items = []
    for occurrence, person in sorted(
        upcoming, key=lambda entry: (entry[0], name_sort_key(entry[1].first_name), entry[1].pk)
    ):
        days_until = (occurrence - today).days
        items.append(
            {
                "person": person,
                "date": occurrence,
                "days_until": days_until,
                "is_today": days_until == 0,
                "has_plan": occurrence in covered.get(person.pk, set()),
                "create_url": birthday_plan_url(person),
            }
        )
    return items
