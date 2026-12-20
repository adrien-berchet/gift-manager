"""The MCP endpoint and the page where users manage the agent tokens that open it.

The endpoint is a stateless view speaking the Streamable HTTP transport over POST.
"""

from __future__ import annotations

import logging
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Q
from django.http import Http404
from django.http import HttpResponse
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils import translation
from django.utils.translation import gettext
from django.views.decorators.csrf import csrf_exempt
from django.views.generic import View

from gift_manager.mcp import protocol
from gift_manager.mcp import tokens
from gift_manager.mcp.forms import AgentTokenForm
from gift_manager.mcp.models import AgentToken

logger = logging.getLogger(__name__)

PROTOCOL_VERSION_HEADER = "MCP-Protocol-Version"
# Usable (neither revoked nor expired) tokens a user may hold at once
MAX_TOKENS_PER_USER = 20
TOKENS_TEMPLATE = "gift_manager/agent_tokens.html"


def _no_store(response: HttpResponse) -> HttpResponse:
    response["Cache-Control"] = "no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _json(body: dict, status: int = 200) -> HttpResponse:
    return _no_store(JsonResponse(body, status=status))


def _origin_allowed(request) -> bool:
    """Refuse requests a web page sent from another site (DNS rebinding protection).

    MCP clients that are not browsers send no ``Origin`` header.
    """
    origin = request.headers.get("Origin")
    if origin is None:
        return True
    return urlsplit(origin).netloc == request.get_host()


def _bearer_token(request) -> str:
    scheme, _, value = request.headers.get("Authorization", "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def _unauthorized() -> HttpResponse:
    response = _json({"error": "A valid agent token is required."}, status=401)
    response["WWW-Authenticate"] = 'Bearer realm="gift-manager-mcp"'
    return response


def _transport_error(request) -> HttpResponse | None:
    """Return the response refusing a request this transport does not accept, if any."""
    if request.method != "POST":
        response = _no_store(HttpResponse(status=405))
        response["Allow"] = "POST"
        return response
    if not _origin_allowed(request):
        return _json({"error": "Origin not allowed."}, status=403)
    return None


@csrf_exempt  # Bearer tokens, never cookies, authenticate this endpoint: CSRF cannot apply
def mcp_endpoint(request):
    """Answer one JSON-RPC message for the user who owns the bearer token.

    The session cookie is ignored: only an agent token gives access.
    """
    if not settings.MCP_ENABLED:
        raise Http404
    refusal = _transport_error(request)
    if refusal is not None:
        return refusal

    token = tokens.authenticate(_bearer_token(request))
    if token is None:
        return _unauthorized()

    version = request.headers.get(PROTOCOL_VERSION_HEADER)
    if version is not None and version not in protocol.SUPPORTED_PROTOCOL_VERSIONS:
        return _json(
            protocol.error_body(
                None,
                protocol.INVALID_REQUEST,
                "Unsupported protocol version",
                {"supported": list(protocol.SUPPORTED_PROTOCOL_VERSIONS), "requested": version},
            ),
            status=400,
        )

    try:
        message = protocol.parse_message(request.body)
    except protocol.JsonRpcError as exc:
        return _json(protocol.error_body(None, exc.code, exc.message), status=400)

    if message.kind != "request":
        return _no_store(HttpResponse(status=202))

    with translation.override(token.user.profile.language):
        return _json(protocol.handle_request(message, token.user))


class McpEnabledMixin:
    """Answer 404 while the MCP endpoint is disabled: tokens would open nothing."""

    def dispatch(self, request, *args, **kwargs):
        if not settings.MCP_ENABLED:
            raise Http404
        return super().dispatch(request, *args, **kwargs)


class AgentTokensView(LoginRequiredMixin, McpEnabledMixin, View):
    """List the user's agent tokens and create new ones.

    A new token is shown in the response to the POST only, never stored or sent again, so
    this response must not be cached.
    """

    def _render(self, request, form, new_token: str | None = None) -> HttpResponse:
        now = timezone.now()
        active = AgentToken.objects.filter(user=request.user, revoked_at__isnull=True)
        context = {
            "form": form,
            "tokens": [{"obj": token, "expired": not token.is_usable(now)} for token in active],
            "new_token": new_token,
            "endpoint_url": request.build_absolute_uri(reverse("mcp_endpoint")),
        }
        return _no_store(render(request, TOKENS_TEMPLATE, context))

    def get(self, request, *args, **kwargs):
        return self._render(request, AgentTokenForm())

    def post(self, request, *args, **kwargs):
        form = AgentTokenForm(request.POST)
        if form.is_valid():
            usable = AgentToken.objects.filter(
                Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()),
                user=request.user,
                revoked_at__isnull=True,
            )
            if usable.count() >= MAX_TOKENS_PER_USER:
                form.add_error(
                    None,
                    gettext("You already have %(count)d agent tokens. Revoke one first.")
                    % {"count": MAX_TOKENS_PER_USER},
                )
            else:
                _, raw = tokens.create_token(
                    request.user, name=form.cleaned_data["name"], expires_at=form.expires_at()
                )
                return self._render(request, AgentTokenForm(), new_token=raw)
        return self._render(request, form)


class RevokeAgentTokenView(LoginRequiredMixin, McpEnabledMixin, View):
    """Revoke one of the user's agent tokens."""

    def post(self, request, pk, *args, **kwargs):
        token = get_object_or_404(AgentToken, pk=pk, user=request.user, revoked_at__isnull=True)
        tokens.revoke(token)
        messages.success(
            request, gettext("The agent token “%(name)s” was revoked.") % {"name": token.name}
        )
        return redirect("gift_manager:agent_tokens")
