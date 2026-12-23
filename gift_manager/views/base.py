"""Base classes and mixins for views."""

import json
import logging
from copy import deepcopy

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.urls import reverse_lazy
from django.utils.translation import gettext
from django.views.generic import CreateView
from django.views.generic import DeleteView
from django.views.generic import DetailView
from django.views.generic import ListView
from django.views.generic import UpdateView

from gift_manager.models import PermissionLevel
from gift_manager.models import Profile
from gift_manager.models import Relation
from gift_manager.name_ordering import by_name
from gift_manager.permissions import PERMISSION_LEVELS
from gift_manager.plan_coordination import hidden_recipient_ids
from gift_manager.plan_coordination import surprise_sharing_warning
from gift_manager.services import PermissionService
from gift_manager.sharing_service import SharingService
from gift_manager.templatetags.custom_filters import format_price
from gift_manager.views.common import get_user

logger = logging.getLogger(__name__)


def report_sharing_warning(request, response, warning: str) -> None:
    """Show a sharing warning to the sharer: a toast for HTMX saves, a flash message otherwise.

    It travels in its own ``showWarning`` event, next to the success notification the response
    already carries, so the two do not overwrite each other.
    """
    if not warning:
        return
    if request.headers.get("HX-Request") != "true":
        messages.warning(request, warning)
        return
    raw = response.headers.get("HX-Trigger", "")
    try:
        triggers = json.loads(raw) if raw else {}
    except ValueError:
        triggers = {raw: {}}  # a plain event name
    triggers["showWarning"] = {"message": warning}
    response["HX-Trigger"] = json.dumps(triggers)


class HTMXResponseMixin:
    """Mixin to handle HTMX-specific responses and template selection."""

    htmx_template_name = None
    close_modal = False
    close_offcanvas = False

    @staticmethod
    def build_hx_trigger_header(events) -> str:
        """Return an HTMX trigger header from event names and event detail mappings."""
        event_details = {}
        for event in events:
            if isinstance(event, str):
                event_details[event] = {}
            else:
                event_details.update(event)
        return json.dumps(event_details)

    def dispatch(self, request, *args, **kwargs):
        """Detect HTMX requests and store the flag."""
        self.is_htmx = request.headers.get("HX-Request") == "true"
        return super().dispatch(request, *args, **kwargs)

    def get_template_names(self):
        """Return HTMX-specific template if available and request is HTMX."""
        if self.is_htmx and hasattr(self, "htmx_template_name") and self.htmx_template_name:
            return [self.htmx_template_name]
        return super().get_template_names()

    def form_valid(self, form):
        """Handle successful form submission with HTMX-specific responses."""
        response = super().form_valid(form)

        logger.debug(
            "[HTMXResponseMixin.form_valid] is_htmx=%s, response status=%s",
            self.is_htmx,
            getattr(response, "status_code", "N/A"),
        )

        if self.is_htmx:
            # Build HX-Trigger events
            triggers = []

            # Always trigger list update for CRUD operations
            triggers.append("list:update")

            # Add modal/offcanvas close triggers if specified
            if getattr(self, "close_modal", False):
                triggers.append("modal:close")
            if getattr(self, "close_offcanvas", False):
                triggers.append("offcanvas:close")

            # Add success notification
            if hasattr(self, "get_success_message"):
                success_message = self.get_success_message()  # pylint: disable=assignment-from-none
                if success_message:
                    triggers.append(
                        {"showNotification": {"message": success_message, "type": "success"}}
                    )

            # For HTMX requests, don't redirect - return empty response with triggers
            if hasattr(response, "status_code") and response.status_code == 302:
                response = HttpResponse("")
                response["HX-Reswap"] = "none"

            # Set HX-Trigger header on the final response
            if triggers:
                trigger_value = self.build_hx_trigger_header(triggers)
                response["HX-Trigger"] = trigger_value
                logger.debug("[HTMXResponseMixin.form_valid] Set HX-Trigger: %s", trigger_value)

        logger.debug(
            "[HTMXResponseMixin.form_valid] Final response status=%s, headers=%s",
            getattr(response, "status_code", "N/A"),
            dict(response.items()) if hasattr(response, "items") else "N/A",
        )
        return response

    def form_invalid(self, form):
        """Handle form validation errors with HTMX-specific responses."""
        response = super().form_invalid(form)

        if self.is_htmx:
            response.status_code = 422
            # Add error notification trigger
            error_message = "Please correct the errors below."
            response["HX-Trigger"] = json.dumps(
                {"showNotification": {"message": error_message, "type": "error"}}
            )

        return response

    def delete(self, request, *args, **kwargs):
        """Handle DELETE requests with HTMX-specific responses."""
        response = super().delete(request, *args, **kwargs)

        if self.is_htmx:
            # Build HX-Trigger events for delete operations
            triggers = []

            # Always trigger list update for delete operations
            triggers.append("list:update")

            # Add modal close trigger if specified
            if getattr(self, "close_modal", False):
                triggers.append("modal:close")

            # Add success notification
            if hasattr(self, "get_success_message"):
                success_message = self.get_success_message()  # pylint: disable=assignment-from-none
                if success_message:
                    triggers.append(
                        {"showNotification": {"message": success_message, "type": "success"}}
                    )

            # Set HX-Trigger header
            if triggers:
                response["HX-Trigger"] = self.build_hx_trigger_header(triggers)

            # For HTMX requests, don't redirect - return empty response
            if hasattr(response, "status_code") and response.status_code == 302:
                return HttpResponse("")

        return response

    def get_success_message(self):
        """Override in subclasses to provide success messages."""
        return


