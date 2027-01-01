"""Tests for authentication and email verification."""

import re
import uuid
from html import unescape
from uuid import UUID

import pytest
from allauth.account.models import EmailAddress
from django.contrib.auth.models import User
from django.core import mail
from django.test import Client
from django.urls import reverse
from pytest_django.asserts import assertContains
from pytest_django.asserts import assertNotContains

from gift_manager.email_encoding import encode_email
from gift_manager.models import Invitation


@pytest.mark.django_db
class TestReturnAfterLogin:
    """A visitor sent to the login page gets back to the page they asked for."""

    @pytest.fixture
    def user(self):
        user = User.objects.create_user(
            username="returning", email="returning@example.com", password="TestPassword123!"
        )
        EmailAddress.objects.create(user=user, email=user.email, primary=True, verified=True)
        return user

    def submit_login_page(self, client, login_page_url):
        """Open the login page and submit its form as a browser would."""
        page = client.get(login_page_url).content.decode()
        # The language switcher has its own "next" field, so only look inside the login form
        form = re.search(r'<form[^>]*class="login-form".*?</form>', page, re.DOTALL).group(0)
        data = {"login": "returning", "password": "TestPassword123!"}
        # The form posts to the bare login URL, so only its hidden field carries the target
        target = re.search(r'name="next"\s+value="([^"]*)"', form)
        if target:
            data["next"] = unescape(target.group(1))
        return client.post(reverse("account_login"), data)

    @pytest.mark.parametrize(
        ("url_name", "args"),
        [
            ("gift_manager:gifts", []),
            ("gift_manager:gift_create", []),
            ("gift_manager:gift_detail", [UUID(int=1)]),
        ],
    )
    def test_login_returns_to_requested_page(self, client, user, url_name, args):
        requested = reverse(url_name, args=args)
        login_redirect = client.get(requested)
        assert login_redirect.status_code == 302

        response = self.submit_login_page(client, login_redirect.url)

        assert response.status_code == 302
        assert response.url == requested

    def test_external_next_url_is_not_followed(self, client, user):
        login_page_url = f"{reverse('account_login')}?next=https://evil.example.com/"

        response = self.submit_login_page(client, login_page_url)

        assert response.status_code == 302
        assert response.url == "/"
        assert client.session["_auth_user_id"] == str(user.pk)


@pytest.mark.django_db
class TestPasswordManagers:
    """Password managers and phone keyboards get the hints they need to fill the forms."""

    def get_inputs(self, client, url_name):
        page = client.get(reverse(url_name)).content.decode()
        return {name: tag for tag, name in re.findall(r'(<input[^>]*\bname="([^"]*)"[^>]*>)', page)}

    @pytest.mark.parametrize(
        ("url_name", "username", "password", "password_hint"),
        [
            ("account_login", "login", "password", "current-password"),
            ("account_signup", "username", "password1", "new-password"),
        ],
    )
    def test_username_and_password_are_identified(
        self, client, url_name, username, password, password_hint
    ):
        inputs = self.get_inputs(client, url_name)

        assert 'autocomplete="username"' in inputs[username]
        assert f'autocomplete="{password_hint}"' in inputs[password]

    @pytest.mark.parametrize(
        ("url_name", "field"),
        [
            ("account_login", "login"),
            ("account_signup", "username"),
            ("account_signup", "password1"),
        ],
    )
    def test_keyboard_does_not_change_what_is_typed(self, client, url_name, field):
        field_input = self.get_inputs(client, url_name)[field]

        assert 'autocapitalize="none"' in field_input
        assert 'autocorrect="off"' in field_input
        assert 'spellcheck="false"' in field_input


