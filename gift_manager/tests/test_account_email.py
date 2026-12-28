"""allauth works with readable addresses while ``User.email`` stays encoded."""

import importlib
import re

import pytest
from allauth.account.models import EmailAddress
from django.apps import apps
from django.contrib.auth.models import User
from django.urls import reverse

from gift_manager.email_encoding import decode_email
from gift_manager.email_encoding import encode_email
from gift_manager.email_encoding import is_encrypted_email

pytestmark = pytest.mark.django_db

CURRENT = "ana@example.com"
NEW = "ana.new@example.com"
PASSWORD = "TestPassword123!"


@pytest.fixture
def account():
    user = User.objects.create_user("ana", encode_email(CURRENT), PASSWORD)
    EmailAddress.objects.create(user=user, email=CURRENT, verified=True, primary=True)
    return user


def _addresses(user):
    return set(EmailAddress.objects.filter(user=user).values_list("email", flat=True))


def _assert_stored_encoded(user, email):
    user.refresh_from_db()
    assert is_encrypted_email(user.email)
    assert decode_email(user.email) == email


def _link(message, path):
    return re.search(rf"https?://[^/]+({path}\S+)", message.body).group(1)


def test_opening_the_email_page_adds_no_address(client, account):
    client.force_login(account)

    response = client.get(reverse("account_email"))

    assert response.context["new_emailaddress"] is None
    assert _addresses(account) == {CURRENT}
    _assert_stored_encoded(account, CURRENT)


def test_the_email_page_requires_login(client):
    response = client.get(reverse("account_email"))

    assert response.status_code == 302
    assert "login" in response.url


def test_changing_the_address_keeps_it_encoded_until_and_after_confirmation(
    client, account, mailoutbox
):
    client.force_login(account)

    client.post(reverse("account_email"), {"action_add": "", "email": NEW})

    assert _addresses(account) == {CURRENT, NEW}
    _assert_stored_encoded(account, CURRENT)
    [message] = mailoutbox
    assert message.to == [NEW]

    client.post(_link(message, "/accounts/confirm-email/"))

    assert _addresses(account) == {NEW}
    _assert_stored_encoded(account, NEW)


def test_cancelling_a_change_keeps_the_current_address(client, account):
    client.force_login(account)
    client.post(reverse("account_email"), {"action_add": "", "email": NEW})

    client.post(reverse("account_email"), {"action_remove": "", "email": NEW})

    assert _addresses(account) == {CURRENT}
    _assert_stored_encoded(account, CURRENT)


def test_resetting_the_password_adds_no_address(client, account, mailoutbox):
    client.post(reverse("account_reset_password"), {"email": CURRENT})
    [message] = mailoutbox
    form_page = client.get(_link(message, "/accounts/password/reset/key/"), follow=True)

    client.post(
        form_page.redirect_chain[-1][0],
        {"password1": "Another-Pass-456", "password2": "Another-Pass-456"},
    )

    account.refresh_from_db()
    assert account.check_password("Another-Pass-456")
    assert _addresses(account) == {CURRENT}


def test_a_reset_link_sent_to_a_pending_address_is_void_once_it_is_removed(
    client, account, mailoutbox
):
    pending = EmailAddress.objects.create(user=account, email=NEW)
    client.post(reverse("account_reset_password"), {"email": NEW})
    [message] = mailoutbox
    assert message.to == [NEW]
    link = _link(message, "/accounts/password/reset/key/")
    pending.delete()

    response = client.get(link, follow=True)

    assert response.context["token_fail"] is True


def test_login_of_an_account_without_a_stored_address_sends_to_the_real_one(client, mailoutbox):
    user = User.objects.create_user("old", encode_email("old@example.com"), PASSWORD)

    client.post(reverse("account_login"), {"login": "old", "password": PASSWORD})

    assert _addresses(user) == {"old@example.com"}
    assert mailoutbox[0].to == ["old@example.com"]
    _assert_stored_encoded(user, "old@example.com")


def test_a_value_that_cannot_be_decoded_is_not_encoded_again(client, account):
    """It would grow at each visit, up to more than the column holds."""
    undecodable = "gAAAAABunreadable"
    User.objects.filter(pk=account.pk).update(email=undecodable)
    client.force_login(account)

    client.get(reverse("account_email"))

    account.refresh_from_db()
    assert account.email == undecodable
    assert _addresses(account) == {CURRENT}


def test_login_with_a_value_that_cannot_be_decoded_adds_no_address(client, mailoutbox):
    undecodable = "gAAAAABunreadable"
    user = User.objects.create_user("old", undecodable, PASSWORD)

    client.post(reverse("account_login"), {"login": "old", "password": PASSWORD})

    user.refresh_from_db()
    assert user.email == undecodable
    assert _addresses(user) == set()
    assert mailoutbox == []


@pytest.fixture
def migration():
    return importlib.import_module("gift_manager.migrations.0061_repair_account_emails")


def test_the_migration_removes_only_the_encoded_addresses(account, migration):
    EmailAddress.objects.create(user=account, email=NEW)
    EmailAddress.objects.create(user=account, email=account.email.lower())

    migration.remove_encoded_addresses(apps, None)

    assert _addresses(account) == {CURRENT, NEW}


def test_the_migration_encodes_the_readable_value_of_accounts_with_an_address(account, migration):
    User.objects.filter(pk=account.pk).update(email=CURRENT)
    EmailAddress.objects.create(user=account, email=NEW)
    without_address = User.objects.create_user("old", "old@example.com", PASSWORD)

    migration.encode_readable_user_emails(apps, None)

    _assert_stored_encoded(account, CURRENT)
    without_address.refresh_from_db()
    assert without_address.email == "old@example.com"
