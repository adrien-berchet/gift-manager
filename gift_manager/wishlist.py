"""Business rules for wishes: listing, claiming, planning and plan synchronisation.

Privacy boundary: the wisher never learns whether a wish is claimed or planned. Every function
that a wisher could reach therefore denies them *before* it looks at the claim state, so the
outcome is identical whatever that state is.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists
from django.db.models import OuterRef
from django.db.models import QuerySet
from django.utils import timezone
from django.utils.translation import gettext as _

from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import ReceivedGift
from gift_manager.models import Relation
from gift_manager.models import RelationPermission
from gift_manager.models import Wish
from gift_manager.name_ordering import name_sort_key
from gift_manager.services import PermissionService
from gift_manager.statuses import is_abandoned_status
from gift_manager.statuses import is_given_status

CLAIM_FIELDS = ["claimed_by", "claimed_at"]


def _lock(wish: Wish) -> Wish:
    """Return the wish re-read from the database under a row lock (needs ``atomic``)."""
    return Wish.objects.select_for_update().get(pk=wish.pk)


def _owner_ids(relation: Relation) -> set[int]:
    """Return the plan's owners, using the snapshot taken before it was deleted if any."""
    stashed = getattr(relation, "_wish_owner_ids", None)
    if stashed is not None:
        return set(stashed)
    return PermissionService.owner_user_ids(relation)


def reserves_wish(plan: Relation) -> bool:
    """Whether *plan* still holds its wish: not abandoned and not revealed yet.

    Once revealed, the wisher's received gift decides whether the wish stays received, so the
    plan no longer keeps the wish claimed (see ``_wish_is_fulfilled``).
    """
    return plan.revealed_at is None and not is_abandoned_status(plan.status)


def _active_plans_owned_by(wish: Wish, user: User) -> list[Relation]:
    """Return the plans fulfilling *wish* that *user* owns and that still reserve it."""
    permissions = RelationPermission.objects.filter(
        user=user,
        permission_type=PermissionLevel.OWNER,
        relation__wish=wish,
    ).select_related("relation__status")
    return [p.relation for p in permissions if reserves_wish(p.relation)]


def _release(wish: Wish) -> None:
    wish.claimed_by = None
    wish.claimed_at = None


def purge_if_orphaned(wish: Wish) -> bool:
    """Permanently delete a wish soft-deleted by the wisher once no claim or active plan remains."""
    if not wish.is_deleted_by_wisher:
        return False
    if wish.claimed_by_id is not None:
        return False
    active = [
        plan
        for plan in wish.fulfilling_plans.select_related("status")
        if not is_abandoned_status(plan.status)
    ]
    if not active:
        wish.delete()
        return True
    return False


def get_active_plan_for_wish(wish: Wish, friend: User, person: Person) -> Relation | None:
    """Return an active plan owned by *friend* fulfilling *wish* for *person*, or None."""
    for relation in _active_plans_owned_by(wish, friend):
        if relation.person_id == person.pk:
            return relation
    return None


def get_wisher_wishes(wisher: User, *, include_archived: bool = False) -> QuerySet[Wish]:
    """Return the wisher's own wishes, hiding archived ones unless asked."""
    wishes = Wish.objects.for_wisher(wisher)
    if not include_archived:
        wishes = wishes.filter(is_archived=False)
    return wishes


def get_friend_visible_wishes(wisher: User, friend: User) -> QuerySet[Wish]:
    """Return the wishes of *wisher* that their confirmed *friend* may see."""
    if not PermissionService.users_are_friends(friend, wisher):
        raise PermissionDenied(_("You can only view wishlists of confirmed friends."))
    return Wish.objects.visible_to_friend(friend, wisher)


