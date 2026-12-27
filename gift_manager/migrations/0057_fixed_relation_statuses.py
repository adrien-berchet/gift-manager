import django.db.models.deletion
from django.db import migrations
from django.db import models

# Name in the removed table, French label it had, value of the new field
STATUSES = [
    ("Idea", "Idée", 1),
    ("Planned", "À acheter / préparer", 2),
    ("Purchased", "À donner", 3),
    ("Given", "Offert", 4),
    ("Abandoned", "Abandonné", 5),
]


def copy_statuses_to_field(apps, schema_editor):
    """Store the status of each gift plan as a number.

    A status without an equivalent stops the migration when plans use it: guessing one would
    change them.
    """
    RelationStatus = apps.get_model("gift_manager", "RelationStatus")
    Relation = apps.get_model("gift_manager", "Relation")
    values = {name: value for name, _, value in STATUSES}
    names = {
        status.pk: status.status_en or status.status
        for status in RelationStatus.objects.filter(pk__in=Relation.objects.values("status"))
    }

    unknown = sorted(name for name in names.values() if name not in values)
    if unknown:
        msg = (
            f"Unknown gift plan statuses: {', '.join(unknown)}. With the previous release, move "
            f"their gift plans to one of {', '.join(values)}, then run the migration again."
        )
        raise ValueError(msg)

    for pk, name in names.items():
        Relation.objects.filter(status_id=pk).update(status_value=values[name])


def copy_statuses_to_table(apps, schema_editor):
    """Create the table rows again and link the gift plans to them."""
    RelationStatus = apps.get_model("gift_manager", "RelationStatus")
    Relation = apps.get_model("gift_manager", "Relation")
    for name, french_label, value in STATUSES:
        status = RelationStatus.objects.create(status=name, status_en=name, status_fr=french_label)
        Relation.objects.filter(status_value=value).update(status=status)


class Migration(migrations.Migration):
    dependencies = [
        ("gift_manager", "0056_canonical_status_names"),
    ]

    operations = [
        migrations.AddField(
            model_name="relation",
            name="status_value",
            field=models.PositiveSmallIntegerField(
                choices=[
                    (1, "Idea"),
                    (2, "To prepare"),
                    (3, "To give"),
                    (4, "Given"),
                    (5, "Abandoned"),
                ],
                default=1,
            ),
        ),
        # Nullable so that reversing the migration can add the column back before filling it
        migrations.AlterField(
            model_name="relation",
            name="status",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                to="gift_manager.relationstatus",
            ),
        ),
        migrations.RunPython(copy_statuses_to_field, copy_statuses_to_table),
        migrations.RemoveField(model_name="relation", name="status"),
        migrations.RenameField(model_name="relation", old_name="status_value", new_name="status"),
        migrations.DeleteModel(name="RelationStatus"),
    ]
