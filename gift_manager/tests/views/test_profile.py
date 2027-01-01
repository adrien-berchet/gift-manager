import re
import uuid
from datetime import timedelta
from unittest.mock import Mock
from unittest.mock import patch

import pytest
from allauth.account.models import EmailAddress
from allauth.account.signals import email_confirmed
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core import mail
from django.core.cache import cache
from django.test import Client
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from pytest_django.asserts import assertContains

from gift_manager.email_encoding import decode_email
from gift_manager.email_encoding import encode_email
from gift_manager.invitations import INVITATION_TOKEN_SESSION_KEY
from gift_manager.models import Gift
from gift_manager.models import Invitation
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import Profile
from gift_manager.permissions import create_or_update_permission
from gift_manager.permissions import get_permission
from gift_manager.services import PermissionService
from gift_manager.views import ProfileDetailView


@pytest.mark.django_db
class TestProfileDetailView:
    """Tests for ProfileDetailView."""

    def test_get_object(self, user):
        """Test that get_object returns the profile of the current user."""
        # Arrange
        view = ProfileDetailView()
        view.request = Mock()
        view.request.user = user

        # Act
        profile = view.get_object()

        # Assert
        assert profile == user.profile

    @override_settings(USE_I18N=False)
    def test_profile_detail_view(self, user):
        """Test the complete ProfileDetailView."""
        # Arrange
        client = Client()
        client.force_login(user)
        url = reverse("gift_manager:profile_detail")

        # Act
        response = client.get(url)

        # Assert
        assert response.status_code == 200
        assert "gift_manager/profile/tastes.html" in [t.name for t in response.templates]
        assert response.context["profile"] == user.profile


