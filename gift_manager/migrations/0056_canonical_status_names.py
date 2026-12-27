from django.db import migrations
from django.db.models import Q

CANONICAL_NAMES = {
    "To buy / prepare": "Planned",
    "To give": "Purchased",
}


def use_canonical_status_names(apps, schema_editor):
    """Give the statuses of older databases the English names the code looks for.

    Quick actions, budgets and badges find a status by its English name, so they ignored these
    ones. The French labels are only displayed: they are kept. The gift plans of an older status
    go to the current one when there are both.
    """
    RelationStatus = apps.get_model("gift_manager", "RelationStatus")
    Relation = apps.get_model("gift_manager", "Relation")
    for legacy_name, canonical_name in CANONICAL_NAMES.items():
        for legacy in RelationStatus.objects.filter(
            Q(status=legacy_name) | Q(status_en=legacy_name)
        ):
            others = RelationStatus.objects.exclude(pk=legacy.pk)
            canonical = others.filter(
                Q(status=canonical_name) | Q(status_en=canonical_name)
            ).first()
            if canonical is None:
                legacy.status = legacy.status_en = canonical_name
                legacy.save()
            else:
                Relation.objects.filter(status=legacy).update(status=canonical)
                legacy.delete()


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