class FilterByUserMixin:
    """Mixin to filter objects by the current user."""

    def get_queryset(self):
        return self.model.objects.accessible_by(self.request.user)


class GetObjectByTokenMixin:
    """Mixin to get an object by its token."""

    pk_name = None

    def get_object(self, queryset=None):
        queryset = self.get_queryset()
        obj_id = self.kwargs.get("pk")
        if obj_id is None:
            msg = "No object found matching the query"
            raise Http404(msg)
        if self.pk_name is None:
            msg = "pk_name attribute is required"
            raise AttributeError(msg)
        kwargs = {self.pk_name: obj_id}
        return get_object_or_404(queryset, **kwargs)


LEAVE_ACCESS_QUERY = "intent=leave_access"


def delete_action_button(context: dict, *, url: str, label: str) -> dict:
    """Return a detail page's delete button, following ``context["delete_mode"]``.

    "delete" keeps the Delete button, "leave" turns it into "Remove my access" (the object stays
    shared with the others), and anything else disables it with the reason. ``context`` comes
    from ``ContextPermissionMixin``.
    """
    mode = context["delete_mode"]
    if mode == PermissionService.DELETE_MODE_DELETE:
        return {"type": "delete", "url": url, "label": label}
    if mode == PermissionService.DELETE_MODE_LEAVE:
        return {
            "type": "leave",
            "url": f"{url}?{LEAVE_ACCESS_QUERY}",
            "label": gettext("Remove my access"),
            "tooltip": gettext("It stays shared with the other people who have access."),
        }
    if mode == PermissionService.DELETE_MODE_HANDOVER:
        return {
            "type": "leave",
            "url": f"{url}?{LEAVE_ACCESS_QUERY}",
            "label": gettext("Hand over and remove my access"),
            "tooltip": gettext(
                "You are its only owner: choose who becomes the owner before you leave it."
            ),
        }
    return {
        "type": "delete",
        "url": url,
        "label": label,
        "enabled": False,
        "tooltip": context["delete_disabled_reason"],
    }


class ContextPermissionMixin:
    """Mixin to add permission context to the view."""

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context["is_editor"] = (
            PermissionService.get_effective_permission(self.object, user) >= PermissionLevel.EDITOR
        )
        mode, reason = PermissionService.delete_mode_for(user, self.object)
        context["delete_mode"] = mode
        context["delete_disabled_reason"] = reason
        context["can_leave_access"] = mode in {
            PermissionService.DELETE_MODE_LEAVE,
            PermissionService.DELETE_MODE_HANDOVER,
        }
        return context


class BaseListView(LoginRequiredMixin, ListView):
    """Base class for list views."""

    template_name = None  # Will be defined in the subclasses
    context_object_name = "data"
    login_url = "/accounts/login/"
    redirect_field_name = "redirect_to"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.column_names = {}  # Will be defined in the subclasses

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["type"] = self.object_type
        context["translated_type"] = gettext(self.object_type)
        context["column_names"] = self.column_names
        return context


