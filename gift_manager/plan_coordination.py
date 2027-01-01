"""Coordination between the collaborators of a gift plan: claim, comments and surprise flag.

Every rule lives here so views stay thin. Access is decided by
``PermissionService.get_effective_permission``; on top of it, a surprise plan addressed to the
acting user is treated as inaccessible, the same way ``Relation.objects.accessible_by`` hides it.
"""

from collections.abc import Iterable

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy
from django.utils.translation import ngettext

from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Relation
from gift_manager.models import RelationComment
from gift_manager.models import RelationContribution
from gift_manager.models import RelationPermission
from gift_manager.name_ordering import name_sort_key
from gift_manager.services import PermissionService
from gift_manager.statuses import is_terminal_status

MAX_COMMENT_LENGTH = 2000

# Field that confirms showing a plan to the person it is for
CONFIRM_RECIPIENTS_PARAM = "confirm_recipient_sharing"

COMMENT_BLANK_ERROR = gettext_lazy("Write a comment before sending it.")
COMMENT_TOO_LONG_ERROR = gettext_lazy("A comment can have at most %(limit)d characters.")


class AlreadyClaimed(Exception):  # noqa: N818
    """The gift plan is already claimed by another collaborator."""

    def __init__(self, claimed_by: User | None):
        super().__init__(gettext("This gift plan is already claimed."))
        self.claimed_by = claimed_by


def is_recipient_of_plan(relation: Relation, user: User | None) -> bool:
    """Return whether user is the recipient of the plan.

    For a person recipient, true if person.account == user.
    For a group recipient, true if user is a member UNLESS user is an OWNER of the plan.
    """
    if not user or not user.is_authenticated:
        return False
    if relation.person_id and relation.person.account_id == user.pk:
        return True
    if relation.group_id:
        is_member = (
            relation.group.get_all_members(include_nested=True).filter(account=user).exists()
        )
        if is_member:
            level = PermissionService.get_effective_permission(relation, user)
            return level < PermissionLevel.OWNER
    return False


def require_level(relation: Relation, user: User, minimum: int) -> int:
    """Return the user's permission level on the plan, or raise ``PermissionDenied``.

    A surprise plan addressed to the user counts as inaccessible whatever their level.
    """
    level = PermissionService.get_effective_permission(relation, user)
    if level < minimum:
        raise PermissionDenied(gettext("You do not have permission to do this on this gift plan."))
    if Relation.objects.hidden_surprises_for(user).filter(pk=relation.pk).exists():
        raise PermissionDenied(gettext("You do not have permission to do this on this gift plan."))
    return level


def claim(relation: Relation, user: User) -> Relation:
    """Claim the plan for ``user``: they are the one buying the gift.

    Claiming a plan you already hold changes nothing; a plan held by someone else raises
    ``AlreadyClaimed``. The row lock makes the second of two concurrent claims see the first.
    """
    require_level(relation, user, PermissionLevel.VIEWER)
    with transaction.atomic():
        PermissionService.lock_object(relation)
        current = Relation.objects.select_related("claimed_by", "person", "group").get(
            pk=relation.pk
        )
        if current.claimed_by_id is not None and current.claimed_by_id != user.pk:
            raise AlreadyClaimed(current.claimed_by)
        if current.claimed_by_id is None:
            Relation.objects.filter(pk=relation.pk).update(
                claimed_by=user, claimed_at=timezone.now()
            )
            current.claimed_by = user

        if current.is_group_gift and not is_recipient_of_plan(current, user):
            RelationContribution.objects.get_or_create(
                relation=current,
                user=user,
                defaults={"name": user.username},
            )
    relation.refresh_from_db(fields=["claimed_by", "claimed_at"])
    return relation