@pytest.mark.django_db
class TestSendInvitationView:
    """Tests for SendInvitationView."""

    @pytest.fixture(autouse=True)
    def setup_user(self, user):
        """Create a test user and authenticate the client."""
        self.user = user
        self.client = Client()
        self.client.force_login(self.user)
        cache.delete(f"gift_manager:invitation-send:{self.user.pk}")

    @override_settings(USE_I18N=False)
    def test_get(self):
        """Test that GET request renders send_invitation.html template."""
        # Arrange
        url = reverse("gift_manager:send_invitation")

        # Act
        response = self.client.get(url)

        # Assert
        assert response.status_code == 200
        assert "gift_manager/send_invitation.html" in [t.name for t in response.templates]

    @override_settings(USE_I18N=False)
    @patch("gift_manager.views.profile.send_mail")
    def test_post(self, mock_send_mail):
        """Test that POST request creates invitation, sends email and redirects."""
        # Arrange
        url = reverse("gift_manager:send_invitation")
        data = {"recipient_email": "recipient@example.com"}

        # Act
        response = self.client.post(url, data)

        # Assert
        # Check redirection
        assert response.status_code == 302
        assert response.url == reverse("gift_manager:send_invitation")

        # Verify invitation was created (email is stored encrypted)
        invitation = Invitation.objects.get(sender=self.user)
        assert invitation.email == "recipient@example.com"  # Use decoded property
        assert invitation.token is not None

        # Verify email was sent
        mock_send_mail.assert_called_once()
        assert mock_send_mail.called

        # Check email parameters in the call
        call_args = mock_send_mail.call_args_list[0].kwargs
        sender = self.user.username
        link = reverse("gift_manager:accept_invitation", args=[invitation.token])
        assert call_args["subject"] == f"{sender} invites you to Gift Manager"
        for body in (call_args["message"], call_args["html_message"]):
            assert f"{sender} invites you to be their friend" in body
            assert link in body
            assert "The link works until" in body
        assert 'src="http://testserver/static' in call_args["html_message"]
        assert "recipient@example.com" in call_args["recipient_list"]

    @override_settings(USE_I18N=False)
    @patch("gift_manager.views.profile.send_mail")
    def test_post_rejects_duplicate_pending_invitation(self, mock_send_mail):
        """A second invitation to the same address, whatever its case, is refused."""
        url = reverse("gift_manager:send_invitation")

        first_response = self.client.post(url, {"recipient_email": "Recipient@Example.COM"})
        second_response = self.client.post(url, {"recipient_email": "recipient@example.com"})

        assert first_response.status_code == 302
        assert second_response.status_code == 400
        assert "already pending" in second_response.content.decode()
        invitations = Invitation.objects.filter(sender=self.user)
        assert invitations.count() == 1
        assert invitations.get().email == "recipient@example.com"
        mock_send_mail.assert_called_once()

    @override_settings(USE_I18N=False, INVITATION_SEND_LIMIT=1)
    @patch("gift_manager.views.profile.send_mail")
    def test_duplicate_pending_invitation_does_not_use_rate_limit_quota(self, mock_send_mail):
        """A refused duplicate must not count against the send limit."""
        url = reverse("gift_manager:send_invitation")
        self.client.post(url, {"recipient_email": "first@example.com"})
        cache.delete(f"gift_manager:invitation-send:{self.user.pk}")

        duplicate = self.client.post(url, {"recipient_email": "first@example.com"})
        other = self.client.post(url, {"recipient_email": "second@example.com"})

        assert duplicate.status_code == 400
        assert other.status_code == 302

    @override_settings(USE_I18N=False, INVITATION_EXPIRY_DAYS=7)
    @patch("gift_manager.views.profile.send_mail")
    def test_expired_pending_invitation_does_not_block_new_one(self, mock_send_mail):
        """An expired invitation is not pending, so a new one can be sent."""
        expired = Invitation.objects.create(
            sender=self.user, recipient_email=encode_email("again@example.com")
        )
        Invitation.objects.filter(pk=expired.pk).update(
            created_at=timezone.now() - timedelta(days=30)
        )

        response = self.client.post(
            reverse("gift_manager:send_invitation"), {"recipient_email": "again@example.com"}
        )

        assert response.status_code == 302
        assert Invitation.objects.filter(sender=self.user).count() == 2
        mock_send_mail.assert_called_once()

    @override_settings(USE_I18N=False)
    @patch("gift_manager.views.profile.send_mail")
    def test_post_rejects_self_invitation(self, mock_send_mail):
        """Users cannot create invitation tokens for their own account email."""
        self.user.email = encode_email("sender@example.com")
        self.user.save(update_fields=["email"])
        url = reverse("gift_manager:send_invitation")

        response = self.client.post(url, {"recipient_email": "sender@example.com"})

        assert response.status_code == 400
        assert "You cannot send an invitation to yourself." in response.content.decode()
        assert Invitation.objects.filter(sender=self.user).count() == 0
        mock_send_mail.assert_not_called()

    @override_settings(USE_I18N=False)
    @patch("gift_manager.views.profile.send_mail")
    def test_post_rejects_existing_friend_invitation(self, mock_send_mail):
        """Users cannot create invitation tokens for an existing friend."""
        friend = User.objects.create_user(
            username="friend_user",
            email=encode_email("friend@example.com"),
            password="testpass123",
        )
        self.user.profile.friends.add(friend.profile)
        friend.profile.friends.add(self.user.profile)
        url = reverse("gift_manager:send_invitation")

        response = self.client.post(url, {"recipient_email": "friend@example.com"})

        assert response.status_code == 400
        assert "You are already friends with this user." in response.content.decode()
        assert Invitation.objects.filter(sender=self.user).count() == 0
        mock_send_mail.assert_not_called()

    @override_settings(USE_I18N=False)
    def test_post_invalid_email_shows_field_error(self):
        """An invalid address re-renders the form with an inline error."""
        response = self.client.post(
            reverse("gift_manager:send_invitation"), {"recipient_email": "not-an-email"}
        )

        assert response.status_code == 400
        assert response.context["form"].errors["recipient_email"] == [
            "Enter a valid email address."
        ]
        assert Invitation.objects.filter(sender=self.user).count() == 0

    @override_settings(USE_I18N=False)
    @patch("gift_manager.views.profile.send_mail")
    def test_post_lists_pending_invitation_without_success_message(self, mock_send_mail):
        """After sending, the pending list shows the invitation, so no toast repeats it."""
        url = reverse("gift_manager:send_invitation")

        response = self.client.post(url, {"recipient_email": "new@example.com"}, follow=True)

        content = response.content.decode()
        assert "Invitation sent to new@example.com." not in content
        assert "Pending invitations" in content
        assert [i.email for i in response.context["pending_invitations"]] == ["new@example.com"]

    @override_settings(USE_I18N=False, INVITATION_EXPIRY_DAYS=7)
    def test_pending_list_excludes_expired_accepted_and_other_senders(self):
        """Only the sender's unaccepted, unexpired invitations are listed."""
        other = User.objects.create_user(username="other", password="x", email="o@example.com")
        active = Invitation.objects.create(
            sender=self.user, recipient_email=encode_email("a@example.com")
        )
        expired = Invitation.objects.create(
            sender=self.user, recipient_email=encode_email("b@example.com")
        )
        Invitation.objects.filter(pk=expired.pk).update(
            created_at=timezone.now() - timedelta(days=30)
        )
        Invitation.objects.create(
            sender=self.user, recipient_email=encode_email("c@example.com"), accepted=True
        )
        Invitation.objects.create(sender=other, recipient_email=encode_email("d@example.com"))

        response = self.client.get(reverse("gift_manager:send_invitation"))

        assert list(response.context["pending_invitations"]) == [active]

    @override_settings(USE_I18N=False, INVITATION_SEND_LIMIT=1)
    @patch("gift_manager.views.profile.send_mail")
    def test_post_throttles_repeated_invitation_sends(self, mock_send_mail):
        """The invitation endpoint limits repeated email sends per sender."""
        url = reverse("gift_manager:send_invitation")

        first_response = self.client.post(url, {"recipient_email": "first@example.com"})
        second_response = self.client.post(url, {"recipient_email": "second@example.com"})

        assert first_response.status_code == 302
        assert second_response.status_code == 429
        assert Invitation.objects.filter(sender=self.user).count() == 1
        mock_send_mail.assert_called_once()


