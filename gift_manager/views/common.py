"""Common utilities and type definitions for views."""

import uuid
from datetime import date
from datetime import datetime

from django.contrib.auth.decorators import login_required
from django.db.models import Model
from django.db.models import Prefetch
from django.db.models import Q
from django.http import HttpResponseBadRequest
from django.http import JsonResponse
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext
from django.views.decorators.http import require_GET
from django.views.decorators.http import require_POST

from gift_manager.birthdays import build_upcoming_birthdays
from gift_manager.expected_recipients.dashboard import build_upcoming_expected_events
from gift_manager.getting_started import compute_getting_started
from gift_manager.gift_plan_cards import build_gift_plan_action_groups
from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import GiftTag
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Profile
from gift_manager.models import ReceivedGift
from gift_manager.models import Relation
from gift_manager.models import RelationComment
from gift_manager.models import Wish
from gift_manager.models import birthday_event_name_q
from gift_manager.news import NEWS_MAX_AGE
from gift_manager.news import build_news
from gift_manager.secret_santa import dashboard as secret_santa_dashboard
from gift_manager.statuses import is_terminal_status

# Type definitions for clarity
type ModelType = type[Model]
SharedObjectType = Person | PersonGroup | Gift | Event | Relation

# Characters of a comment shown in the global search, and how many of them come before the match:
# few, because a phone only has room for about 40
SEARCH_COMMENT_LENGTH = 100
SEARCH_COMMENT_LEAD = 20


def _find_next_upcoming_item(gift_plans: list[Relation], user, today: date) -> dict | None:
    """Return the soonest open gift plan or event occurrence from today onwards, if any."""
    candidates = []

    open_plans = [
        plan
        for plan in gift_plans
        if plan.gift_date and plan.gift_date >= today and not is_terminal_status(plan.status)
    ]
    if open_plans:
        plan = min(open_plans, key=lambda item: item.gift_date)
        candidates.append(
            {
                "kind": "gift_plan",
                "title": f"{plan.gift.name} → {plan.recipient_name}",
                "date": plan.gift_date,
                "url": reverse("gift_manager:relation_detail", kwargs={"pk": plan.relation_id}),
            }
        )

    # Recurring events store their first date, so rank them by their next occurrence
    event_occurrences = [
        (occurrence, event)
        for event in Event.objects.accessible_by(user).filter(date__isnull=False, is_birthday=False)
        if (occurrence := event.next_occurrence(today)) is not None
    ]
    if event_occurrences:
        occurrence, event = min(event_occurrences, key=lambda pair: pair[0])
        candidates.append(
            {
                "kind": "event",
                "title": event.name,
                "date": occurrence,
                "url": reverse("gift_manager:event_detail", kwargs={"pk": event.event_id}),
            }
        )

    if not candidates:
        return None
    item = min(candidates, key=lambda candidate: candidate["date"])
    item["days_until"] = (item["date"] - today).days
    return item


def home(request):
    """Home page view with dashboard."""
    context = {}

    if request.user.is_authenticated:
        user = request.user

        now = timezone.now()
        today = timezone.localdate()

        gift_plan_queryset = (
            Relation.objects.accessible_by(user)
            .with_related_objects()
            .prefetch_related("gift__tags")
            .order_by_gift_day()
        )
        gift_plans = list(gift_plan_queryset)
        context["has_gift_plans"] = bool(gift_plans)
        action_groups = build_gift_plan_action_groups(
            gift_plans,
            user=user,
            today=today,
            now=now,
        )

        # "Awaiting reaction" follows up on given plans: it gets its own section and stays out
        # of "Needs attention"
        attention_groups = [group for group in action_groups if group["key"] != "reaction"]
        context["dashboard_attention_groups"] = attention_groups
        context["dashboard_reaction_group"] = next(
            (group for group in action_groups if group["key"] == "reaction"), None
        )

        context["news"] = build_news(user)
        context["upcoming_birthdays"] = build_upcoming_birthdays(user, today)
        context["upcoming_expected_events"] = build_upcoming_expected_events(user, today)
        context["secret_santa_cards"] = secret_santa_dashboard.cards(user)

        if not attention_groups:
            context["next_upcoming_item"] = _find_next_upcoming_item(gift_plans, user, today)

        if not user.profile.getting_started_hidden_at:
            getting_started = compute_getting_started(user)
            if not getting_started.all_done:
                context["getting_started"] = getting_started

    return render(request, "gift_manager/home.html", context)


