from datetime import date

from dateutil.relativedelta import relativedelta
from django.db import migrations
from django.db import models
from django.utils import timezone

PURCHASED = 3
GIVEN = 4
ABANDONED = 5

PERIODS = {
    "daily": relativedelta(days=1),
    "weekly": relativedelta(weeks=1),
    "monthly": relativedelta(months=1),
    "yearly": relativedelta(years=1),
}
# A date well before every plan: a birthday has no first occurrence
FIRST_BIRTHDAY_YEAR = 1904
MAX_GIFT_LATENESS_DAYS = 30
DOUBTFUL_LEAD_DAYS = 60


class Occasions:
    """The dates a gift plan can be for: those of its event, or the birthdays of its recipient."""

    def __init__(self, first: date, period: relativedelta):
        self.first = first
        self.period = period

    def around(self, day: date) -> tuple[date | None, date]:
        """Return the last occasion before ``day`` and the first one on or after it."""
        if day <= self.first:
            return None, self.first
        average_days = (self.first + self.period * 100 - self.first).days / 100
        index = max(0, int((day - self.first).days / average_days) - 1)
        # Counted from the first date, so that the 31st stays the 31st after a shorter month
        while self.first + self.period * index < day:
            index += 1
        return self.first + self.period * (index - 1), self.first + self.period * index

    def for_gift_day(self, day: date) -> date:
        previous, following = self.around(day)
        if following == day or previous is None:
            return following
        lateness = min(MAX_GIFT_LATENESS_DAYS, (following - previous).days // 2)
        return previous if (day - previous).days <= lateness else following

    def nearest(self, day: date) -> date:
        previous, following = self.around(day)
        if previous is not None and day - previous < following - day:
            return previous
        return following


def plan_occasions(plan) -> Occasions | None:
    """Return the occasions of a plan of a repeating event or of a birthday."""
    event = plan.event
    if event.is_birthday:
        person = plan.person
        if person is None or person.birthday_day is None or person.birthday_month is None:
            return None
        first = date(FIRST_BIRTHDAY_YEAR, person.birthday_month, person.birthday_day)
        return Occasions(first, PERIODS["yearly"])
    if event.schedule_type != "recurring" or event.date is None or not event.recurrence:
        return None
    return Occasions(event.date, PERIODS[event.recurrence])


def find_occasion(plan, occasions: Occasions, today: date) -> tuple[date, bool]:
    """Return the occasion of an existing plan, and whether it is doubtful."""
    if plan.gift_date is not None:
        occasion = occasions.for_gift_day(plan.gift_date)
        return occasion, (occasion - plan.gift_date).days > DOUBTFUL_LEAD_DAYS
    if plan.status == GIVEN and plan.status_changed_at is not None:
        return occasions.nearest(timezone.localdate(plan.status_changed_at)), False
    first = occasions.around(timezone.localdate(plan.creation_date))[1]
    if plan.status in (GIVEN, ABANDONED) or first >= today:
        return first, False
    previous, following = occasions.around(today)
    # A gift that is ready was most likely given at the last occasion
    return previous if plan.status == PURCHASED else following, True


def set_occasions(apps, schema_editor):
    """Give each plan of an event with dates its occasion, and live plans without a day a day."""
    relation_model = apps.get_model("gift_manager", "Relation")
    today = timezone.localdate()
    changed = []
    doubtful = []
    plans = relation_model.objects.filter(event__isnull=False).select_related("event", "person")
    for plan in plans.order_by("pk"):
        if plan.event.schedule_type == "one_time" and not plan.event.is_birthday:
            plan.occasion_date = plan.event.date
        else:
            occasions = plan_occasions(plan)
            if occasions is None:
                continue
            try:
                plan.occasion_date, is_doubtful = find_occasion(plan, occasions, today)
            except (ValueError, OverflowError):
                # The next occasion is after the year 9999: the plan keeps its day only
                continue
            if is_doubtful:
                doubtful.append(plan)
        if plan.gift_date is None and plan.status not in (GIVEN, ABANDONED):
            plan.gift_date = plan.occasion_date
        changed.append(plan)
    relation_model.objects.bulk_update(changed, ["occasion_date", "gift_date"], batch_size=500)
    if doubtful:
        # Ids only: names are personal data and would end up in the deployment logs
        print(f"\n  {len(doubtful)} gift plan(s) whose occasion is a guess, to check:")  # noqa: T201
        for plan in doubtful:
            print(f"    /relations/{plan.relation_id}/  {plan.occasion_date}")  # noqa: T201


class Migration(migrations.Migration):
    dependencies = [("gift_manager", "0058_rename_due_date_gift_date")]

    operations = [
        migrations.AddField(
            model_name="relation",
            name="occasion_date",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.RunPython(set_occasions, migrations.RunPython.noop),
    ]
