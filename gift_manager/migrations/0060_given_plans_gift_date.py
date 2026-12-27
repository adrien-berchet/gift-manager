from django.db import migrations
from django.utils import timezone

GIVEN = 4


def set_given_days(apps, schema_editor):
    """Give each given plan the day it was given, as when a plan is marked as given.

    Its planned day, or the day of the click when it had none or was given earlier. A planned day
    to come cannot be the one it was given: without a click nor a past occasion, it is unknown.
    """
    relation_model = apps.get_model("gift_manager", "Relation")
    changed = []
    for plan in relation_model.objects.filter(status=GIVEN).order_by("pk"):
        # The click was not recorded for the oldest plans: a past occasion is the best guess left
        marked_on = timezone.localdate(plan.status_changed_at) if plan.status_changed_at else None
        latest = marked_on or timezone.localdate()
        if plan.gift_date is not None and plan.gift_date <= latest:
            continue
        given_on = marked_on
        if given_on is None and plan.occasion_date and plan.occasion_date <= latest:
            given_on = plan.occasion_date
        if given_on != plan.gift_date:
            plan.gift_date = given_on
            changed.append(plan)
    relation_model.objects.bulk_update(changed, ["gift_date"], batch_size=500)


class Migration(migrations.Migration):
    dependencies = [("gift_manager", "0059_relation_occasion_date")]

    operations = [migrations.RunPython(set_given_days, migrations.RunPython.noop)]
