"""Fallback-mode mixins for Django views."""

import re
from collections.abc import Mapping
from contextlib import suppress

from django.http import HttpRequest
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import NoReverseMatch
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.translation import gettext
from django.views.decorators.vary import vary_on_headers

# Models routed by public UUID: model name -> (URL name prefix, UUID field).
# Primary keys are internal and never appear in the app's URLs.
FALLBACK_ROUTES = {
    "person": ("person", "person_id"),
    "gift": ("gift", "gift_id"),
    "event": ("event", "event_id"),
    "persongroup": ("person_group", "group_id"),
    "gifttag": ("gift_tag", "tag_id"),
    "relation": ("relation", "relation_id"),
}


# Matched against the lowercased User-Agent. The lookahead keeps the major version whole,
# so that "firefox/3" does not also match Firefox 30 or 300.
OLD_BROWSER_PATTERN = re.compile(r"(?:msie [678]|opera/9|firefox/3)(?!\d)")


def fallback_route(model_meta) -> tuple[str, str] | None:
    """Return (URL name prefix, UUID field) for a model, or None if it has no routes."""
    return FALLBACK_ROUTES.get(model_meta.model_name)


class FallbackModeMixin:
    """Mixin to handle explicit no-JS and fallback rendering in views."""

    # Template names for different modes
    fallback_template_name = None
    no_js_template_name = None

    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Detect request type and set fallback flags."""
        # Detect if JavaScript is disabled
        self.no_js = request.GET.get("no_js") == "1" or request.POST.get("no_js") == "1"

        # Detect if this is an explicit fallback request.
        self.is_fallback = self.no_js or not self.supports_standard_mode(request)

        # Store original HTMX flag
        self.is_htmx = getattr(self, "is_htmx", request.headers.get("HX-Request") == "true")

        # Override HTMX flag if in fallback mode
        if self.is_fallback:
            self.is_htmx = False

        return super().dispatch(request, *args, **kwargs)

    def supports_standard_mode(self, request: HttpRequest) -> bool:
        """Check if the request can use the standard app templates."""
        user_agent = request.META.get("HTTP_USER_AGENT", "").lower()

        return OLD_BROWSER_PATTERN.search(user_agent) is None

    def supports_enhanced_features(self, request: HttpRequest) -> bool:
        """Compatibility alias for older callers."""
        return self.supports_standard_mode(request)

    def get_template_names(self) -> list:
        """Return appropriate template based on request type."""
        templates = []

        # Add no-JS template if available and needed
        if self.no_js and self.no_js_template_name:
            templates.append(self.no_js_template_name)

        # Add fallback template if available and needed
        if self.is_fallback and self.fallback_template_name:
            templates.append(self.fallback_template_name)

        # Add HTMX template if available and appropriate
        if self.is_htmx and hasattr(self, "htmx_template_name") and self.htmx_template_name:
            templates.append(self.htmx_template_name)

        # Add default templates
        templates.extend(super().get_template_names())

        return templates

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        """Add fallback-mode context."""
        context = super().get_context_data(**kwargs)

        context["no_js"] = self.no_js
        context["is_fallback"] = self.is_fallback

        return context

    def form_valid(self, form) -> HttpResponse:
        """Handle fallback-aware form validation."""
        response = super().form_valid(form)

        # For non-AJAX requests, always redirect to avoid re-submission
        if (not self.is_htmx or self.is_fallback) and (
            hasattr(response, "status_code") and response.status_code == 200
        ):
            success_url = self.get_success_url()
            return redirect(success_url)

        return response


class NoJSRedirectMixin:
    """Mixin to handle redirects for non-JavaScript requests."""

    def get_success_url(self) -> str:
        """Get success URL, adding no_js parameter if needed."""
        success_url = super().get_success_url()

        if getattr(self, "no_js", False):
            separator = "&" if "?" in success_url else "?"
            success_url += f"{separator}no_js=1"

        return success_url


class FallbackListMixin:
    """Mixin to provide fallback list functionality."""

    # Name of the creation view and label of the button that opens it
    fallback_create_name: str
    fallback_create_label: str

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        """Add fallback list context."""
        context = super().get_context_data(**kwargs)

        if getattr(self, "is_fallback", False):
            # Add fallback table data
            context["fallback_table_data"] = self.get_fallback_table_data()
            context["fallback_create_url"] = (
                reverse(f"gift_manager:{self.fallback_create_name}") + "?no_js=1"
            )
            context["fallback_create_label"] = self.fallback_create_label

        return context

    def get_fallback_table_data(self) -> dict[str, object]:
        """Get data for fallback table rendering."""
        queryset = self.get_queryset()

        search_term = self.request.GET.get("search", "").strip()
        if search_term:
            queryset = self.filter_fallback_by_name(queryset, search_term)

        # Get column information
        columns = self.get_fallback_columns()

        # Prepare table data
        table_data = {
            "columns": columns,
            "rows": [],
        }

        for obj in queryset:
            row = {}
            for column in columns:
                field_name = str(column["field"])
                value = self.get_fallback_field_value(obj, field_name)
                row[field_name] = self.format_fallback_value(value, column)

            # Add action URLs
            row["actions"] = self.get_fallback_actions(obj)
            table_data["rows"].append(row)

        return table_data

    def filter_fallback_by_name(self, queryset, term: str):
        """Keep the objects whose displayed name contains ``term``, ignoring case."""
        return queryset.filter(name__icontains=term)

    def get_fallback_field_value(self, obj, field_name: str) -> object:
        """Return a table value from model instances or values-queryset dicts."""
        if isinstance(obj, Mapping):
            return obj.get(field_name, "")
        if field_name == "__str__":
            return str(obj)
        return getattr(obj, field_name, "")

    def get_fallback_columns(self) -> list:
        """Get column definitions for fallback table."""
        # Override in subclasses to define columns
        return [
            {"field": "id", "label": "ID", "type": "text"},
            {"field": "__str__", "label": "Name", "type": "text"},
        ]

    def format_fallback_value(self, value: object, column: dict[str, object]) -> str:
        """Format value for fallback table display."""
        if value is None:
            return ""

        column_type = column.get("type", "text")

        if column_type == "date" and hasattr(value, "strftime"):
            return value.strftime("%Y-%m-%d")
        if column_type == "datetime" and hasattr(value, "strftime"):
            return value.strftime("%Y-%m-%d %H:%M")
        if column_type == "boolean":
            return gettext("Yes") if value else gettext("No")
        return str(value)

    def get_fallback_actions(self, obj) -> list:
        """Get action links for fallback table."""
        actions = []
        if isinstance(obj, Mapping):
            model = getattr(self, "model", None)
            if model is None:
                return actions
            model_meta = model._meta
        else:
            model_meta = obj._meta

        route = fallback_route(model_meta)
        if route is None:
            return actions
        model_name, uuid_field = route
        pk = obj.get(uuid_field) if isinstance(obj, Mapping) else getattr(obj, uuid_field)

        if pk is None:
            return actions

        with suppress(NoReverseMatch):
            actions.extend(
                [
                    {
                        "label": gettext("View"),
                        "url": reverse(f"gift_manager:{model_name}_detail", kwargs={"pk": pk}),
                        "class": "btn btn-sm btn-outline-primary",
                    },
                    {
                        "label": gettext("Edit"),
                        "url": reverse(f"gift_manager:{model_name}_edit", kwargs={"pk": pk})
                        + "?no_js=1",
                        "class": "btn btn-sm btn-outline-warning",
                    },
                    {
                        "label": gettext("Delete"),
                        "url": reverse(f"gift_manager:{model_name}_delete", kwargs={"pk": pk})
                        + "?no_js=1",
                        "class": "btn btn-sm btn-outline-danger",
                    },
                ]
            )

        return actions


class FallbackModeContextMixin(FallbackModeMixin, NoJSRedirectMixin):
    """Combine fallback-mode helpers for form and list views."""


@method_decorator(vary_on_headers("User-Agent"), name="dispatch")
class FallbackModeListMixin(FallbackModeContextMixin, FallbackListMixin):
    """Fallback-mode mixin for list views."""


@method_decorator(vary_on_headers("User-Agent"), name="dispatch")
class FallbackModeFormMixin(FallbackModeContextMixin):
    """Fallback-mode mixin for form views."""
