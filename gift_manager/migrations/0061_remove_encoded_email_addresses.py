from django.db import migrations


def remove_encoded_addresses(apps, schema_editor):
    """Remove the addresses that hold the encoded ``User.email`` instead of an address.

    allauth stored them in lower case, so they cannot be decoded. The real address is in another
    row, or allauth adds it at the next login.
    """
    email_address_model = apps.get_model("account", "EmailAddress")
    email_address_model.objects.filter(verified=False).exclude(email__contains="@").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("gift_manager", "0060_given_plans_gift_date"),
        ("account", "0009_emailaddress_unique_primary_email"),
    ]

    operations = [migrations.RunPython(remove_encoded_addresses, migrations.RunPython.noop)]