@pytest.mark.django_db
class TestAcceptInvitationView:
    """Tests for AcceptInvitationView with a real database."""

    @pytest.fixture(autouse=True)
    def setup_invitation(self):
        """Prepares the test environment with users and invitation."""
        # Create a sender user (email stored encrypted)
        self.sender = User.objects.create_user(
            username="sender_user",
            email=encode_email("sender@example.com"),
            password="testpass123",
        )
        # Create a recipient user (email stored encrypted)
        self.recipient = User.objects.create_user(
            username="recipient_user",
            email=encode_email("recipient@example.com"),
            password="testpass123",
        )
        # Create an invitation with a valid UUID token (email stored encrypted)
        self.token = str(uuid.uuid4())
        self.invitation = Invitation.objects.create(
            sender=self.sender,
            recipient_email=encode_email("recipient@example.com"),
            token=self.token,
            accepted=False,
        )
        self.client = Client()

    @override_settings(USE_I18N=False)
    def test_accept_invitation_authenticated(self):
        """Test accepting an invitation by an authenticated user."""
        # Authenticate the user
        self.client.login(username="recipient_user", password="testpass123")

        # URL to accept the invitation
        url = reverse("gift_manager:accept_invitation", kwargs={"token": self.token})

        # Perform the GET request
        response = self.client.get(url)

        # Verify that the redirection works
        assert response.status_code == 302
        assert reverse("gift_manager:profile_friends") in response.url

        # Verify that the invitation has been marked as accepted
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is True
        assert self.invitation.accepted_at is not None

        # Verify that the profiles are linked as friends
        recipient_profile = Profile.objects.get(user=self.recipient)
        sender_profile = Profile.objects.get(user=self.sender)
        assert sender_profile in recipient_profile.friends.all()
        assert recipient_profile in sender_profile.friends.all()

    @override_settings(USE_I18N=False)
    def test_accept_invitation_authenticated_must_match_invited_email(self):
        """A forwarded invitation token cannot be accepted by another account."""
        attacker = User.objects.create_user(
            username="attacker_user",
            email=encode_email("attacker@example.com"),
            password="testpass123",
        )
        self.client.login(username="attacker_user", password="testpass123")
        url = reverse("gift_manager:accept_invitation", kwargs={"token": self.token})

        response = self.client.get(url)

        assert response.status_code == 302
        assert reverse("gift_manager:profile_friends") in response.url
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is False
        assert self.invitation.accepted_at is None
        attacker_profile = Profile.objects.get(user=attacker)
        sender_profile = Profile.objects.get(user=self.sender)
        assert sender_profile not in attacker_profile.friends.all()
        assert attacker_profile not in sender_profile.friends.all()

    @override_settings(USE_I18N=False)
    def test_accept_invitation_rejects_unverified_allauth_email(self):
        """An unverified secondary email does not prove control of the invited address."""
        attacker = User.objects.create_user(
            username="attacker_user",
            email=encode_email("attacker@example.com"),
            password="testpass123",
        )
        EmailAddress.objects.create(
            user=attacker,
            email="recipient@example.com",
            primary=False,
            verified=False,
        )
        self.client.login(username="attacker_user", password="testpass123")
        url = reverse("gift_manager:accept_invitation", kwargs={"token": self.token})

        response = self.client.get(url)

        assert response.status_code == 302
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is False
        assert self.invitation.accepted_at is None
        attacker_profile = Profile.objects.get(user=attacker)
        sender_profile = Profile.objects.get(user=self.sender)
        assert sender_profile not in attacker_profile.friends.all()

    @override_settings(USE_I18N=False)
    def test_accept_invitation_authenticated_matches_allauth_email(self):
        """Invitation acceptance can match an allauth account email for the user."""
        self.recipient.email = encode_email("different@example.com")
        self.recipient.save(update_fields=["email"])
        EmailAddress.objects.create(
            user=self.recipient,
            email="recipient@example.com",
            primary=True,
            verified=True,
        )
        self.client.login(username="recipient_user", password="testpass123")
        url = reverse("gift_manager:accept_invitation", kwargs={"token": self.token})

        response = self.client.get(url, follow=True)

        assert response.redirect_chain[-1][0] == reverse("gift_manager:profile_friends")
        assertContains(response, "You are now friends with sender_user.")
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is True
        recipient_profile = Profile.objects.get(user=self.recipient)
        sender_profile = Profile.objects.get(user=self.sender)
        assert sender_profile in recipient_profile.friends.all()

    @override_settings(USE_I18N=False)
    def test_accept_invitation_unauthenticated(self):
        """Test accepting an invitation by an unauthenticated user."""
        # URL to accept the invitation without being logged in
        url = reverse("gift_manager:accept_invitation", kwargs={"token": self.token})

        # Perform the GET request
        response = self.client.get(url)

        # Verify that the user is redirected to the signup page
        assert response.status_code == 302
        assert "accounts/signup" in response.url
        assert f"invitation_token={self.token}" in response.url
        assert self.client.session[INVITATION_TOKEN_SESSION_KEY] == self.token

        # Verify that the invitation has not been accepted
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is False
        assert self.invitation.accepted_at is None

    def _open_invitation_then_log_in(self, account_email, **login_data):
        """Open the invitation logged out, then log in to an account with this address."""
        EmailAddress.objects.create(
            user=self.recipient, email=account_email, primary=True, verified=True
        )
        self.recipient.email = encode_email(account_email)
        self.recipient.save(update_fields=["email"])
        self.client.get(reverse("gift_manager:accept_invitation", args=[self.token]))
        return self.client.post(
            reverse("account_login"),
            {"login": "recipient_user", "password": "testpass123", **login_data},
            follow=True,
        )

    def test_login_accepts_the_invitation_opened_before(self):
        response = self._open_invitation_then_log_in("recipient@example.com")

        assert response.redirect_chain[-1][0] == reverse("gift_manager:profile_friends")
        assertContains(response, "sender_user")
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is True
        assert self.recipient.profile.friends.get() == self.sender.profile

    def test_login_for_a_page_accepts_the_invitation_and_opens_this_page(self):
        page = reverse("gift_manager:gifts")

        response = self._open_invitation_then_log_in("recipient@example.com", next=page)

        assert response.redirect_chain == [(page, 302)]
        assertContains(response, "You are now friends with sender_user.")
        assert self.recipient.profile.friends.get() == self.sender.profile

    def test_login_after_a_reactivation_accepts_the_invitation(self):
        self.recipient.profile.self_deactivated_at = timezone.now()
        self.recipient.profile.save()
        self.recipient.is_active = False
        self.recipient.save()
        response = self._open_invitation_then_log_in("recipient@example.com")
        assert response.redirect_chain[-1][0] == reverse("reactivate_account")

        login_page = self.client.post(reverse("reactivate_account"), follow=True)
        response = self.client.post(
            login_page.redirect_chain[-1][0],
            {"login": "recipient_user", "password": "testpass123"},
            follow=True,
        )

        assert response.redirect_chain[-1][0] == reverse("gift_manager:profile_detail")
        assertContains(response, "You are now friends with sender_user.")
        assert self.recipient.profile.friends.get() == self.sender.profile

    def test_login_for_a_page_with_another_address_opens_this_page_and_explains(self):
        page = reverse("gift_manager:gifts")

        response = self._open_invitation_then_log_in("different@example.com", next=page)

        assert response.redirect_chain == [(page, 302)]
        assertContains(
            response, "This invitation can only be accepted by the invited email address."
        )
        assert not self.recipient.profile.friends.exists()

    def test_login_with_another_address_explains_why_the_invitation_is_not_accepted(self):
        response = self._open_invitation_then_log_in("different@example.com")

        assertContains(
            response, "This invitation can only be accepted by the invited email address."
        )
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is False
        assert not self.recipient.profile.friends.exists()

    @pytest.mark.parametrize("url_name", ["account_login", "account_signup"])
    def test_entrance_pages_open_the_home_page_once_logged_in(self, url_name):
        """The error of a pending invitation is shown by the login only."""
        self._open_invitation_then_log_in("different@example.com")

        response = self.client.get(reverse(url_name), follow=True)

        assert response.redirect_chain[-1][0] == reverse("gift_manager:home")

    @pytest.mark.parametrize(
        ("confirmed_email", "accepted"),
        [("recipient@example.com", True), ("unrelated@example.com", False)],
    )
    def test_confirming_an_address_after_the_login_opens_the_home_page(
        self, confirmed_email, accepted
    ):
        self._open_invitation_then_log_in("different@example.com")
        self.client.post(reverse("account_email"), {"action_add": "", "email": confirmed_email})
        link = re.search(r"/accounts/confirm-email/\S+", mail.outbox[-1].body)[0]

        response = self.client.post(link, follow=True)

        assert EmailAddress.objects.get(email=confirmed_email).verified is True
        assert response.redirect_chain[-1][0] == reverse("gift_manager:home")
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is accepted


