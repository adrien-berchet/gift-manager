"""Expected recipients models: a user's list of people and groups to plan a gift for, per event.

A list belongs to one user and is never shared, even when its event is: it does not go
through ``PermissionService``, and every read filters its people and groups with
``accessible_by``. It is not a gift plan (``Relation``), which needs a gift.
"""

from __future__ import annotations

from django.conf import settings
from django.core.validators import MaxValueValidator
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy

__all__ = [
    "DEFAULT_DASHBOARD_WINDOW_DAYS",
    "MAX_DASHBOARD_WINDOW_DAYS",
    "MIN_DASHBOARD_WINDOW_DAYS",
    "ExpectedRecipient",
    "ExpectedRecipientList",
]

DEFAULT_DASHBOARD_WINDOW_DAYS = 30
# At least the day before the event; a year is enough for yearly events
MIN_DASHBOARD_WINDOW_DAYS = 1
MAX_DASHBOARD_WINDOW_DAYS = 365


class ExpectedRecipientList(models.Model):
    """The people and groups one user expects to give a gift to at an event, and when."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="expected_recipient_lists",
    )
    event = models.ForeignKey(
        "gift_manager.Event",
        on_delete=models.CASCADE,
        related_name="expected_recipient_lists",
    )
    dashboard_window_days = models.PositiveSmallIntegerField(
        gettext_lazy("Show on the dashboard"),
        default=DEFAULT_DASHBOARD_WINDOW_DAYS,
        validators=[
            MinValueValidator(MIN_DASHBOARD_WINDOW_DAYS),
            MaxValueValidator(MAX_DASHBOARD_WINDOW_DAYS),
        ],
        help_text=gettext_lazy("Days before the event."),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = gettext_lazy("Expected recipient list")
        verbose_name_plural = gettext_lazy("Expected recipient lists")
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "event"], name="expected_recipient_list_unique_owner_event"
            ),
            models.CheckConstraint(
                condition=Q(
                    dashboard_window_days__gte=MIN_DASHBOARD_WINDOW_DAYS,
                    dashboard_window_days__lte=MAX_DASHBOARD_WINDOW_DAYS,
                ),
                name="expected_recipient_list_window_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.owner} - {self.event}"


class ExpectedRecipient(models.Model):
    """One person or one group of an expected recipient list.

    An expected group waits for a gift plan addressed to that group, like a gift plan's
    recipient: its members are not expected, and their own plans do not cover it.
    """

    recipient_list = models.ForeignKey(
        ExpectedRecipientList, on_delete=models.CASCADE, related_name="entries"
    )
    person = models.ForeignKey(
        "gift_manager.Person",
        on_delete=models.CASCADE,
        related_name="expected_entries",
        null=True,
        blank=True,
    )
    group = models.ForeignKey(
        "gift_manager.PersonGroup",
        on_delete=models.CASCADE,
        related_name="expected_entries",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = gettext_lazy("Expected recipient")
        verbose_name_plural = gettext_lazy("Expected recipients")
        constraints = [
            models.UniqueConstraint(
                fields=["recipient_list", "person"],
                name="expected_recipient_unique_person",
            ),
            models.UniqueConstraint(
                fields=["recipient_list", "group"],
                name="expected_recipient_unique_group",
            ),
            models.CheckConstraint(
                condition=Q(person__isnull=False, group__isnull=True)
                | Q(person__isnull=True, group__isnull=False),
                name="expected_recipient_person_xor_group",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.recipient_list} - {self.person or self.group}"