def claim_wish(wish: Wish, friend: User) -> Wish:
    """Reserve *wish* for *friend*; use the returned instance, it holds the fresh state."""
    with transaction.atomic():
        wish = _lock(wish)
        if friend.pk == wish.wisher_id:
            raise PermissionDenied(_("You cannot claim your own wish."))
        if not PermissionService.users_are_friends(friend, wish.wisher):
            raise PermissionDenied(_("Only confirmed friends can claim wishes."))
        if wish.claimed_by_id == friend.pk:
            return wish
        if wish.is_archived or wish.is_fulfilled:
            raise ValidationError(_("Cannot claim an archived or fulfilled wish."))
        if wish.claimed_by_id is not None:
            raise ValidationError(_("This wish has already been claimed by another friend."))
        wish.claimed_by = friend
        wish.claimed_at = timezone.now()
        wish.save(update_fields=CLAIM_FIELDS)
        return wish


def release_wish_claim(wish: Wish, actor: User) -> Wish:
    """Drop the claim on *wish*; only its claimer (or a superuser) may, and never the wisher."""
    with transaction.atomic():
        wish = _lock(wish)
        if actor.pk == wish.wisher_id:
            raise PermissionDenied(_("You cannot release claims on your own wish."))
        if not (actor.is_superuser or PermissionService.users_are_friends(actor, wish.wisher)):
            raise PermissionDenied(_("Only confirmed friends can release claims."))
        if wish.claimed_by_id is None:
            return wish
        if actor.pk != wish.claimed_by_id and not actor.is_superuser:
            raise PermissionDenied(_("Only the user who claimed this wish can release the claim."))
        if _active_plans_owned_by(wish, wish.claimed_by):
            raise ValidationError(
                _("Abandon or delete the gift plan for this wish before releasing the claim.")
            )
        _release(wish)
        wish.save(update_fields=CLAIM_FIELDS)
        purge_if_orphaned(wish)
        return wish


def plan_wish(wish: Wish, friend: User, person: Person, event: Event | None = None) -> Relation:
    """Claim *wish* for *friend* and create the private surprise plan that fulfils it.

    Calling it again for the same friend and person returns the existing plan.
    """
    if friend.pk == wish.wisher_id:
        raise PermissionDenied(_("You cannot claim your own wish."))
    if not PermissionService.users_are_friends(friend, wish.wisher):
        raise PermissionDenied(_("Only confirmed friends can claim wishes."))
    if wish.is_archived or wish.is_fulfilled:
        raise ValidationError(_("Cannot claim an archived or fulfilled wish."))
    if person.account_id != wish.wisher_id:
        raise ValidationError(_("The recipient person must represent the wisher of this wish."))
    if PermissionService.get_effective_permission(person, friend) < PermissionLevel.EDITOR:
        raise PermissionDenied(_("You need edit rights on this person to plan a gift for them."))
    if (
        event is not None
        and PermissionService.get_effective_permission(event, friend) < PermissionLevel.VIEWER
    ):
        raise PermissionDenied(_("You do not have access to this event."))

    with transaction.atomic():
        wish = _lock(wish)
        existing = get_active_plan_for_wish(wish, friend, person)
        if existing:
            return existing

        claim_wish(wish, friend)
        gift = Gift.objects.create(name=wish.title, url=wish.url, comment=wish.notes)
        PermissionService.create_or_update_permission(
            friend, gift, permission_level=PermissionLevel.OWNER
        )
        relation = Relation(person=person, gift=gift, event=event, wish=wish, is_surprise=True)
        relation.full_clean()
        relation.save()
        PermissionService.create_or_update_permission(
            friend, relation, permission_level=PermissionLevel.OWNER, object_attr="relation"
        )
        return relation


@dataclass(frozen=True)
class WishReceipt:
    """What the wisher recorded receiving for one wish."""

    received_gift: ReceivedGift | None  # latest gift that marks the wish as received
    last_gift: ReceivedGift  # latest gift linked to the wish, counted or not


def own_receipts(user: User, wishes: Iterable[Wish]) -> dict[int, WishReceipt]:
    """Map wish pk -> the wisher's own received gifts for it, in one query.

    Anti-spoiler: built from the gifts the wisher recorded (or that a giver revealed to them),
    never from ``Wish.is_fulfilled``, which a friend's "Given" plan also sets.
    """
    gifts = (
        ReceivedGift.objects.for_user(user)
        .filter(wish__in=list(wishes))
        .order_by("-received_on", "-created_at")
        .only("received_gift_id", "wish_id", "received_on", "fulfills_wish")
    )
    latest: dict[int, ReceivedGift] = {}
    counted: dict[int, ReceivedGift] = {}
    for gift in gifts:
        latest.setdefault(gift.wish_id, gift)
        if gift.fulfills_wish:
            counted.setdefault(gift.wish_id, gift)
    return {
        wish_id: WishReceipt(received_gift=counted.get(wish_id), last_gift=gift)
        for wish_id, gift in latest.items()
    }


