"""Gift-related views."""

from django.contrib.postgres.aggregates import JSONBAgg
from django.db.models import F
from django.db.models import Func
from django.db.models import Q
from django.db.models import Value
from django.shortcuts import render
from django.urls import reverse
from django.urls import reverse_lazy
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from gift_manager.forms import GiftForm
from gift_manager.forms import GiftRelationForm
from gift_manager.mixins.fallback_mode import FallbackModeFormMixin
from gift_manager.mixins.fallback_mode import FallbackModeListMixin
from gift_manager.mixins.performance import QueryOptimizationMixin
from gift_manager.mixins.permissions import PermissionContextMixin
from gift_manager.mixins.permissions import PermissionUpdateMixin
from gift_manager.mixins.permissions import SingleObjectPermissionMixin
from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import GiftTag
from gift_manager.models import Relation
from gift_manager.models import RelationStatus
from gift_manager.name_ordering import by_name
from gift_manager.name_ordering import name_sort_key
from gift_manager.permissions import PERMISSION_LEVELS
from gift_manager.plan_ordering import newest_first
from gift_manager.services import PermissionService
from gift_manager.templatetags.custom_filters import format_price
from gift_manager.templatetags.custom_filters import safe_http_url
from gift_manager.views.base import BaseCreateView
from gift_manager.views.base import BaseDeleteView
from gift_manager.views.base import BaseDetailView
from gift_manager.views.base import BaseListView
from gift_manager.views.base import BaseUpdateView
from gift_manager.views.base import QueryStringPrefillMixin
from gift_manager.views.base import delete_action_button


