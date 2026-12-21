"""Agent access tokens for the MCP endpoint."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy

__all__ = ["AgentToken"]


class AgentToken(models.Model):
    """A bearer token one AI agent (MCP client) uses to read its owner's data.

    The raw token is ``gmcp_<prefix>_<secret>``. Only ``prefix`` (not secret, used to look the
    token up) and a SHA-256 hash of the whole raw token are stored, so a database leak does
    not leak usable tokens. The raw token is shown once, when it is created.
    """

    NAME_MAX_LENGTH = 100

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="agent_tokens"
    )
    name = models.CharField(gettext_lazy("Name"), max_length=NAME_MAX_LENGTH)
    prefix = models.CharField(max_length=16, unique=True, editable=False)
    secret_hash = models.CharField(max_length=64, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True, editable=False)
    expires_at = models.DateTimeField(gettext_lazy("Expires"), null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name = gettext_lazy("Agent token")
        verbose_name_plural = gettext_lazy("Agent tokens")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.name} ({self.prefix})"

    def is_usable(self, now) -> bool:
        """Return whether the token is neither revoked nor expired at ``now``."""
        return self.revoked_at is None and (self.expires_at is None or now < self.expires_at)
