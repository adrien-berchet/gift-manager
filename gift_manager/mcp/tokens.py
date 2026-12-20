"""Create, check and revoke agent access tokens."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from django.utils import timezone

from gift_manager.mcp.models import AgentToken

TOKEN_SCHEME = "gmcp"  # noqa: S105 - the public token marker, not a secret
PREFIX_BYTES = 6  # 8 URL-safe characters
SECRET_BYTES = 32  # 256 bits: a fast hash is enough, no password-style key stretching needed


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _new_prefix() -> str:
    # The prefix is split from the secret on "_", so it must not contain one
    return secrets.token_urlsafe(PREFIX_BYTES).replace("_", "x")


def create_token(user, *, name: str, expires_at=None) -> tuple[AgentToken, str]:
    """Create a token for ``user`` and return it with its raw value, which is never stored."""
    prefix = _new_prefix()
    while AgentToken.objects.filter(prefix=prefix).exists():
        prefix = _new_prefix()
    raw = f"{TOKEN_SCHEME}_{prefix}_{secrets.token_urlsafe(SECRET_BYTES)}"
    token = AgentToken.objects.create(
        user=user, name=name, prefix=prefix, secret_hash=_hash(raw), expires_at=expires_at
    )
    return token, raw


def _split(raw: str) -> str | None:
    """Return the prefix of a well-formed raw token, or None."""
    scheme, sep, rest = raw.partition("_")
    prefix, sep2, secret = rest.partition("_")
    if scheme != TOKEN_SCHEME or not sep or not sep2 or not prefix or not secret:
        return None
    if "_" in prefix:
        return None
    return prefix


def authenticate(raw: str, *, now=None) -> AgentToken | None:
    """Return the usable token matching ``raw``, recording its use, or None.

    A token is usable when it is not revoked, not expired and its owner is active.
    """
    prefix = _split(raw or "")
    if prefix is None:
        return None
    token = AgentToken.objects.select_related("user").filter(prefix=prefix).first()
    if token is None or not hmac.compare_digest(token.secret_hash, _hash(raw)):
        return None
    now = now or timezone.now()
    if not token.is_usable(now) or not token.user.is_active:
        return None
    AgentToken.objects.filter(pk=token.pk).update(last_used_at=now)
    token.last_used_at = now
    return token


def revoke(token: AgentToken) -> None:
    """Revoke ``token``: it stops working at once and cannot be reactivated."""
    if token.revoked_at is None:
        token.revoked_at = timezone.now()
        token.save(update_fields=["revoked_at"])
