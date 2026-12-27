from django.db import migrations
from django.db.models import Q

CANONICAL_NAMES = {
    "To buy / prepare": "Planned",
    "To give": "Purchased",
}


def use_canonical_status_names(apps, schema_editor):
    """Give the statuses of older databases the English names the code looks for.

    Quick actions, budgets and badges find a status by its English name, so they ignored these
    ones. The French labels are only displayed: they are kept.
    """
    RelationStatus = apps.get_model("gift_manager", "RelationStatus")
    for legacy_name, canonical_name in CANONICAL_NAMES.items():
        RelationStatus.objects.filter(Q(status=legacy_name) | Q(status_en=legacy_name)).update(
            status=canonical_name, status_en=canonical_name
        )


class Migration(migrations.Migration):
    dependencies = [
        ("gift_manager", "0055_given_status_french_label"),
    ]

    operations = [
        migrations.RunPython(
            use_canonical_status_names,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
