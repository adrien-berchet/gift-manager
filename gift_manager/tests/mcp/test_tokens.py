"""Agent access tokens: creation, storage and authentication."""

from datetime import timedelta

import pytest
from django.utils import timezone

from gift_manager.mcp import tokens
from gift_manager.mcp.models import AgentToken
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


def test_created_token_authenticates_its_owner():
    user = UserFactory()
    _, raw = tokens.create_token(user, name="Laptop")

    assert tokens.authenticate(raw).user == user


def test_raw_token_is_not_stored():
    token, raw = tokens.create_token(UserFactory(), name="Laptop")

    stored = AgentToken.objects.filter(pk=token.pk).values().get()
    assert raw not in [str(value) for value in stored.values()]
    secret = raw.split("_", 2)[2]
    assert all(secret not in str(value) for value in stored.values())


def test_each_token_is_different():
    user = UserFactory()
    _, first = tokens.create_token(user, name="Laptop")
    _, second = tokens.create_token(user, name="Phone")

    assert first != second
    assert tokens.authenticate(first).name == "Laptop"
    assert tokens.authenticate(second).name == "Phone"


def test_wrong_secret_with_a_known_prefix_is_rejected():
    _, raw = tokens.create_token(UserFactory(), name="Laptop")
    scheme, prefix, secret = raw.split("_", 2)
    tampered = f"{scheme}_{prefix}_{'A' if secret[0] != 'A' else 'B'}{secret[1:]}"

    assert tokens.authenticate(tampered) is None


@pytest.mark.parametrize(
    "raw",
    ["", "gmcp_", "gmcp__", "not-a-token", "gmcp_unknownprefix_secret", "Bearer x", "gmcp_a_b_c"],
)
def test_malformed_or_unknown_tokens_are_rejected(raw):
    tokens.create_token(UserFactory(), name="Laptop")

    assert tokens.authenticate(raw) is None


def test_revoked_token_is_rejected():
    token, raw = tokens.create_token(UserFactory(), name="Laptop")

    tokens.revoke(token)

    assert tokens.authenticate(raw) is None


def test_expired_token_is_rejected():
    now = timezone.now()
    _, raw = tokens.create_token(UserFactory(), name="Laptop", expires_at=now + timedelta(days=1))

    assert tokens.authenticate(raw, now=now + timedelta(days=1, seconds=1)) is None
    assert tokens.authenticate(raw, now=now + timedelta(hours=23)) is not None


def test_token_of_an_inactive_user_is_rejected():
    user = UserFactory()
    _, raw = tokens.create_token(user, name="Laptop")
    user.is_active = False
    user.save()

    assert tokens.authenticate(raw) is None


def test_successful_authentication_records_last_use():
    token, raw = tokens.create_token(UserFactory(), name="Laptop")
    used_at = timezone.now() + timedelta(minutes=5)

    tokens.authenticate(raw, now=used_at)

    token.refresh_from_db()
    assert token.last_used_at == used_at


def test_failed_authentication_does_not_record_use():
    token, raw = tokens.create_token(UserFactory(), name="Laptop")
    tokens.revoke(token)

    tokens.authenticate(raw)

    token.refresh_from_db()
    assert token.last_used_at is None
