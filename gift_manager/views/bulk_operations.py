"""Views for handling bulk operations on entities."""

import json
import logging
from typing import Any

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import NON_FIELD_ERRORS
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpRequest
from django.http import HttpResponse
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.utils.translation import ngettext
from django.views import View
from django.views.generic import TemplateView

from gift_manager import wishlist
from gift_manager.forms import RelationForm
from gift_manager.forms import RelationGiftDayForm
from gift_manager.forms import RelationOccasionForm
from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import GiftTag
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Relation
from gift_manager.reminders import offer_reminders
from gift_manager.services import PermissionService
from gift_manager.statuses import RelationStatus
from gift_manager.views.base import HTMXResponseMixin
from gift_manager.views.sharing import share_page_url

logger = logging.getLogger(__name__)


class BulkOperationView(LoginRequiredMixin, View):
    """Handle bulk operations on multiple entities."""

    # Map entity types to their models
    ENTITY_MODELS = {
        "person": Person,
        "gift": Gift,
        "event": Event,
        "relation": Relation,
        "persongroup": PersonGroup,
        "gifttag": GiftTag,
    }

    # Map entity types to their UUID lookup field (not the auto-generated PK)
    ENTITY_UUID_FIELDS = {
        "person": "person_id",
        "gift": "gift_id",
        "event": "event_id",
        "relation": "relation_id",
        "persongroup": "group_id",
        "gifttag": "tag_id",
    }

    def post(self, request: HttpRequest) -> HttpResponse:
        """Handle bulk operation requests."""
        try:
            # Parse request data
            if request.content_type == "application/json":
                data = json.loads(request.body)
            else:
                data = request.POST

            action = data.get("action")
            entity_type = data.get("entity_type")
            entity_ids = data.get("entity_ids", [])

            # Validate input
            if not action or not entity_type or not entity_ids:
                return JsonResponse(
                    {"success": False, "error": _("Missing required parameters")}, status=400
                )

            if entity_type not in self.ENTITY_MODELS:
                return JsonResponse(
                    {"success": False, "error": _("Invalid entity type")}, status=400
                )

            # Convert single ID to list
            if isinstance(entity_ids, str):
                entity_ids = [entity_ids]

            # Handle different bulk actions
            if action == "bulk_delete":
                return self.handle_bulk_delete(request, entity_type, entity_ids)
            if action == "bulk_share":
                return self.handle_bulk_share(request, entity_type, entity_ids)
            if action == "bulk_update_status":
                return self.handle_bulk_update_status(
                    request,
                    entity_type,
                    entity_ids,
                    data.get("new_status"),
                )
            return JsonResponse(
                {"success": False, "error": _("Unknown action: {}").format(action)}, status=400
            )

        except json.JSONDecodeError:
            return JsonResponse({"success": False, "error": _("Invalid JSON data")}, status=400)
        except Exception as e:
            logger.exception("Error in bulk operation: %s", e)
            return JsonResponse(
                {"success": False, "error": _("An error occurred while processing the request")},
                status=500,
            )

    def handle_bulk_delete(
        self, request: HttpRequest, entity_type: str, entity_ids: list[str]
    ) -> HttpResponse:
        """Handle bulk delete operation."""
        model = self.ENTITY_MODELS[entity_type]
        results = {
            "success": True,
            PermissionService.DELETE_RESULT_DELETED: [],
            "failed": [],
            PermissionService.DELETE_RESULT_UNSHARED: [],
            "permission_denied": [],
        }

        try:
            with transaction.atomic():
                for entity_id in entity_ids:
                    self._handle_bulk_delete_item(request, model, entity_type, entity_id, results)

                # Generate success message
                deleted_count = len(results[PermissionService.DELETE_RESULT_DELETED])
                shared_removed_count = len(results[PermissionService.DELETE_RESULT_UNSHARED])
                failed_count = len(results["failed"])
                permission_denied_count = len(results["permission_denied"])

                if deleted_count > 0 or shared_removed_count > 0:
                    message_parts = []
                    if deleted_count > 0:
                        message_parts.append(_("{} items deleted").format(deleted_count))
                    if shared_removed_count > 0:
                        message_parts.append(_("{} items unshared").format(shared_removed_count))

                    success_message = ", ".join(message_parts)
                    if failed_count > 0:
                        success_message += _(", {} items failed").format(failed_count)
                    if permission_denied_count > 0:
                        success_message += _(
                            ", {} items skipped (insufficient permissions)"
                        ).format(permission_denied_count)

                    results["message"] = success_message
                else:
                    results["success"] = False
                    if permission_denied_count > 0:
                        results["error"] = _("Insufficient permissions to delete {} items").format(
                            permission_denied_count
                        )
                    else:
                        results["error"] = _("No items could be processed")

        except Exception as e:
            logger.exception("Error in bulk delete: %s", e)
            results["success"] = False
            results["error"] = _("An error occurred during bulk delete")

        return JsonResponse(results)

    def _handle_bulk_delete_item(
        self,
        request: HttpRequest,
        model,
        entity_type: str,
        entity_id: str,
        results: dict[str, list],
    ) -> None:
        """Handle one bulk delete item and record its result."""
        try:
            result_key = self._delete_or_unshare_object(request, model, entity_type, entity_id)
            results[result_key].append(str(entity_id))
        except PermissionDenied:
            results["permission_denied"].append(str(entity_id))
        except Exception as e:
            logger.warning("Failed to delete %s %s: %s", entity_type, entity_id, e)
            results["failed"].append({"id": str(entity_id), "error": str(e)})

    def _delete_or_unshare_object(
        self, request: HttpRequest, model, entity_type: str, entity_id: str
    ) -> str:
        """Delete an object or remove the current user's share."""
        uuid_field = self.ENTITY_UUID_FIELDS.get(entity_type, model._meta.pk.name)
        obj = get_object_or_404(
            model.objects.accessible_by(request.user),
            **{uuid_field: entity_id},
        )
        return PermissionService.delete_or_leave(request.user, obj)

    def handle_bulk_share(
        self, request: HttpRequest, entity_type: str, entity_ids: list[str]
    ) -> HttpResponse:
        """Handle bulk share operation."""
        # The share page preselects these objects (limited to what the user can access)
        share_url = share_page_url(entity_type, entity_ids)

        return JsonResponse(
            {
                "success": True,
                "redirect_url": share_url,
                "message": _("Redirecting to share page..."),
            }
        )

    def handle_bulk_update_status(
        self,
        request: HttpRequest,
        entity_type: str,
        entity_ids: list[str],
        new_status: str | int | None,
    ) -> HttpResponse:
        """Handle bulk status updates for gift plans."""
        if entity_type != "relation":
            return JsonResponse(
                {
                    "success": False,
                    "error": _("Bulk status updates are only available for gift plans."),
                },
                status=400,
            )

        try:
            relation_status = RelationStatus(int(new_status))
        except (TypeError, ValueError):
            return JsonResponse(
                {"success": False, "error": _("Choose a valid status.")},
                status=400,
            )

        results = {
            "success": True,
            "updated": [],
            "failed": [],
            "permission_denied": [],
        }

        try:
            with transaction.atomic():
                for entity_id in entity_ids:
                    self._handle_bulk_update_status_item(
                        request,
                        entity_id,
                        relation_status,
                        results,
                    )

                updated_count = len(results["updated"])
                failed_count = len(results["failed"])
                permission_denied_count = len(results["permission_denied"])

                if updated_count > 0:
                    results["message"] = _updated_plans_message(
                        updated_count,
                        failed_count,
                        permission_denied_count,
                    )
                else:
                    results["success"] = False
                    if permission_denied_count > 0 and failed_count == 0:
                        results["error"] = ngettext(
                            "You do not have permission to update %(count)d selected gift plan.",
                            "You do not have permission to update %(count)d selected gift plans.",
                            permission_denied_count,
                        ) % {"count": permission_denied_count}
                    else:
                        results["error"] = _("No gift plans could be updated.")

        except Exception as e:
            logger.exception("Error in bulk status update: %s", e)
            results["success"] = False
            results["error"] = _("An error occurred during bulk status update")

        updated = Relation.objects.filter(relation_id__in=results["updated"])
        results["warning"] = wishlist.wish_reservation_warning(updated, request.user)
        return JsonResponse(results)

    def _handle_bulk_update_status_item(
        self,
        request: HttpRequest,
        entity_id: str,
        relation_status: RelationStatus,
        results: dict[str, list],
    ) -> None:
        """Update one gift-plan status and record its result."""
        try:
            relation = Relation.objects.accessible_by(request.user).get(relation_id=entity_id)
        except (Relation.DoesNotExist, ValidationError, ValueError):
            results["failed"].append(
                {
                    "id": str(entity_id),
                    "error": _("Gift plan not found."),
                }
            )
            return

        if (
            PermissionService.get_effective_permission(relation, request.user)
            < PermissionLevel.EDITOR
        ):
            results["permission_denied"].append(str(entity_id))
            return

        relation.status = relation_status
        relation.save(update_fields=["status"])
        results["updated"].append(str(entity_id))


