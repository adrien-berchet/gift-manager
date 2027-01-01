"""What the people around a user did lately on the gift plans they share.

Nothing is stored for the news: they are read from the plans, comments and invitations
themselves. So a claim that was released, a deleted comment or a plan that the user can no longer
see (a surprise for them, access removed) leaves the news by itself.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta

from django.db.models import Exists
from django.db.models import OuterRef
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import ngettext

from gift_manager.models import Invitation
from gift_manager.models import ReceivedGift
from gift_manager.models import Relation
from gift_manager.models import RelationComment
from gift_manager.models import RelationPermission

NEWS_MAX_AGE = timedelta(days=30)

type Period = tuple[datetime, datetime]


@dataclass(frozen=True)
class NewsItem:
    """One thing that someone else did."""

    at: datetime
    icon: str
    tone: str  # color of the icon on the home page: a ".news-icon--" style
    text: str
    url: str


def _within(field: str, period: Period) -> dict[str, datetime]:
    """Return the filters that keep what happened after the start of the period, up to its end."""
    start, end = period
    return {f"{field}__gt": start, f"{field}__lte": end}


def _before_access(user, plan_field: str, time_field: str) -> Exists:
    """Match what happened on a plan before it was shared with the user: no news for them."""
    return Exists(
        RelationPermission.objects.filter(
            user=user, relation=OuterRef(plan_field), shared_at__gt=OuterRef(time_field)
        )
    )


def _plan_item(plan: Relation, at: datetime, icon: str, tone: str, text: str, **names) -> NewsItem:
    values = {"gift": plan.gift.name, "recipient": plan.recipient_name, **names}
    return NewsItem(at, icon, tone, text % values, plan.get_absolute_url())


def _shared_plans(user, plans, period: Period) -> Iterable[NewsItem]:
    for access in RelationPermission.objects.filter(
        user=user, relation__in=plans, **_within("shared_at", period), shared_by__isnull=False
    ).select_related("shared_by", "relation__gift", "relation__person", "relation__group"):
        yield _plan_item(
            access.relation,
            access.shared_at,
            "fa-share-nodes",
            "primary",
            gettext("%(name)s shared a gift plan with you: “%(gift)s” for %(recipient)s."),
            name=access.shared_by.username,
        )


def _claimed_plans(user, plans, period: Period) -> Iterable[NewsItem]:
    for plan in (
        plans.filter(**_within("claimed_at", period), claimed_by__isnull=False)
        .exclude(claimed_by=user)
        .exclude(_before_access(user, "pk", "claimed_at"))
        .select_related("claimed_by")
    ):
        yield _plan_item(
            plan,
            plan.claimed_at,
            "fa-hand",
            "success",
            gettext("%(name)s is taking care of “%(gift)s” for %(recipient)s."),
            name=plan.claimed_by.username,
        )


def _commented_plans(user, plans, period: Period) -> Iterable[NewsItem]:
    """Yield one item for all the new comments of a plan."""
    comments_by_plan: dict[int, list[RelationComment]] = {}
    for comment in (
        RelationComment.objects.filter(
            relation__in=plans, **_within("created_at", period), author__isnull=False
        )
        .exclude(author=user)
        .exclude(_before_access(user, "relation", "created_at"))
        .select_related("author", "relation__gift", "relation__person", "relation__group")
    ):
        comments_by_plan.setdefault(comment.relation_id, []).append(comment)
    for comments in comments_by_plan.values():
        latest = comments[-1]
        yield _plan_item(
            latest.relation,
            latest.created_at,
            "fa-comment",
            "info",
            ngettext(
                "%(name)s commented on “%(gift)s” for %(recipient)s.",
                "%(count)d new comments on “%(gift)s” for %(recipient)s, "
                "the last one from %(name)s.",
                len(comments),
            ),
            name=latest.author.username,
            count=len(comments),
        )


def _shared_reactions(user, plans, period: Period) -> Iterable[NewsItem]:
    for received in (
        ReceivedGift.objects.filter(
            source_relation__in=plans, **_within("reaction_shared_at", period)
        )
        .exclude(recipient_user=user)
        .exclude(_before_access(user, "source_relation", "reaction_shared_at"))
        .select_related(
            "recipient_user",
            "source_relation__gift",
            "source_relation__person",
            "source_relation__group",
        )
    ):
        yield _plan_item(
            received.source_relation,
            received.reaction_shared_at,
            "fa-heart",
            "danger",
            gettext("%(name)s shared their reaction to “%(gift)s”."),
            name=received.recipient_user.username,
        )


def _accepted_invitations(user, period: Period) -> Iterable[NewsItem]:
    for invitation in Invitation.objects.filter(
        sender=user, accepted=True, **_within("accepted_at", period)
    ).select_related("person"):
        yield NewsItem(
            invitation.accepted_at,
            "fa-user-check",
            "warning",
            gettext("%(name)s accepted your invitation.")
            % {"name": invitation.person or invitation.email},
            reverse("gift_manager:profile_friends"),
        )


def build_news(
    user, *, since: datetime | None = None, until: datetime | None = None
) -> list[NewsItem]:
    """Return the news of ``user``, the latest first.

    They start after the last ones the user dismissed, and never before ``since``, by default
    ``NEWS_MAX_AGE`` ago. They stop at ``until``, by default now.
    """
    until = until or timezone.now()
    since = since or until - NEWS_MAX_AGE
    period = (max(since, user.profile.news_seen_at or since), until)
    plans = Relation.objects.accessible_by(user).select_related("gift", "person", "group")
    items = [
        *_shared_plans(user, plans, period),
        *_claimed_plans(user, plans, period),
        *_commented_plans(user, plans, period),
        *_shared_reactions(user, plans, period),
        *_accepted_invitations(user, period),
    ]
    return sorted(items, key=lambda item: item.at, reverse=True)
