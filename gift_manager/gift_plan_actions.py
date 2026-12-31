"""Shared helpers for gift-plan card quick actions."""

from datetime import date
from datetime import datetime
from datetime import timedelta

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext

from gift_manager import wishlist
from gift_manager.models import Event
from gift_manager.models import Relation
from gift_manager.models import Wish
from gift_manager.services import PermissionService
from gift_manager.sharing_service import RelationExposureDenied
from gift_manager.sharing_service import SharingService
from gift_manager.statuses import RelationStatus
from gift_manager.statuses import is_abandoned_status
from gift_manager.statuses import is_idea_status
from gift_manager.statuses import is_terminal_status
from gift_manager.validators import parse_day

ACTION_STATUSES = {
    "given": RelationStatus.GIVEN,
    "purchased": RelationStatus.PURCHASED,
    "planned": RelationStatus.PLANNED,
    "abandoned": RelationStatus.ABANDONED,
}


def _status_action(name: str, label: str, icon: str, button_class: str) -> dict:
    """Return metadata for a status-changing card action."""
    return {
        "kind": "status",
        "name": name,
        "label": label,
        "icon": icon,
        "button_class": button_class,
    }


def _edit_action() -> dict:
    """Return metadata for the contextual full edit action."""
    return {
        "kind": "edit",
        "name": "add_details",
        "label": gettext("Add details"),
        "icon": "fa-pen-to-square",
        "button_class": "btn-primary",
    }


def _date_action() -> dict:
    """Return metadata for the direct date-setting action."""
    return {
        "kind": "date",
        "name": "set_date",
        "label": gettext("Set date"),
        "icon": "fa-calendar-plus",
        "button_class": "btn-outline-primary",
    }


def _planning_action() -> dict:
    """Return metadata for the direct planning action."""
    return {
        "kind": "planning",
        "name": "plan",
        "label": gettext("Plan"),
        "icon": "fa-calendar-check",
        "button_class": "btn-outline-primary",
    }


def gift_plan_requires_planning_fields(relation) -> bool:
    """Return whether the relation should have concrete planning details."""
    return not is_idea_status(relation.status) and not is_terminal_status(relation.status)


def gift_plan_has_missing_event(relation) -> bool:
    """Return whether the relation needs an event to complete its planning details."""
    return gift_plan_requires_planning_fields(relation) and relation.event_id is None


def _given_action() -> dict:
    """Return metadata for the action that marks a plan as given."""
    return _status_action("given", gettext("Given"), "fa-circle-check", "btn-success")


def _purchased_action() -> dict:
    """Return metadata for the action that marks a plan as purchased."""
    return _status_action(
        "purchased", gettext("Purchased"), "fa-bag-shopping", "btn-outline-primary"
    )


def build_gift_plan_quick_actions(
    relation, urgency_key: str, *, can_edit: bool, is_claimer: bool = False
) -> list[dict]:
    """Return the quick actions that should be shown for a gift-plan card.

    The user who claimed the plan buys and gives the gift: they can say so, one step after the
    other, even when they cannot edit the plan.
    """
    if not can_edit:
        if not is_claimer or is_terminal_status(relation.status):
            return []
        is_purchased = relation.status == RelationStatus.PURCHASED
        return [_given_action() if is_purchased else _purchased_action()]

    current_status_is_terminal = is_terminal_status(relation.status)
    needs_answer = urgency_key in {"overdue", "to_confirm", "due_soon"}
    actions = []

    if needs_answer and not current_status_is_terminal:
        actions.append(_given_action())

    if (
        urgency_key in {"overdue", "due_soon", "later"}
        and not current_status_is_terminal
        and relation.status != RelationStatus.PURCHASED
    ):
        actions.append(_purchased_action())

    if needs_answer and gift_plan_has_missing_event(relation):
        actions.append(_edit_action())

    if urgency_key == "needs_details":
        actions.append(_edit_action())
        if relation.gift_date is None:
            actions.append(_date_action())

    if urgency_key == "ideas" and not current_status_is_terminal:
        if relation.status != RelationStatus.PLANNED:
            actions.append(_planning_action())
        actions.append(
            _status_action(
                "abandoned",
                gettext("Abandon"),
                "fa-ban",
                "btn-outline-secondary",
            )
        )

    return actions