def release(relation: Relation, user: User) -> None:
    """Release the claim: allowed to the claimer and to the owners of the plan."""
    level = require_level(relation, user, PermissionLevel.VIEWER)
    with transaction.atomic():
        PermissionService.lock_object(relation)
        claimed_by_id = (
            Relation.objects.filter(pk=relation.pk).values_list("claimed_by_id", flat=True).get()
        )
        if claimed_by_id is None:
            return
        if claimed_by_id != user.pk and level < PermissionLevel.OWNER:
            raise PermissionDenied(gettext("Only the person who claimed this gift can release it."))
        Relation.objects.filter(pk=relation.pk).update(claimed_by=None, claimed_at=None)
    relation.refresh_from_db(fields=["claimed_by", "claimed_at"])


def add_comment(relation: Relation, user: User, text: str) -> RelationComment:
    """Add a comment from ``user``; the text is stripped, non-blank and length-limited."""
    require_level(relation, user, PermissionLevel.VIEWER)
    text = (text or "").strip()
    if not text:
        raise ValidationError(COMMENT_BLANK_ERROR)
    if len(text) > MAX_COMMENT_LENGTH:
        raise ValidationError(COMMENT_TOO_LONG_ERROR, params={"limit": MAX_COMMENT_LENGTH})
    return RelationComment.objects.create(relation=relation, author=user, text=text)


def delete_comment(comment: RelationComment, user: User) -> None:
    """Delete a comment: allowed to its author and to the owners of the plan."""
    level = require_level(comment.relation, user, PermissionLevel.VIEWER)
    if comment.author_id != user.pk and level < PermissionLevel.OWNER:
        raise PermissionDenied(gettext("You cannot delete this comment."))
    comment.delete()


def can_be_surprise_for_owners(
    recipient: Person | PersonGroup | None, owner_ids: Iterable[int]
) -> bool:
    """Return whether a plan for ``recipient`` can be a surprise, given the plan's owners.

    It cannot when the recipient is a person linked to one of the owners: they would be hiding
    the plan from themselves. A group recipient is always possible; its owners are never hidden.
    """
    return not (isinstance(recipient, Person) and recipient.account_id in set(owner_ids))


def can_be_surprise(relation: Relation) -> bool:
    """Return whether the surprise flag can be set on an existing plan."""
    return can_be_surprise_for_owners(
        relation.recipient, PermissionService.owner_user_ids(relation)
    )


def default_surprise_for(recipient: Person | PersonGroup | None, creator: User) -> bool:
    """Return the surprise flag a new plan for ``recipient`` starts with.

    On when the recipient is an app user other than the creator: a linked person, or a group
    (nested groups included) with such a member.
    """
    if isinstance(recipient, Person):
        return recipient.account_id is not None and recipient.account_id != creator.pk
    if isinstance(recipient, PersonGroup):
        return (
            recipient.get_all_members(include_nested=True)
            .filter(account__isnull=False)
            .exclude(account=creator)
            .exists()
        )
    return False


def card_coordination(relations: Iterable[Relation], user: User) -> dict[int, dict]:
    """Return what the card of each plan says about its collaborators, keyed by plan.

    ``claimed_by`` and ``shared_by`` are usernames, or an empty string: a plan is only "shared by"
    its owners for the users who do not own it.
    """
    relations = list(relations)
    claimers = dict(
        User.objects.filter(
            pk__in={relation.claimed_by_id for relation in relations} - {None}
        ).values_list("pk", "username")
    )
    comment_counts = dict(
        RelationComment.objects.filter(relation__in=relations)
        .order_by()
        .values_list("relation")
        .annotate(Count("pk"))
    )
    owners: dict[int, dict[int, str]] = {}
    for relation_id, owner_id, username in RelationPermission.objects.filter(
        relation__in=relations, permission_type=PermissionLevel.OWNER
    ).values_list("relation", "user", "user__username"):
        owners.setdefault(relation_id, {})[owner_id] = username

    summaries = {}
    for relation in relations:
        names = owners.get(relation.pk, {})
        summaries[relation.pk] = {
            "claimed_by": claimers.get(relation.claimed_by_id, ""),
            "is_claimer": relation.claimed_by_id == user.pk,
            "comment_count": comment_counts.get(relation.pk, 0),
            "shared_by": ""
            if user.pk in names
            else ", ".join(sorted(names.values(), key=name_sort_key)),
        }
    return summaries