class BulkPlanDatesView(LoginRequiredMixin, View):
    """Change the same dates of several gift plans, in a panel.

    The panel shows one form for all the plans, but each plan is saved by a form of its own: it
    applies the rules of that plan, and nothing is saved when one of them is refused.
    """

    template_name = "gift_manager/includes/bulk_plan_dates_form.html"
    title: str

    def get(self, request: HttpRequest) -> HttpResponse:
        plans, skipped_count = self._selected_plans(request.GET)
        return self._render_form(plans, skipped_count, self.shared_values(plans))

    def post(self, request: HttpRequest) -> HttpResponse:
        plans, skipped_count = self._selected_plans(request.POST)
        refused_plan, refusal = self._save_plans(plans)
        if refusal:
            return self._render_form(
                plans,
                skipped_count,
                request.POST.dict(),
                refused_plan=refused_plan,
                refusal=refusal,
            )

        offer_reminders(request.user, *plans)
        response = HttpResponse("")
        response["HX-Reswap"] = "none"
        response["HX-Trigger"] = HTMXResponseMixin.build_hx_trigger_header(
            [
                {
                    "showNotification": {
                        "message": _updated_plans_message(len(plans), 0, skipped_count),
                        "type": "warning" if skipped_count else "success",
                    }
                },
                "bulk:saved",
                "offcanvas:close",
                "list:update",
            ]
        )
        return response

    def _save_plans(self, plans: list[Relation]) -> tuple:
        """Save all the plans, or none, and return the first one refused with its form, if any.

        A value that no plan can take is refused with the form alone.
        """
        shared_form = self.plan_form(Relation())
        if shared_form.errors.keys() - {NON_FIELD_ERRORS}:
            return None, shared_form
        with transaction.atomic():
            for plan in plans:
                form = self.plan_form(plan)
                if not form.is_valid():
                    transaction.set_rollback(True)
                    return plan, form
                form.save()
        return None, None

    def _selected_plans(self, values) -> tuple[list[Relation], int]:
        """Return the selected plans the user can edit, and how many of the others there are."""
        selected_ids = set(values.get("plans", "").split(","))
        try:
            accessible = list(
                Relation.objects.accessible_by(self.request.user)
                .with_related_objects()
                .filter(relation_id__in=selected_ids)
            )
        except ValidationError:
            accessible = []
        permissions = PermissionService.get_effective_permissions(accessible, self.request.user)
        plans = [plan for plan in accessible if permissions[plan.pk] >= PermissionLevel.EDITOR]
        if not plans:
            raise PermissionDenied
        return plans, len(selected_ids) - len(plans)

    def _render_form(
        self, plans, skipped_count, values, *, refused_plan=None, refusal=None
    ) -> HttpResponse:
        return render(
            self.request,
            self.template_name,
            {
                "form": self.shown_form(plans, values),
                "title": self.title,
                "selection": (self.request.POST or self.request.GET)["plans"],
                "plan_count": len(plans),
                "skipped_count": skipped_count,
                "refused_plan": refused_plan,
                "refusal": refusal,
                **self.extra_context(),
            },
            status=422 if refusal else 200,
        )

    def shared_values(self, plans: list[Relation]) -> dict:
        """Return the current values that all the plans have in common."""
        raise NotImplementedError

    def shown_form(self, plans: list[Relation], values: dict):
        """Return the form of the panel, filled in with ``values``."""
        raise NotImplementedError

    def plan_form(self, plan: Relation):
        """Return the submitted form of one plan."""
        raise NotImplementedError

    def extra_context(self) -> dict:
        return {}


