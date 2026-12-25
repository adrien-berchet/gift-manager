"""Tests for authentication and email verification."""

import re
from html import unescape
from uuid import UUID

import pytest
from allauth.account.models import EmailAddress
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse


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
                "email2": "newuser@example.com",
                "password1": "StrongPassword123!",
                "password2": "StrongPassword123!",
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
                "password2": "StrongPassword123!",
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