@pytest.mark.django_db
class TestInvitationBoundSignupView:
    """Tests for accepting invitations through signup and email verification."""

    @pytest.fixture(autouse=True)
    def setup_invitation(self):
        self.sender = User.objects.create_user(
            username="sender_user",
            email=encode_email("sender@example.com"),
            password="testpass123",
        )
        self.token = str(uuid.uuid4())
        self.invitation = Invitation.objects.create(
            sender=self.sender,
            recipient_email=encode_email("recipient@example.com"),
            token=self.token,
            accepted=False,
        )
        self.client = Client()

    @override_settings(USE_I18N=False)
    def test_signup_with_invitation_requires_invited_email(self):
        """A pending invitation cannot be claimed by signing up with another email."""
        accept_url = reverse("gift_manager:accept_invitation", kwargs={"token": self.token})
        self.client.get(accept_url)

        response = self.client.post(
            reverse("account_signup"),
            {
                "username": "wrong_recipient",
                "email": "wrong@example.com",
                "password1": "StrongPassword123!",
            },
        )

        assert response.status_code == 200
        assert b"Use the email address this invitation was sent to." in response.content
        assert User.objects.filter(username="wrong_recipient").exists() is False
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is False
        assert self.client.session[INVITATION_TOKEN_SESSION_KEY] == self.token

    @override_settings(USE_I18N=False)
    def test_signup_with_invitation_accepts_after_email_confirmation(self):
        """The invite is accepted only after allauth verifies the matching email."""
        accept_url = reverse("gift_manager:accept_invitation", kwargs={"token": self.token})
        self.client.get(accept_url)

        response = self.client.post(
            reverse("account_signup"),
            {
                "username": "recipient_signup",
                "email": "recipient@example.com",
                "password1": "StrongPassword123!",
            },
        )

        assert response.status_code == 302
        user = User.objects.get(username="recipient_signup")
        email_address = EmailAddress.objects.get(user=user, email="recipient@example.com")
        assert email_address.verified is False
        assert user.email != "recipient@example.com"
        assert decode_email(user.email) == "recipient@example.com"
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is False
        assert self.client.session[INVITATION_TOKEN_SESSION_KEY] == self.token

        email_address.verified = True
        email_address.save(update_fields=["verified"])
        request = Mock(GET={}, POST={}, session=self.client.session)
        email_confirmed.send(sender=EmailAddress, request=request, email_address=email_address)

        self.invitation.refresh_from_db()
        assert self.invitation.accepted is True
        assert self.invitation.accepted_at is not None
        recipient_profile = Profile.objects.get(user=user)
        sender_profile = Profile.objects.get(user=self.sender)
        assert sender_profile in recipient_profile.friends.all()
        assert recipient_profile in sender_profile.friends.all()
        assert INVITATION_TOKEN_SESSION_KEY not in request.session
        user.refresh_from_db()
        assert user.email != "recipient@example.com"
        assert decode_email(user.email) == "recipient@example.com"