@pytest.mark.django_db
class TestEmailVerification:
    """Test email verification during signup and login."""

    def test_user_cannot_login_before_email_verification(self):
        """Test that users must verify email before logging in when verification is mandatory."""
        client = Client()

        # Create a user programmatically (simulating signup without email verification)
        user = User.objects.create_user(
            username="testuser", email="test@example.com", password="TestPassword123!"
        )

        # Create unverified email address
        EmailAddress.objects.create(
            user=user, email="test@example.com", primary=True, verified=False
        )

        # Attempt to login
        login_url = reverse("account_login")
        response = client.post(
            login_url, {"login": "testuser", "password": "TestPassword123!"}, follow=True
        )

        # Should not be logged in successfully
        assert not response.wsgi_request.user.is_authenticated, (
            "User should not be able to login before email verification"
        )

    def test_user_can_login_after_email_verification(self):
        """Test that users can login after verifying their email."""
        client = Client()

        # Create a user with verified email
        user = User.objects.create_user(
            username="testuser", email="test@example.com", password="TestPassword123!"
        )

        # Create verified email address
        EmailAddress.objects.create(
            user=user, email="test@example.com", primary=True, verified=True
        )

        # Attempt to login
        login_url = reverse("account_login")
        response = client.post(
            login_url,
            {"login": "testuser", "password": "TestPassword123!"},
            follow=True,
        )

        # Should be logged in successfully
        assert response.wsgi_request.user.is_authenticated, (
            "User should be able to login after email verification"
        )
        assert response.wsgi_request.user.username == "testuser"

    def test_signup_creates_unverified_email_address(self):
        """Test that signup creates an unverified EmailAddress entry."""
        client = Client()

        # Signup with new account
        signup_url = reverse("account_signup")
        client.post(
            signup_url,
            {
                "username": "newuser",
                "email": "newuser@example.com",
                "password1": "StrongPassword123!",
            },
            follow=True,
        )

        # Check that user was created
        user = User.objects.filter(username="newuser").first()
        assert user is not None, "User should be created after signup"

        # Check that EmailAddress entry exists and is unverified
        email_address = EmailAddress.objects.filter(user=user, email="newuser@example.com").first()
        assert email_address is not None, "EmailAddress entry should be created"
        assert not email_address.verified, "Email should not be verified immediately after signup"

    def test_email_required_setting_enforced(self):
        """Test that ACCOUNT_EMAIL_REQUIRED setting is enforced during signup."""
        client = Client()

        # Attempt to signup without email (should fail with ACCOUNT_EMAIL_REQUIRED=True)
        signup_url = reverse("account_signup")
        client.post(
            signup_url,
            {
                "username": "nousermail",
                "password1": "StrongPassword123!",
            },
            follow=True,
        )

        # Check that user was NOT created
        user = User.objects.filter(username="nousermail").first()
        assert user is None, (
            "User should not be created without email when ACCOUNT_EMAIL_REQUIRED=True"
        )


