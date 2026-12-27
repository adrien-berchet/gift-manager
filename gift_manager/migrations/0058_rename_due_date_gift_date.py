from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("gift_manager", "0057_fixed_relation_statuses")]

    operations = [
        migrations.RenameField(model_name="relation", old_name="due_date", new_name="gift_date")
    ]
