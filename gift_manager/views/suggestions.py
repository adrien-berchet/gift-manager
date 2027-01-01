"""Views for recipient gift plan suggestions.

Each view serves a person route and a group route. ``is_person`` comes from the URL
configuration, never from the request.
"""

import dataclasses
import uuid

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.http import HttpResponse
from django.http import HttpResponseBadRequest
from django.http import HttpResponseNotAllowed
from django.shortcuts import get_object_or_404
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET
from django.views.decorators.http import require_POST

from gift_manager.metadata_visibility import are_notes_hidden
from gift_manager.models import GiftSuggestion
from gift_manager.models import GiftSuggestionGeneration
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Wish
from gift_manager.person_profile import append_person_provenance_note
from gift_manager.person_profile import promote_tags_to_person_interests
from gift_manager.person_profile import promotion_target
from gift_manager.services import PermissionService
from gift_manager.suggestions.catalogue import describe_reason
from gift_manager.suggestions.occasions import get_upcoming_occasions
from gift_manager.suggestions.service import AI_BATCH_SIZE
from gift_manager.suggestions.service import GiftSuggestionService
from gift_manager.suggestions.service import budget_label
from gift_manager.suggestions.service import normalize_dismiss_input
from gift_manager.views.base import HTMXResponseMixin
from gift_manager.wishlist import get_available_wishes

SUGGESTIONS_SECTION_TEMPLATE = "gift_manager/includes/gift_suggestions_section.html"
CATALOGUE_ITEMS_TEMPLATE = "gift_manager/includes/gift_suggestions_catalogue_items.html"
AI_BLOCK_TEMPLATE = "gift_manager/includes/gift_suggestions_ai_block.html"
DISMISSED_PANEL_TEMPLATE = "gift_manager/includes/gift_suggestions_dismissed_panel.html"


def suggestions_url_for(recipient: Person | PersonGroup) -> str:
    """Return the base suggestions URL for a recipient."""
    if isinstance(recipient, Person):
        return reverse("gift_manager:person_suggestions", kwargs={"pk": recipient.person_id})
    return reverse("gift_manager:person_group_suggestions", kwargs={"pk": recipient.group_id})


def ideas_url_for(recipient: Person | PersonGroup) -> str:
    """Return the ideas URL for a recipient."""
    if isinstance(recipient, Person):
        return reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": recipient.person_id})
    return reverse("gift_manager:person_group_suggestion_ideas", kwargs={"pk": recipient.group_id})


def dismissed_url_for(recipient: Person | PersonGroup) -> str:
    """Return the dismissed suggestions URL for a recipient."""
    if isinstance(recipient, Person):
        return reverse(
            "gift_manager:person_suggestions_dismissed", kwargs={"pk": recipient.person_id}
        )
    return reverse(
        "gift_manager:person_group_suggestions_dismissed", kwargs={"pk": recipient.group_id}
    )


def restore_url_for(recipient: Person | PersonGroup) -> str:
    """Return the restore suggestion URL for a recipient."""
    if isinstance(recipient, Person):
        return reverse("gift_manager:person_suggestion_restore", kwargs={"pk": recipient.person_id})
    return reverse(
        "gift_manager:person_group_suggestion_restore", kwargs={"pk": recipient.group_id}
    )


def purge_url_for(recipient: Person | PersonGroup) -> str:
    """Return the purge suggestion URL for a recipient."""
    if isinstance(recipient, Person):
        return reverse("gift_manager:person_suggestion_purge", kwargs={"pk": recipient.person_id})
    return reverse("gift_manager:person_group_suggestion_purge", kwargs={"pk": recipient.group_id})


def _is_section_refresh(request) -> bool:
    """Whether the section asks for itself again (see ``_render_suggestions``)."""
    return request.GET.get("refresh") == "1"


def _get_recipient_or_404(user, pk: uuid.UUID, *, is_person: bool) -> Person | PersonGroup:
    if is_person:
        return get_object_or_404(Person.objects.accessible_by(user), person_id=pk)
    return get_object_or_404(PersonGroup.objects.accessible_by(user), group_id=pk)