class GiftListView(
    FallbackModeListMixin,
    QueryOptimizationMixin,
    PermissionContextMixin,
    BaseListView,
):
    model = Gift
    template_name = "gift_manager/gift_list.html"
    fallback_template_name = "gift_manager/fallback/list_fallback.html"
    no_js_template_name = "gift_manager/fallback/list_fallback.html"
    object_type = "Gifts"
    fallback_create_name = "gift_create"
    fallback_create_label = _("New gift")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.column_names = {
            "name": gettext("Gift name"),
            "comment": gettext("Comment"),
            "url": gettext("Link"),
            "price": gettext("Price"),
            "tags": gettext("Tags"),
        }

    @property
    def show_unassigned(self) -> bool:
        """Whether only gifts not used by any visible gift plan are listed (?unassigned=1)."""
        return self.request.GET.get("unassigned") == "1"

    def get_grid_data(self, items) -> list:
        rows = []
        currency = self.request.user.profile.currency
        for item in items:
            gift_id = str(item["gift_id"])
            tags_info = [
                {
                    "id": str(tag["id"]),
                    "name": str(tag["name"]),
                    "url": reverse("gift_manager:gift_tag_detail", args=[tag["id"]]),
                }
                for tag in item.get("tags_info") or []
            ]
            price = item.get("price")
            rows.append(
                [
                    "",  # Checkbox placeholder - Index 0
                    item.get("name") or "",  # Index 1
                    item.get("comment") or "",  # Index 2
                    safe_http_url(item.get("url")),  # Index 3
                    f"{price}" if price is not None else "",  # Index 4
                    tags_info,  # Index 5
                    gift_id,  # Index 6
                    reverse("gift_manager:gift_relation_create", args=[gift_id]),  # Index 7
                    reverse("gift_manager:gift_detail", args=[gift_id]),  # Index 8
                    reverse("gift_manager:gift_edit", args=[gift_id]),  # Index 9
                    reverse("gift_manager:gift_delete", args=[gift_id]),  # Index 10
                    format_price(price, currency),  # Index 11
                ]
            )
        return rows

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        self._populate_tag_info_fallback(context.get("data", []))
        context["grid_data"] = self.get_grid_data(context.get("data", []))
        context["unique_tags"] = (
            GiftTag.objects.accessible_by(self.request.user)
            .values("name")
            .distinct()
            .order_by(by_name("name"))
        )
        context["show_unassigned"] = self.show_unassigned
        # Whether the user can see any gift at all, whatever the filter: with none, the page
        # shows an empty state instead of the grid
        context["has_gifts"] = Gift.objects.accessible_by(self.request.user).exists()
        return context

    def _populate_tag_info_fallback(self, data) -> None:
        """Populate tag metadata when the database cannot annotate JSON rows."""
        items = [item for item in data if isinstance(item, dict)]
        gift_ids = [item.get("gift_id") for item in items if not item.get("tags_info")]
        if not gift_ids:
            return

        accessible_tag_ids = GiftTag.objects.accessible_by(self.request.user).values("pk")
        tags_by_gift = {gift_id: [] for gift_id in gift_ids}
        for row in (
            Gift.objects.filter(gift_id__in=gift_ids)
            .filter(tags__pk__in=accessible_tag_ids)
            .values("gift_id", "tags__tag_id", "tags__name")
            .order_by(by_name("tags__name"))
        ):
            tag_id = row["tags__tag_id"]
            tag_name = row["tags__name"]
            if tag_id and tag_name:
                tags_by_gift[row["gift_id"]].append({"id": str(tag_id), "name": tag_name})

        for item in items:
            if not item.get("tags_info"):
                item["tags_info"] = tags_by_gift.get(item["gift_id"], [])

    def get_queryset(self):
        """Return Gifts for the current user or shared with the user."""
        from django.db import connection

        base_queryset = Gift.objects.accessible_by(self.request.user).order_by(by_name("name"))
        if self.show_unassigned:
            base_queryset = base_queryset.not_in_visible_plans(self.request.user)

        # Use database-specific aggregation
        if connection.vendor == "postgresql":
            return base_queryset.annotate(
                tags_info=JSONBAgg(
                    Func(
                        Value("id"),
                        F("tags__tag_id"),
                        Value("name"),
                        F("tags__name"),
                        function="jsonb_build_object",
                    ),
                    filter=Q(
                        tags__tag_id__isnull=False,
                        tags__pk__in=GiftTag.objects.accessible_by(self.request.user).values("pk"),
                    ),
                    distinct=True,
                ),
            ).values("gift_id", "name", "comment", "url", "price", "tags_info")
        # For SQLite and other databases, use a simpler approach
        return base_queryset.prefetch_related("tags").values(
            "gift_id", "name", "comment", "url", "price"
        )

    def get_fallback_columns(self):
        """Get column definitions for fallback table."""
        return [
            {"field": "name", "label": _("Gift name"), "type": "text"},
            {"field": "comment", "label": _("Comment"), "type": "text"},
        ]


