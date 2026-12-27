"""Statuses of a gift plan and shared helpers to classify them."""

from django.db import models
from django.utils.translation import gettext_lazy


class RelationStatus(models.IntegerChoices):
    """The steps of a gift plan, numbered in the order lists sort them."""

    IDEA = 1, gettext_lazy("Idea")
    PLANNED = 2, gettext_lazy("To buy / prepare")
    PURCHASED = 3, gettext_lazy("To give")
    GIVEN = 4, gettext_lazy("Given")
    ABANDONED = 5, gettext_lazy("Abandoned")

    @property
    def slug(self) -> str:
        """Return the name of the status in CSS classes and AI prompts."""
        return self.name.lower()


TERMINAL_STATUSES = frozenset((RelationStatus.GIVEN, RelationStatus.ABANDONED))


def is_idea_status(status) -> bool:
    """Return whether *status* is the open-ended Idea status."""
    return status == RelationStatus.IDEA


def is_terminal_status(status) -> bool:
    """Return whether *status* represents work that no longer needs action."""
    return status in TERMINAL_STATUSES


def is_given_status(status) -> bool:
    """Return whether *status* is the Given status."""
    return status == RelationStatus.GIVEN


def is_abandoned_status(status) -> bool:
    """Return whether *status* is the Abandoned status."""
    return status == RelationStatus.ABANDONED


def can_rate_status(status) -> bool:
    """Return whether a gift plan in *status* can carry a reaction rating."""
    return is_terminal_status(status)