def active_wishes(user: User) -> QuerySet[Wish]:
    """Return the wishes shown as active on the user's wishlist (not archived, not received).

    Like ``own_receipts``, "received" comes from the user's own received gifts, never from
    ``Wish.is_fulfilled``, which a friend's "Given" plan also sets.
    """
    received_wish_ids = (
        ReceivedGift.objects.for_user(user)
        .filter(fulfills_wish=True, wish__isnull=False)
        .values("wish_id")
    )
    return get_wisher_wishes(user).exclude(pk__in=received_wish_ids)


def count_active_wishes(user: User) -> int:
    """Count the wishes shown as active on the user's wishlist (see ``active_wishes``)."""
    return active_wishes(user).count()


# What a visitor of the share link may read; claim and fulfillment columns are never loaded
GUEST_WISH_FIELDS = ("title", "url", "price_hint", "notes", "priority")


def guest_wishes(owner: User) -> QuerySet[Wish]:
    """Return the owner's active wishes as shown to a visitor of their share link.

    Anti-spoiler: the owner can open their own link, so it must show nothing that the owner's
    wishlist page hides. Only ``GUEST_WISH_FIELDS`` are loaded.
    """
    return active_wishes(owner).only(*GUEST_WISH_FIELDS)


def own_received_gifts(user: User, wish: Wish) -> list[ReceivedGift]:
    """The wisher's received gifts linked to *wish*, newest first, givers prefetched."""
    from gift_manager.received_gifts import annotate_snapshot_givers  # noqa: PLC0415

    return annotate_snapshot_givers(
        user,
        ReceivedGift.objects.for_user(user)
        .filter(wish=wish)
        .prefetch_related("giver_persons", "giver_groups", "giver_accounts")
        .order_by("-received_on", "-created_at"),
    )


def _wish_is_fulfilled(wish: Wish, active_plans: Iterable[Relation]) -> bool:
    """Whether a given plan or one of the wisher's received gifts fulfils *wish*.

    Once a given plan is revealed, the wisher holds a received gift for it and decides: turning
    off "Mark the wish as received" on that gift, or deleting it, reopens the wish (e.g. food
    that can be received again), so a revealed plan no longer counts on its own.
    """
    has_given = any(
        is_given_status(plan.status) and plan.revealed_at is None for plan in active_plans
    )
    return has_given or ReceivedGift.objects.filter(wish=wish, fulfills_wish=True).exists()


def recompute_wish_fulfilled(wish: Wish) -> bool:
    """Recompute and save ``wish.is_fulfilled`` from fulfilling plans and received gifts."""
    plans = Relation.objects.filter(wish=wish).select_related("status")
    active = [plan for plan in plans if not is_abandoned_status(plan.status)]
    fulfilled = _wish_is_fulfilled(wish, active)

    if wish.is_fulfilled != fulfilled:
        wish.is_fulfilled = fulfilled
        wish.save(update_fields=["is_fulfilled"])
    return fulfilled


def recompute_wish_fulfilled_by_id(wish_id: int) -> None:
    """Lock and recompute ``wish.is_fulfilled`` by ID."""
    with transaction.atomic():
        wish = Wish.objects.select_for_update().filter(pk=wish_id).first()
        if wish is not None:
            recompute_wish_fulfilled(wish)