@login_required
@require_POST
def news_seen(request):
    """Remove from the home page the news that the user has read."""
    try:
        until = datetime.fromisoformat(request.POST.get("until", ""))
    except ValueError:
        until = None
    if until is None or timezone.is_naive(until):
        return HttpResponseBadRequest()
    # Only the news of this period are ever read, and the database cannot hold any date
    now = timezone.now()
    until = min(max(until, now - NEWS_MAX_AGE), now)
    Profile.objects.filter(user=request.user).update(news_seen_at=until)
    return redirect("gift_manager:home")


def _search_comment(query: str, *comments: str | None) -> str:
    """Return the part to show of the first comment that matches, or else of the first one."""
    texts = [text for comment in comments if (text := " ".join((comment or "").split()))]
    needle = " ".join(query.split()).lower()
    text = next((text for text in texts if needle in text.lower()), texts[0] if texts else "")
    match_start = text.lower().find(needle)
    start = max(match_start - SEARCH_COMMENT_LEAD, 0)
    if start:
        # Start on a whole word when there is one before the match
        start = text.find(" ", start - 1, match_start) + 1 or start
    end = start + SEARCH_COMMENT_LENGTH
    return ("…" if start else "") + text[start:end].rstrip() + ("…" if end < len(text) else "")


def _gift_plan_result(plan: Relation, query: str = "", *thread: str) -> dict:
    return {
        "type": "gift_plan",
        "icon": "fa-hand-holding-heart",
        "title": plan.gift.name,
        "subtitle": " · ".join(
            part for part in (plan.recipient_name, plan.event.name if plan.event else "") if part
        ),
        "comment": _search_comment(query, plan.comment, plan.gift.comment, *thread),
        "url": plan.get_absolute_url(),
    }


def _gift_result(gift: Gift, query: str = "") -> dict:
    return {
        "type": "gift",
        "icon": "fa-gift",
        "title": gift.name,
        "subtitle": "",
        "comment": _search_comment(query, gift.comment),
        "url": gift.get_absolute_url(),
    }


@login_required
@require_GET
def recent_search_items(request):
    """Return the current version of gifts and gift plans that the user opened from the search.

    The browser only remembers which ones they are. Those that were deleted, or that the user
    can no longer see, are left out.
    """
    try:
        ids = [uuid.UUID(value) for value in request.GET.getlist("id")]
    except ValueError:
        return HttpResponseBadRequest()
    plans = (
        Relation.objects.accessible_by(request.user)
        .with_related_objects()
        .filter(relation_id__in=ids)
    )
    gifts = Gift.objects.accessible_by(request.user).filter(gift_id__in=ids)
    return JsonResponse({"results": [*map(_gift_plan_result, plans), *map(_gift_result, gifts)]})


