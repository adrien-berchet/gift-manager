"""Daily limit of AI runs, shared by all the AI features of a user."""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from gift_manager.models import GiftSuggestionGeneration
from gift_manager.suggestions.ai.client import AIClient


def daily_limit_reached(user) -> bool:
    """Return whether the user has no AI run left today.

    A run counts when it succeeded, or while it may still be in progress.
    """
    now = timezone.now()
    today_start = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    timeout = float(getattr(settings, "GIFT_SUGGESTIONS_AI_TIMEOUT", 15.0))
    in_flight_window = now - timedelta(seconds=int(timeout * 2))
    count = (
        GiftSuggestionGeneration.objects.filter(user=user, created_at__gte=today_start)
        .filter(Q(succeeded=True) | Q(succeeded=False, created_at__gte=in_flight_window))
        .count()
    )
    return count >= getattr(settings, "GIFT_SUGGESTIONS_AI_DAILY_LIMIT", 20)


def reserve_generation(
    user, client: AIClient, prompt_version: int, **recipient
) -> GiftSuggestionGeneration | None:
    """Record a run that is about to start, or return None when the daily limit is reached."""
    with transaction.atomic():
        # Two requests at the same time must not both take the last run
        get_user_model().objects.select_for_update().get(pk=user.pk)
        if daily_limit_reached(user):
            return None
        return GiftSuggestionGeneration.objects.create(
            user=user,
            prompt_version=prompt_version,
            model=getattr(client, "model", ""),
            **recipient,
        )