class SharedUsersMixin:
    """Mixin to add shared users with their permissions to the context."""

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)

        # Get the users with whom this object is shared, with their permissions
        permissions = PermissionService.get_permission_map(self.object)
        # A surprise plan is hidden from its recipient: say so next to the person it is shared with
        hidden_ids = (
            hidden_recipient_ids(self.object) if isinstance(self.object, Relation) else set()
        )
        shared_users = []
        for user in self.object.shared_with.exclude(id=self.request.user.id).order_by(
            by_name("username")
        ):
            permission = permissions.get(user.id, PermissionLevel.NONE)
            permission_label = PermissionLevel.get_label(permission)
            shared_users.append(
                {
                    "user": user,
                    "permission": permission,
                    "permission_label": permission_label,
                    "hidden_surprise": user.id in hidden_ids,
                }
            )

        context["shared_users"] = shared_users
        return context


class QueryStringPrefillMixin:
    """Prefill create-form fields from query-string parameters.

    ``prefill_fields`` maps a query-string parameter to the form field it fills. Only
    non-empty values for declared fields are used, so the form is never prefilled with
    arbitrary data.
    """

    prefill_fields: dict[str, str] = {}

    def get_initial(self) -> dict:
        initial = super().get_initial()
        for param, field in self.prefill_fields.items():
            value = self.request.GET.get(param, "").strip()
            if value:
                initial[field] = value
        return initial


class CreatePermissionMixin:
    """Mixin to add shared user permissions to CreateView forms."""

    def get_initial(self) -> dict:
        initial = super().get_initial()

        # Get the current user profile and its friends
        current_user_profile = Profile.objects.get(user=self.request.user)
        friend_profiles = current_user_profile.friends.all()
        friend_users = User.objects.filter(profile__in=friend_profiles)

        # Prepare the lists for the shared users and unshared friends
        self.unshared_friends = [
            {
                "user": friend,
                "form_id": f"share_{friend.id}",  # Unique identifier for the form
            }
            for friend in friend_users
        ]
        return initial

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        if hasattr(self, "unshared_friends"):
            context["unshared_friends"] = self.unshared_friends

        # Add the permission levels available for the dropdown menus
        # Force evaluation of lazy translations in the current language context
        context["permission_levels"] = [
            {"value": level["value"], "label": str(level["label"])} for level in PERMISSION_LEVELS
        ]
        return context

    def form_valid(self, form):
        """Process the form and add shared user permissions."""
        # Save the object and get the response
        response = super().form_valid(form)

        friend_user_ids = set(
            User.objects.filter(profile__in=self.request.user.profile.friends.all()).values_list(
                "id", flat=True
            )
        )

        # Process the shared users
        granted_users = []
        for key, value in self.request.POST.items():
            if (
                key.startswith("share_with_") and value
            ):  # Not empty value means the user is selected
                try:
                    user_id = int(key.split("_")[-1])
                    permission = PermissionService.validate_permission_level(int(value))
                    user = User.objects.get(id=user_id)

                except (ValueError, TypeError) as e:
                    logger.warning("Invalid permission value: %s", e)
                    raise PermissionDenied(gettext("Invalid permission value.")) from e
                except User.DoesNotExist:
                    logger.warning("User not found: %s", user_id)
                    raise PermissionDenied(gettext("User not found.")) from None

                if user_id not in friend_user_ids:
                    raise PermissionDenied(gettext("Objects can only be shared with friends."))

                # Create or update the permission for this user (cascading to related objects)
                SharingService.grant(self.request.user, self.object, user, permission)
                granted_users.append(user)

        report_sharing_warning(
            self.request, response, surprise_sharing_warning(self.object, granted_users)
        )
        return response


class BaseCreateView(LoginRequiredMixin, CreatePermissionMixin, HTMXResponseMixin, CreateView):
    """Base class for create views."""

    template_name = "gift_manager/create_form.html"
    htmx_template_name = "gift_manager/includes/form_partial.html"
    form_fields_template = "gift_manager/includes/forms/generic_fields.html"
    form_css_class = "entity-form"
    form_type = "entity"
    show_sharing_section = True
    close_offcanvas = True
    login_url = "/accounts/login/"

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["type"] = self.object_type
        context["translated_type"] = gettext(self.object_type)
        context["action"] = gettext("Create")
        context["cancel_url"] = self.get_cancel_url()
        context.setdefault("form_action_url", self.request.path)
        context["form_fields_template"] = self.form_fields_template
        context["form_css_class"] = self.form_css_class
        context["form_type"] = self.form_type
        context["form_surface"] = "offcanvas" if self.is_htmx else "page"
        context["sharing_mode"] = "create"
        context["show_sharing_section"] = self.show_sharing_section
        return context

    def get_cancel_url(self) -> str:
        """URL to redirect to when the cancel button is clicked."""
        # Prefer dynamic success URL if provided by subclass
        try:
            url = self.get_success_url()
            if url:
                return url
        except Exception:  # noqa: S110
            pass
        # Fallback to static success_url if defined
        return getattr(self, "success_url", "/")

    def form_valid(self, form):
        try:
            with transaction.atomic():
                response = super().form_valid(form)

                PermissionService.create_or_update_permission(
                    self.request.user,
                    form.instance,
                    permission_level=PermissionLevel.OWNER,
                    object_attr=self.context_object_name,
                )
                return response
        except Exception:
            logger.exception("Error in BaseCreateView.form_valid")
            raise