@login_required
@require_GET
def global_search(request):
    """Global search API endpoint."""
    query = request.GET.get("q", "").strip()

    if not query or len(query) < 2:
        return JsonResponse({"results": []})

    user = request.user
    max_per_category = 5

    thread_matches = RelationComment.objects.filter(text__icontains=query)

    # Search Gift Plans, the latest first: by gift, recipient or event name, and by the comments
    # that their page shows to everyone who can see the plan
    gift_plans = (
        Relation.objects.accessible_by(user)
        .with_related_objects()
        .filter(
            Q(gift__name__icontains=query)
            | Q(person__first_name__icontains=query)
            | Q(person__family_name__icontains=query)
            | Q(group__name__icontains=query)
            | Q(event__name__icontains=query)
            | birthday_event_name_q(query, "event__")
            | Q(comment__icontains=query)
            | Q(gift__comment__icontains=query)
            # A subquery, so a plan with several matching comments is not listed several times
            | Q(pk__in=thread_matches.values("relation"))
        )
        .prefetch_related(Prefetch("comments", thread_matches, to_attr="matching_comments"))
        .order_by_plan_date()[:max_per_category]
    )
    results = [
        _gift_plan_result(plan, query, *(comment.text for comment in plan.matching_comments))
        for plan in gift_plans
    ]

    # Search Gifts
    gifts = (
        Gift.objects.accessible_by(user)
        .filter(Q(name__icontains=query) | Q(comment__icontains=query))
        .order_by("-creation_date")[:max_per_category]
    )
    results.extend(_gift_result(gift, query) for gift in gifts)

    # Search Persons
    persons = (
        Person.objects.accessible_by(user)
        .filter(Q(first_name__icontains=query) | Q(family_name__icontains=query))
        .order_by("-creation_date")[:max_per_category]
    )
    results.extend(
        {
            "type": "recipient",
            "icon": "fa-user",
            "title": str(person),
            "subtitle": gettext("Person"),
            "url": reverse("gift_manager:person_detail", kwargs={"pk": person.person_id}),
        }
        for person in persons
    )

    # Search Person Groups
    groups = (
        PersonGroup.objects.accessible_by(user)
        .filter(name__icontains=query)
        .order_by("-creation_date")[:max_per_category]
    )
    results.extend(
        {
            "type": "recipient",
            "icon": "fa-layer-group",
            "title": group.name,
            "subtitle": gettext("Group"),
            "url": reverse("gift_manager:person_group_detail", kwargs={"pk": group.group_id}),
        }
        for group in groups
    )

    # Search Events
    events = (
        Event.objects.accessible_by(user)
        .filter(
            Q(name__icontains=query) | Q(comment__icontains=query) | birthday_event_name_q(query)
        )
        .order_by("-creation_date")[:max_per_category]
    )
    results.extend(
        {
            "type": "event",
            "icon": "fa-calendar-alt",
            "title": event.name,
            "subtitle": event.comment[:50] + "..."
            if event.comment and len(event.comment) > 50
            else event.comment or "",
            "url": reverse("gift_manager:event_detail", kwargs={"pk": event.event_id}),
        }
        for event in events
    )

    # Search Gift Tags
    tags = (
        GiftTag.objects.accessible_by(user)
        .filter(name__icontains=query)
        .order_by("-creation_date")[:max_per_category]
    )
    results.extend(
        {
            "type": "tag",
            "icon": "fa-tag",
            "title": tag.name,
            "subtitle": "",
            "url": reverse("gift_manager:gift_tag_detail", kwargs={"pk": tag.tag_id}),
        }
        for tag in tags
    )

    # Search the user's own received gifts (title, description, occasion and givers).
    # Givers kept from a revealed plan are left out: some of them are only shown as a count.
    matching_persons = Person.objects.accessible_by(user).filter(
        Q(first_name__icontains=query) | Q(family_name__icontains=query)
    )
    matching_groups = PersonGroup.objects.accessible_by(user).filter(name__icontains=query)
    received_gifts = (
        ReceivedGift.objects.for_user(user)
        .select_related("event")
        .filter(
            Q(title__icontains=query)
            | Q(description__icontains=query)
            | Q(occasion_text__icontains=query)
            | Q(event__name__icontains=query)
            | birthday_event_name_q(query, "event__")
            | Q(giver_label__icontains=query)
            | Q(giver_persons__in=matching_persons)
            | Q(giver_groups__in=matching_groups)
        )
        .distinct()
        .order_by("-received_on", "-pk")[:max_per_category]
    )
    results.extend(
        {
            "type": "received_gift",
            "icon": "fa-box-open",
            "title": received_gift.title,
            "subtitle": " · ".join(
                part
                for part in (
                    received_gift.giver_label,
                    received_gift.occasion_text
                    or (received_gift.event.name if received_gift.event else ""),
                    str(received_gift.received_on.year),
                )
                if part
            ),
            "url": reverse(
                "gift_manager:received_gift_detail",
                kwargs={"pk": received_gift.received_gift_id},
            ),
        }
        for received_gift in received_gifts
    )

    # Search the user's own wishes
    wishes = (
        Wish.objects.for_wisher(user)
        .filter(Q(title__icontains=query) | Q(notes__icontains=query))
        .order_by("-created_at", "-pk")[:max_per_category]
    )
    results.extend(
        {
            "type": "wish",
            "icon": "fa-star",
            "title": wish.title,
            "subtitle": wish.notes[:50] + "..." if len(wish.notes) > 50 else wish.notes,
            "url": reverse("gift_manager:wish_edit", kwargs={"wish_id": wish.wish_id}),
        }
        for wish in wishes
    )

    return JsonResponse({"results": results})