def _shared_value(values) -> object:
    """Return the value all the items have, or None when they differ."""
    distinct = set(values)
    return distinct.pop() if len(distinct) == 1 else None


class BulkGiftDayView(BulkPlanDatesView):
    """Give the same day to several gift plans."""

    title = gettext_lazy("Change the gift day")

    def shared_values(self, plans):
        return {"gift_date": _shared_value(plan.gift_date for plan in plans)}

    def shown_form(self, plans, values):
        return RelationGiftDayForm(initial={"gift_date": values.get("gift_date")})

    def plan_form(self, plan):
        return RelationGiftDayForm(self.request.POST, instance=plan)


class BulkOccasionView(BulkPlanDatesView):
    """Make several gift plans for the same event and date."""

    title = gettext_lazy("Change the occasion")

    def shared_values(self, plans):
        event = _shared_value(plan.event_id for plan in plans)
        return {
            "event": event,
            "occasion_date": event and _shared_value(plan.occasion_date for plan in plans),
        }

    def shown_form(self, plans, values):
        # The dates of a birthday depend on the recipient: there are some to choose for one only
        recipient = _shared_value(plan.recipient_key for plan in plans)
        form = RelationForm(
            initial={
                "recipient": recipient or "",
                "event": values.get("event"),
                "occasion_date": values.get("occasion_date"),
            },
            user=self.request.user,
        )
        form.fields["event"].required = True
        return form

    def plan_form(self, plan):
        return RelationOccasionForm(self.request.POST, instance=plan, user=self.request.user)

    def extra_context(self):
        return {"changes_occasion": True}


