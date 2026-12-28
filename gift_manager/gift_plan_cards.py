"""Presentation data for gift-plan cards shared by the Dashboard and workspace."""

from collections.abc import Sequence
from datetime import date
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext
from django.utils.translation import ngettext
from django.utils.translation import pgettext

from gift_manager.gift_plan_actions import build_gift_plan_quick_actions
from gift_manager.gift_plan_actions import gift_plan_has_contextual_edit_action
from gift_manager.gift_plan_actions import gift_plan_has_missing_event
from gift_manager.gift_plan_actions import gift_plan_requires_planning_fields
from gift_manager.gift_plan_actions import past_plan_urgency_key
from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.plan_repeat import duplicate_plan_url
from gift_manager.received_gifts import revealable_relation_pks
from gift_manager.services import PermissionService
from gift_manager.statuses import RelationStatus
from gift_manager.statuses import can_rate_status
from gift_manager.statuses import is_abandoned_status
from gift_manager.statuses import is_given_status
from gift_manager.statuses import is_idea_status
from gift_manager.statuses import is_terminal_status


def gift_plan_status_class(status) -> str:
    """Return the shared CSS status class for a gift-plan status."""
    return f"gift-plan-status--{RelationStatus(status).slug}"


GIFT_PLAN_DUE_DAYS_LIMIT = 13
GIFT_PLAN_DUE_WEEKS_LIMIT = 62


def gift_plan_due_relative_label(gift_date: date, today: date) -> str:
    """Return how far a gift day is from today, such as "in 6 days" or "3 weeks late".

    Days are used up to 13 days, weeks up to 62 days and calendar months after that,
    always rounded down, in both directions.
    """
    delta = (gift_date - today).days
    if delta == 0:
        return pgettext("gift day", "Today")
    if delta == 1:
        return pgettext("gift day", "Tomorrow")

    days = abs(delta)
    if days <= GIFT_PLAN_DUE_DAYS_LIMIT:
        count = days
        if delta > 0:
            label = ngettext("in %(count)s day", "in %(count)s days", count)
        else:
            label = ngettext("%(count)s day late", "%(count)s days late", count)
    elif days <= GIFT_PLAN_DUE_WEEKS_LIMIT:
        count = days // 7
        if delta > 0:
            label = ngettext("in %(count)s week", "in %(count)s weeks", count)
        else:
            label = ngettext("%(count)s week late", "%(count)s weeks late", count)
    else:
        span = relativedelta(max(gift_date, today), min(gift_date, today))
        count = span.years * 12 + span.months
        if delta > 0:
            label = ngettext("in %(count)s month", "in %(count)s months", count)
        else:
            label = ngettext("%(count)s month late", "%(count)s months late", count)
    return label % {"count": count}


def gift_plan_gift_date_display(gift_date: date, today: date) -> str:
    """Return a short gift day, with the year only when it is not the current year."""
    if gift_date.year == today.year:
        # Translators: PHP-style date format (Django "date" filter) for a day and a short month,
        # such as "Dec. 24". Keep the format characters, only change their order.
        date_pattern = pgettext("short date without year", "N j")
    else:
        # Translators: PHP-style date format (Django "date" filter) for a day, a short month and
        # a year, such as "Feb. 14, 2027". Keep the format characters, only change their order.
        date_pattern = pgettext("short date with year", "N j, Y")
    return date_format(gift_date, date_pattern)


