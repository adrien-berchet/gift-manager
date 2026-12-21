"""The official MCP SDK client can connect to the endpoint and call its tools.

The SDK is a test-only dependency: it checks that the hand-written protocol layer still
matches what real clients send, in both negotiation modes header-capable clients use
(``legacy``: the ``initialize`` handshake; ``auto``: probe ``server/discover`` first, then
fall back to the handshake).
"""

import asyncio

import httpx2
import pytest
from mcp import Client
from mcp import MCPError
from mcp.client.streamable_http import streamable_http_client

from gift_manager.mcp import tokens
from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def served(live_server, settings):
    """Return the endpoint URL and a token of a user who can see one person."""
    settings.MCP_ENABLED = True
    user = UserFactory()
    person = PersonFactory(first_name="Alice", family_name="Martin")
    PermissionService.create_or_update_permission(
        user, person, permission_level=PermissionLevel.VIEWER, object_attr="person"
    )
    _, raw = tokens.create_token(user, name="SDK client")
    return f"{live_server.url}/mcp/", raw


async def _session(url: str, token: str, mode: str) -> dict:
    http_client = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"})
    transport = streamable_http_client(url, http_client=http_client)
    async with http_client, Client(transport, mode=mode) as client:
        tools = await client.list_tools()
        result = await client.call_tool("search_people", {"query": "ali"})
        return {
            "version": client.protocol_version,
            "tools": sorted(tool.name for tool in tools.tools),
            "result": result,
        }


@pytest.mark.parametrize("mode", ["legacy", "auto"])
def test_sdk_client_connects_and_calls_a_tool(served, mode):
    url, token = served

    outcome = asyncio.run(_session(url, token, mode))

    assert outcome["version"] == "2025-11-25"
    assert outcome["tools"] == [
        "gift_history",
        "list_gift_plans",
        "search_people",
        "upcoming_occasions",
    ]
    assert outcome["result"].is_error is False
    assert outcome["result"].structured_content["items"][0]["name"] == "Alice Martin"


def _leaf_errors(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaf_errors(inner)]
    return [error]


def test_sdk_client_with_a_wrong_token_is_refused(served):
    url, _ = served

    with pytest.raises(BaseException) as raised:  # noqa: PT011 - the SDK wraps it in groups
        asyncio.run(_session(url, "gmcp_wrong_token", "legacy"))

    # The SDK reports the 401 as a generic MCP error; the status code is pinned in test_endpoint
    assert [type(error) for error in _leaf_errors(raised.value)] == [MCPError]