@pytest.mark.django_db
class TestAcceptInvitationViewExpiration:
    """Tests for AcceptInvitationView expiration handling."""

    @pytest.fixture(autouse=True)
    def setup_invitation(self):
        """Prepares the test environment with users and invitation."""
        # Create a sender user (email stored encrypted)
        self.sender = User.objects.create_user(
            username="sender_user",
            email=encode_email("sender@example.com"),
            password="testpass123",
        )
        # Create a recipient user (email stored encrypted)
        self.recipient = User.objects.create_user(
            username="recipient_user",
            email=encode_email("recipient@example.com"),
            password="testpass123",
        )
        # Create an invitation with a valid UUID token (email stored encrypted)
        self.token = str(uuid.uuid4())
        self.invitation = Invitation.objects.create(
            sender=self.sender,
            recipient_email=encode_email("recipient@example.com"),
            token=self.token,
            accepted=False,
        )
        self.client = Client()

    @override_settings(USE_I18N=False, INVITATION_EXPIRY_DAYS=7)
    def test_accept_invitation_expired_authenticated(self):
        """Test accepting an expired invitation by an authenticated user."""
        # Make the invitation expired by modifying its creation date
        self.invitation.created_at = timezone.now() - timedelta(days=8)
        self.invitation.save()

        # Authenticate the user
        self.client.login(username="recipient_user", password="testpass123")

        # URL to accept the invitation
        url = reverse("gift_manager:accept_invitation", kwargs={"token": self.token})

        # Perform the GET request
        response = self.client.get(url)

        # Verify that the user is redirected to the invitation expired page
        assert response.status_code == 302
        assert reverse("gift_manager:invitation_expired") in response.url

        # Verify that the invitation has not been accepted
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is False
        assert self.invitation.accepted_at is None

    @override_settings(USE_I18N=False, INVITATION_EXPIRY_DAYS=7)
    def test_accept_invitation_expired_unauthenticated(self):
        """Test accepting an expired invitation by an unauthenticated user."""
        # Make the invitation expired by modifying its creation date
        self.invitation.created_at = timezone.now() - timedelta(days=8)
        self.invitation.save()

        # URL to accept the invitation without being logged in
        url = reverse("gift_manager:accept_invitation", kwargs={"token": self.token})

        # Perform the GET request
        response = self.client.get(url)

        # Verify that the user is redirected to the invitation expired page
        assert response.status_code == 302
        assert reverse("gift_manager:invitation_expired") in response.url

        # Verify that the invitation has not been accepted
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is False
        assert self.invitation.accepted_at is None

    @override_settings(USE_I18N=False, INVITATION_EXPIRY_DAYS=None)
    def test_accept_invitation_no_expiry_setting(self):
        """Test accepting an invitation when no expiry setting is configured."""
        # Make the invitation old but should not expire if no setting
        self.invitation.created_at = timezone.now() - timedelta(days=365)
        self.invitation.save()

        # Authenticate the user
        self.client.login(username="recipient_user", password="testpass123")

        # URL to accept the invitation
        url = reverse("gift_manager:accept_invitation", kwargs={"token": self.token})

        # Perform the GET request
        response = self.client.get(url)

        # Verify that the invitation is accepted (no expiration without setting)
        assert response.status_code == 302
        assert reverse("gift_manager:profile_friends") in response.url

        # Verify that the invitation has been accepted
        self.invitation.refresh_from_db()
        assert self.invitation.accepted is True
        assert self.invitation.accepted_at is not None


@pytest.mark.django_db
class TestInvitationExpiredView:
    """Tests for InvitationExpiredView."""

    @override_settings(USE_I18N=False)
    def test_get_invitation_expired_page(self):
        """Test that GET request renders the invitation expired template."""
        # Arrange
        url = reverse("gift_manager:invitation_expired")
        client = Client()

        # Act
        response = client.get(url)

        # Assert
        assert response.status_code == 200
        assert "gift_manager/invitation_expired.html" in [t.name for t in response.templates]