def _updated_plans_message(
    updated_count: int, failed_count: int, permission_denied_count: int
) -> str:
    """Build the feedback message for the update of several gift plans."""
    message = ngettext(
        "%(count)d gift plan updated",
        "%(count)d gift plans updated",
        updated_count,
    ) % {"count": updated_count}

    if permission_denied_count > 0:
        message += ngettext(
            ", %(count)d skipped (insufficient permissions)",
            ", %(count)d skipped (insufficient permissions)",
            permission_denied_count,
        ) % {"count": permission_denied_count}

    if failed_count > 0:
        message += ngettext(
            ", %(count)d failed",
            ", %(count)d failed",
            failed_count,
        ) % {"count": failed_count}

    return message


class BulkDeleteConfirmationView(LoginRequiredMixin, TemplateView):
    """View for bulk delete confirmation modal."""

    template_name = "gift_manager/includes/bulk_delete_confirmation_modal.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add bulk delete confirmation context."""
        context = super().get_context_data(**kwargs)

        entity_type = self.request.GET.get("entity_type", "")
        entity_ids = self.request.GET.get("entity_ids", "").split(",")
        entity_ids = [id.strip() for id in entity_ids if id.strip()]

        # Get entity model and objects
        model = BulkOperationView.ENTITY_MODELS.get(entity_type)
        entities = []

        if model and entity_ids:
            try:
                # Filter by user permissions (use UUID field, not auto PK)
                uuid_field = BulkOperationView.ENTITY_UUID_FIELDS.get(
                    entity_type, model._meta.pk.name
                )
                queryset = model.objects.accessible_by(self.request.user)
                entities = list(queryset.filter(**{f"{uuid_field}__in": entity_ids}))
            except Exception as e:
                logger.warning("Error fetching entities for bulk delete confirmation: %s", e)

        count = len(entities)
        warning_message = ""

        if entity_type == "gift":
            warning_message = ngettext(
                "You are about to delete one gift.",
                "You are about to delete %(count)s gifts.",
                count,
            ) % {"count": count}
        elif entity_type == "person":
            warning_message = ngettext(
                "You are about to delete one person.",
                "You are about to delete %(count)s people.",
                count,
            ) % {"count": count}
        elif entity_type == "event":
            warning_message = ngettext(
                "You are about to delete one event.",
                "You are about to delete %(count)s events.",
                count,
            ) % {"count": count}
        elif entity_type == "relation":
            warning_message = ngettext(
                "You are about to delete one gift plan.",
                "You are about to delete %(count)s gift plans.",
                count,
            ) % {"count": count}
        elif entity_type == "persongroup":
            warning_message = ngettext(
                "You are about to delete one person group.",
                "You are about to delete %(count)s person groups.",
                count,
            ) % {"count": count}
        elif entity_type == "gifttag":
            warning_message = ngettext(
                "You are about to delete one gift tag.",
                "You are about to delete %(count)s gift tags.",
                count,
            ) % {"count": count}
        else:
            # Fallback for any other type - although all should be covered
            warning_message = ngettext(
                "You are about to delete %(count)s item.",
                "You are about to delete %(count)s items.",
                count,
            ) % {"count": count}

        context.update(
            {
                "entity_type": entity_type,
                "entities": entities,
                "entity_count": count,
                "warning_message": warning_message,
            }
        )

        return context