class EditPermissionMixin:
    """Mixin to add shared user permissions to UpdateView forms."""

    def get_initial(self) -> dict:
        initial = super().get_initial()
        self.object = self.get_object()

        # Get the current user profile and its friends
        current_user_profile = Profile.objects.get(user=self.request.user)
        friend_profiles = current_user_profile.friends.all()
        friend_users = User.objects.filter(profile__in=friend_profiles).order_by(
            by_name("username")
        )

        # Prepare the lists for the shared users and unshared friends
        friends_list = []
        permissions = PermissionService.get_permission_map(self.object)

        # Process all friends and determine their sharing status
        for friend in friend_users:
            # Check if the friend is already shared with
            is_shared = friend.id in permissions

            if is_shared:
                permission = permissions[friend.id]
                permission_label = PermissionLevel.get_label(permission)

                friends_list.append(
                    {
                        "user": friend,
                        "permission": permission,
                        "permission_label": permission_label,
                        "form_id": f"perm_{friend.id}",  # Unique identifier for the form
                        "is_shared": True,
                    }
                )
            else:
                friends_list.append(
                    {
                        "user": friend,
                        "permission": None,
                        "form_id": f"share_{friend.id}",  # Unique identifier for the form
                        "is_shared": False,
                    }
                )

        self.friends_list = friends_list
        return initial

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        if hasattr(self, "shared_users"):
            context["shared_users"] = self.shared_users
        if hasattr(self, "unshared_friends"):
            context["unshared_friends"] = self.unshared_friends
        if hasattr(self, "friends_list"):
            context["friends_list"] = self.friends_list

        # Add the permission levels available for the dropdown menus
        context["permission_levels"] = deepcopy(PERMISSION_LEVELS)
        return context

    def form_valid(self, form):
        """Persist permission selectors submitted with the main edit form."""
        with transaction.atomic():
            response = super().form_valid(form)
            with PermissionService.locked_for_permission_change(self.object):
                warning = self._process_main_form_permission_fields()
        report_sharing_warning(self.request, response, warning)
        return response

    def _process_main_form_permission_fields(self) -> str:
        """Apply non-JavaScript edit-time sharing changes from permission_<id> fields."""
        granted_users = []
        for key, value in self.request.POST.items():
            if not key.startswith("permission_"):
                continue

            try:
                user_id = int(key.removeprefix("permission_"))
            except ValueError:
                logger.warning("Invalid permission field name: %s", key)
                raise PermissionDenied(gettext("Invalid permission value.")) from None

            try:
                user = User.objects.get(id=user_id)
                current_permission = PermissionService.get_permission(self.object, user)
                if value == "not_shared":
                    if current_permission == PermissionLevel.NONE:
                        continue
                    PermissionService.assert_can_manage_permission(
                        self.request.user,
                        self.object,
                        user,
                        None,
                    )
                    PermissionService.delete_permission(user, self.object)
                elif value:
                    permission_level = int(value)
                    PermissionService.validate_permission_level(permission_level)
                    if current_permission == permission_level:
                        continue
                    PermissionService.assert_can_manage_permission(
                        self.request.user,
                        self.object,
                        user,
                        permission_level,
                    )
                    SharingService.grant(self.request.user, self.object, user, permission_level)
                    granted_users.append(user)
            except PermissionDenied:
                raise
            except User.DoesNotExist:
                logger.warning("User not found for permission update: %s", user_id)
                raise PermissionDenied(gettext("User not found.")) from None
            except (ValueError, TypeError) as e:
                logger.warning("Invalid permission update from main form: %s", e)
                raise PermissionDenied(gettext("Invalid permission value.")) from e

        return surprise_sharing_warning(self.object, granted_users)

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        self.is_htmx = request.headers.get("HX-Request") == "true"

        # Case 1: Update an existing permission
        if "update_permission" in request.POST:
            return self._handle_update_permission(request)

        # Case 2: Remove an existing sharing
        if "remove_share" in request.POST:
            return self._handle_remove_share(request)

        # Case 3: Share the object with a new user
        if "share_with" in request.POST:
            return self._handle_share_with(request)

        # HTMX permission change (no explicit action parameter)
        if self.is_htmx and "permission" in request.POST:
            return self._handle_update_permission(request)

        # For other cases, call the parent post method
        return super().post(request, *args, **kwargs)

    def _handle_grant_permission(self, request, permission_level: int) -> HttpResponse:
        """Grant or update sharing permission for a user."""
        try:
            user, _username = get_user(request.POST.get("user_id"))
        except (User.DoesNotExist, ValueError, TypeError):
            logger.warning("User not found for permission change: %s", request.POST.get("user_id"))
            return self._handle_error(request, gettext("User not found."))

        try:
            with PermissionService.locked_for_permission_change(self.object):
                PermissionService.assert_can_manage_permission(
                    request.user,
                    self.object,
                    user,
                    permission_level,
                )
                SharingService.grant(request.user, self.object, user, permission_level)
            warning = surprise_sharing_warning(self.object, [user])

            if self.is_htmx:
                response = render(
                    request,
                    "gift_manager/includes/permission_row_partial.html",
                    {
                        "shared_user": user,
                        "permission": permission_level,
                        "permission_levels": PERMISSION_LEVELS,
                        "is_shared": True,
                        "update_url": request.path,
                    },
                )
                if warning:
                    response["HX-Trigger"] = json.dumps(
                        {"showNotification": {"message": warning, "type": "warning"}}
                    )
                return response

            if warning:
                messages.warning(request, warning)
            return self.get(request)

        except (ValueError, TypeError) as e:
            logger.warning("Invalid permission value: %s", e)
            return self._handle_error(request, gettext("Invalid permission value."))

    def _handle_update_permission(self, request) -> HttpResponse:
        """Update an existing permission."""
        permission_value = request.POST.get("permission")
        if permission_value == "not_shared":
            return self._handle_remove_share(request)

        try:
            new_permission = int(permission_value)
        except (ValueError, TypeError) as e:
            logger.warning("Invalid permission value: %s", e)
            return self._handle_error(request, gettext("Invalid permission value."))

        return self._handle_grant_permission(request, new_permission)

    def _handle_remove_share(self, request) -> HttpResponse:
        """Remove an existing sharing."""
        try:
            user, _username = get_user(request.POST.get("user_id"))
        except (User.DoesNotExist, ValueError, TypeError):
            logger.warning("User not found for share removal: %s", request.POST.get("user_id"))
            return self._handle_error(request, gettext("User not found."))

        with PermissionService.locked_for_permission_change(self.object):
            PermissionService.assert_can_manage_permission(
                request.user,
                self.object,
                user,
                None,
            )
            PermissionService.delete_permission(user, self.object)

        if self.is_htmx:
            # The re-rendered row shows the removed sharing
            return render(
                request,
                "gift_manager/includes/permission_row_partial.html",
                {
                    "shared_user": user,
                    "permission": None,
                    "permission_levels": PERMISSION_LEVELS,
                    "is_shared": False,
                    "update_url": request.path,
                },
            )

        # Fallback for non-HTMX requests: the page shows the removed sharing
        return self.get(request)

    def _handle_share_with(self, request) -> HttpResponse:
        """Share the object with a new user."""
        try:
            permission = int(request.POST.get("permission", PermissionLevel.VIEWER))
        except (ValueError, TypeError) as e:
            logger.warning("Invalid permission value for sharing: %s", e)
            return self._handle_error(request, gettext("Invalid permission value."))

        return self._handle_grant_permission(request, permission)

    def _handle_error(self, request, error_message: str) -> HttpResponse:
        """Handle errors by returning appropriate response.

        Args:
            request: The HTTP request.
            error_message: The error message to display to the user.
        """
        messages.error(request, error_message)
        return self.get(request)