@pytest.mark.django_db
class TestLoginPage:
    """The login page uses the shared form components."""

    def test_renders_shared_fields(self, client):
        response = client.get(reverse("account_login"))

        content = response.content.decode()
        assert response.status_code == 200
        assert "form-field" in content
        assert 'class="form-control"' in content
        assert reverse("account_reset_password") in content

    def test_invalid_credentials_show_error_summary(self, client):
        response = client.post(
            reverse("account_login"), {"login": "nobody", "password": "wrong-password"}
        )

        assert response.status_code == 200
        assert "form-error-summary" in response.content.decode()

    def test_remember_checkbox_uses_bootstrap_class(self, client):
        content = client.get(reverse("account_login")).content.decode()

        assert "form-check-input" in content

    def test_remember_checkbox_rendered_and_labeled_en_and_fr(self, client):
        # English
        client.cookies.load({"django_language": "en"})
        response_en = client.get(reverse("account_login"))
        content_en = response_en.content.decode()
        assert '<input type="checkbox" name="remember"' in content_en
        assert 'class="form-check-input"' in content_en
        assert 'id="id_remember"' in content_en
        assert '<label class="form-check-label" for="id_remember">' in content_en
        assert "Remember Me" in content_en

        # French
        client.cookies.load({"django_language": "fr"})
        response_fr = client.get(reverse("account_login"))
        content_fr = response_fr.content.decode()
        assert '<input type="checkbox" name="remember"' in content_fr
        assert 'class="form-check-input"' in content_fr
        assert 'id="id_remember"' in content_fr
        assert '<label class="form-check-label" for="id_remember">' in content_fr
        assert "Se souvenir de moi" in content_fr

    def test_successful_login_redirects(self, client):
        user = User.objects.create_user(
            username="loginuser", email="login@example.com", password="TestPassword123!"
        )
        EmailAddress.objects.create(
            user=user, email="login@example.com", verified=True, primary=True
        )

        response = client.post(
            reverse("account_login"), {"login": "loginuser", "password": "TestPassword123!"}
        )

        assert response.status_code == 302
        assert "_auth_user_id" in client.session

    def test_login_without_remember_expires_at_browser_close(self, client):
        user = User.objects.create_user(
            username="unremembered", email="unremembered@example.com", password="TestPassword123!"
        )
        EmailAddress.objects.create(
            user=user, email="unremembered@example.com", verified=True, primary=True
        )

        response = client.post(
            reverse("account_login"),
            {"login": "unremembered", "password": "TestPassword123!"},
        )

        assert response.status_code == 302
        assert client.session.get_expire_at_browser_close() is True
        from django.conf import settings

        session_cookie = response.cookies[settings.SESSION_COOKIE_NAME]
        assert session_cookie["max-age"] == ""
        assert session_cookie["expires"] == ""

    def test_login_with_remember_persists_session(self, client):
        user = User.objects.create_user(
            username="remembered", email="remembered@example.com", password="TestPassword123!"
        )
        EmailAddress.objects.create(
            user=user, email="remembered@example.com", verified=True, primary=True
        )

        response = client.post(
            reverse("account_login"),
            {"login": "remembered", "password": "TestPassword123!", "remember": "on"},
        )

        assert response.status_code == 302
        assert client.session.get_expire_at_browser_close() is False
        from django.conf import settings

        assert client.session.get_expiry_age() == settings.SESSION_COOKIE_AGE
        session_cookie = response.cookies[settings.SESSION_COOKIE_NAME]
        assert session_cookie["max-age"] == settings.SESSION_COOKIE_AGE
        assert session_cookie["expires"] != ""