def gift_plan_has_contextual_edit_action(actions: list[dict]) -> bool:
    """Return whether quick actions already include an edit-panel action."""
    return any(action["kind"] == "edit" for action in actions)


QUICK_ACTION_UNDO_SALT = "gift_manager.relation_quick_action_undo"
QUICK_ACTION_UNDO_MAX_AGE = 300
UNDOABLE_QUICK_ACTIONS = frozenset(("given", "purchased", "abandoned", "set_date"))
REACTION_PROMPT_ACTIONS = frozenset(("given", "abandoned"))


def past_plan_urgency_key(relation) -> str:
    """Return the urgency bucket of a plan whose gift day is past.

    An idea is no commitment: it is never late. A gift that was ready was most likely given:
    only the user can tell.
    """
    if is_idea_status(relation.status):
        return "ideas"
    return "to_confirm" if relation.status == RelationStatus.PURCHASED else "overdue"


def gift_plan_urgency_key(relation, *, today=None, window_days=7) -> str:
    """Return the urgency bucket for a gift plan.

    Only the last days of an idea make it urgent, when it is time to choose.
    """
    today = today or timezone.localdate()
    is_idea = is_idea_status(relation.status)
    if is_terminal_status(relation.status):
        urgency_key = "completed"
    elif relation.gift_date is None:
        urgency_key = "ideas" if is_idea else "needs_details"
    elif relation.gift_date < today:
        urgency_key = past_plan_urgency_key(relation)
    elif relation.gift_date <= today + timedelta(days=window_days):
        urgency_key = "due_soon"
    elif is_idea:
        urgency_key = "ideas"
    elif gift_plan_requires_planning_fields(relation) and relation.event_id is None:
        urgency_key = "needs_details"
    else:
        urgency_key = "later"
    return urgency_key


def gift_plan_has_missing_gift_date(relation) -> bool:
    """Return whether an active gift plan is missing a gift day."""
    return gift_plan_requires_planning_fields(relation) and relation.gift_date is None


def relation_undo_state(relation, *, field: str) -> dict:
    """Return the JSON-safe values an undo token tracks for a relation."""
    if field == "gift_date":
        return {"gift_date": relation.gift_date.isoformat() if relation.gift_date else None}
    changed_at = relation.status_changed_at
    revealed_at = relation.revealed_at
    return {
        "status": relation.status,
        "status_changed_at": changed_at.isoformat() if changed_at else None,
        # Marking a plan as given can change its day
        "gift_date": relation.gift_date.isoformat() if relation.gift_date else None,
        "occasion_date": relation.occasion_date.isoformat() if relation.occasion_date else None,
        # A reaction saved meanwhile must block the undo: it would stay on the reverted plan
        "reaction_rating": relation.reaction_rating,
        "reaction_note": relation.reaction_note or "",
        # Revealing creates a permanent snapshot, so reverting the status afterward is invalid
        "revealed_at": revealed_at.isoformat() if revealed_at else None,
    }


def build_quick_action_undo(changes: list[tuple[Relation, dict]], user, action: str) -> dict:
    """Return the notification payload that lets the user revert a quick action.

    ``changes`` holds each changed plan with its ``relation_undo_state`` before the action.
    """
    field = "gift_date" if action == "set_date" else "status"
    token = signing.dumps(
        {
            "user": user.pk,
            "changes": [
                {
                    "relation": str(relation.relation_id),
                    "field": field,
                    "previous": previous,
                    "current": relation_undo_state(relation, field=field),
                }
                for relation, previous in changes
            ],
        },
        salt=QUICK_ACTION_UNDO_SALT,
        # It is sent in a response header, whose size the reverse proxy limits
        compress=True,
    )
    return {
        "url": reverse("gift_manager:relation_quick_action_undo"),
        "token": token,
        "label": gettext("Undo"),
    }


def available_relation_quick_action_names(
    relation, *, can_edit: bool, is_claimer: bool
) -> set[str]:
    """Return POST-capable quick action names for the relation's current card bucket."""
    urgency_key = gift_plan_urgency_key(relation)
    actions = build_gift_plan_quick_actions(
        relation, urgency_key, can_edit=can_edit, is_claimer=is_claimer
    )
    return {action["name"] for action in actions if action["kind"] != "edit"}