class BaseUpdateView(
    FilterByUserMixin,
    GetObjectByTokenMixin,
    LoginRequiredMixin,
    EditPermissionMixin,
    HTMXResponseMixin,
    UpdateView,
):
    """Base class for update views."""

    template_name = "gift_manager/edit_form.html"
    htmx_template_name = "gift_manager/includes/form_partial.html"
    form_fields_template = "gift_manager/includes/forms/generic_fields.html"
    form_css_class = "entity-form"
    form_type = "entity"
    show_sharing_section = True
    close_offcanvas = True
    login_url = "/accounts/login/"
    required_permission = PermissionLevel.EDITOR

    def get_object(self, queryset=None):
        """Return the object only when the current user can edit it."""
        obj = super().get_object(queryset)
        self._ensure_user_can_edit(obj)
        return obj

    def _ensure_user_can_edit(self, obj) -> None:
        """Deny edit-form access unless the current user has editor permission."""
        permission = PermissionService.get_effective_permission(obj, self.request.user)

        if permission < self.required_permission:
            logger.warning(
                "User %s with permission %s tried to edit %s object %s",
                self.request.user,
                permission,
                self.object_type,
                obj,
            )
            raise PermissionDenied(gettext("You do not have permission to edit this object."))

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["type"] = self.object_type
        context["translated_type"] = gettext(self.object_type)
        context["action"] = gettext("Edit")
        context["cancel_url"] = self.get_cancel_url()
        context.setdefault("form_action_url", self.request.path)
        context["form_fields_template"] = self.form_fields_template
        context["form_css_class"] = self.form_css_class
        context["form_type"] = self.form_type
        context["form_surface"] = "offcanvas" if self.is_htmx else "page"
        context["sharing_mode"] = "edit"
        context["show_sharing_section"] = self.show_sharing_section
        context.update(self._delete_action_context(self.get_delete_url()))
        return context

    def _delete_action_context(self, delete_url: str | None) -> dict:
        """The edit form's delete button follows what deleting does for this user."""
        if delete_url is None:
            return {"delete_url": None}
        mode, reason = PermissionService.delete_mode_for(self.request.user, self.object)
        if mode == PermissionService.DELETE_MODE_LEAVE:
            return {
                "delete_url": f"{delete_url}?{LEAVE_ACCESS_QUERY}",
                "delete_label": gettext("Remove my access"),
            }
        if mode == PermissionService.DELETE_MODE_HANDOVER:
            return {
                "delete_url": f"{delete_url}?{LEAVE_ACCESS_QUERY}",
                "delete_label": gettext("Hand over and remove my access"),
            }
        if mode == PermissionService.DELETE_MODE_DELETE:
            return {"delete_url": delete_url}
        # Shown disabled with the reason (e.g. the only owner with nobody to hand it over to)
        return {"delete_url": delete_url, "delete_disabled_reason": reason}

    def get_cancel_url(self) -> str:
        """URL to redirect to when the cancel button is clicked."""
        return reverse_lazy(
            f"gift_manager:{self.detail_url_name}", kwargs={"pk": self.kwargs["pk"]}
        )

    def get_delete_url(self) -> str | None:
        """URL for the delete confirmation page, when the conventional route exists."""
        delete_url_name = getattr(self, "delete_url_name", None)
        if delete_url_name is None and self.detail_url_name.endswith("_detail"):
            delete_url_name = self.detail_url_name.removesuffix("_detail") + "_delete"

        if delete_url_name is None:
            return None

        return reverse(f"gift_manager:{delete_url_name}", kwargs={"pk": self.kwargs["pk"]})

    def form_valid(self, form):
        with transaction.atomic():
            return super().form_valid(form)

    def get_success_url(self) -> str:
        return reverse(
            f"gift_manager:{self.detail_url_name}",
            kwargs={"pk": getattr(self.object, self.pk_name)},
        )


