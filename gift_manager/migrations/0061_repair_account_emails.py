from django.db import migrations

from gift_manager.email_encoding import encode_email


def remove_encoded_addresses(apps, schema_editor):
    """Remove the addresses that hold the encoded ``User.email`` instead of an address.

    allauth stored them in lower case, so they cannot be decoded. The real address is in another
    row, or allauth adds it at the next login.
    """
    email_address_model = apps.get_model("account", "EmailAddress")
    email_address_model.objects.filter(verified=False).exclude(email__contains="@").delete()


def encode_readable_user_emails(apps, schema_editor):
    """Encode the ``User.email`` that allauth left readable during a change of address.

    An account without any stored address is left alone: it can only be found by this value until
    its next login, which stores the address and encodes the value.
    """
    user_model = apps.get_model("auth", "User")
    users = user_model.objects.filter(email__contains="@", emailaddress__isnull=False).distinct()
    for user in users:
        user.email = encode_email(user.email)
        user.save(update_fields=["email"])


class Migration(migrations.Migration):
    dependencies = [
        ("gift_manager", "0060_given_plans_gift_date"),
        ("account", "0009_emailaddress_unique_primary_email"),
    ]

    operations = [
        migrations.RunPython(remove_encoded_addresses, migrations.RunPython.noop),
        migrations.RunPython(encode_readable_user_emails, migrations.RunPython.noop),
    ]