def coordination_context(relation: Relation, user: User) -> dict:
    """Return what the plan's detail page needs to show the claim and the comment thread."""
    level = PermissionService.get_effective_permission(relation, user)
    is_owner = level >= PermissionLevel.OWNER
    claimed_by = relation.claimed_by if relation.is_claimed else None
    comments = list(relation.comments.select_related("author"))
    has_collaborators = (
        relation.shared_with.exclude(pk=user.pk)
        .exclude(pk__in=hidden_recipient_ids(relation))
        .exists()
    )
    return {
        "claimed_by": claimed_by,
        "claimed_at": relation.claimed_at if claimed_by else None,
        # Nothing is left to buy or give once the plan is given or abandoned. Alone on a plan,
        # taking it only matters for a group gift, whose contributors pay back the buyer.
        "can_claim": claimed_by is None
        and not is_terminal_status(relation.status)
        and (has_collaborators or relation.is_group_gift),
        "can_comment": has_collaborators or bool(comments),
        "can_release": claimed_by is not None and (claimed_by.pk == user.pk or is_owner),
        "comments": [
            {"obj": comment, "can_delete": comment.author_id == user.pk or is_owner}
            for comment in comments
        ],
    }


def plan_recipient_account_ids(relation: Relation) -> set[int]:
    """Return non-owner user IDs representing this plan's recipient (person or group members)."""
    candidates: set[int | None] = set()
    if relation.person_id is not None:
        candidates = {relation.person.account_id} - {None}
    elif relation.group_id is not None:
        candidates = set(
            relation.group.get_all_members(include_nested=True)
            .filter(account__isnull=False)
            .values_list("account_id", flat=True)
        )
    if not candidates or relation.pk is None:
        return candidates
    return candidates - PermissionService.owner_user_ids(relation)


def recipients_shown_by_sharing(relation: Relation, users: Iterable[User]) -> list[User]:
    """Return the ``users`` who would discover their own gift if the plan was shared with them.

    A surprise stays hidden from them, and someone who already sees a plan for them learns nothing.
    ``relation`` may hold unsaved changes: what they see now is read from the database.
    """
    if relation.is_surprise:
        return []
    recipient_ids = plan_recipient_account_ids(relation)
    return [
        user
        for user in users
        if user.pk in recipient_ids
        and not Relation.objects.accessible_by(user)
        .addressed_to(user)
        .filter(pk=relation.pk)
        .exists()
    ]


def recipient_sharing_warning(recipients: Iterable[User]) -> str:
    """Return what sharing a plan with its own ``recipients`` does."""
    names = ", ".join(sorted((user.username for user in recipients), key=name_sort_key))
    return gettext(
        "This gift is for %(names)s, who will see it if you share the plan. "
        "Mark the plan as a surprise to keep it hidden."
    ) % {"names": names}


def hidden_recipient_ids(relation: Relation) -> set[int]:
    """Return the users a surprise plan is hidden from, in a constant number of queries.

    These are the linked user of the recipient person, or the linked users of the members of the
    recipient group (nested groups included), except the owners of the plan. It is the same rule
    as ``Relation.objects.hidden_surprises_for``, computed from the plan's side so a list of
    people can be checked at once.
    """
    if not relation.is_surprise:
        return set()
    return plan_recipient_account_ids(relation)


def surprise_sharing_warning(obj: object, users: Iterable[User]) -> str:
    """Return a warning when ``obj`` is a surprise plan that some of ``users`` cannot see.

    Sharing still goes through (the sharer may have a reason); the warning tells them that
    those people will not see the plan. Empty when there is nothing to warn about.
    """
    if not isinstance(obj, Relation):
        return ""
    hidden = hidden_recipient_ids(obj)
    names = sorted((user.username for user in users if user.pk in hidden), key=name_sort_key)
    if not names:
        return ""
    return ngettext(
        "%(names)s will not be able to see the gift plan “%(gift)s”: it is a surprise for them.",
        "%(names)s will not be able to see the gift plan “%(gift)s”: it is a surprise for them.",
        len(names),
    ) % {"names": ", ".join(names), "gift": obj.gift.name}