def build_gift_plan_card(
    relation: Relation,
    *,
    urgency_key: str,
    permission: int,
    event_options: Sequence[Event] | None = None,
    can_reveal: bool = False,
    today: date | None = None,
) -> dict:
    """Build a card using the caller's grouping and resolved permission.

    Permission lookup stays with the caller so prefetched workspace permissions
    can be reused without adding a query for every card. ``today`` defaults to the
    local date and drives the relative gift day label.
    """
    if today is None:
        today = timezone.localdate()
    is_given = is_given_status(relation.status)
    # A given plan shows when it was given instead of its gift day
    shows_gift_date = relation.gift_date is not None and not is_given
    # "3 days late" would mean nothing for a given or abandoned plan, nor for an idea
    is_never_late = is_terminal_status(relation.status) or (
        is_idea_status(relation.status) and shows_gift_date and relation.gift_date < today
    )
    shows_relative_due = shows_gift_date and not is_never_late
    due_relative_label = ""
    if urgency_key == "to_confirm":
        due_relative_label = gettext("Given?")
    elif shows_relative_due:
        due_relative_label = gift_plan_due_relative_label(relation.gift_date, today)
    can_edit = permission >= PermissionLevel.EDITOR
    quick_actions = build_gift_plan_quick_actions(relation, urgency_key, can_edit=can_edit)
    has_planning_action = any(action["kind"] == "planning" for action in quick_actions)
    has_missing_event = gift_plan_has_missing_event(relation)
    return {
        "relation": relation,
        "urgency_key": urgency_key,
        "status_class": gift_plan_status_class(relation.status),
        "is_given": is_given,
        "detail_url": reverse("gift_manager:relation_detail", kwargs={"pk": relation.relation_id}),
        "edit_url": reverse("gift_manager:relation_edit", kwargs={"pk": relation.relation_id}),
        "duplicate_url": duplicate_plan_url(relation),
        "quick_action_url": reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": relation.relation_id}
        ),
        "reaction_url": reverse(
            "gift_manager:relation_reaction", kwargs={"pk": relation.relation_id}
        ),
        "reveal_url": reverse("gift_manager:relation_reveal", kwargs={"pk": relation.relation_id})
        if can_reveal
        else "",
        "can_reveal": can_reveal,
        "quick_actions": quick_actions,
        "has_contextual_edit_action": gift_plan_has_contextual_edit_action(quick_actions),
        "event_options": event_options if has_planning_action and event_options is not None else [],
        "has_missing_event": has_missing_event,
        "missing_event_label": gettext("Missing event") if has_missing_event else "",
        "can_edit": can_edit,
        "can_rate_inline": can_edit
        and can_rate_status(relation.status)
        and relation.reaction_rating is None,
        "can_edit_reaction": can_edit and relation.has_visible_reaction,
        "reaction_is_estimate": is_abandoned_status(relation.status),
        "due_relative_label": due_relative_label,
        "gift_date_display": gift_plan_gift_date_display(relation.gift_date, today)
        if shows_gift_date
        else "",
    }


DASHBOARD_QUICK_ACTION_DUE_SOON_DAYS = 7
DASHBOARD_STALE_AFTER_DAYS = 30
DASHBOARD_REACTION_WINDOW_DAYS = 30
DASHBOARD_PAGINATED_ACTION_GROUPS = frozenset(("overdue", "to_confirm", "upcoming", "incomplete"))
DASHBOARD_COMPACT_ACTION_GROUPS = frozenset(("overdue", "to_confirm", "upcoming", "incomplete"))
DASHBOARD_MAX_RENDERED_ACTIONS_PER_GROUP = 24


def _build_dashboard_action_item(
    relation: Relation,
    action_key: str,
    user,
    permission: int | None = None,
    *,
    today: date,
    can_reveal: bool = False,
) -> dict:
    """Return presentation data for a dashboard gift-plan action."""
    urgency_key = {
        "upcoming": "due_soon",
        "incomplete": "needs_details",
        "stale": "later",
        "reaction": "completed",
    }.get(action_key, action_key)
    if permission is None:
        permission = PermissionService.get_permission(relation, user)
    return build_gift_plan_card(
        relation,
        urgency_key=urgency_key,
        permission=permission,
        can_reveal=can_reveal,
        today=today,
    )


def _awaits_reaction(relation: Relation, *, today: date) -> bool:
    """Return whether a recently given, unrated gift plan is waiting for a reaction."""
    if relation.reaction_rating is not None:
        return False

    given_on = relation.given_on
    return given_on is not None and given_on >= today - timedelta(
        days=DASHBOARD_REACTION_WINDOW_DAYS
    )


def _classify_dashboard_group_key(
    relation: Relation,
    *,
    today: date,
    due_soon_end: date,
    stale_before,
) -> str | None:
    """Return the active dashboard bucket key for a non-terminal plan, or None.

    Ideas are listed only when due soon.
    """
    is_past = relation.gift_date is not None and relation.gift_date < today
    if relation.gift_date and not is_past and relation.gift_date <= due_soon_end:
        return "upcoming"
    if is_idea_status(relation.status):
        return None
    if is_past:
        return past_plan_urgency_key(relation)
    if gift_plan_requires_planning_fields(relation) and (
        relation.gift_date is None or relation.event_id is None
    ):
        return "incomplete"
    if relation.creation_date and relation.creation_date <= stale_before:
        return "stale"
    return None


def _gather_by_occasion(cards: list[dict]) -> list[dict]:
    """Gather the cards of plans for the same date of an event into one, at the first one's place.

    Only plans that the user can mark as given are gathered. A plan that is alone keeps its card.
    """
    occasions: dict[tuple, dict] = {}
    gathered = []
    for card in cards:
        relation = card["relation"]
        if relation.event_id is None or not card["can_edit"]:
            gathered.append(card)
            continue
        key = (relation.event_id, relation.occasion_date)
        if key not in occasions:
            occasions[key] = {
                "occasion_label": relation.occasion_label,
                "page_key": f"to-confirm-{relation.event_id}-{relation.occasion_date}",
                "cards": [],
            }
            gathered.append(occasions[key])
        occasions[key]["cards"].append(card)
    return [entry["cards"][0] if len(entry.get("cards", ())) == 1 else entry for entry in gathered]