class DeleteSharedMixin:
    """Mixin to delete shared objects."""

    def get_display_object_type(self) -> str:
        """Return the user-facing object type used in delete messages."""
        return getattr(self, "display_object_type", self.object_type)

    def get_new_owner(self):
        """Return the user chosen to take over the object (only owner leaving), if any."""
        try:
            new_owner_id = int(self.request.POST.get("new_owner", ""))
        except ValueError:
            return None
        return User.objects.filter(pk=new_owner_id).first()

    def is_leave_access_request(self) -> bool:
        """Return whether this request explicitly asks to remove only current access."""
        if self.request.method == "POST":
            return (
                "leave_access" in self.request.POST
                or self.request.POST.get("intent") == "leave_access"
            )
        return self.request.GET.get("intent") == "leave_access"

    def post(self, request, *args, **kwargs):
        """Overload the delete method to handle conditional deletion.

        If the object is shared with other users, only the sharing with the current user is removed.
        Otherwise, the object is completely deleted.
        """
        with transaction.atomic():
            self.object = self.get_object()
            success_url = self.get_success_url()
            action = PermissionService.delete_or_leave(
                request.user,
                self.object,
                is_leave_request=self.is_leave_access_request(),
                new_owner=self.get_new_owner(),
            )

            if action == PermissionService.DELETE_RESULT_UNSHARED:
                success_message = gettext(
                    "You no longer have access to this {}, but it remains shared with other users"
                ).format(gettext(self.get_display_object_type()).lower())
            else:
                success_message = gettext("{} successfully deleted").format(
                    gettext(self.get_display_object_type())
                )

            # Handle HTMX vs regular requests
            is_htmx = getattr(self, "is_htmx", False)
            logger.debug("Delete request - is_htmx: %s", is_htmx)

            if is_htmx:
                # For HTMX requests, return appropriate response with triggers
                response = HttpResponse("")

                # Build HX-Trigger events
                triggers = []
                triggers.append("list:update")

                if getattr(self, "close_modal", False):
                    triggers.append("modal:close")

                triggers.append(
                    {"showNotification": {"message": success_message, "type": "success"}}
                )

                response["HX-Trigger"] = HTMXResponseMixin.build_hx_trigger_header(triggers)
                logger.debug("HTMX response - HX-Trigger: %s", response["HX-Trigger"])
                return response
            # For regular requests, add message and redirect
            logger.debug("Regular response - redirecting to: %s", success_url)
            messages.success(request, success_message)
            return redirect(success_url)