def _posted_target(request) -> tuple[str, uuid.UUID] | None:
    """Return what a suggestion action is about: ``("gift", id)`` or ``("suggestion", id)``.

    None when the request names neither or both. A malformed id is a 404, like an unknown one.
    """
    gift_raw = request.POST.get("gift")
    suggestion_raw = request.POST.get("suggestion")
    if bool(gift_raw) == bool(suggestion_raw):
        return None
    kind, raw_id = ("gift", gift_raw) if gift_raw else ("suggestion", suggestion_raw)
    try:
        return kind, uuid.UUID(raw_id)
    except ValueError:
        raise Http404 from None


def _is_htmx(request) -> bool:
    return getattr(request, "htmx", False) or request.headers.get("HX-Request") == "true"


def _redirect_to_recipient(recipient: Person | PersonGroup) -> HttpResponse:
    """Redirect to the detail page of the recipient, after an action without HTMX."""
    if isinstance(recipient, Person):
        return redirect("gift_manager:person_detail", pk=recipient.person_id)
    return redirect("gift_manager:person_group_detail", pk=recipient.group_id)


def _wishes_to_suggest(user, recipient: Person | PersonGroup) -> list[Wish]:
    """Return the wishes the user can still fulfil, when the recipient is a friend's record."""
    if not isinstance(recipient, Person) or recipient.account is None:
        return []
    if not PermissionService.users_are_friends(user, recipient.account):
        return []
    return list(get_available_wishes(recipient.account, user))


def _render_suggestions(
    request, recipient: Person | PersonGroup, *, with_ai_ideas: bool = False
) -> HttpResponse:
    """Render the suggestions section, or the next catalogue items for a positive offset.

    The first load of the section loads its AI ideas afterwards. A section rendered again after
    an action comes ``with_ai_ideas``: loading them afterwards would shrink the ideas to their
    loading message for a moment, and move everything below them under the user's pointer.
    """
    raw_offset = request.GET.get("offset", 0)
    try:
        offset = int(raw_offset)
        offset = max(offset, 0)
    except (ValueError, TypeError):
        offset = 0

    surface = request.GET.get("surface", "")
    service = GiftSuggestionService(request.user, recipient)
    page = service.catalogue_page(offset=offset)

    candidates = [
        dataclasses.replace(c, reason_text=describe_reason(c.reason, recipient))
        for c in page.candidates
    ]

    context = {
        "recipient": recipient,
        "is_person": isinstance(recipient, Person),
        "candidates": candidates,
        "next_offset": page.next_offset,
        "suggestions_url": suggestions_url_for(recipient),
        "ideas_url": ideas_url_for(recipient) if service.ai_enabled else "",
        "dismissed_url": dismissed_url_for(recipient),
        "dismissed_count": service.dismissed_count(),
        "surface": surface,
        "ai_enabled": service.ai_enabled,
        "can_promote_to_profile": promotion_target(request.user, recipient) is not None,
    }

    if offset > 0:
        return render(request, CATALOGUE_ITEMS_TEMPLATE, context)
    context["wishes"] = _wishes_to_suggest(request.user, recipient)
    context["can_plan_wishes"] = bool(context["wishes"]) and (
        PermissionService.get_effective_permission(recipient, request.user)
        >= PermissionLevel.EDITOR
    )
    if with_ai_ideas and service.ai_enabled:
        context.update(_ai_block_context(request, recipient, service.ai_block(), surface=surface))
        context["ai_ideas_inline"] = True
    return render(request, SUGGESTIONS_SECTION_TEMPLATE, context)


@login_required
@require_GET
def recipient_suggestions(request, pk: uuid.UUID, *, is_person: bool) -> HttpResponse:
    """Return catalogue and AI suggestions for a person or a group."""
    recipient = _get_recipient_or_404(request.user, pk, is_person=is_person)
    return _render_suggestions(request, recipient, with_ai_ideas=_is_section_refresh(request))


def _ai_block_context(
    request,
    recipient: Person | PersonGroup,
    block,
    *,
    surface: str,
    occasion: str = "",
    budget: str = "",
    hint: str = "",
    upcoming_occasions=None,
) -> dict:
    if upcoming_occasions is None:
        upcoming_occasions = get_upcoming_occasions(request.user, recipient)

    valid_occasion_names = {occ["name"] for occ in upcoming_occasions}
    selected_occasion = occasion if occasion in valid_occasion_names else ""

    return {
        "recipient": recipient,
        "is_person": isinstance(recipient, Person),
        "block": block,
        "ideas_url": ideas_url_for(recipient),
        "surface": surface,
        "upcoming_occasions": upcoming_occasions,
        "selected_occasion": selected_occasion,
        "selected_budget": budget,
        "current_hint": hint,
        "budgets": [
            (value, budget_label(value, request.user))
            for value in GiftSuggestionGeneration.Budget.values
        ],
        "has_unused_notes": (
            isinstance(recipient, Person)
            and bool(recipient.notes)
            and not are_notes_hidden(recipient, request.user)
            and not request.user.profile.ai_share_person_notes
        ),
        "can_promote_to_profile": promotion_target(request.user, recipient) is not None,
    }


