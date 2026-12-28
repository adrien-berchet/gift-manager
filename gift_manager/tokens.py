"""Tokens of the account emails."""

from allauth.account.models import EmailAddress
from django.contrib.auth.tokens import PasswordResetTokenGenerator


class AccountPasswordResetTokenGenerator(PasswordResetTokenGenerator):
    """Password reset tokens that any change to the addresses of the account makes void.

    Same rule as the generator of allauth, which would first add the encoded ``User.email`` to
    these addresses.
    """

    def _make_hash_value(self, user, timestamp) -> str:
        emails = EmailAddress.objects.filter(user=user).values_list("email", flat=True)
        return super()._make_hash_value(user, timestamp) + "|".join(sorted(emails))
