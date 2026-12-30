"""Sharing-related views."""

import logging
from collections.abc import Sequence
from copy import deepcopy
from urllib.parse import urlencode
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Model
from django.db.models import TextField
from django.db.models import Value
from django.db.models.functions import Concat
from django.http import HttpResponse
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext
from django.utils.translation import ngettext
from django.views.generic import View

from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Relation
from gift_manager.name_ordering import by_name
from gift_manager.permissions import PERMISSION_LEVELS
from gift_manager.plan_coordination import CONFIRM_RECIPIENTS_PARAM
from gift_manager.plan_coordination import recipient_sharing_warning
from gift_manager.plan_coordination import recipients_shown_by_sharing
from gift_manager.plan_coordination import surprise_sharing_warning
from gift_manager.services import PermissionService
from gift_manager.sharing_service import INSUFFICIENT_SHARE_PERMISSION_ERROR
from gift_manager.sharing_service import PERMISSION_ESCALATION_ERROR
from gift_manager.sharing_service import SharingService

logger = logging.getLogger(__name__)

NON_FRIEND_SHARE_ERROR = "Objects can only be shared with friends."
UNSHAREABLE_OBJECT_ERROR = "One or more selected objects cannot be shared."


class ShareObjectsView(LoginRequiredMixin, View):
    """View for sharing objects with friends."""

    template_name = "gift_manager/share_objects.html"
    minimum_share_permission = PermissionLevel.OWNER
    # Grants skipped because the friend already had equal or higher direct access
    kept_permission_count = 0
    surprise_warnings: list[str] = []

    def get(self, request):
        """Display the sharing form."""
        # Get user's friends
        friends = User.objects.filter(
            pk__in=request.user.profile.friends.all().values_list("user_id", flat=True)
        ).select_related("profile")

        # Get the user's objects for each type
        persons = (
            Person.objects.accessible_by(request.user)
            .annotate(
                complete_name=Concat(
                    "family_name",
                    Value(" "),
                    "first_name",
                    output_field=TextField(),
                ),
            )
            .prefetch_related("groups")
            .order_by(by_name("complete_name"))
        )
        person_groups = (
            PersonGroup.objects.accessible_by(request.user)
            .prefetch_related("person_set")
            .order_by(by_name("name"))
        )
        gifts = Gift.objects.accessible_by(request.user).order_by(by_name("name"))
        # Global events (Birthday) are visible to everyone and cannot be shared one by one
        events = (
            Event.objects.accessible_by(request.user)
            .exclude(is_global=True)
            .order_by(by_name("name"))
        )
        relations = (
            Relation.objects.accessible_by(request.user)
            .select_related("person", "group", "gift", "event")
            .order_by(
                by_name("person__family_name"),
                by_name("person__first_name"),
                by_name("group__name"),
                by_name("gift__name"),
                by_name("event__name"),
                "status",
            )
        )

        context = {
            "preselected": self._get_preselection(
                request,
                persons=persons,
                person_groups=person_groups,
                gifts=gifts,
                events=events,
                relations=relations,
            ),
            "friends": friends,
            "persons": persons,
            "person_groups": person_groups,
            "gifts": gifts,
            "events": events,
            "relations": relations,
            "permission_levels": deepcopy(PERMISSION_LEVELS),
        }

        return render(request, self.template_name, context)

    # entity_type values of share_page_url (model names) -> (context key, UUID field)
    PRESELECTION_TARGETS = {
        "person": ("persons", "person_id"),
        "persongroup": ("person_groups", "group_id"),
        "gift": ("gifts", "gift_id"),
        "event": ("events", "event_id"),
        "relation": ("relations", "relation_id"),
    }

    @staticmethod
    def _parse_uuid(raw_id: str) -> str | None:
        """Return the canonical form of a UUID string, or None when malformed."""
        try:
            return str(UUID(raw_id.strip()))
        except ValueError:
            return None

    def _get_preselection(self, request, **querysets) -> dict[str, list[str]]:
        """Return the UUIDs from ?entity_type=&ids= that the user can actually share.

        Ids are only kept when they belong to the accessible objects listed on the
        page, so forged, unknown or malformed ids are ignored.
        """
        preselected = {
            key: [] for key in ("persons", "person_groups", "gifts", "events", "relations")
        }
        target = self.PRESELECTION_TARGETS.get(request.GET.get("entity_type", ""))
        if target is None:
            return preselected

        requested = {
            parsed
            for raw_id in request.GET.get("ids", "").split(",")
            if (parsed := self._parse_uuid(raw_id)) is not None
        }

        key, id_field = target
        preselected[key] = [
            str(getattr(obj, id_field))
            for obj in querysets[key]
            if str(getattr(obj, id_field)) in requested
        ]
        return preselected

    def post(self, request):  # noqa: C901, PLR0911, PLR0912, PLR0915
        """Process sharing of selected objects."""
        self.kept_permission_count = 0
        self.surprise_warnings = []
        try:
            with transaction.atomic():
                # Get selected friends
                friends = self._get_selected_friends(request)
                if not friends:
                    logger.info("User %s tried to share without selecting friends", request.user)
                    messages.error(request, gettext("Please select at least one friend."))
                    return self.get(request)

                # Get selected objects by type
                selection = self._get_selection_from_request(request)

                # Check if at least one object is selected
                if not any(selection.values()):
                    logger.info("User %s tried to share without selecting objects", request.user)
                    messages.error(request, gettext("Please select at least one object to share."))
                    return self.get(request)

                # Get selected permission level (default to VIEWER if not specified)
                try:
                    permission_level = int(
                        request.POST.get("permission_level", PermissionLevel.VIEWER)
                    )
                    if permission_level not in [
                        PermissionLevel.VIEWER,
                        PermissionLevel.EDITOR,
                        PermissionLevel.OWNER,
                    ]:
                        msg = (
                            f"Invalid permission level provided by user {request.user}: "
                            f"{permission_level}"
                        )
                        logger.warning(msg)
                        raise ValueError(msg)  # noqa: TRY301
                except (ValueError, TypeError) as e:
                    logger.warning(
                        "Invalid permission level provided by user %s: %s", request.user, e
                    )
                    messages.error(request, gettext("Invalid permission level selected."))
                    return self.get(request)

                if CONFIRM_RECIPIENTS_PARAM not in request.POST and (
                    warnings := self._recipient_warnings(
                        request.user, selection["relation_ids"], friends, permission_level
                    )
                ):
                    return self._ask_confirmation(request, warnings)

                # Options for sharing groups
                share_group_persons = "share_group_persons" in request.POST
                share_child_groups = "share_child_groups" in request.POST

                # Perform sharing for each object type
                shared_items = {}

                if selection["person_ids"]:
                    shared_items["persons"] = self._share_persons(
                        selection["person_ids"],
                        friends,
                        permission_level,
                        actor=request.user,
                    )

                if selection["person_group_ids"]:
                    shared_items["person_groups"] = self._share_person_groups(
                        selection["person_group_ids"],
                        friends,
                        share_members=share_group_persons,
                        share_children=share_child_groups,
                        permission_level=permission_level,
                        actor=request.user,
                    )

                if selection["gift_ids"]:
                    shared_items["gifts"] = self._share_gifts(
                        selection["gift_ids"],
                        friends,
                        permission_level,
                        actor=request.user,
                    )

                if selection["event_ids"]:
                    shared_items["events"] = self._share_events(
                        selection["event_ids"],
                        friends,
                        permission_level,
                        actor=request.user,
                    )

                if selection["relation_ids"]:
                    shared_items["relations"] = self._share_relations(
                        selection["relation_ids"],
                        friends,
                        permission_level,
                        actor=request.user,
                    )

            # Success message
            total_shared = sum(shared_items.values())
            logger.info(
                "User %s shared %s items with %s friend(s) at permission level %s",
                request.user,
                total_shared,
                len(friends),
                permission_level,
            )
            messages.success(
                request, gettext("Successfully shared items with {} friend(s)").format(len(friends))
            )
            self._add_kept_permissions_message(request)
            self._add_surprise_warnings(request)

            return redirect("gift_manager:share_objects")

        except PermissionDenied as e:
            logger.warning("Permission denied for user %s in ShareObjectsView: %s", request.user, e)
            messages.error(
                request, gettext("You don't have permission to share one or more selected objects.")
            )
            return self.get(request)

        except ValidationError as e:
            logger.info("Validation error in ShareObjectsView for user %s: %s", request.user, e)
            messages.error(request, gettext("Invalid data provided. Please check your selections."))
            return self.get(request)

        except Exception:
            logger.exception("Unexpected error in ShareObjectsView for user %s", request.user)
            messages.error(request, gettext("An unexpected error occurred while sharing objects."))
            return self.get(request)

    def _recipient_warnings(
        self, actor: User, relation_ids: list[str], friends: Sequence[User], permission_level: int
    ) -> list[tuple[Relation, str]]:
        """Return, with a warning, each plan that would show one of ``friends`` their own gift."""
        relations = self._get_shareable_objects(
            actor, Relation, "relation_id", relation_ids, permission_level, object_label="relations"
        )
        return [
            (relation, recipient_sharing_warning(recipients))
            for relation in relations
            if (recipients := recipients_shown_by_sharing(relation, friends))
        ]

    def _ask_confirmation(self, request, warnings: list[tuple[Relation, str]]) -> HttpResponse:
        """Show the warnings, with a form that sends the same choices again."""
        return render(
            request,
            "gift_manager/share_confirm.html",
            {
                "warnings": warnings,
                "choices": [
                    (name, value)
                    for name, values in request.POST.lists()
                    if name != "csrfmiddlewaretoken"
                    for value in values
                ],
                "confirm_param": CONFIRM_RECIPIENTS_PARAM,
            },
        )

    def _add_surprise_warnings(self, request) -> None:
        """Warn about the surprise plans hidden from the friends they were just shared with."""
        for warning in self.surprise_warnings:
            messages.warning(request, warning)

    def _add_kept_permissions_message(self, request) -> None:
        """Tell the user when existing equal or higher permissions were left unchanged."""
        if not self.kept_permission_count:
            return
        messages.info(
            request,
            ngettext(
                "%(count)d existing permission was already at or above the selected "
                "level and was kept.",
                "%(count)d existing permissions were already at or above the selected "
                "level and were kept.",
                self.kept_permission_count,
            )
            % {"count": self.kept_permission_count},
        )

    def _get_selected_friends(self, request) -> Sequence[User]:
        """Get selected friends from the request.

        Args:
            request: The HTTP request

        Returns:
            Sequence of selected users
        """
        friend_ids = self._parse_user_ids(request.POST.getlist("friends"))
        if not friend_ids:
            return []

        allowed_friend_profiles = request.user.profile.friends.all()
        friends = list(
            User.objects.filter(id__in=friend_ids, profile__in=allowed_friend_profiles)
            .select_related("profile")
            .order_by(by_name("username"))
        )
        found_friend_ids = {friend.id for friend in friends}
        if found_friend_ids != friend_ids:
            logger.warning(
                "User %s tried to share with non-friend or unknown users: %s",
                request.user,
                sorted(friend_ids - found_friend_ids),
            )
            raise PermissionDenied(NON_FRIEND_SHARE_ERROR)

        return friends

    def _parse_user_ids(self, raw_ids: list[str]) -> set[int]:
        """Parse posted user IDs and reject malformed values."""
        try:
            return {int(raw_id) for raw_id in raw_ids}
        except (TypeError, ValueError) as e:
            raise ValidationError(gettext("Invalid friend selection.")) from e

    def _get_selection_from_request(self, request) -> dict[str, list[str]]:
        """Get the IDs of selected objects from the request.

        Args:
            request: The HTTP request

        Returns:
            Dictionary containing the IDs of selected objects by type
        """
        return {
            "person_ids": request.POST.getlist("persons"),
            "person_group_ids": request.POST.getlist("person_groups"),
            "gift_ids": request.POST.getlist("gifts"),
            "event_ids": request.POST.getlist("events"),
            "relation_ids": request.POST.getlist("relations"),
        }

    def _share_simple_entities(
        self,
        model: type[Model],
        uuid_field: str,
        ids: list[str],
        friends: Sequence[User],
        permission_level: int,
        *,
        actor: User,
        object_label: str,
    ) -> int:
        """Share selected entities of a simple type with selected friends."""
        objects = self._get_shareable_objects(
            actor,
            model,
            uuid_field,
            ids,
            permission_level,
            object_label=object_label,
        )

        for obj in objects:
            for friend in friends:
                self._share_object_with_friend(actor, friend, obj, permission_level)

        return len(objects)

    def _share_persons(
        self,
        person_ids: list[str],
        friends: Sequence[User],
        permission_level: int,
        *,
        actor: User,
    ) -> int:
        """Share selected persons with selected friends."""
        return self._share_simple_entities(
            Person,
            "person_id",
            person_ids,
            friends,
            permission_level,
            actor=actor,
            object_label="persons",
        )

    def _share_person_groups(
        self,
        person_group_ids: list[str],
        friends: Sequence[User],
        *,
        share_members: bool = False,
        share_children: bool = False,
        permission_level: int,
        actor: User,
    ) -> int:
        """Share selected groups with selected friends.

        Args:
            person_group_ids: List of group IDs to share
            friends: Sequence of friends to share with
            share_members: If True, the persons in the groups are also shared
            share_children: If True, all child groups are also shared
            permission_level: Permission level to apply
            actor: User performing the share

        Returns:
            Number of shared groups
        """
        groups = self._get_shareable_objects(
            actor,
            PersonGroup,
            "group_id",
            person_group_ids,
            permission_level,
            object_label="person groups",
        )

        # Collect all groups to share (including children if requested)
        all_groups_to_share = set(groups)
        if share_children:
            descendants = PersonGroup.hierarchy_subquery(groups)
            all_groups_to_share.update(PersonGroup.objects.filter(pk__in=descendants))

        # Deterministic order so concurrent shares take the row locks in the same order
        all_groups_to_share = sorted(all_groups_to_share, key=lambda group: group.pk)
        for group in all_groups_to_share:
            self._validate_share_permission(actor, group, permission_level, "person groups")

            if share_members:
                for person in group.person_set.all():
                    self._validate_share_permission(actor, person, permission_level, "persons")

        # Share all groups
        for group in all_groups_to_share:
            for friend in friends:
                with transaction.atomic():
                    self._share_object_with_friend(actor, friend, group, permission_level)

                    # If requested, also share the persons in the group
                    if share_members:
                        for person in group.person_set.order_by("pk"):
                            self._share_object_with_friend(actor, friend, person, permission_level)

        return len(all_groups_to_share)

    def _share_gifts(
        self,
        gift_ids: list[str],
        friends: Sequence[User],
        permission_level: int,
        *,
        actor: User,
    ) -> int:
        """Share selected gifts with selected friends."""
        return self._share_simple_entities(
            Gift,
            "gift_id",
            gift_ids,
            friends,
            permission_level,
            actor=actor,
            object_label="gifts",
        )

    def _share_events(
        self,
        event_ids: list[str],
        friends: Sequence[User],
        permission_level: int,
        *,
        actor: User,
    ) -> int:
        """Share selected events with selected friends."""
        return self._share_simple_entities(
            Event,
            "event_id",
            event_ids,
            friends,
            permission_level,
            actor=actor,
            object_label="events",
        )

    def _share_relations(
        self,
        relation_ids: list[str],
        friends: Sequence[User],
        permission_level: int,
        *,
        actor: User,
    ) -> int:
        """Share selected relations with selected friends.

        Includes cascade sharing of related objects.

        Args:
            relation_ids: List of relation IDs to share
            friends: Sequence of friends to share with
            permission_level: Permission level to apply
            actor: User performing the share

        Returns:
            Number of shared relations
        """
        relations = self._get_shareable_objects(
            actor,
            Relation,
            "relation_id",
            relation_ids,
            permission_level,
            object_label="relations",
        )

        for friend in friends:
            for relation in relations:
                self._share_relation_with_friend(actor, friend, relation, permission_level)

        # After every grant, so a recipient who was just made an owner is not reported
        for relation in relations:
            if warning := surprise_sharing_warning(relation, friends):
                self.surprise_warnings.append(warning)

        return len(relations)

    def _share_relation_with_friend(
        self, actor: User, friend: User, relation: Relation, permission_level: int
    ) -> None:
        """Share a relation and what it displays without lowering existing access.

        ``SharingService.grant`` never lowers access to the related objects but overwrites
        the permission on the relation itself, so it is only used when it raises it.
        """
        related_objects = SharingService.related_objects(relation)
        with transaction.atomic():
            for obj in (relation, *related_objects):
                PermissionService.lock_object(obj)

            if PermissionService.get_permission(relation, friend) < permission_level:
                SharingService.grant(actor, relation, friend, permission_level)
                return

            self.kept_permission_count += 1
            # Keep the relation's access but still expose the objects it displays
            for related in related_objects:
                if SharingService.needs_cascade_grant(related, friend, permission_level):
                    SharingService.assert_can_share(actor, related, permission_level)
                    self._share_object_with_friend(actor, friend, related, permission_level)

    def _get_shareable_objects(
        self,
        actor: User,
        model,
        id_field: str,
        object_ids: list[str],
        permission_level: int,
        *,
        object_label: str,
    ) -> list:
        """Return selected objects only when every posted ID is shareable by the actor."""
        requested_ids = {str(object_id) for object_id in object_ids}
        if not requested_ids:
            return []
        if "" in requested_ids:
            raise ValidationError(gettext("Invalid object selection."))

        objects = list(
            model.objects.accessible_by(actor)
            .filter(**{f"{id_field}__in": requested_ids})
            .order_by("pk")
        )
        found_ids = {str(getattr(obj, id_field)) for obj in objects}
        if found_ids != requested_ids:
            logger.warning(
                "User %s tried to share unauthorized or unknown %s: %s",
                actor,
                object_label,
                sorted(requested_ids - found_ids),
            )
            raise PermissionDenied(UNSHAREABLE_OBJECT_ERROR)

        for obj in objects:
            self._validate_share_permission(actor, obj, permission_level, object_label)

        return objects

    def _validate_share_permission(
        self, actor: User, obj, permission_level: int, object_label: str
    ) -> None:
        """Require owner-level share authority and block grants above actor permission."""
        actor_permission = self._get_actor_permission(actor, obj)
        if actor_permission < self.minimum_share_permission:
            logger.warning(
                "User %s with permission %s tried to share %s object %s",
                actor,
                actor_permission,
                object_label,
                obj,
            )
            raise PermissionDenied(INSUFFICIENT_SHARE_PERMISSION_ERROR)

        if permission_level > actor_permission:
            logger.warning(
                "User %s with permission %s tried to grant permission %s on %s object %s",
                actor,
                actor_permission,
                permission_level,
                object_label,
                obj,
            )
            raise PermissionDenied(PERMISSION_ESCALATION_ERROR)

    def _get_actor_permission(self, actor: User, obj) -> int:
        """Return actor permission, treating legacy linked Person owners as owners."""
        return PermissionService.get_effective_permission(obj, actor)

    def _share_object_with_friend(
        self, actor: User, friend: User, obj, permission_level: int
    ) -> bool:
        """Grant a friend at least permission_level on obj, never lowering their access.

        The share page only adds access: an equal or higher direct permission is kept, so
        it can neither demote nor remove an owner. The object's row lock serializes the
        read and the write with the edit pages (``locked_for_permission_change``), so a
        concurrent raise cannot be overwritten with the lower level read before it.

        Returns:
            True when the permission was created or raised, False when it was kept.
        """
        with PermissionService.locked_for_permission_change(obj):
            if PermissionService.get_permission(obj, friend) >= permission_level:
                self.kept_permission_count += 1
                return False

            PermissionService.change_access(actor, obj, friend, permission_level)
        return True


def share_page_url(entity_type: str, ids: Sequence[str]) -> str:
    """Return the URL of the Share page with these objects selected."""
    query = urlencode({"entity_type": entity_type, "ids": ",".join(ids)})
    return f"{reverse('gift_manager:share_objects')}?{query}"


def object_share_url(obj: Model) -> str | None:
    """Return the URL of the Share page with ``obj`` selected, or None if it cannot list it."""
    entity_type = type(obj).__name__.lower()
    target = ShareObjectsView.PRESELECTION_TARGETS.get(entity_type)
    if target is None:
        return None
    _key, id_field = target
    return share_page_url(entity_type, [str(getattr(obj, id_field))])
