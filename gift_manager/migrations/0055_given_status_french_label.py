from django.db import migrations
from django.db.models import Q


def use_offert_for_given_status(apps, schema_editor):
    """Name the Given status "Offert" in French, as the rest of the interface does.

    Older databases stored "Donné", so a given plan's badge read "Donné" next to the
    "Offert le …" badge of the plans whose giving day is known.
    """
    RelationStatus = apps.get_model("gift_manager", "RelationStatus")
    RelationStatus.objects.filter(Q(status="Given") | Q(status_en="Given")).update(
        status_fr="Offert"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("gift_manager", "0054_expected_recipient_groups"),
    ]

    operations = [
        migrations.RunPython(
            use_offert_for_given_status,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
