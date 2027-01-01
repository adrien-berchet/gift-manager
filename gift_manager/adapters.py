"""Custom allauth adapters for handling email encryption."""

from contextlib import contextmanager
from functools import partial

from allauth.account.adapter import DefaultAccountAdapter
from allauth.utils import build_absolute_uri
from django.urls import reverse

from gift_manager.email_encoding import decode_email
from gift_manager.email_encoding import encode_email
from gift_manager.email_layout import layout_context
from gift_manager.invitations import accept_invitation_with_message
from gift_manager.invitations import get_request_pending_invitation


def ensure_user_email_encoded(user) -> None:
    """Ensure Django's User.email field remains encoded after allauth sync hooks."""
    # An encoded value never contains "@", even one that the current key cannot decode
    if "@" in user.email:
        user.email = encode_email(user.email)
        user.save(update_fields=["email"])


@contextmanager
def readable_user_email(user):
    """Let allauth read the address of the user in clear, and keep it encoded in the database.

    allauth compares ``User.email`` with the addresses of the account. It takes the encoded value
    for another address, and would add it to the account as a change waiting for confirmation.
    """
    email = decode_email(user.email)
    # allauth ignores an empty address, but would add a value that cannot be decoded
    user.email = email if "@" in email else ""
    try:
        yield
    finally:
        # allauth may have saved another value
        user.refresh_from_db(fields=["email"])
        ensure_user_email_encoded(user)


class EncryptedEmailAccountAdapter(DefaultAccountAdapter):  # pylint: disable=abstract-method
    """Custom account adapter that encrypts email addresses for privacy."""

    def save_user(self, request, user, form, *, commit=True):  # pylint: disable=arguments-differ
        """Save user with encrypted email address."""
        # Get the plain email from the form
        plain_email = form.cleaned_data.get("email")

        # Call the parent save_user to set all fields
        user = super().save_user(request, user, form, commit=False)

        # Encrypt the email before saving
        if plain_email:
            user.email = encode_email(plain_email)

        if commit:
            user.save()
        return user

    def get_email_confirmation_url(self, request, emailconfirmation):
        """Carry the pending invitation, for a link opened outside the browser of the sign-up."""
        url = super().get_email_confirmation_url(request, emailconfirmation)
        invitation = get_request_pending_invitation(request)
        if invitation is None:
            return url
        return f"{url}?invitation_token={invitation.token}"

    def post_login(self, request, user, *, redirect_url, **kwargs):
        """Accept the invitation opened before the login, now that its account is known."""
        if invitation := get_request_pending_invitation(request):
            accept_invitation_with_message(request, invitation, user)
            redirect_url = redirect_url or reverse("gift_manager:profile_friends")
        return super().post_login(request, user, redirect_url=redirect_url, **kwargs)

    def send_mail(self, template_prefix, email, context):
        """Send mail using decrypted email address, with what the layout of the emails needs."""
        # Decrypt the email for sending
        decrypted_email = decode_email(email) if email else email
        layout = layout_context(partial(build_absolute_uri, self.request))
        super().send_mail(template_prefix, decrypted_email, {**layout, **context})