def sync_wish_on_plan_change(relation: Relation, *, is_deleted: bool = False) -> None:
    """Re-derive a wish's fulfilled flag and claim from the plans that fulfil it."""
    if relation.wish_id is None:
        return
    with transaction.atomic():
        wish = Wish.objects.select_for_update().filter(pk=relation.wish_id).first()
        if wish is None:
            return

        plans = Relation.objects.filter(wish=wish).select_related("status")
        if is_deleted:
            plans = plans.exclude(pk=relation.pk)
        plans = list(plans)
        fulfilled = _wish_is_fulfilled(
            wish, [plan for plan in plans if not is_abandoned_status(plan.status)]
        )
        active = [plan for plan in plans if reserves_wish(plan)]

        update_fields = []
        if wish.is_fulfilled != fulfilled:
            wish.is_fulfilled = fulfilled
            update_fields.append("is_fulfilled")

        if not active:
            # A claim can exist without any plan, so only the claimer's own plan releases it.
            if wish.claimed_by_id is not None and wish.claimed_by_id in _owner_ids(relation):
                _release(wish)
                update_fields += CLAIM_FIELDS
        elif wish.claimed_by_id is None and not is_deleted:
            # The plan came back to life: hand the wish back to one of its owners.
            owner_id = _first_owner_able_to_claim(relation, wish)
            if owner_id is not None:
                wish.claimed_by_id = owner_id
                wish.claimed_at = timezone.now()
                update_fields += CLAIM_FIELDS

        if update_fields:
            wish.save(update_fields=update_fields)

        if purge_if_orphaned(wish):
            relation.wish_id = None


def _first_owner_able_to_claim(relation: Relation, wish: Wish) -> int | None:
    """Return the first owner of the plan who is active and a friend of the wisher."""
    return (
        RelationPermission.objects.filter(
            relation_id=relation.pk,
            permission_type=PermissionLevel.OWNER,
            user__is_active=True,
            user__profile__friends__user=wish.wisher_id,
        )
        .order_by("pk")
        .values_list("user_id", flat=True)
        .first()
    )


def wish_reservation_warning(plans: Iterable[Relation], user: User) -> str:
    """Return a warning naming the gifts of active *plans* whose owners do not hold the wish.

    A restarted plan is left so when none of its owners can claim the wish, or when someone else
    claimed it meanwhile. The message never says who. The wisher gets no warning: it would reveal
    the state of their wish. Empty when there is nothing to warn about.
    """
    claimed_by_owner = RelationPermission.objects.filter(
        relation=OuterRef("pk"),
        permission_type=PermissionLevel.OWNER,
        user=OuterRef("wish__claimed_by"),
    )
    not_held = (
        Relation.objects.filter(pk__in=[plan.pk for plan in plans], wish__isnull=False)
        .exclude(wish__wisher=user)
        .exclude(Exists(claimed_by_owner))
        .select_related("gift", "status", "wish")
    )
    unreserved, reserved_by_other = set(), set()
    for plan in not_held:
        if not reserves_wish(plan):
            continue
        if plan.wish.claimed_by_id is not None:
            reserved_by_other.add(plan.gift.name)
        elif not (plan.wish.is_fulfilled or plan.wish.is_archived):
            unreserved.add(plan.gift.name)

    warnings = []
    if unreserved:
        warnings.append(
            _(
                "Wish not reserved: %(gifts)s. No active owner of the gift plan is a friend of the "
                "person who made the wish, so someone else could give the same gift."
            )
            % {"gifts": _joined_names(unreserved)}
        )
    if reserved_by_other:
        warnings.append(
            _(
                "Wish already reserved: %(gifts)s. Someone who does not own the gift plan has "
                "reserved the wish and could give the same gift."
            )
            % {"gifts": _joined_names(reserved_by_other)}
        )
    return " ".join(warnings)


def _joined_names(names: set[str]) -> str:
    return ", ".join(sorted(names, key=name_sort_key))


def release_claims_after_unfriending(user: User, former_friend: User) -> None:
    """Unlink plans and drop claims each ex-friend held on the other's wishes."""
    with transaction.atomic():
        affected_wishes = []
        for wisher, giver in ((user, former_friend), (former_friend, user)):
            Relation.objects.filter(
                wish__wisher=wisher,
                relationpermission__user=giver,
                relationpermission__permission_type=PermissionLevel.OWNER,
            ).update(wish=None)
            claims = list(Wish.objects.filter(wisher=wisher, claimed_by=giver))
            Wish.objects.filter(wisher=wisher, claimed_by=giver).update(
                claimed_by=None, claimed_at=None
            )
            affected_wishes.extend(claims)
        for w in affected_wishes:
            w.refresh_from_db()
            purge_if_orphaned(w)


