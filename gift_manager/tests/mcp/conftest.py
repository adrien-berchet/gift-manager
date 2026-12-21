"""Shared helpers for the MCP endpoint tests."""

import json

import pytest
from django.urls import reverse

from gift_manager.mcp import tokens
from gift_manager.tests.factories import UserFactory


@pytest.fixture
def mcp_enabled(settings):
    settings.MCP_ENABLED = True


@pytest.fixture
def agent_user(db):
    return UserFactory()


@pytest.fixture
def agent_token(agent_user):
    _, raw = tokens.create_token(agent_user, name="Test agent")
    return raw


class McpClient:
    """Post JSON-RPC messages to the MCP endpoint, the way an MCP client does."""

    def __init__(self, client, token: str | None):
        self.client = client
        self.token = token
        self.next_id = 0

    def post(self, body, *, token: str | None = None, raw_body: str | None = None, **headers):
        token = self.token if token is None else token
        if token:
            headers.setdefault("Authorization", f"Bearer {token}")
        headers.setdefault("Accept", "application/json, text/event-stream")
        return self.client.post(
            reverse("mcp_endpoint"),
            data=raw_body if raw_body is not None else json.dumps(body),
            content_type="application/json",
            headers=headers,
        )

    def request(self, method: str, params: dict | None = None, **headers):
        """Send a request and return the decoded JSON-RPC response."""
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        if params is not None:
            message["params"] = params
        response = self.post(message, **headers)
        assert response.status_code == 200, response.content
        return response.json()

    def call_tool(self, name: str, arguments: dict | None = None) -> dict:
        """Call a tool and return its JSON-RPC ``result``."""
        reply = self.request("tools/call", {"name": name, "arguments": arguments or {}})
        assert "result" in reply, reply
        return reply["result"]


@pytest.fixture
def mcp(client, mcp_enabled, agent_token):
    return McpClient(client, agent_token)