class GiftCreateView(
    QueryStringPrefillMixin, FallbackModeFormMixin, QueryOptimizationMixin, BaseCreateView
):
    model = Gift
    form_class = GiftForm
    success_url = reverse_lazy("gift_manager:gifts")
    context_object_name = "gift"
    object_type = "Gift"
    htmx_template_name = "gift_manager/includes/gift_form_partial.html"
    form_fields_template = "gift_manager/includes/forms/gift_fields.html"
    form_css_class = "gift-form"
    form_type = "gift"
    close_offcanvas = True
    prefill_fields = {"name": "name", "url": "url", "price": "price"}
    create_gift_plan_action = "create_gift_plan"
    gift_plan_template_name = "gift_manager/includes/relation_form_partial.html"

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields["tags"].queryset = GiftTag.objects.accessible_by(self.request.user).order_by(
            by_name("name")
        )
        return form

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["secondary_submit_actions"] = [
            {
                "name": "after_save",
                "value": self.create_gift_plan_action,
                "label": _("Save and create gift plan"),
                "icon": "fas fa-gift",
                "css_class": "btn btn-outline-primary form-secondary-submit-action",
            }
        ]
        return context

    def should_create_gift_plan_after_save(self) -> bool:
        return self.request.POST.get("after_save") == self.create_gift_plan_action

    def get_success_url(self):
        if self.should_create_gift_plan_after_save():
            return reverse("gift_manager:gift_relation_create", kwargs={"pk": self.object.gift_id})
        return super().get_success_url()

    def form_valid(self, form):
        response = super().form_valid(form)
        if self.is_htmx and self.should_create_gift_plan_after_save():
            return self.render_gift_plan_form_after_create()
        return response

    def render_gift_plan_form_after_create(self):
        form = GiftRelationForm(gift_id=self.object.gift_id, user=self.request.user)
        form.fields["event"].queryset = Event.objects.accessible_by(self.request.user).order_by(
            by_name("name")
        )
        self.get_initial()

        context = {
            "form": form,
            "object": None,
            "type": gettext("Gift Plan"),
            "translated_type": gettext("Gift Plan"),
            "action": gettext("Create"),
            "cancel_url": reverse("gift_manager:gift_detail", kwargs={"pk": self.object.gift_id}),
            "form_action_url": self.get_success_url(),
            "form_fields_template": "gift_manager/includes/forms/relation_fields.html",
            "form_css_class": "relation-form",
            "form_type": "relation",
            "form_surface": "offcanvas",
            "sharing_mode": "create",
            "show_sharing_section": True,
            "unshared_friends": getattr(self, "unshared_friends", []),
            "permission_levels": [
                {"value": level["value"], "label": str(level["label"])}
                for level in PERMISSION_LEVELS
            ],
        }
        response = render(self.request, self.gift_plan_template_name, context)
        response["HX-Trigger"] = self.build_hx_trigger_header(["list:update"])
        return response


class GiftUpdateView(
    PermissionUpdateMixin, FallbackModeFormMixin, QueryOptimizationMixin, BaseUpdateView
):
    model = Gift
    form_class = GiftForm
    pk_name = "gift_id"
    context_object_name = "gift"
    object_type = "Gift"
    detail_url_name = "gift_detail"
    htmx_template_name = "gift_manager/includes/gift_form_partial.html"
    form_fields_template = "gift_manager/includes/forms/gift_fields.html"
    form_css_class = "gift-form"
    form_type = "gift"
    close_offcanvas = True

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields["tags"].queryset = GiftTag.objects.accessible_by(self.request.user).order_by(
            by_name("name")
        )
        return form


class GiftDeleteView(BaseDeleteView):
    model = Gift
    success_url = reverse_lazy("gift_manager:gifts")
    pk_name = "gift_id"
    object_type = "gift"


class GiftDetailView(SingleObjectPermissionMixin, BaseDetailView):
    model = Gift
    template_name = "gift_manager/gift_detail.html"
    context_object_name = "gift"
    pk_name = "gift_id"
    htmx_template_name = "gift_manager/includes/gift_detail_partial.html"

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        relations = sorted(
            Relation.objects.accessible_by(self.request.user)
            .filter(gift=self.object)
            .select_related("status", "person", "group", "event")
            .with_edit_flag(self.request.user),
            key=lambda r: (
                r.status_id,
                newest_first(r),
                name_sort_key(r.recipient_name),
                name_sort_key(r.event.name if r.event_id else ""),
            ),
        )
        # Each plan carries what deleting it does for the user: delete, or only leave it
        context["relations"] = PermissionService.with_delete_modes(
            self.request.user, relations, "relation_id"
        )
        context["relation_statuses"] = RelationStatus.objects.all()

        # Add action buttons
        is_editor = context["is_editor"]
        context["action_buttons"] = [
            {
                "type": "edit",
                "url": reverse("gift_manager:gift_edit", kwargs={"pk": self.object.gift_id}),
                "label": _("Edit gift"),
                "enabled": is_editor,
                "tooltip": _("You do not have permission to edit this object")
                if not is_editor
                else None,
            },
            delete_action_button(
                context,
                url=reverse("gift_manager:gift_delete", kwargs={"pk": self.object.gift_id}),
                label=_("Delete gift"),
            ),
        ]
        return context