def detach_plans(plans: Iterable[Relation]) -> None:
    """Unlink plans from their wishes, dropping orphaned claims but keeping is_fulfilled."""
    plans_list = list(plans)
    if not plans_list:
        return

    plan_data = [
        (p.pk, p.wish_id, PermissionService.owner_user_ids(p))
        for p in plans_list
        if p.wish_id is not None
    ]

    if not plan_data:
        return

    Relation.objects.filter(pk__in=[pd[0] for pd in plan_data]).update(wish=None)

    wish_ids = {pd[1] for pd in plan_data}
    for w_id in wish_ids:
        with transaction.atomic():
            wish = Wish.objects.select_for_update().filter(pk=w_id).first()
            if wish is None:
                continue
            claimer_id = wish.claimed_by_id
            if claimer_id is not None:
                all_detached_owners = set()
                for _rel_pk, wish_pk, owners in plan_data:
                    if wish_pk == w_id:
                        all_detached_owners.update(owners)
                if claimer_id in all_detached_owners:
                    remaining_active = _active_plans_owned_by(wish, wish.claimed_by)
                    if not remaining_active:
                        wish.claimed_by = None
                        wish.claimed_at = None
                        wish.save(update_fields=CLAIM_FIELDS)
            purge_if_orphaned(wish)


def _viewer_is_friend(
    viewer: User, wish: Wish, user_attr: str, viewer_friend_ids: set[int] | None
) -> bool:
    if viewer_friend_ids is not None:
        return getattr(wish, f"{user_attr}_id") in viewer_friend_ids
    return PermissionService.users_are_friends(viewer, getattr(wish, user_attr))


def _own_claim_label(wish: Wish, viewer: User) -> str:
    if wish.is_fulfilled and ReceivedGift.objects.filter(wish=wish, fulfills_wish=True).exists():
        active_plans = _active_plans_owned_by(wish, viewer)
        if not any(is_given_status(plan.status) for plan in active_plans):
            return _("Already received")
    return _("Claimed by you")


def format_claimer_label(
    wish: Wish, viewer: User, viewer_friend_ids: set[int] | None = None
) -> str:
    """Return the claim pill text *viewer* may see; the wisher always gets an empty string.

    ``viewer_friend_ids`` holds User ids and spares one friendship query per wish.
    """
    if viewer.pk == wish.wisher_id:
        return ""
    is_wisher_friend = _viewer_is_friend(viewer, wish, "wisher", viewer_friend_ids)
    if not (viewer.is_superuser or is_wisher_friend):
        return ""
    if wish.claimed_by_id is None:
        return _("Already given") if wish.is_fulfilled else _("Available")
    if viewer.pk == wish.claimed_by_id:
        return _own_claim_label(wish, viewer)
    knows_claimer = _viewer_is_friend(viewer, wish, "claimed_by", viewer_friend_ids)
    if knows_claimer:
        return _("Claimed by @%(username)s") % {"username": wish.claimed_by.username}
    return _("Claimed by a friend")


def delete_wish(wish: Wish, actor: User) -> None:
    """Delete *wish*, or soft-delete it when a claim or active plan still depends on it."""
    if actor.pk != wish.wisher_id and not actor.is_superuser:
        raise PermissionDenied(_("Only the wisher can delete this wish."))
    with transaction.atomic():
        wish = _lock(wish)
        active = [
            plan
            for plan in wish.fulfilling_plans.select_related("status")
            if not is_abandoned_status(plan.status)
        ]
        if wish.claimed_by_id is not None or active:
            wish.is_deleted_by_wisher = True
            wish.is_archived = True
            wish.save(update_fields=["is_deleted_by_wisher", "is_archived"])
            # Mirror hard-delete behavior on the wisher's side: unlink received gifts and recompute
            ReceivedGift.objects.filter(wish=wish).update(wish=None)
            recompute_wish_fulfilled(wish)
        else:
            wish.delete()
