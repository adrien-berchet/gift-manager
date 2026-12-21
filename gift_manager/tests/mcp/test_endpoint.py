"""The MCP endpoint: switch, HTTP rules, authentication and the JSON-RPC protocol."""

import pytest
from django.test import Client
from django.urls import reverse

from gift_manager.mcp import tokens
from gift_manager.mcp.models import AgentToken
from gift_manager.tests.mcp.conftest import McpClient

pytestmark = pytest.mark.django_db

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test-client", "version": "1.0"},
    },
}
PING = {"jsonrpc": "2.0", "id": 7, "method": "ping"}


# --- Switch and HTTP rules ---


def test_endpoint_is_absent_while_disabled(client, agent_token, settings):
    settings.MCP_ENABLED = False

    response = McpClient(client, agent_token).post(PING)

    assert response.status_code == 404


def test_get_is_not_allowed(client, mcp_enabled, agent_token):
    response = client.get(
        reverse("mcp_endpoint"), headers={"Authorization": f"Bearer {agent_token}"}
    )

    assert response.status_code == 405
    assert response["Allow"] == "POST"


def test_responses_are_never_cached(mcp):
    response = mcp.post(PING)

    assert response["Cache-Control"] == "no-store"


def test_csrf_token_is_not_required(mcp_enabled, agent_token):
    csrf_client = Client(enforce_csrf_checks=True)

    response = McpClient(csrf_client, agent_token).post(PING)

    assert response.status_code == 200


def test_foreign_origin_is_refused(mcp):
    response = mcp.post(PING, Origin="https://evil.example")

    assert response.status_code == 403


def test_same_origin_is_accepted(mcp):
    response = mcp.post(PING, Origin="http://testserver")

    assert response.status_code == 200


# --- Authentication ---


def test_request_without_token_is_unauthorized(client, mcp_enabled):
    response = McpClient(client, token=None).post(PING)

    assert response.status_code == 401
    assert response["WWW-Authenticate"].startswith("Bearer")


@pytest.mark.parametrize(
    "authorization",
    ["Bearer gmcp_nope_nope", "Basic dXNlcjpwYXNz", "Bearer", "gmcp_x_y"],
)
def test_invalid_credentials_are_unauthorized(client, mcp_enabled, agent_token, authorization):
    response = McpClient(client, token=None).post(PING, Authorization=authorization)

    assert response.status_code == 401


def test_revoked_token_is_unauthorized(client, mcp_enabled, agent_token):
    tokens.revoke(AgentToken.objects.get())

    response = McpClient(client, agent_token).post(PING)

    assert response.status_code == 401


def test_session_login_alone_is_unauthorized(client, mcp_enabled, agent_user):
    client.force_login(agent_user)

    response = McpClient(client, token=None).post(PING)

    assert response.status_code == 401


def test_unauthorized_request_runs_no_method(client, mcp_enabled):
    response = McpClient(client, token=None).post(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    )

    assert response.status_code == 401
    assert b"tools" not in response.content


# --- Lifecycle ---


def test_initialize_echoes_a_supported_version(mcp):
    result = mcp.request("initialize", INITIALIZE["params"])["result"]

    assert result["protocolVersion"] == "2025-06-18"
    assert "tools" in result["capabilities"]
    assert result["serverInfo"]["name"]


def test_initialize_offers_the_latest_version_for_an_unknown_one(mcp):
    params = {**INITIALIZE["params"], "protocolVersion": "2099-01-01"}

    result = mcp.request("initialize", params)["result"]

    assert result["protocolVersion"] == "2025-11-25"


def test_notifications_are_accepted_without_a_body(mcp):
    response = mcp.post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    assert response.status_code == 202
    assert response.content == b""


def test_ping_returns_an_empty_result(mcp):
    reply = mcp.request("ping")

    assert reply == {"jsonrpc": "2.0", "id": 1, "result": {}}


def test_supported_protocol_version_header_is_accepted(mcp):
    reply = mcp.request("ping", **{"MCP-Protocol-Version": "2025-11-25"})

    assert reply["result"] == {}


def test_unsupported_protocol_version_header_is_a_bad_request(mcp):
    response = mcp.post(PING, **{"MCP-Protocol-Version": "2026-07-28"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32600


# --- JSON-RPC errors ---


@pytest.mark.parametrize("method", ["resources/list", "server/discover", "tools/delete"])
def test_unknown_methods_are_not_found(mcp, method):
    reply = mcp.request(method)

    assert reply["error"]["code"] == -32601
    assert reply["id"] == 1


def test_malformed_json_is_a_parse_error(mcp):
    response = mcp.post(None, raw_body="{not json")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32700
    assert response.json()["id"] is None


def test_deeply_nested_json_is_a_parse_error(mcp):
    response = mcp.post(None, raw_body="[" * 100_000)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32700


@pytest.mark.parametrize(
    "body",
    [
        [PING],
        {"jsonrpc": "1.0", "id": 1, "method": "ping"},
        {"jsonrpc": "2.0", "id": 1, "method": 42},
        {"jsonrpc": "2.0", "id": 1},
        "ping",
    ],
)
def test_invalid_requests_are_rejected(mcp, body):
    response = mcp.post(body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32600


def test_unknown_tool_is_an_invalid_params_error(mcp):
    reply = mcp.request("tools/call", {"name": "delete_everything", "arguments": {}})

    assert reply["error"]["code"] == -32602


def test_tools_are_listed_with_schemas_and_read_only_hints(mcp):
    tools = mcp.request("tools/list")["result"]["tools"]

    assert tools
    for tool in tools:
        assert tool["inputSchema"]["type"] == "object"
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["description"]
