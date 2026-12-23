"""Event-related views."""

import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_http_methods

from gift_manager.expected_recipients.service import OCCURRENCE_PARAM
from gift_manager.expected_recipients.service import parse_occurrence
from gift_manager.expected_recipients.status import build_event_recipient_status
from gift_manager.forms import EventForm
from gift_manager.mixins.fallback_mode import FallbackModeFormMixin
from gift_manager.mixins.fallback_mode import FallbackModeListMixin
from gift_manager.mixins.performance import QueryOptimizationMixin
from gift_manager.mixins.permissions import PermissionContextMixin
from gift_manager.mixins.permissions import PermissionUpdateMixin
from gift_manager.models import Event
from gift_manager.models import RelationStatus
from gift_manager.name_ordering import by_name
from gift_manager.plan_repeat import find_repeat_candidates
from gift_manager.plan_repeat import repeat_plans
from gift_manager.plan_repeat import supports_plan_again
from gift_manager.services import BudgetService
from gift_manager.views.base import BaseCreateView
from gift_manager.views.base import BaseDeleteView
from gift_manager.views.base import BaseDetailView
from gift_manager.views.base import BaseListView
from gift_manager.views.base import BaseUpdateView
from gift_manager.views.base import QueryStringPrefillMixin
from gift_manager.views.base import delete_action_button
from gift_manager.views.expected_recipients import manage_forms


class EventListView(
    FallbackModeListMixin,
    QueryOptimizationMixin,
    PermissionContextMixin,
    BaseListView,
):
    model = Event
    template_name = "gift_manager/event_list.html"
    fallback_template_name = "gift_manager/fallback/list_fallback.html"
    no_js_template_name = "gift_manager/fallback/list_fallback.html"
    object_type = "Events"
    fallback_create_name = "event_create"
    fallback_create_label = _("New event")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.column_names = {
            "name": gettext("Event name"),
            "comment": gettext("Comment"),
            "schedule": gettext("Schedule"),
        }

    def get_queryset(self):
        """Return Events for the current user or shared with the user."""
        return Event.objects.for_list_display(self.request.user).order_by(by_name("name"))

    def get_grid_data(self, items) -> list:
        rows = []
        for item in items:
            event_id = str(item.event_id)
            rows.append(
                [
                    "",  # Checkbox column placeholder - Index 0
                    item.name,  # Index 1
                    item.comment or "",  # Index 2
                    item.date_summary,  # Index 3
                    event_id,  # Index 4
                    reverse("gift_manager:event_detail", args=[event_id]),  # Index 5
                    reverse("gift_manager:event_edit", args=[event_id]),  # Index 6
                    reverse("gift_manager:event_delete", args=[event_id]),  # Index 7
                    bool(item.is_birthday),  # Index 8
                ]
            )
        return rows

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["grid_data"] = self.get_grid_data(context.get("data", []))
        return context

    def get_fallback_columns(self):
        """Get column definitions for fallback table."""
        return [
            {"field": "name", "label": _("Event name"), "type": "text"},
            {"field": "comment", "label": _("Comment"), "type": "text"},
            {"field": "schedule_type", "label": _("Schedule type"), "type": "text"},
            {"field": "date", "label": _("Date"), "type": "date"},
        ]


class EventCreateView(
    QueryStringPrefillMixin, FallbackModeFormMixin, QueryOptimizationMixin, BaseCreateView
):
    model = Event
    form_class = EventForm
    success_url = reverse_lazy("gift_manager:events")
    context_object_name = "event"
    object_type = "Event"
    htmx_template_name = "gift_manager/includes/event_form_partial.html"
    form_fields_template = "gift_manager/includes/forms/event_fields.html"
    form_css_class = "event-form"
    form_type = "event-edit"
    close_offcanvas = True
    prefill_fields = {"name": "name"}


class EventUpdateView(
    PermissionUpdateMixin, FallbackModeFormMixin, QueryOptimizationMixin, BaseUpdateView
):
    model = Event
    form_class = EventForm
    pk_name = "event_id"
    context_object_name = "event"
    object_type = "Event"
    detail_url_name = "event_detail"
    htmx_template_name = "gift_manager/includes/event_form_partial.html"
    form_fields_template = "gift_manager/includes/forms/event_fields.html"
    form_css_class = "event-form"
    form_type = "event-edit"
    close_offcanvas = True


class EventDeleteView(BaseDeleteView):
    model = Event
    success_url = reverse_lazy("gift_manager:events")
    pk_name = "event_id"
    object_type = "event"


class EventDetailView(BaseDetailView):
    model = Event
    template_name = "gift_manager/event_detail.html"
    context_object_name = "event"
    pk_name = "event_id"
    htmx_template_name = "gift_manager/includes/event_detail_partial.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # One occurrence of the event, with one row per recipient and each plan's actions
        status = build_event_recipient_status(
            self.request.user,
            self.object,
            timezone.localdate(),
            parse_occurrence(self.request.GET.get(OCCURRENCE_PARAM)),
        )
        context["recipient_status"] = status
        if status.can_manage:
            context.update(manage_forms(self.request.user, status))
        context["relation_statuses"] = RelationStatus.objects.all()
        context["budget"] = BudgetService.for_event(self.request.user, self.object)

        # Add action buttons
        is_editor = context["is_editor"]
        context["action_buttons"] = [
            {
                "type": "edit",
                "url": reverse("gift_manager:event_edit", kwargs={"pk": self.object.event_id}),
                "label": _("Edit event"),
                "enabled": is_editor,
                "tooltip": _("You do not have permission to edit this object")
                if not is_editor
                else None,
            },
            delete_action_button(
                context,
                url=reverse("gift_manager:event_delete", kwargs={"pk": self.object.event_id}),
                label=_("Delete event"),
            ),
        ]
        if supports_plan_again(self.object):
            context["action_buttons"].insert(
                1,
                {
                    "type": "custom",
                    "url": reverse(
                        "gift_manager:event_plan_again", kwargs={"pk": self.object.event_id}
                    ),
                    "label": _("Plan again"),
                    "icon": "fas fa-rotate-right",
                    "btn_class": "btn-outline-secondary",
                },
            )
        return context


def parse_uuids(raw_values) -> list[uuid.UUID]:
    """Return the valid UUIDs among posted values, ignoring the others."""
    return [uuid.UUID(raw) for raw in raw_values if _is_uuid(raw)]


def _is_uuid(raw) -> bool:
    try:
        uuid.UUID(raw)
    except ValueError:
        return False
    return True


@login_required
@require_http_methods(["GET", "POST"])
def event_plan_again(request, pk):
    """List the last occurrence's plans of a repeating event and recreate the chosen ones."""
    event = get_object_or_404(Event.objects.accessible_by(request.user), event_id=pk)
    if not supports_plan_again(event):
        raise Http404

    if request.method == "POST":
        relation_ids = parse_uuids(request.POST.getlist("relations"))
        created = repeat_plans(request.user, event, relation_ids)
        # The event page lists the new plans, so only the empty outcome needs a message
        if not created:
            messages.info(request, gettext("No gift plan was created."))
        return redirect("gift_manager:event_detail", pk=event.event_id)

    return render(
        request,
        "gift_manager/event_plan_again.html",
        {
            "event": event,
            "candidates": find_repeat_candidates(request.user, event),
        },
    )