def set_relation_quick_action_gift_date(relation, gift_date_value: str | None) -> None:
    """Set a relation gift day from a quick-action date value."""
    gift_date = parse_day(gift_date_value)
    if gift_date is None:
        raise ValueError
    relation.gift_date = gift_date
    relation.save(update_fields=["gift_date"])


def set_relation_quick_action_status(relation, action: str) -> None:
    """Set a relation status for a status quick action."""
    relation.status = ACTION_STATUSES[action]
    relation.save(update_fields=["status"])


def set_relation_quick_action_plan(
    relation,
    user,
    *,
    event_id: str | None,
    gift_date_value: str | None,
) -> None:
    """Set concrete planning fields and mark an idea as planned."""
    gift_date = parse_day(gift_date_value)
    if not event_id or gift_date is None:
        raise ValueError

    try:
        event = Event.objects.accessible_by(user).get(event_id=event_id)
    except (Event.DoesNotExist, ValidationError, ValueError) as exc:
        raise ValueError from exc

    previous_related_ids = SharingService.relation_related_ids(relation)
    # An occasion to come was chosen for this event: another gift day does not change it
    keeps_occasion = (
        relation.event == event
        and relation.occasion_date is not None
        and relation.occasion_date >= timezone.localdate()
    )
    relation.status = RelationStatus.PLANNED
    relation.event = event
    relation.gift_date = gift_date
    relation.gift_day_is_chosen = True
    if not keeps_occasion:
        relation.occasion_date = event.default_occasion(relation.person, gift_date)
    with transaction.atomic():
        # The new event is shown to everyone the gift plan is shared with
        SharingService.cascade_relation_reassignment(user, relation, previous_related_ids)
        relation.save(update_fields=["status", "event", "gift_date"])


def apply_relation_quick_action(relation, user, action: str, post_data) -> str:
    """Apply a validated quick action and return its success message."""
    if action == "plan":
        try:
            set_relation_quick_action_plan(
                relation,
                user,
                event_id=post_data.get("event"),
                gift_date_value=post_data.get("gift_date"),
            )
        except ValueError as exc:
            msg = gettext("Choose a valid event and gift day.")
            raise ValueError(msg) from exc
        except RelationExposureDenied as exc:
            raise ValueError(str(exc.message)) from exc
        return gettext('Gift plan moved to "To prepare".')

    if action == "set_date":
        try:
            set_relation_quick_action_gift_date(relation, post_data.get("gift_date"))
        except ValueError as exc:
            msg = gettext("Choose a valid gift day.")
            raise ValueError(msg) from exc
        return gettext("Gift day updated.")

    set_relation_quick_action_status(relation, action)
    messages = {
        "given": gettext("Gift plan marked as given."),
        "purchased": gettext("Gift plan marked as purchased."),
        "planned": gettext('Gift plan moved to "To prepare".'),
        "abandoned": gettext("Gift plan abandoned."),
    }
    return messages[action]


def restore_relation_from_undo(relation, change: dict) -> bool:
    """Restore the previous values when the relation still matches the undone state."""
    field = change["field"]
    if relation_undo_state(relation, field=field) != change["current"]:
        return False

    previous = change["previous"]
    if field == "gift_date":
        updates = {
            "gift_date": date.fromisoformat(previous["gift_date"])
            if previous["gift_date"]
            else None
        }
        Relation.objects.filter(pk=relation.pk).update(**updates)
        return True

    with transaction.atomic():
        if relation.wish_id is not None:
            wish = Wish.objects.select_for_update().filter(pk=relation.wish_id).first()
            # "Abandon" is only offered on a plan that is not closed, so undoing it revives the plan
            if wish is not None and is_abandoned_status(relation.status):
                owner_ids = PermissionService.owner_user_ids(relation)
                if wish.claimed_by_id is not None and wish.claimed_by_id not in owner_ids:
                    return False

        changed_at = previous["status_changed_at"]
        updates = {
            "status": previous["status"],
            "status_changed_at": datetime.fromisoformat(changed_at) if changed_at else None,
            "gift_date": previous["gift_date"],
            "occasion_date": previous["occasion_date"],
        }
        # A queryset update keeps status_changed_at: save() would stamp it with now().
        Relation.objects.filter(pk=relation.pk).update(**updates)

        if relation.wish_id is not None:
            wishlist.sync_wish_on_plan_change(relation)

    return True
