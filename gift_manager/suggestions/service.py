"""Gift suggestion service for catalogue recommendations and plan creation."""

import logging
import time
import uuid
from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Prefetch
from django.db.models import Q
from django.db.models import QuerySet
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _

from gift_manager.metadata_visibility import VisibleMetadata
from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import GiftSuggestion
from gift_manager.models import GiftSuggestionGeneration
from gift_manager.models import GiftTag
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Relation
from gift_manager.plan_coordination import default_surprise_for
from gift_manager.services import PermissionService
from gift_manager.statuses import RelationStatus
from gift_manager.statuses import is_abandoned_status
from gift_manager.suggestions.ai.client import get_ai_client
from gift_manager.suggestions.ai.prompt import PROMPT_VERSION
from gift_manager.suggestions.ai.strategy import AIStrategy
from gift_manager.suggestions.catalogue import CatalogueStrategy
from gift_manager.suggestions.history import RecipientHistory
from gift_manager.suggestions.history import build_preference_profile
from gift_manager.suggestions.history import build_recipient_history
from gift_manager.suggestions.names import normalize_gift_name
from gift_manager.suggestions.quota import daily_limit_reached
from gift_manager.suggestions.quota import reserve_generation
from gift_manager.suggestions.types import SuggestionCandidate
from gift_manager.suggestions.types import SuggestionContext
from gift_manager.templatetags.custom_filters import CURRENCY_SYMBOLS

logger = logging.getLogger(__name__)

CATALOGUE_PAGE_SIZE = 5
CATALOGUE_FIRST_PAGE_WITH_AI = 3
AI_BATCH_SIZE = 2
AI_MAX_VISIBLE = 6


def budget_label(budget: str, user) -> str:
    """Return a budget of the AI ideas in the currency of the user, such as "30-75€"."""
    symbol = CURRENCY_SYMBOLS[user.profile.currency]
    # Letter codes such as "CHF" need a space after the amount, symbols do not
    separator = "\u00a0" if symbol.isalpha() else ""
    return f"{GiftSuggestionGeneration.Budget(budget).label}{separator}{symbol}"


def normalize_dismiss_input(reason: str = "", comment: str = "") -> tuple[str, str]:
    """Normalize dismissal reason and comment.

    Infers 'custom' if a note is provided without reason.
    """
    reason = (reason or "").strip()
    comment = (comment or "").strip()[: GiftSuggestion.DISMISS_COMMENT_MAX_LENGTH]
    valid_reasons = set(GiftSuggestion.DismissReason.values)
    if reason and reason not in valid_reasons:
        reason = ""
    if comment and not reason:
        reason = GiftSuggestion.DismissReason.CUSTOM
    elif reason == GiftSuggestion.DismissReason.CUSTOM and not comment:
        reason = ""
    return reason, comment


_DEFAULT = object()


@dataclass(frozen=True)
class CataloguePage:
    """A single page of catalogue candidates."""

    candidates: list[SuggestionCandidate]
    next_offset: int | None


@dataclass(frozen=True)
class AIBlock:
    """A block of AI suggestions with status notices."""

    ideas: list[GiftSuggestion]
    notice: str | None
    can_request_more: bool