def build_gift_plan_action_groups(
    relations: list[Relation],
    *,
    user,
    today: date,
    now,
    due_soon_days: int = DASHBOARD_QUICK_ACTION_DUE_SOON_DAYS,
) -> list[dict]:
    """Build priority-ordered dashboard action groups for gift plans.

    ``due_soon_days`` is the length of the "Due soon" window; the reminder digest widens it
    to the lookahead chosen by the user.
    """
    due_soon_end = today + timedelta(days=due_soon_days)
    stale_before = now - timedelta(days=DASHBOARD_STALE_AFTER_DAYS)
    groups = {
        "overdue": {
            "key": "overdue",
            "label": gettext("Overdue"),
            "icon": "fa-triangle-exclamation",
            "items": [],
        },
        "to_confirm": {
            "key": "to_confirm",
            "label": gettext("To confirm"),
            "icon": "fa-circle-question",
            "items": [],
        },
        "upcoming": {
            "key": "upcoming",
            "label": gettext("Due soon"),
            "icon": "fa-clock",
            "items": [],
        },
        "incomplete": {
            "key": "incomplete",
            "label": gettext("Needs details"),
            "icon": "fa-list-check",
            "items": [],
        },
        "stale": {
            "key": "stale",
            "label": gettext("Stale"),
            "icon": "fa-hourglass-half",
            "items": [],
        },
        "reaction": {
            "key": "reaction",
            "label": gettext("Awaiting reaction"),
            "icon": "fa-heart",
            "items": [],
        },
    }

    reaction_entries: list[tuple[Relation, int]] = []
    for relation in relations:
        if is_terminal_status(relation.status):
            if _awaits_reaction(relation, today=today):
                permission = PermissionService.get_effective_permission(relation, user)
                if permission >= PermissionLevel.EDITOR:
                    reaction_entries.append((relation, permission))
            continue

        group_key = _classify_dashboard_group_key(
            relation,
            today=today,
            due_soon_end=due_soon_end,
            stale_before=stale_before,
        )
        if group_key is not None:
            groups[group_key]["items"].append(
                _build_dashboard_action_item(relation, group_key, user, today=today)
            )

    if reaction_entries:
        revealable_pks = revealable_relation_pks([rel for rel, _perm in reaction_entries], user)
        for relation, permission in reaction_entries:
            groups["reaction"]["items"].append(
                _build_dashboard_action_item(
                    relation,
                    "reaction",
                    user,
                    permission,
                    today=today,
                    can_reveal=relation.pk in revealable_pks,
                )
            )

    group_order = ("overdue", "to_confirm", "upcoming", "incomplete", "stale", "reaction")
    action_groups = [groups[key] for key in group_order if groups[key]["items"]]
    for group in action_groups:
        is_paginated = group["key"] in DASHBOARD_PAGINATED_ACTION_GROUPS
        group["is_paginated"] = is_paginated
        group["is_compact"] = group["key"] in DASHBOARD_COMPACT_ACTION_GROUPS
        group["workspace_focus"] = {
            "overdue": "overdue",
            "to_confirm": "to_confirm",
            "upcoming": "due_soon",
            "incomplete": "needs_details",
        }.get(group["key"], "")
        display_limit = DASHBOARD_MAX_RENDERED_ACTIONS_PER_GROUP if is_paginated else 4
        group["display_items"] = group["items"][:display_limit]
        if group["key"] == "to_confirm":
            group["display_items"] = _gather_by_occasion(group["display_items"])
    return action_groups


def build_dashboard_summary(action_groups: list[dict], unassigned_gift_count: int) -> dict:
    """Return compact action counts for the dashboard summary strip."""
    action_counts = {group["key"]: len(group["items"]) for group in action_groups}
    # Unassigned gifts are ideas kept for later, not something to act on: they have their own
    # tile (and gift list filter) but do not count as needing attention
    attention_count = sum(count for key, count in action_counts.items() if key != "reaction")
    return {
        "attention": attention_count,
        "overdue": action_counts.get("overdue", 0),
        "to_confirm": action_counts.get("to_confirm", 0),
        "upcoming": action_counts.get("upcoming", 0),
        "incomplete": action_counts.get("incomplete", 0),
        "stale": action_counts.get("stale", 0),
        "reaction": action_counts.get("reaction", 0),
        "unassigned_gifts": unassigned_gift_count,
    }
