"""The agent token page: create, list and revoke one's own tokens."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from gift_manager.mcp import tokens
from gift_manager.mcp.models import AgentToken
from gift_manager.mcp.views import MAX_TOKENS_PER_USER
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

PAGE = "gift_manager:agent_tokens"


def page_url() -> str:
    return reverse(PAGE)


def revoke_url(token) -> str:
    return reverse("gift_manager:agent_token_revoke", args=[token.pk])


@pytest.fixture
def logged_in(client, agent_user):
    client.force_login(agent_user)
    return client


def test_page_is_absent_while_the_endpoint_is_disabled(logged_in, settings):
    settings.MCP_ENABLED = False

    assert logged_in.get(page_url()).status_code == 404
    assert logged_in.post(page_url(), {"name": "x", "expires_in": "30"}).status_code == 404
    assert not AgentToken.objects.exists()


def test_profile_links_to_the_page_only_while_enabled(logged_in, settings):
    settings.MCP_ENABLED = False
    hidden = logged_in.get(reverse("gift_manager:profile_detail")).content.decode()
    settings.MCP_ENABLED = True
    shown = logged_in.get(reverse("gift_manager:profile_detail")).content.decode()

    assert page_url() not in hidden
    assert page_url() in shown


def test_page_requires_login(client, mcp_enabled):
    response = client.get(page_url())

    assert response.status_code == 302
    assert "login" in response["Location"]


def test_page_lists_only_the_users_own_usable_tokens(logged_in, mcp_enabled, agent_user):
    tokens.create_token(agent_user, name="My laptop")
    revoked, _ = tokens.create_token(agent_user, name="Old phone")
    tokens.revoke(revoked)
    tokens.create_token(UserFactory(), name="Someone else's agent")

    html = logged_in.get(page_url()).content.decode()

    assert "My laptop" in html
    assert "Old phone" not in html
    assert "Someone else" not in html


def test_page_shows_the_endpoint_url_and_the_data_warning(logged_in, mcp_enabled):
    html = logged_in.get(page_url()).content.decode()

    assert "http://testserver/mcp/" in html
    assert 'id="agent-data-warning"' in html
    assert reverse("gift_manager:help_topic", args=["ai-agents"]) in html


def test_creating_a_token_shows_it_once(logged_in, mcp_enabled, agent_user):
    response = logged_in.post(page_url(), {"name": "Claude Desktop", "expires_in": "90"})

    token = AgentToken.objects.get()
    html = response.content.decode()
    raw = html.split('id="new-agent-token"', 1)[1].split(">", 1)[1].split("</code>", 1)[0]
    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    assert token.user == agent_user
    assert token.name == "Claude Desktop"
    assert tokens.authenticate(raw).pk == token.pk
    assert raw not in logged_in.get(page_url()).content.decode()


@pytest.mark.parametrize(("choice", "days"), [("30", 30), ("90", 90), ("365", 365)])
def test_token_expiry_follows_the_choice(logged_in, mcp_enabled, choice, days):
    logged_in.post(page_url(), {"name": "Agent", "expires_in": choice})

    expected = timezone.now() + timedelta(days=days)
    assert abs(AgentToken.objects.get().expires_at - expected) < timedelta(minutes=1)


def test_token_can_be_created_without_expiry(logged_in, mcp_enabled):
    logged_in.post(page_url(), {"name": "Agent", "expires_in": "never"})

    assert AgentToken.objects.get().expires_at is None


@pytest.mark.parametrize(
    "data",
    [
        {"name": "", "expires_in": "30"},
        {"name": "Agent", "expires_in": "7"},
        {"name": "x" * 101, "expires_in": "30"},
    ],
)
def test_invalid_form_creates_no_token(logged_in, mcp_enabled, data):
    response = logged_in.post(page_url(), data)

    assert response.status_code == 200
    assert not AgentToken.objects.exists()
    assert "new-agent-token" not in response.content.decode()


def test_number_of_tokens_is_limited(logged_in, mcp_enabled, agent_user):
    for index in range(MAX_TOKENS_PER_USER):
        tokens.create_token(agent_user, name=f"Agent {index}")

    logged_in.post(page_url(), {"name": "One too many", "expires_in": "30"})

    assert AgentToken.objects.filter(user=agent_user).count() == MAX_TOKENS_PER_USER


def test_revoked_tokens_do_not_count_towards_the_limit(logged_in, mcp_enabled, agent_user):
    for index in range(MAX_TOKENS_PER_USER):
        token, _ = tokens.create_token(agent_user, name=f"Agent {index}")
        tokens.revoke(token)

    logged_in.post(page_url(), {"name": "Fresh start", "expires_in": "30"})

    assert AgentToken.objects.filter(user=agent_user, revoked_at__isnull=True).count() == 1


def test_expired_tokens_do_not_count_towards_the_limit(logged_in, mcp_enabled, agent_user):
    yesterday = timezone.now() - timedelta(days=1)
    for index in range(MAX_TOKENS_PER_USER):
        tokens.create_token(agent_user, name=f"Agent {index}", expires_at=yesterday)

    logged_in.post(page_url(), {"name": "Fresh start", "expires_in": "30"})

    assert AgentToken.objects.filter(user=agent_user).count() == MAX_TOKENS_PER_USER + 1


def test_revoking_a_token_stops_it(logged_in, mcp_enabled, agent_user):
    token, raw = tokens.create_token(agent_user, name="Agent")

    response = logged_in.post(revoke_url(token))

    assert response.status_code == 302
    assert response["Location"] == page_url()
    assert tokens.authenticate(raw) is None


def test_another_users_token_cannot_be_revoked(logged_in, mcp_enabled):
    token, raw = tokens.create_token(UserFactory(), name="Not mine")

    response = logged_in.post(revoke_url(token))

    assert response.status_code == 404
    assert tokens.authenticate(raw) is not None


def test_revoking_needs_a_post(logged_in, mcp_enabled, agent_user):
    token, raw = tokens.create_token(agent_user, name="Agent")

    assert logged_in.get(revoke_url(token)).status_code == 405
    assert tokens.authenticate(raw) is not None