class CancelToPreviousMixin:
    """Mixin to redirect to the previous page or a default URL."""

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        # Retrieve the referer URL (previous page) or use the default URL
        referer = self.request.META.get("HTTP_REFERER")
        context["cancel_url"] = referer or self.success_url
        return context


class DeleteConfirmationMixin:
    """Mixin to provide delete confirmation data for modal templates."""

    def get_entity_icon(self):
        """Return the FontAwesome icon class for the entity type."""
        icon_map = {
            "person": "user",
            "gift": "gift",
            "event": "calendar-alt",
            "relation": "hand-holding-heart",
            "persongroup": "layer-group",
            "gifttag": "tag",
        }
        return icon_map.get(self.object_type.lower(), "cube")

    def get_entity_details(self):
        """Return a list of additional details to display for the entity."""
        details = []

        # Add common details based on object attributes
        # Person emails are stored encrypted: only ever display the decoded value.
        if hasattr(self.object, "email_address") and (email := self.object.email):
            details.append(gettext("Email: {email}").format(email=email))

        if hasattr(self.object, "created_at") and self.object.created_at:
            details.append(
                gettext("Created: {date}").format(date=self.object.created_at.strftime("%Y-%m-%d"))
            )

        if hasattr(self.object, "date_summary") and getattr(self.object, "is_scheduled", False):
            schedule = self.object.date_summary
            details.append(gettext("Schedule: {schedule}").format(schedule=schedule))

        if getattr(self.object, "price", None) is not None:
            currency = self.request.user.profile.currency
            details.append(
                gettext("Price: {price}").format(price=format_price(self.object.price, currency))
            )

        return details

    def _count_visible(self, related_manager) -> int:
        """Count the related objects, counting only the gift plans the user may see."""
        queryset = related_manager.all()
        if queryset.model is Relation:
            queryset = Relation.objects.accessible_by(self.request.user).filter(
                pk__in=queryset.values("pk")
            )
        return queryset.count()

    def get_related_objects(self):
        """Return information about related objects that will be affected."""
        related = []

        # Check for common relationships
        if hasattr(self.object, "gifts") and hasattr(self.object.gifts, "count"):
            count = self._count_visible(self.object.gifts)
            if count > 0:
                related.append(
                    {"name": "gift", "name_plural": "gifts", "count": count, "icon": "gift"}
                )

        if hasattr(self.object, "events") and hasattr(self.object.events, "count"):
            count = self._count_visible(self.object.events)
            if count > 0:
                related.append(
                    {
                        "name": "event",
                        "name_plural": "events",
                        "count": count,
                        "icon": "calendar-alt",
                    }
                )

        if hasattr(self.object, "relations") and hasattr(self.object.relations, "count"):
            count = self._count_visible(self.object.relations)
            if count > 0:
                related.append(
                    {
                        "name": "relation",
                        "name_plural": "relations",
                        "count": count,
                        "icon": "hand-holding-heart",
                    }
                )

        return related

    def get_cascade_warning(self):
        """Return a warning message about cascade deletions if applicable."""
        # Override in subclasses for specific cascade warnings
        return

    def get_additional_fields(self):
        """Return additional form fields needed for deletion."""
        return {}