@pytest.mark.django_db
class TestSignupPages:
    """The sign-up form and the pages that confirm the email address."""

    PASSWORD = "StrongPassword123!"

    def _sign_up(self, client) -> str:
        """Create an account and return the path of the link received by email."""
        response = client.post(
            reverse("account_signup"),
            {
                "email": "camille@example.com",
                "username": "camille",
                "password1": self.PASSWORD,
            },
        )
        assert response.url == reverse("account_email_verification_sent")
        return re.search(r"https?://[^/]+(/accounts/confirm-email/\S+)", mail.outbox[-1].body)[1]

    def test_form_asks_for_the_email_and_the_password_once(self, client):
        response = client.get(reverse("account_signup"))

        assert list(response.context["form"].fields) == [
            "email",
            "username",
            "password1",
        ]
        assertContains(response, "at least 10 characters")
        assertNotContains(response, "entirely numeric")

    def test_other_password_rules_are_explained_when_broken(self, client):
        response = client.post(
            reverse("account_signup"),
            {
                "email": "camille@example.com",
                "username": "camille",
                "password1": "83920174655",
            },
        )

        assertContains(response, "entirely numeric")
        assert not User.objects.exists()

    def _invite(self) -> Invitation:
        """Create an invitation from alice to the address used by the sign-up."""
        return Invitation.objects.create(
            sender=User.objects.create_user(username="alice", password=self.PASSWORD),
            recipient_email=encode_email("camille@example.com"),
            token=uuid.uuid4(),
        )

    def test_invited_person_sees_who_invited_them(self, client):
        invitation = self._invite()

        response = client.get(
            reverse("account_signup"), {"invitation_token": str(invitation.token)}
        )

        assertContains(response, "alice invited you.")
        assertContains(response, 'value="camille@example.com"')

    def test_link_logs_in_the_browser_of_the_sign_up(self, client):
        link = self._sign_up(client)
        assertContains(client.get(link), "camille@example.com")
        assert "_auth_user_id" not in client.session

        response = client.post(link)

        assert response.url == "/"
        assert "_auth_user_id" in client.session

    def test_link_tells_the_invited_person_who_became_a_friend(self, client):
        client.get(reverse("gift_manager:accept_invitation", args=[self._invite().token]))
        link = self._sign_up(client)

        response = client.post(link, follow=True)

        assert response.redirect_chain[-1][0] == reverse("gift_manager:home")
        assertContains(response, "You are now friends with alice.")

    def test_link_only_confirms_the_address_in_another_browser(self, client):
        link = self._sign_up(client)
        other_browser = Client()

        response = other_browser.post(link)

        assert response.url == reverse("account_login")
        assert "_auth_user_id" not in other_browser.session
        assert EmailAddress.objects.get().verified

    @pytest.mark.parametrize("from_invitation", [True, False])
    def test_link_accepts_the_invitation_of_the_sign_up_in_another_browser(
        self, client, from_invitation
    ):
        invitation = self._invite()
        if from_invitation:
            client.get(reverse("gift_manager:accept_invitation", args=[invitation.token]))
        link = self._sign_up(client)
        other_browser = Client()

        form = other_browser.get(link)
        action = re.search(r'<form method="post"(?: action="([^"]*)")?>', form.content.decode())[1]
        # A form without an action is sent to the address of its page
        response = other_browser.post(action or link, follow=True)

        assert ("You are now friends with alice." in response.content.decode()) is from_invitation
        invitation.refresh_from_db()
        assert invitation.accepted is from_invitation
        friends = invitation.sender.profile.friends.values_list("user__username", flat=True)
        assert list(friends) == (["camille"] if from_invitation else [])

    def test_used_link_offers_a_new_one(self, client):
        link = self._sign_up(client)
        client.post(link)

        assertContains(Client().get(link), "ask for a new link")

    def test_login_before_confirmation_sends_a_new_link(self, client):
        self._sign_up(client)

        response = Client().post(
            reverse("account_login"), {"login": "camille", "password": self.PASSWORD}, follow=True
        )

        assertContains(response, "Check your emails")
        assert len(mail.outbox) == 2


@pytest.mark.django_db
class TestAccountEmails:
    """The emails about an account have the look of the other emails of the app."""

    PASSWORD = "StrongPassword123!"

    @pytest.fixture(autouse=True)
    def user(self):
        user = User.objects.create_user("camille", "camille@example.com", self.PASSWORD)
        EmailAddress.objects.create(user=user, email=user.email, primary=True, verified=True)
        return user

    @pytest.mark.parametrize(
        ("url_name", "data", "expected"),
        [
            ("account_signup", {"email": "zoe@example.com", "username": "zoe"}, "account “zoe”"),
            ("account_signup", {"email": "camille@example.com", "username": "other"}, "has one"),
            ("account_reset_password", {"email": "camille@example.com"}, "username is “camille”"),
            ("account_reset_password", {"email": "zoe@example.com"}, "no Gift Manager account"),
            ("account_email", {"email": "new@example.com", "action_add": ""}, "account “camille”"),
        ],
    )
    def test_both_versions_say_the_same(self, client, user, url_name, data, expected):
        if url_name == "account_email":
            client.force_login(user)
        client.post(reverse(url_name), {"password1": self.PASSWORD, **data})

        [message] = mail.outbox
        html = unescape(message.alternatives[0].content)
        _greeting, *lines = filter(None, message.body.splitlines())
        link = next(line for line in lines if line.startswith("http"))
        assert message.to == [data["email"]]
        assert message.subject.startswith("[Gift Manager] ")
        assert expected in message.body
        assert f'href="{link}"' in html
        assert 'src="http://testserver/static' in html
        for line in lines:
            assert line in html or line == "Open this link to continue:"

    def test_a_username_cannot_add_markup(self, client, user):
        User.objects.filter(pk=user.pk).update(username="<b>camille</b>")

        client.post(reverse("account_reset_password"), {"email": "camille@example.com"})

        assert "&lt;b&gt;camille" in mail.outbox[0].alternatives[0].content