def _render_ai_block(
    request,
    recipient: Person | PersonGroup,
    block,
    occasion: str = "",
    budget: str = "",
    hint: str = "",
    upcoming_occasions=None,
) -> HttpResponse:
    surface = request.GET.get("surface") or request.POST.get("surface", "")
    context = _ai_block_context(
        request,
        recipient,
        block,
        surface=surface,
        occasion=occasion,
        budget=budget,
        hint=hint,
        upcoming_occasions=upcoming_occasions,
    )
    return render(request, AI_BLOCK_TEMPLATE, context)


@login_required
def recipient_suggestion_ideas(request, pk: uuid.UUID, *, is_person: bool) -> HttpResponse:
    """Return or generate AI ideas for a person or a group."""
    recipient = _get_recipient_or_404(request.user, pk, is_person=is_person)
    service = GiftSuggestionService(request.user, recipient)
    if request.method == "POST":
        count_raw = request.POST.get("count")
        occasion_raw = (request.POST.get("occasion") or "").strip()
        budget_raw = (request.POST.get("budget") or "").strip()
        hint = (request.POST.get("hint") or "").strip()[:120]

        upcoming_occasions = get_upcoming_occasions(request.user, recipient)
        events = {occ["name"]: occ["event"] for occ in upcoming_occasions}
        occasion = occasion_raw if occasion_raw in events else ""
        budget = budget_raw if budget_raw in GiftSuggestionGeneration.Budget.values else ""

        count = AI_BATCH_SIZE
        if count_raw is not None:
            try:
                count = max(1, min(int(count_raw), 5))
            except (ValueError, TypeError):
                count = AI_BATCH_SIZE
        block = service.request_more_ideas(
            count=count,
            occasion=occasion,
            budget=budget,
            hint=hint,
            event=events.get(occasion),
        )
        return _render_ai_block(
            request,
            recipient,
            block,
            occasion=occasion,
            budget=budget,
            hint=hint,
            upcoming_occasions=upcoming_occasions,
        )
    if request.method == "GET":
        block = service.ai_block()
        return _render_ai_block(request, recipient, block)
    return HttpResponseNotAllowed(["GET", "POST"])


@login_required
@require_POST
def recipient_suggestion_accept(request, pk: uuid.UUID, *, is_person: bool) -> HttpResponse:
    """Accept a suggestion for a person or a group and create an Idea plan."""
    recipient = _get_recipient_or_404(request.user, pk, is_person=is_person)
    target = _posted_target(request)
    if target is None:
        return HttpResponseBadRequest(_("Provide either gift or suggestion."))

    kind, target_id = target
    service = GiftSuggestionService(request.user, recipient)
    if kind == "gift":
        service.accept_gift(target_id)
    else:
        service.accept_suggestion(target_id)

    surface = request.POST.get("surface", "")
    if not _is_htmx(request):
        return _redirect_to_recipient(recipient)

    if surface == "page":
        response = HttpResponse(status=204)
        response["HX-Refresh"] = "true"
        return response

    response = _render_suggestions(request, recipient, with_ai_ideas=True)
    response["HX-Trigger"] = HTMXResponseMixin.build_hx_trigger_header(["list:update"])
    return response


def _promote_dismissal_to_profile(
    user,
    recipient: Person | PersonGroup,
    suggestion: GiftSuggestion,
    reason: str,
    comment: str,
) -> bool:
    target_person = promotion_target(user, recipient)
    if not target_person:
        return False

    item_name = (
        suggestion.gift.name if (suggestion.gift_id and suggestion.gift) else suggestion.name
    )
    tags = (
        suggestion.gift.tags.all()
        if (suggestion.gift_id and suggestion.gift)
        else suggestion.tags.all()
    )

    note_text = comment
    if not note_text and reason == GiftSuggestion.DismissReason.ALREADY_OWNED_OR_PRACTICED:
        note_text = _("Already owned or practiced")

    promoted = False
    if note_text and append_person_provenance_note(
        target_person,
        source_label=_("Suggestion"),
        item_name=item_name,
        text=note_text,
    ):
        promoted = True

    if reason == GiftSuggestion.DismissReason.ALREADY_OWNED_OR_PRACTICED:
        added_tags = promote_tags_to_person_interests(target_person, tags, user)
        if added_tags:
            promoted = True

    return promoted