@pytest.mark.django_db
class TestUpdateAppPreferencesView:
    """Tests for UpdateAppPreferencesView."""

    @pytest.fixture(autouse=True)
    def setup_user(self, user):
        """Create a test user and authenticate the client."""
        self.user = user
        self.client = Client()
        self.client.force_login(self.user)

    @override_settings(USE_I18N=False)
    def test_update_desktop_to_card(self):
        """Test updating desktop view preference to card."""
        # Arrange
        url = reverse("gift_manager:update_app_preferences")
        data = {"currency": "EUR", "default_view_desktop": "card", "default_view_mobile": "card"}

        # Act
        response = self.client.post(url, data)

        # Assert
        assert response.status_code == 302
        assert reverse("gift_manager:profile_preferences") in response.url

        # Verify the preference was saved
        self.user.profile.refresh_from_db()
        assert self.user.profile.default_view_desktop == "card"
        assert self.user.profile.default_view_mobile == "card"

    @override_settings(USE_I18N=False)
    def test_update_mobile_to_list(self):
        """Test updating mobile view preference to list."""
        # Arrange
        url = reverse("gift_manager:update_app_preferences")
        data = {"currency": "EUR", "default_view_desktop": "list", "default_view_mobile": "list"}

        # Act
        response = self.client.post(url, data)

        # Assert
        assert response.status_code == 302

        # Verify the preference was saved
        self.user.profile.refresh_from_db()
        assert self.user.profile.default_view_desktop == "list"
        assert self.user.profile.default_view_mobile == "list"

    @override_settings(USE_I18N=False)
    def test_invalid_values_are_refused(self):
        """Test that invalid view preference values are refused."""
        # Arrange
        # First set valid values
        self.user.profile.default_view_desktop = "list"
        self.user.profile.default_view_mobile = "card"
        self.user.profile.save()

        url = reverse("gift_manager:update_app_preferences")
        data = {
            "currency": "EUR",
            "default_view_desktop": "invalid",
            "default_view_mobile": "also_invalid",
        }

        # Act
        response = self.client.post(url, data)

        # Assert
        assert response.status_code == 302

        # Verify the invalid values were refused (preferences remain unchanged)
        self.user.profile.refresh_from_db()
        assert self.user.profile.default_view_desktop == "list"
        assert self.user.profile.default_view_mobile == "card"

    def test_ai_consent_follows_the_switch(self):
        """An unticked switch is not sent, and withdraws the consent."""
        url = reverse("gift_manager:update_app_preferences")
        data = {"currency": "EUR", "default_view_desktop": "list", "default_view_mobile": "card"}

        self.client.post(url, {**data, "ai_share_person_notes": "on"})
        self.user.profile.refresh_from_db()
        assert self.user.profile.ai_share_person_notes is True

        self.client.post(url, data)
        self.user.profile.refresh_from_db()
        assert self.user.profile.ai_share_person_notes is False

    @override_settings(USE_I18N=False)
    def test_unauthenticated_user_redirected(self):
        """Test that unauthenticated users are redirected to login."""
        # Arrange
        client = Client()  # New client without authentication
        url = reverse("gift_manager:update_app_preferences")
        data = {"currency": "EUR", "default_view_desktop": "card", "default_view_mobile": "list"}

        # Act
        response = client.post(url, data)

        # Assert
        assert response.status_code == 302
        assert "login" in response.url


@pytest.mark.django_db
class TestViewPreferencesInTemplates:
    """Tests for view preferences being passed to templates."""

    @pytest.fixture(autouse=True)
    def setup_user(self, user):
        """Create a test user and authenticate the client."""
        self.user = user
        self.client = Client()
        self.client.force_login(self.user)

    @override_settings(USE_I18N=False)
    def test_preferences_in_gift_list_page(self):
        """Test that view preferences are included in the gift list page."""
        # Arrange
        self.user.profile.default_view_desktop = "card"
        self.user.profile.default_view_mobile = "list"
        self.user.profile.save()

        url = reverse("gift_manager:gifts")

        # Act
        response = self.client.get(url)

        # Assert
        assert response.status_code == 200
        content = response.content.decode("utf-8")
        assert "window.userViewPreferences" in content
        assert "desktop: 'card'" in content
        assert "mobile: 'list'" in content

    @override_settings(USE_I18N=False)
    def test_preferences_in_person_list_page(self):
        """Test that view preferences are included in the person list page."""
        # Arrange
        self.user.profile.default_view_desktop = "list"
        self.user.profile.default_view_mobile = "card"
        self.user.profile.save()

        url = reverse("gift_manager:persons")

        # Act
        response = self.client.get(url)

        # Assert
        assert response.status_code == 200
        content = response.content.decode("utf-8")
        assert "window.userViewPreferences" in content
        assert "desktop: 'list'" in content
        assert "mobile: 'card'" in content

    @override_settings(USE_I18N=False)
    def test_preferences_default_values(self):
        """Test that default view preferences are used when not explicitly set."""
        # Arrange - use default profile values (list for desktop, card for mobile)
        url = reverse("gift_manager:gifts")

        # Act
        response = self.client.get(url)

        # Assert
        assert response.status_code == 200
        content = response.content.decode("utf-8")
        assert "window.userViewPreferences" in content
        # Default values from Profile model
        assert "desktop: 'list'" in content
        assert "mobile: 'card'" in content