class GiftSuggestionService:
    """Coordinates suggestion scoring, pagination, and user plan actions."""

    def __init__(self, user, recipient: Person | PersonGroup, *, ai_client=_DEFAULT):
        if ai_client is _DEFAULT:
            ai_client = get_ai_client()
        self.user = user
        self.recipient = recipient
        self.ai_client = ai_client

    @property
    def ai_enabled(self) -> bool:
        """Return whether an AI ideas provider is active."""
        return self.ai_client is not None

    def _recipient_filter(self) -> dict[str, Person | PersonGroup]:
        if isinstance(self.recipient, Person):
            return {"person": self.recipient}
        return {"group": self.recipient}

    def _excluded_gift_ids(self, history: RecipientHistory) -> frozenset[int]:
        """Return the gifts planned for the recipient, or already accepted or dismissed."""
        user_catalogue_gift_ids = set(
            GiftSuggestion.objects.filter(
                user=self.user,
                source=GiftSuggestion.Source.CATALOGUE,
                state__in=[GiftSuggestion.State.DISMISSED, GiftSuggestion.State.ACCEPTED],
                **self._recipient_filter(),
            ).values_list("gift_id", flat=True)
        )
        return frozenset(history.planned_gift_ids | user_catalogue_gift_ids)

    def _locked_ai_suggestion(self, suggestion_uuid: uuid.UUID, **filters) -> GiftSuggestion:
        """Return the user's AI suggestion for the recipient, locked until the transaction ends.

        Raises a 404 when it does not exist or does not match ``filters``.
        """
        try:
            return GiftSuggestion.objects.select_for_update().get(
                suggestion_id=suggestion_uuid,
                user=self.user,
                source=GiftSuggestion.Source.AI,
                **self._recipient_filter(),
                **filters,
            )
        except GiftSuggestion.DoesNotExist:
            raise Http404(_("Suggestion not found.")) from None

    def _existing_plans(self, gift: Gift) -> QuerySet[Relation]:
        """Return the accessible plans of the gift made directly for the recipient."""
        plans = Relation.objects.accessible_by(self.user)
        if isinstance(self.recipient, Person):
            return plans.filter(person=self.recipient, gift=gift, group__isnull=True)
        return plans.filter(group=self.recipient, gift=gift, person__isnull=True)

    def catalogue_page(self, offset: int = 0) -> CataloguePage:
        """Return a page of ranked catalogue suggestions."""
        page_size = (
            CATALOGUE_FIRST_PAGE_WITH_AI
            if (offset == 0 and self.ai_enabled)
            else CATALOGUE_PAGE_SIZE
        )

        history = build_recipient_history(self.user, self.recipient)
        rec_filter = self._recipient_filter()
        excluded_gift_ids = self._excluded_gift_ids(history)

        blocked_names = frozenset(
            GiftSuggestion.objects.filter(
                user=self.user,
                state=GiftSuggestion.State.DISMISSED,
                **rec_filter,
            ).values_list("normalized_name", flat=True)
        )

        ctx = SuggestionContext(
            user=self.user,
            recipient=self.recipient,
            history=history,
            excluded_gift_ids=excluded_gift_ids,
            blocked_names=blocked_names,
        )

        candidates = CatalogueStrategy().suggest(ctx, limit=offset + page_size + 1)
        page_candidates = candidates[offset : offset + page_size]
        has_next = len(candidates) > offset + page_size
        next_offset = (offset + page_size) if has_next else None

        return CataloguePage(candidates=page_candidates, next_offset=next_offset)

    def _ai_context(
        self,
        occasion: str = "",
        budget: str = "",
        hint: str = "",
    ) -> SuggestionContext:
        history = build_recipient_history(self.user, self.recipient)
        rec_filter = self._recipient_filter()
        excluded_gift_ids = self._excluded_gift_ids(history)

        planned_gift_names = set(
            Gift.objects.filter(pk__in=history.planned_gift_ids).values_list("name", flat=True)
        )
        ai_suggestion_names = set(
            GiftSuggestion.objects.filter(
                user=self.user,
                source=GiftSuggestion.Source.AI,
                **rec_filter,
            ).values_list("normalized_name", flat=True)
        )
        dismissed_catalogue_names = set(
            GiftSuggestion.objects.filter(
                user=self.user,
                source=GiftSuggestion.Source.CATALOGUE,
                state=GiftSuggestion.State.DISMISSED,
                **rec_filter,
            ).values_list("normalized_name", flat=True)
        )
        blocked_names = frozenset(
            {normalize_gift_name(name) for name in planned_gift_names if name}
            | {s for s in ai_suggestion_names if s}
            | {s for s in dismissed_catalogue_names if s}
        )

        visible_tag_ids = set(GiftTag.objects.accessible_by(self.user).values_list("pk", flat=True))
        preference_profile = build_preference_profile(self.user, history, visible_tag_ids)

        return SuggestionContext(
            user=self.user,
            recipient=self.recipient,
            history=history,
            excluded_gift_ids=excluded_gift_ids,
            blocked_names=blocked_names,
            occasion=occasion,
            budget=budget,
            hint=hint,
            preference_profile=preference_profile,
        )

    def _get_pending_ai_ideas(self) -> list[GiftSuggestion]:
        rec_filter = self._recipient_filter()
        return list(
            GiftSuggestion.objects.filter(
                user=self.user,
                source=GiftSuggestion.Source.AI,
                state=GiftSuggestion.State.PENDING,
                **rec_filter,
            )
            .prefetch_related("tags")
            .order_by("-generation__created_at", "-score", "pk")[:AI_MAX_VISIBLE]
        )

    def ai_block(self) -> AIBlock:
        """Return the current block of AI suggestions without auto-generating."""
        if not self.ai_enabled:
            return AIBlock(ideas=[], notice=None, can_request_more=False)

        ideas = self._get_pending_ai_ideas()
        limit_reached = daily_limit_reached(self.user)
        return AIBlock(
            ideas=ideas,
            notice="limit" if limit_reached else None,
            can_request_more=not limit_reached,
        )

    def request_more_ideas(
        self,
        count: int = AI_BATCH_SIZE,
        occasion: str = "",
        budget: str = "",
        hint: str = "",
        event: Event | None = None,
    ) -> AIBlock:
        """Generate another batch of AI ideas, subject to the daily limit.

        ``occasion`` is the name sent to the provider, and ``event`` the one of the future plans.
        """
        if not self.ai_enabled:
            return AIBlock(ideas=[], notice=None, can_request_more=False)

        count = max(1, min(count, 5))
        rec_filter = self._recipient_filter()
        generation = reserve_generation(
            self.user, self.ai_client, PROMPT_VERSION, event=event, budget=budget, **rec_filter
        )
        if generation is None:
            ideas = self._get_pending_ai_ideas()
            return AIBlock(ideas=ideas, notice="limit", can_request_more=False)

        start_time = time.monotonic()
        try:
            strategy = AIStrategy(self.ai_client)
            ctx = self._ai_context(occasion=occasion, budget=budget, hint=hint)
            candidates = strategy.suggest(ctx, limit=count)
            duration_ms = int((time.monotonic() - start_time) * 1000)
        except Exception:
            duration_ms = int((time.monotonic() - start_time) * 1000)
            generation.duration_ms = duration_ms
            generation.save(update_fields=["duration_ms"])
            logger.exception(
                "AI suggestion generation failed for user %s on recipient %s",
                self.user.pk,
                self.recipient.pk,
            )
            ideas = self._get_pending_ai_ideas()
            return AIBlock(ideas=ideas, notice="unavailable", can_request_more=True)

        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=self.user.pk)
            # Re-fetch existing normalized names for this user and recipient to catch any suggestion
            # created, accepted, or dismissed while the AI provider call was in flight.
            existing_blocked = set(
                GiftSuggestion.objects.filter(
                    user=self.user,
                    **rec_filter,
                ).values_list("normalized_name", flat=True)
            )
            existing_blocked.update(
                normalize_gift_name(name)
                for name in Gift.objects.filter(pk__in=ctx.history.planned_gift_ids).values_list(
                    "name", flat=True
                )
                if name
            )

            created_count = 0
            for cand in candidates:
                norm_name = normalize_gift_name(cand.name)
                if not norm_name or norm_name in existing_blocked:
                    continue
                existing_blocked.add(norm_name)

                sugg = GiftSuggestion.objects.create(
                    user=self.user,
                    source=GiftSuggestion.Source.AI,
                    state=GiftSuggestion.State.PENDING,
                    name=cand.name,
                    description=cand.description,
                    reason=cand.reason if isinstance(cand.reason, str) else cand.reason_text,
                    normalized_name=norm_name,
                    score=cand.score,
                    generation=generation,
                    **rec_filter,
                )
                if cand.tag_ids:
                    sugg.tags.set(cand.tag_ids)
                created_count += 1

            generation.succeeded = True
            generation.idea_count = created_count
            generation.duration_ms = duration_ms
            generation.save(update_fields=["succeeded", "idea_count", "duration_ms"])

        ideas = self._get_pending_ai_ideas()
        can_more = not daily_limit_reached(self.user)
        return AIBlock(ideas=ideas, notice=None, can_request_more=can_more)

    def accept_gift(self, gift_uuid: uuid.UUID) -> Relation:
        """Accept a catalogue suggestion and create an Idea plan for the recipient."""
        gift = get_object_or_404(Gift.objects.accessible_by(self.user), gift_id=gift_uuid)
        return self._create_idea_plan(gift, record_catalogue_acceptance=True)

    def dismiss_gift(
        self, gift_uuid: uuid.UUID, *, reason: str = "", comment: str = ""
    ) -> GiftSuggestion:
        """Dismiss a catalogue suggestion so it no longer appears."""
        gift = get_object_or_404(Gift.objects.accessible_by(self.user), gift_id=gift_uuid)
        reason, comment = normalize_dismiss_input(reason, comment)
        rec_filter = self._recipient_filter()
        suggestion, _ = GiftSuggestion.objects.update_or_create(
            user=self.user,
            gift=gift,
            source=GiftSuggestion.Source.CATALOGUE,
            **rec_filter,
            defaults={
                "state": GiftSuggestion.State.DISMISSED,
                "name": gift.name,
                "normalized_name": normalize_gift_name(gift.name),
                "dismiss_reason": reason,
                "dismiss_comment": comment,
            },
        )
        suggestion.tags.set(gift.tags.all())
        return suggestion

    def dismissed_count(self) -> int:
        """Return count of dismissed suggestions for this recipient."""
        accessible_gifts = Gift.objects.accessible_by(self.user)
        return (
            GiftSuggestion.objects.filter(
                user=self.user,
                state=GiftSuggestion.State.DISMISSED,
                **self._recipient_filter(),
            )
            .filter(Q(gift__isnull=True) | Q(gift__in=accessible_gifts))
            .count()
        )

    def dismissed_suggestions(self) -> list[GiftSuggestion]:
        """Return all dismissed suggestions for this recipient."""
        accessible_gifts = Gift.objects.accessible_by(self.user)
        visible_tag_ids = VisibleMetadata(self.user).tag_ids
        visible_gift_tags = Prefetch(
            "gift__tags",
            queryset=GiftTag.objects.filter(pk__in=visible_tag_ids),
        )
        visible_ai_tags = Prefetch(
            "tags",
            queryset=GiftTag.objects.filter(pk__in=visible_tag_ids),
        )
        return list(
            GiftSuggestion.objects.filter(
                user=self.user,
                state=GiftSuggestion.State.DISMISSED,
                **self._recipient_filter(),
            )
            .filter(Q(gift__isnull=True) | Q(gift__in=accessible_gifts))
            .select_related("gift")
            .prefetch_related(visible_ai_tags, visible_gift_tags)
            .order_by("-updated_at", "-created_at")
        )

    def restore_gift(self, gift_uuid: uuid.UUID) -> None:
        """Restore a dismissed catalogue gift so it becomes eligible for suggestions again."""
        gift = get_object_or_404(Gift.objects.accessible_by(self.user), gift_id=gift_uuid)
        rec_filter = self._recipient_filter()
        deleted, _by_model = GiftSuggestion.objects.filter(
            user=self.user,
            gift=gift,
            source=GiftSuggestion.Source.CATALOGUE,
            state=GiftSuggestion.State.DISMISSED,
            **rec_filter,
        ).delete()
        if not deleted:
            raise Http404(_("Suggestion not found."))

    def restore_suggestion(self, suggestion_uuid: uuid.UUID) -> None:
        """Restore a dismissed AI suggestion so it returns to pending ideas."""
        with transaction.atomic():
            suggestion = self._locked_ai_suggestion(
                suggestion_uuid, state=GiftSuggestion.State.DISMISSED
            )
            suggestion.state = GiftSuggestion.State.PENDING
            suggestion.dismiss_reason = ""
            suggestion.dismiss_comment = ""
            suggestion.save(
                update_fields=["state", "dismiss_reason", "dismiss_comment", "updated_at"]
            )

    def purge_gift(self, gift_uuid: uuid.UUID) -> None:
        """Completely purge a catalogue suggestion dismissal record."""
        self.restore_gift(gift_uuid)

    def purge_suggestion(self, suggestion_uuid: uuid.UUID) -> None:
        """Completely purge an AI suggestion record from history so the AI can suggest it again."""
        with transaction.atomic():
            suggestion = self._locked_ai_suggestion(
                suggestion_uuid, state=GiftSuggestion.State.DISMISSED
            )
            suggestion.delete()

    def _reconcile_existing_gift(self, name: str) -> Gift | None:
        """Find an existing accessible gift matching the normalized suggestion name."""
        norm_name = normalize_gift_name(name)
        if not norm_name:
            return None

        # Fast path: exact or case-insensitive DB match
        exact = Gift.objects.accessible_by(self.user).filter(name__iexact=name.strip()).first()
        if exact is not None and normalize_gift_name(exact.name) == norm_name:
            return exact

        # Fallback: lightweight scan of (pk, name) tuples avoiding full model loading
        for gift_pk, gift_name in (
            Gift.objects.accessible_by(self.user).values_list("pk", "name").iterator()
        ):
            if normalize_gift_name(gift_name) == norm_name:
                return Gift.objects.get(pk=gift_pk)

        return None

    def accept_suggestion(self, suggestion_uuid: uuid.UUID) -> Relation:
        """Accept an AI gift idea, create the Gift and Relation plan."""
        with transaction.atomic():
            suggestion = self._locked_ai_suggestion(suggestion_uuid)
            if suggestion.state == GiftSuggestion.State.DISMISSED:
                raise Http404(_("Suggestion not found."))

            if suggestion.state == GiftSuggestion.State.ACCEPTED:
                if (
                    suggestion.gift_id
                    and not Gift.objects.accessible_by(self.user)
                    .filter(pk=suggestion.gift_id)
                    .exists()
                ):
                    raise Http404(_("Suggestion not found."))
                plan = self._get_existing_plan(suggestion.gift)
                if plan is not None:
                    return plan
                return self._create_idea_plan(
                    suggestion.gift,
                    record_catalogue_acceptance=False,
                    generation=suggestion.generation,
                )

            existing_gift = self._reconcile_existing_gift(suggestion.name)
            if existing_gift is not None:
                gift = existing_gift
            else:
                gift = Gift.objects.create(
                    name=suggestion.name,
                    comment=suggestion.description,
                )
                visible_tag_ids = VisibleMetadata(self.user).tag_ids
                sugg_tag_ids = set(suggestion.tags.values_list("pk", flat=True))
                valid_tag_ids = sugg_tag_ids & visible_tag_ids
                if valid_tag_ids:
                    gift.tags.set(valid_tag_ids)

                PermissionService.create_or_update_permission(
                    self.user, gift, permission_level=PermissionLevel.OWNER, object_attr="gift"
                )

            plan = self._create_idea_plan(
                gift, record_catalogue_acceptance=False, generation=suggestion.generation
            )

            suggestion.state = GiftSuggestion.State.ACCEPTED
            suggestion.gift = gift
            suggestion.save(update_fields=["state", "gift"])

            return plan

    def dismiss_suggestion(
        self, suggestion_uuid: uuid.UUID, *, reason: str = "", comment: str = ""
    ) -> GiftSuggestion:
        """Dismiss an AI suggestion so it no longer appears."""
        reason, comment = normalize_dismiss_input(reason, comment)
        with transaction.atomic():
            suggestion = self._locked_ai_suggestion(suggestion_uuid)
            if suggestion.state == GiftSuggestion.State.ACCEPTED:
                raise Http404(_("Suggestion not found."))

            if suggestion.state != GiftSuggestion.State.DISMISSED:
                suggestion.state = GiftSuggestion.State.DISMISSED
            suggestion.dismiss_reason = reason
            suggestion.dismiss_comment = comment
            suggestion.save(
                update_fields=["state", "dismiss_reason", "dismiss_comment", "updated_at"]
            )
            return suggestion

    def _upsert_accepted_suggestion(self, gift: Gift) -> None:
        rec_filter = self._recipient_filter()
        GiftSuggestion.objects.update_or_create(
            user=self.user,
            gift=gift,
            source=GiftSuggestion.Source.CATALOGUE,
            **rec_filter,
            defaults={
                "state": GiftSuggestion.State.ACCEPTED,
                "normalized_name": normalize_gift_name(gift.name),
            },
        )

    def _get_existing_plan(self, gift: Gift | None) -> Relation | None:
        if gift is None:
            return None
        existing_plans = self._existing_plans(gift)
        for plan in existing_plans:
            if not is_abandoned_status(plan.status):
                return plan
        return existing_plans.first()

    def _requested_plan_values(self, generation: GiftSuggestionGeneration | None) -> dict:
        """Return the occasion and the budget that the ideas of this run were asked for."""
        if generation is None:
            return {}
        values = {}
        event = Event.objects.accessible_by(self.user).filter(pk=generation.event_id).first()
        if event is not None:
            person = self.recipient if isinstance(self.recipient, Person) else None
            occasion = event.next_occasion(person, timezone.localdate(generation.created_at))
            # An idea can be accepted after the occasion it was asked for: the plan must not move
            # to the one of the next year
            if occasion is not None and occasion >= timezone.localdate():
                values["event"] = event
        if generation.budget:
            # Not in the price: a range says nothing of what this gift costs
            values["comment"] = _("Budget: %(budget)s") % {
                "budget": budget_label(generation.budget, self.user)
            }
        return values

    def _create_idea_plan(
        self,
        gift: Gift,
        *,
        record_catalogue_acceptance: bool = True,
        generation: GiftSuggestionGeneration | None = None,
    ) -> Relation:
        with transaction.atomic():
            if isinstance(self.recipient, Person):
                Person.objects.select_for_update().filter(pk=self.recipient.pk).first()
            else:
                PersonGroup.objects.select_for_update().filter(pk=self.recipient.pk).first()

            for plan in self._existing_plans(gift):
                if not is_abandoned_status(plan.status):
                    if record_catalogue_acceptance:
                        self._upsert_accepted_suggestion(gift)
                    return plan

            create_kwargs = (
                {"person": self.recipient}
                if isinstance(self.recipient, Person)
                else {"group": self.recipient}
            )
            plan = Relation.objects.create(
                gift=gift,
                status=RelationStatus.IDEA,
                is_surprise=default_surprise_for(self.recipient, self.user),
                **create_kwargs,
                **self._requested_plan_values(generation),
            )
            PermissionService.create_or_update_permission(
                self.user, plan, permission_level=PermissionLevel.OWNER, object_attr="relation"
            )
            if record_catalogue_acceptance:
                self._upsert_accepted_suggestion(gift)
            return plan