class BaseDeleteView(
    FilterByUserMixin,
    GetObjectByTokenMixin,
    LoginRequiredMixin,
    DeleteSharedMixin,
    CancelToPreviousMixin,
    DeleteConfirmationMixin,
    HTMXResponseMixin,
    DeleteView,
):
    """Base class for delete views."""

    template_name = "gift_manager/confirm_delete.html"
    htmx_template_name = "gift_manager/includes/delete_confirmation_modal.html"
    close_modal = True
    required_delete_permission = PermissionLevel.EDITOR

    def get_object(self, queryset=None):
        """Return the object only when the current user can delete it or leave it."""
        obj = super().get_object(queryset)
        self._ensure_user_can_delete_or_leave(obj)
        return obj

    def _ensure_user_can_delete_or_leave(self, obj) -> None:
        """Deny delete confirmation access for users without a valid delete action."""
        permission = PermissionService.get_effective_permission(obj, self.request.user)

        if permission < PermissionLevel.VIEWER:
            raise PermissionDenied(gettext("You do not have access to this object."))

        if self.is_leave_access_request() or PermissionService.has_other_access_holder(
            obj, self.request.user
        ):
            # Deleting a shared object only removes the user's own access (delete_or_leave);
            # its only owner first hands it over to someone
            mode, reason = PermissionService.delete_mode_for(self.request.user, obj)
            if mode in {
                PermissionService.DELETE_MODE_LEAVE,
                PermissionService.DELETE_MODE_HANDOVER,
            }:
                return
            if mode == PermissionService.DELETE_MODE_DELETE and not self.is_leave_access_request():
                return
            raise PermissionDenied(reason or gettext("You do not have access to this object."))

        if permission < self.required_delete_permission:
            raise PermissionDenied(gettext("You do not have permission to delete this object."))

        if (
            not PermissionService.has_other_access_holder(obj, self.request.user)
            and permission < self.required_delete_permission
        ):
            raise PermissionDenied(gettext("You do not have permission to delete this object."))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            {
                "entity_type": gettext(self.get_display_object_type()),
                "entity_name": str(self.object),
                "entity_description": getattr(self.object, "description", None),
                "entity_icon": self.get_entity_icon(),
                "entity_details": self.get_entity_details(),
                "delete_url": self.request.path,
                "related_objects": self.get_related_objects(),
                "cascade_warning": self.get_cascade_warning(),
                "additional_fields": self.get_additional_fields(),
                "is_leave_access": self.is_leave_access_request()
                or PermissionService.has_other_access_holder(self.object, self.request.user),
            }
        )
        if (
            context["is_leave_access"]
            and PermissionService.delete_mode_for(self.request.user, self.object)[0]
            == PermissionService.DELETE_MODE_HANDOVER
        ):
            context["handover_candidates"] = PermissionService.handover_candidates(
                self.request.user, self.object
            )
        if context["is_leave_access"]:
            # Leaving only removes the user's own access: the templates then hide the related
            # objects and cascade warnings, which only apply to an actual deletion
            context["additional_fields"] = {
                **context["additional_fields"],
                "intent": "leave_access",
            }
        return context

    def get_success_message(self):
        """Return success message for delete operations."""
        return gettext("{} deleted successfully").format(gettext(self.get_display_object_type()))


class BaseDetailView(
    FilterByUserMixin,
    GetObjectByTokenMixin,
    LoginRequiredMixin,
    ContextPermissionMixin,
    SharedUsersMixin,
    HTMXResponseMixin,
    DetailView,
):
    """Base class for detail views."""

    htmx_template_name = "gift_manager/includes/detail_partial.html"
    login_url = "/accounts/login/"
    redirect_field_name = "redirect_to"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["back_url"] = self.request.GET.get("back")
        if self.request.GET.get("surface") == "page":
            # The full-page shell reloads itself on list:update with ?surface=page
            context["full_page_detail"] = True
        return context