@pytest.mark.django_db
class TestRemoveFriendView:
    """Tests for RemoveFriendView."""

    @pytest.fixture
    def setup_users(self, user, userpassword, user_email):
        """Creates two user friends to test friend removal."""
        # Create two users
        self.user1 = user
        self.user2 = User.objects.create_user(
            username="user2", email=user_email, password=userpassword
        )

        # Create associated profiles
        self.profile1 = self.user1.profile
        self.profile2 = self.user2.profile

        # Add user2 as a friend of user1
        self.profile1.friends.add(self.profile2)
        self.profile2.friends.add(self.profile1)

        self.client = Client()

    @override_settings(USE_I18N=False)
    def test_post_remove_friend(self, setup_users):
        """Test that post method correctly removes a friend."""
        # Authenticate the user
        self.client.force_login(self.user1)

        # URL to remove a friend
        url = reverse("gift_manager:remove_friend", kwargs={"friend_id": self.profile2.pk})

        # Perform the POST request
        response = self.client.post(url)

        # Verify that redirection works
        assert response.status_code == 302
        assert reverse("gift_manager:profile_friends") in response.url

        flashed = [str(m) for m in get_messages(response.wsgi_request)]
        assert any("was removed from your friends" in m for m in flashed)

        # Verify that the friend has been removed from both sides
        self.profile1.refresh_from_db()
        self.profile2.refresh_from_db()

        assert self.profile2 not in self.profile1.friends.all()
        assert self.profile1 not in self.profile2.friends.all()

    @override_settings(USE_I18N=False)
    def test_post_remove_friend_removes_former_friend_from_requester_owned_objects(
        self, setup_users
    ):
        """Test removing a friend drops their non-owner access to requester-owned objects."""
        self.client.force_login(self.user1)
        gift = Gift.objects.create(name="Requester owned")
        create_or_update_permission(self.user1, gift, permission_level=PermissionLevel.OWNER)
        create_or_update_permission(self.user2, gift, permission_level=PermissionLevel.VIEWER)

        url = reverse("gift_manager:remove_friend", kwargs={"friend_id": self.profile2.pk})
        response = self.client.post(url)

        assert response.status_code == 302
        assert get_permission(gift, self.user1) == PermissionLevel.OWNER
        assert get_permission(gift, self.user2) == PermissionLevel.NONE

    @override_settings(USE_I18N=False)
    def test_post_remove_friend_preserves_former_friend_owner_permission(self, setup_users):
        """Test removing a friend never revokes ownership from the former friend."""
        self.client.force_login(self.user1)
        gift = Gift.objects.create(name="Friend owned")
        create_or_update_permission(self.user2, gift, permission_level=PermissionLevel.OWNER)
        create_or_update_permission(self.user1, gift, permission_level=PermissionLevel.VIEWER)

        url = reverse("gift_manager:remove_friend", kwargs={"friend_id": self.profile2.pk})
        response = self.client.post(url)

        assert response.status_code == 302
        assert get_permission(gift, self.user2) == PermissionLevel.OWNER
        assert get_permission(gift, self.user1) == PermissionLevel.NONE

    @override_settings(USE_I18N=False)
    def test_post_remove_friend_revokes_requester_access_to_friend_linked_person(self, setup_users):
        """Test cleanup handles former friend ownership and drops requester access."""
        self.client.force_login(self.user1)
        person = Person.objects.create(
            first_name="Friend",
            family_name="Linked",
            account=self.user2,
        )
        create_or_update_permission(self.user2, person, permission_level=PermissionLevel.OWNER)
        create_or_update_permission(self.user1, person, permission_level=PermissionLevel.VIEWER)

        url = reverse("gift_manager:remove_friend", kwargs={"friend_id": self.profile2.pk})
        response = self.client.post(url)

        assert response.status_code == 302
        person.refresh_from_db()
        assert person.account == self.user2
        assert (
            PermissionService.get_effective_permission(person, self.user2) == PermissionLevel.OWNER
        )
        assert get_permission(person, self.user1) == PermissionLevel.NONE

    @override_settings(USE_I18N=False)
    def test_post_remove_friend_revokes_friend_access_to_requester_linked_person(self, setup_users):
        """Test cleanup preserves requester account ownership and drops friend access."""
        self.client.force_login(self.user1)
        person = Person.objects.create(
            first_name="Requester",
            family_name="Linked",
            account=self.user1,
        )
        create_or_update_permission(self.user1, person, permission_level=PermissionLevel.OWNER)
        create_or_update_permission(self.user2, person, permission_level=PermissionLevel.VIEWER)

        url = reverse("gift_manager:remove_friend", kwargs={"friend_id": self.profile2.pk})
        response = self.client.post(url)

        assert response.status_code == 302
        person.refresh_from_db()
        assert person.account == self.user1
        assert (
            PermissionService.get_effective_permission(person, self.user1) == PermissionLevel.OWNER
        )
        assert get_permission(person, self.user2) == PermissionLevel.NONE

    @override_settings(USE_I18N=False)
    def test_post_remove_friend_preserves_mutual_owner_permissions(self, setup_users):
        """Test cleanup never deletes direct owner rows when both users are owners."""
        self.client.force_login(self.user1)
        gift = Gift.objects.create(name="Co-owned")
        create_or_update_permission(self.user1, gift, permission_level=PermissionLevel.OWNER)
        create_or_update_permission(self.user2, gift, permission_level=PermissionLevel.OWNER)

        url = reverse("gift_manager:remove_friend", kwargs={"friend_id": self.profile2.pk})
        response = self.client.post(url)

        assert response.status_code == 302
        assert get_permission(gift, self.user1) == PermissionLevel.OWNER
        assert get_permission(gift, self.user2) == PermissionLevel.OWNER

    @override_settings(USE_I18N=False)
    def test_post_remove_friend_preserves_third_party_shared_objects(self, setup_users):
        """Test friend removal does not revoke access on third-party-owned objects."""
        self.client.force_login(self.user1)
        owner = User.objects.create_user(username="owner", email="owner@example.com")
        gift = Gift.objects.create(name="Third party owned")
        create_or_update_permission(owner, gift, permission_level=PermissionLevel.OWNER)
        create_or_update_permission(self.user1, gift, permission_level=PermissionLevel.VIEWER)
        create_or_update_permission(self.user2, gift, permission_level=PermissionLevel.VIEWER)

        url = reverse("gift_manager:remove_friend", kwargs={"friend_id": self.profile2.pk})
        response = self.client.post(url)

        assert response.status_code == 302
        assert get_permission(gift, owner) == PermissionLevel.OWNER
        assert get_permission(gift, self.user1) == PermissionLevel.VIEWER
        assert get_permission(gift, self.user2) == PermissionLevel.VIEWER

    @override_settings(USE_I18N=False)
    def test_post_remove_friend_requires_confirmed_friendship_for_permission_cleanup(
        self, setup_users
    ):
        """Test forged non-friend removal does not clean up permissions."""
        self.client.force_login(self.user1)
        non_friend = User.objects.create_user(username="nonfriend", email="nonfriend@example.com")
        gift = Gift.objects.create(name="Forged cleanup")
        create_or_update_permission(self.user1, gift, permission_level=PermissionLevel.OWNER)
        create_or_update_permission(non_friend, gift, permission_level=PermissionLevel.VIEWER)

        url = reverse("gift_manager:remove_friend", kwargs={"friend_id": non_friend.profile.pk})
        response = self.client.post(url)

        assert response.status_code == 302
        assert get_permission(gift, self.user1) == PermissionLevel.OWNER
        assert get_permission(gift, non_friend) == PermissionLevel.VIEWER

    @override_settings(USE_I18N=False)
    def test_post_remove_friend_unauthenticated(self, setup_users):
        """Test that friend removal fails for an unauthenticated user."""
        # URL to remove a friend without being logged in
        url = reverse("gift_manager:remove_friend", kwargs={"friend_id": self.profile2.pk})

        # Perform the POST request
        response = self.client.post(url)

        # Verify that the user is redirected to the login page
        assert response.status_code == 302
        assert "login" in response.url

        # Verify that the friend has not been removed
        self.profile1.refresh_from_db()
        self.profile2.refresh_from_db()

        assert self.profile2 in self.profile1.friends.all()
        assert self.profile1 in self.profile2.friends.all()