@login_required
@require_POST
def recipient_suggestion_dismiss(request, pk: uuid.UUID, *, is_person: bool) -> HttpResponse:
    """Dismiss a suggestion for a person or a group."""
    recipient = _get_recipient_or_404(request.user, pk, is_person=is_person)
    target = _posted_target(request)
    if target is None:
        return HttpResponseBadRequest(_("Provide either gift or suggestion."))

    kind, target_id = target
    service = GiftSuggestionService(request.user, recipient)
    reason, comment = normalize_dismiss_input(
        request.POST.get("reason", ""), request.POST.get("comment", "")
    )

    if kind == "gift":
        suggestion = service.dismiss_gift(target_id, reason=reason, comment=comment)
    else:
        suggestion = service.dismiss_suggestion(target_id, reason=reason, comment=comment)

    promoted = False
    if request.POST.get("promote_to_profile") == "1":
        promoted = _promote_dismissal_to_profile(
            request.user, recipient, suggestion, reason, comment
        )

    if not _is_htmx(request):
        return _redirect_to_recipient(recipient)

    response = _render_suggestions(request, recipient, with_ai_ideas=True)
    if promoted:
        response["HX-Trigger"] = HTMXResponseMixin.build_hx_trigger_header(
            [
                {
                    "showNotification": {
                        "message": _("Preference remembered in recipient's profile."),
                        "type": "info",
                    }
                }
            ]
        )
    return response


def _render_dismissed_panel(request, recipient: Person | PersonGroup) -> HttpResponse:
    service = GiftSuggestionService(request.user, recipient)
    items = service.dismissed_suggestions()
    context = {
        "items": items,
        "restore_url": restore_url_for(recipient),
        "purge_url": purge_url_for(recipient),
    }
    return render(request, DISMISSED_PANEL_TEMPLATE, context)


def _dismissed_panel_updated(request, recipient: Person | PersonGroup) -> HttpResponse:
    """Answer an action of the dismissed panel: the new panel, or a redirect without HTMX."""
    if not _is_htmx(request):
        return _redirect_to_recipient(recipient)

    response = _render_dismissed_panel(request, recipient)
    response["HX-Trigger"] = HTMXResponseMixin.build_hx_trigger_header(["suggestions:refresh"])
    return response


@login_required
@require_GET
def recipient_suggestions_dismissed(request, pk: uuid.UUID, *, is_person: bool) -> HttpResponse:
    """Return the list of dismissed suggestions for a person or a group."""
    recipient = _get_recipient_or_404(request.user, pk, is_person=is_person)
    return _render_dismissed_panel(request, recipient)


@login_required
@require_POST
def recipient_suggestion_restore(request, pk: uuid.UUID, *, is_person: bool) -> HttpResponse:
    """Restore a dismissed suggestion for a person or a group."""
    recipient = _get_recipient_or_404(request.user, pk, is_person=is_person)
    target = _posted_target(request)
    if target is None:
        return HttpResponseBadRequest(_("Provide either gift or suggestion."))

    kind, target_id = target
    service = GiftSuggestionService(request.user, recipient)
    if kind == "gift":
        service.restore_gift(target_id)
    else:
        service.restore_suggestion(target_id)

    return _dismissed_panel_updated(request, recipient)


@login_required
@require_POST
def recipient_suggestion_purge(request, pk: uuid.UUID, *, is_person: bool) -> HttpResponse:
    """Permanently delete a dismissed suggestion record for a person or a group."""
    recipient = _get_recipient_or_404(request.user, pk, is_person=is_person)
    target = _posted_target(request)
    if target is None:
        return HttpResponseBadRequest(_("Provide either gift or suggestion."))

    kind, target_id = target
    service = GiftSuggestionService(request.user, recipient)
    if kind == "gift":
        service.purge_gift(target_id)
    else:
        service.purge_suggestion(target_id)

    return _dismissed_panel_updated(request, recipient)