@pytest.mark.django_db
class TestCancelInvitationView:
    """Tests for CancelInvitationView."""

    @pytest.fixture(autouse=True)
    def setup(self, user):
        self.user = user
        self.client = Client()
        self.client.force_login(user)
        self.invitation = Invitation.objects.create(
            sender=user, recipient_email=encode_email("r@example.com")
        )

    def test_sender_can_cancel(self):
        url = reverse("gift_manager:cancel_invitation", args=[self.invitation.pk])

        response = self.client.post(url)

        assert response.status_code == 302
        assert response.url == reverse("gift_manager:send_invitation")
        assert not Invitation.objects.filter(pk=self.invitation.pk).exists()

    def test_other_user_cannot_cancel(self):
        other = User.objects.create_user(username="intruder", password="x", email="i@example.com")
        self.client.force_login(other)
        url = reverse("gift_manager:cancel_invitation", args=[self.invitation.pk])

        response = self.client.post(url)

        assert response.status_code == 404
        assert Invitation.objects.filter(pk=self.invitation.pk).exists()

    def test_accepted_invitation_cannot_be_cancelled(self):
        Invitation.objects.filter(pk=self.invitation.pk).update(accepted=True)
        url = reverse("gift_manager:cancel_invitation", args=[self.invitation.pk])

        assert self.client.post(url).status_code == 404

    def test_get_not_allowed(self):
        url = reverse("gift_manager:cancel_invitation", args=[self.invitation.pk])

        assert self.client.get(url).status_code == 405

    def test_requires_login(self):
        url = reverse("gift_manager:cancel_invitation", args=[self.invitation.pk])

        response = Client().post(url)

        assert response.status_code == 302
        assert Invitation.objects.filter(pk=self.invitation.pk).exists()


@pytest.mark.django_db
class TestConfirmRemoveFriendView:
    """Tests for the friend-removal confirmation page and the friends list."""

    @pytest.fixture(autouse=True)
    def setup(self, user):
        self.user = user
        self.friend = User.objects.create_user(
            username="buddy", email=encode_email("buddy@example.com"), password="x"
        )
        user.profile.friends.add(self.friend.profile)
        self.friend.profile.friends.add(user.profile)
        self.client = Client()
        self.client.force_login(user)

    def test_confirmation_page_shows_friend_and_post_form(self):
        url = reverse("gift_manager:confirm_remove_friend", args=[self.friend.profile.pk])

        response = self.client.get(url)

        content = response.content.decode()
        assert response.status_code == 200
        assert "buddy" in content
        assert reverse("gift_manager:remove_friend", args=[self.friend.profile.pk]) in content
        # Viewing the confirmation page does not remove anything.
        assert self.user.profile.friends.filter(pk=self.friend.profile.pk).exists()

    def test_confirmation_page_404_for_non_friend(self):
        stranger = User.objects.create_user(username="stranger", password="x", email="s@x.com")

        url = reverse("gift_manager:confirm_remove_friend", args=[stranger.profile.pk])

        assert self.client.get(url).status_code == 404

    def test_profile_lists_friend_with_confirmation_link(self):
        response = self.client.get(reverse("gift_manager:profile_friends"))

        content = response.content.decode()
        assert "buddy@example.com" in content
        assert (
            reverse("gift_manager:confirm_remove_friend", args=[self.friend.profile.pk]) in content
        )
        assert "removeFriendModal" in content

    def test_confirmation_page_requires_login(self):
        url = reverse("gift_manager:confirm_remove_friend", args=[self.friend.profile.pk])

        response = Client().get(url)

        assert response.status_code == 302
        assert "login" in response.url

    def test_friend_username_is_escaped_in_list(self):
        self.friend.username = "<script>x</script>"
        self.friend.save()

        content = self.client.get(reverse("gift_manager:profile_friends")).content.decode()

        assert "<script>x</script>" not in content
        assert "&lt;script&gt;x&lt;/script&gt;" in content
