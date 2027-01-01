"""Relation-related views."""

import contextlib
import json
import uuid
from datetime import date
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Case
from django.db.models import CharField
from django.db.models import Count
from django.db.models import TextField
from django.db.models import Value
from django.db.models import When
from django.db.models.functions import Coalesce
from django.db.models.functions import Concat
from django.db.models.functions import NullIf
from django.http import Http404
from django.http import HttpResponse
from django.http import HttpResponseBadRequest
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import conditional_escape
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext_noop
from django.utils.translation import ngettext
from django.views.decorators.http import require_GET
from django.views.decorators.http import require_http_methods
from django.views.decorators.http import require_POST
from django.views.generic import TemplateView

from gift_manager import group_gifts
from gift_manager import plan_coordination
from gift_manager import wishlist
from gift_manager.birthdays import BIRTHDAY_FOR_PARAM
from gift_manager.expected_recipients.service import EXPECTED_FOR_PARAM
from gift_manager.expected_recipients.service import FOR_EVENT_PARAM
from gift_manager.expected_recipients.service import OCCURRENCE_PARAM
from gift_manager.expected_recipients.service import expected_plan_initial
from gift_manager.forms import GroupGiftContributorForm
from gift_manager.forms import RelationForm
from gift_manager.forms import RelationReactionForm
from gift_manager.forms import resolve_recipient_choice
from gift_manager.gift_plan_actions import QUICK_ACTION_UNDO_MAX_AGE
from gift_manager.gift_plan_actions import QUICK_ACTION_UNDO_SALT
from gift_manager.gift_plan_actions import REACTION_PROMPT_ACTIONS
from gift_manager.gift_plan_actions import UNDOABLE_QUICK_ACTIONS
from gift_manager.gift_plan_actions import apply_relation_quick_action
from gift_manager.gift_plan_actions import available_relation_quick_action_names
from gift_manager.gift_plan_actions import build_gift_plan_quick_actions
from gift_manager.gift_plan_actions import build_quick_action_undo
from gift_manager.gift_plan_actions import gift_plan_has_missing_event
from gift_manager.gift_plan_actions import gift_plan_has_missing_gift_date
from gift_manager.gift_plan_actions import gift_plan_urgency_key
from gift_manager.gift_plan_actions import relation_undo_state
from gift_manager.gift_plan_actions import restore_relation_from_undo
from gift_manager.gift_plan_actions import set_relation_quick_action_status
from gift_manager.gift_plan_cards import REACTION_WINDOW_DAYS
from gift_manager.gift_plan_cards import awaits_reaction
from gift_manager.gift_plan_cards import build_gift_plan_card
from gift_manager.gift_plan_cards import gift_plan_status_class
from gift_manager.gift_plan_creation import GiftPlanCreateForm
from gift_manager.gift_plan_dates import OTHER_OCCASION
from gift_manager.gift_plan_dates import chosen_gift_day
from gift_manager.metadata_visibility import hidden_price_pks
from gift_manager.metadata_visibility import is_price_hidden
from gift_manager.mixins.permissions import PermissionContextMixin
from gift_manager.mixins.permissions import delete_state_context
from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Relation
from gift_manager.models import RelationPermission
from gift_manager.name_ordering import by_name
from gift_manager.name_ordering import name_sort_key
from gift_manager.person_profile import append_person_provenance_note
from gift_manager.person_profile import promote_tags_to_person_interests
from gift_manager.person_profile import promotion_target
from gift_manager.plan_coordination import can_be_surprise_for_owners
from gift_manager.plan_coordination import default_surprise_for
from gift_manager.plan_ordering import by_plan_date
from gift_manager.plan_ordering import newest_first
from gift_manager.plan_repeat import DUPLICATE_OF_PARAM
from gift_manager.plan_repeat import duplicate_initial
from gift_manager.plan_repeat import duplicate_plan_url
from gift_manager.plan_repeat import parse_duplicate_source
from gift_manager.received_gifts import can_reveal_plan
from gift_manager.received_gifts import revealable_relation_pks
from gift_manager.reminders import offer_reminders
from gift_manager.services import PermissionService
from gift_manager.statuses import RelationStatus
from gift_manager.statuses import can_rate_status
from gift_manager.statuses import is_abandoned_status
from gift_manager.statuses import is_given_status
from gift_manager.statuses import is_terminal_status
from gift_manager.validators import parse_day
from gift_manager.views.base import BaseCreateView
from gift_manager.views.base import BaseDeleteView
from gift_manager.views.base import BaseDetailView
from gift_manager.views.base import BaseListView
from gift_manager.views.base import BaseUpdateView
from gift_manager.views.base import HTMXResponseMixin
from gift_manager.views.base import QueryStringPrefillMixin
from gift_manager.views.base import delete_action_button
from gift_manager.views.base import report_warning
from gift_manager.views.base import share_action_buttons
from gift_manager.views.received_gift import ALREADY_REVEALED_PARAM
from gift_manager.views.received_gift import render_relation_reveal_form


class RevealOfferMixin:
    """Offer to reveal a gift plan from the save notification when it has just been given."""

    def form_valid(self, form):
        previous = (
            Relation.objects.filter(pk=form.instance.pk).first() if form.instance.pk else None
        )
        was_given = previous is not None and is_given_status(previous.status)
        response = super().form_valid(form)
        if (
            self.is_htmx
            and not was_given
            and is_given_status(self.object.status)
            and can_reveal_plan(self.object, self.request.user)
        ):
            self._attach_reveal_notification_link(response, created=previous is None)
        return response

    def _attach_reveal_notification_link(self, response: HttpResponse, *, created: bool) -> None:
        raw_trigger = response.get("HX-Trigger")
        try:
            events = json.loads(raw_trigger) if raw_trigger else {}
        except ValueError:
            events = {}
        if not isinstance(events, dict):
            events = {}
        notification = events.get("showNotification")
        if not isinstance(notification, dict):
            fallback = (
                gettext("Gift plan created.") if created else gettext("Gift plan marked as given.")
            )
            notification = {
                "message": self.get_success_message() or fallback,
                "type": "success",
            }
        notification["link"] = {
            "label": gettext("Reveal to recipient"),
            "url": reverse("gift_manager:relation_reveal", kwargs={"pk": self.object.relation_id}),
        }
        events["showNotification"] = notification
        # This notification already says that the plan was created
        events.pop("item:created", None)
        response["HX-Trigger"] = json.dumps(events)


class RelationStatusListView(BaseListView):
    template_name = "gift_manager/status_list.html"
    object_type = "Status"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.column_names = {
            "status": gettext("Status"),
            "plan_count": gettext("Gift Plans"),
        }

    def get_queryset(self):
        return list(RelationStatus)

    def get_plan_counts(self) -> dict:
        """Return how many gift plans the user can access, per status."""
        return dict(
            Relation.objects.accessible_by(self.request.user)
            .order_by()
            .values_list("status")
            .annotate(count=Count("pk", distinct=True))
        )

    def get_grid_data(self, items, plan_counts: dict) -> list:
        """Format status rows for Grid.js: name, number of gift plans, id and detail URL."""
        return [
            [
                status.label,
                plan_counts.get(status, 0),
                str(status.value),
                reverse("gift_manager:relation_status_detail", args=[status.value]),
            ]
            for status in items
        ]

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["translated_type"] = gettext("Statuses")
        context["grid_data"] = self.get_grid_data(context["data"], self.get_plan_counts())
        return context


class RelationStatusDetailView(LoginRequiredMixin, HTMXResponseMixin, TemplateView):
    template_name = "gift_manager/relation_status_detail.html"
    htmx_template_name = "gift_manager/includes/relation_status_detail_partial.html"
    login_url = "/accounts/login/"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            status = RelationStatus(self.kwargs["pk"])
        except ValueError as exc:
            raise Http404 from exc
        context["status"] = status

        # Add relations that have this status (filtered by user)
        # Use with_related_objects() to avoid N+1 queries when accessing
        # person, group, gift, event in the template
        user = self.request.user
        relations = by_plan_date(
            Relation.objects.accessible_by(user)
            .with_related_objects()
            .filter(status=status)
            .with_edit_flag(user)
        )
        context["relations"] = relations
        # Row actions follow the user's rights on each plan, like the other grids
        relation_ids = [relation.relation_id for relation in relations]
        if user.is_superuser:
            permissions = {str(relation_id): PermissionLevel.OWNER for relation_id in relation_ids}
        else:
            permissions = {
                str(relation_id): level
                for relation_id, level in RelationPermission.objects.filter(
                    user=user, relation__in=relations
                ).values_list("relation__relation_id", "permission_type")
            }
        context["user_permissions"] = permissions
        context.update(
            delete_state_context(
                PermissionService.delete_states_for(user, Relation, relation_ids, "relation_id")
            )
        )
        return context


class RelationListView(PermissionContextMixin, BaseListView):
    model = Relation
    template_name = "gift_manager/relation_list.html"
    object_type = gettext_noop("Gift Plans")
    workspace_window_days = 7
    workspace_group_order = (
        "overdue",
        "to_confirm",
        "due_soon",
        "needs_details",
        "later",
        "ideas",
        "reaction",
        "completed",
    )
    attention_urgency_keys = frozenset(("overdue", "to_confirm", "due_soon"))
    show_workspace = True
    show_advanced_list = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.column_names = {
            "gift__name": gettext("Gift"),
            "comment": gettext("Comment"),
            "related_object": gettext("Recipient"),
            "event": gettext("Event"),
            "status": gettext("Status"),
            "gift_date": gettext("Gift day"),
        }

    def get_queryset(self):
        if not self.show_advanced_list:
            return Relation.objects.none()

        return (
            Relation.objects.accessible_by(self.request.user)
            .annotate(
                related_object=Coalesce(
                    NullIf(
                        Concat(
                            "person__first_name",
                            Value(" "),
                            "person__family_name",
                            output_field=TextField(),
                        ),
                        Value(" "),
                    ),
                    "group__name",
                    output_field=TextField(),
                ),
                recipient_type=Case(
                    When(person__isnull=False, then=Value("person")),
                    default=Value("group"),
                    output_field=CharField(),
                ),
            )
            .order_by("pk")
            .values(
                "relation_id",
                "gift__name",
                "gift__gift_id",
                "comment",
                "related_object",
                "recipient_type",
                "person__person_id",
                "group__group_id",
                "event__event_id",
                "status",
                "gift_date",
            )
        )

    def get_workspace_queryset(self):
        """Return relation instances optimized for the card workspace."""
        return (
            Relation.objects.accessible_by(self.request.user)
            .with_related_objects()
            .prefetch_related("gift__tags")
            .order_by_gift_day()
        )

    def get_workspace_groups(self, relations):
        """Group gift plans by urgency for the primary workspace."""
        today = timezone.localdate()
        relations = list(relations)
        permissions = PermissionService.get_effective_permissions(relations, self.request.user)
        revealable_pks = revealable_relation_pks(relations, self.request.user)
        priceless_pks = hidden_price_pks(relations, self.request.user)
        coordination = plan_coordination.card_coordination(relations, self.request.user)
        event_options = list(
            Event.objects.accessible_by(self.request.user)
            .only("id", "event_id", "name", "is_birthday")
            .order_by(by_name("name"))
        )
        groups = {
            "overdue": {
                "key": "overdue",
                "label": gettext("Overdue"),
                "description": gettext("Due before today"),
                "icon": "fa-triangle-exclamation",
                "cards": [],
            },
            "to_confirm": {
                "key": "to_confirm",
                "label": gettext("To confirm"),
                "description": gettext("Ready to give, and the gift day is past"),
                "icon": "fa-circle-question",
                "cards": [],
            },
            "due_soon": {
                "key": "due_soon",
                "label": gettext("Due soon"),
                "description": gettext("Due in the next 7 days"),
                "icon": "fa-clock",
                "cards": [],
            },
            "later": {
                "key": "later",
                "label": gettext("Later"),
                "description": gettext("Due after the next 7 days"),
                "icon": "fa-calendar",
                "cards": [],
            },
            "needs_details": {
                "key": "needs_details",
                "label": gettext("Needs details"),
                "description": gettext("Missing gift day or event"),
                "icon": "fa-list-check",
                "cards": [],
            },
            "ideas": {
                "key": "ideas",
                "label": gettext("Ideas"),
                "description": gettext("Open-ended ideas to revisit later"),
                "icon": "fa-lightbulb",
                "cards": [],
            },
            "reaction": {
                "key": "reaction",
                "label": gettext("Awaiting reaction"),
                "description": gettext("Given in the last %(days)s days, not rated yet")
                % {"days": REACTION_WINDOW_DAYS},
                "icon": "fa-heart",
                "cards": [],
            },
            "completed": {
                "key": "completed",
                "label": gettext("Completed"),
                "description": gettext("Already given or finished"),
                "icon": "fa-circle-check",
                "cards": [],
            },
        }

        for relation in relations:
            card = self.get_workspace_card(
                relation,
                permissions[relation.pk],
                today,
                event_options,
                can_reveal=relation.pk in revealable_pks,
                hides_price=relation.pk in priceless_pks,
                coordination=coordination[relation.pk],
            )
            group_key = card["urgency_key"]
            if card["can_edit"] and awaits_reaction(relation, today=today):
                group_key = "reaction"
            groups[group_key]["cards"].append(card)

        # The other groups keep the gift day order; finished plans are most useful latest first
        for group_key in ("reaction", "completed"):
            groups[group_key]["cards"].sort(
                key=lambda card: card["relation"].completed_on or date.min, reverse=True
            )

        for group in groups.values():
            group["recipient_options"] = self.get_group_recipient_options(group["cards"])

        return [groups[key] for key in self.workspace_group_order if groups[key]["cards"]]

    def get_group_recipient_options(self, cards):
        """Return sorted, de-duplicated recipient filter options for a group's cards."""
        options_by_key = {}
        for card in cards:
            relation = card["relation"]
            recipient_key = relation.recipient_key
            if recipient_key and recipient_key not in options_by_key:
                options_by_key[recipient_key] = relation.recipient_name

        return [
            {"key": recipient_key, "name": name}
            for recipient_key, name in sorted(
                options_by_key.items(), key=lambda item: name_sort_key(item[1])
            )
        ]

    def get_workspace_card(
        self,
        relation,
        permission: int,
        today,
        event_options=None,
        *,
        can_reveal: bool = False,
        hides_price: bool,
        coordination: dict | None = None,
    ):
        """Return presentation data for a single gift-plan card."""
        urgency_key = gift_plan_urgency_key(
            relation,
            today=today,
            window_days=self.workspace_window_days,
        )
        return build_gift_plan_card(
            relation,
            urgency_key=urgency_key,
            permission=permission,
            event_options=event_options,
            can_reveal=can_reveal,
            hides_price=hides_price,
            coordination=coordination,
            today=today,
        )

    def get_advanced_list_row_state(self, relation, today):
        """Return row metadata used to mark attention-worthy advanced list rows."""
        urgency_key = gift_plan_urgency_key(
            relation,
            today=today,
            window_days=self.workspace_window_days,
        )
        needs_attention = urgency_key in self.attention_urgency_keys
        has_missing_gift_date = gift_plan_has_missing_gift_date(relation)
        has_missing_event = gift_plan_has_missing_event(relation)
        missing_data_labels = []
        if has_missing_gift_date:
            missing_data_labels.append(gettext("Missing gift day"))
        if has_missing_event:
            missing_data_labels.append(gettext("Missing event"))
        attention_labels = {
            "overdue": gettext("Overdue"),
            "to_confirm": gettext("To confirm"),
            "due_soon": gettext("Due soon"),
        }
        return {
            "occasion_label": relation.occasion_label,
            "urgency_key": urgency_key,
            "needs_attention": needs_attention,
            "attention_label": attention_labels.get(urgency_key, "") if needs_attention else "",
            "has_missing_data": has_missing_gift_date or has_missing_event,
            "missing_data_label": ", ".join(missing_data_labels),
            "has_missing_gift_date": has_missing_gift_date,
            "missing_gift_date_label": gettext("Missing gift day") if has_missing_gift_date else "",
            "has_missing_event": has_missing_event,
            "missing_event_label": gettext("Missing event") if has_missing_event else "",
        }

    def add_advanced_list_row_state(self, rows):
        """Enrich advanced list rows with server-side urgency metadata and sort them.

        Rows are sorted by status, then recipient, then newest first, then gift: the grid sorts
        them by status and recipient on load and keeps this order for the ties.
        """
        relation_ids = [row["relation_id"] for row in rows if row.get("relation_id")]
        if not relation_ids:
            return rows

        relations_by_id = {
            str(relation.relation_id): relation
            for relation in Relation.objects.accessible_by(self.request.user)
            .with_related_objects()
            .filter(relation_id__in=relation_ids)
        }
        today = timezone.localdate()

        for row in rows:
            relation = relations_by_id.get(str(row.get("relation_id")))
            if relation is None:
                row.update(
                    {
                        "occasion_label": "",
                        "urgency_key": "unknown",
                        "needs_attention": False,
                        "attention_label": "",
                        "has_missing_data": False,
                        "missing_data_label": "",
                        "has_missing_gift_date": False,
                        "missing_gift_date_label": "",
                        "has_missing_event": False,
                        "missing_event_label": "",
                    }
                )
                continue

            row.update(self.get_advanced_list_row_state(relation, today))

        def sort_key(row: dict) -> tuple:
            relation = relations_by_id.get(str(row.get("relation_id")))
            return (
                row["status"],
                name_sort_key(row.get("related_object")),
                newest_first(relation) if relation is not None else (True, 0),
                name_sort_key(row.get("gift__name")),
            )

        return sorted(rows, key=sort_key)

    def get_grid_data(self, items) -> list:
        rows = []
        for item in items:
            relation_id = str(item.get("relation_id") or "")
            gift_id = item.get("gift__gift_id")
            gift_data = (
                {
                    "id": str(gift_id),
                    "name": item.get("gift__name") or "",
                    "url": reverse("gift_manager:gift_detail", args=[gift_id]),
                }
                if gift_id
                else None
            )

            person_id = item.get("person__person_id")
            group_id = item.get("group__group_id")
            recipient_url = None
            if person_id:
                recipient_url = reverse("gift_manager:person_detail", args=[person_id])
            elif group_id:
                recipient_url = reverse("gift_manager:person_group_detail", args=[group_id])

            recipient_data = {
                "text": item.get("related_object") or "",
                "recipientType": item.get("recipient_type") or "",
                "personId": str(person_id) if person_id else None,
                "groupId": str(group_id) if group_id else None,
                "url": recipient_url,
            }

            event_id = item.get("event__event_id")
            if event_id:
                event_data = {
                    "id": str(event_id),
                    "name": item.get("occasion_label") or "",
                    "url": reverse("gift_manager:event_detail", args=[event_id]),
                }
            else:
                event_data = None

            gift_date = item.get("gift_date")
            if gift_date:
                gift_date_data = {
                    "iso": gift_date.strftime("%Y-%m-%d"),
                    "display": date_format(gift_date),
                }
            else:
                gift_date_data = None

            status = RelationStatus(item["status"])

            attention_data = {
                "urgencyKey": item.get("urgency_key") or "unknown",
                "needsAttention": bool(item.get("needs_attention")),
                "label": item.get("attention_label") or "",
                "missingData": bool(item.get("has_missing_data")),
                "missingDataLabel": item.get("missing_data_label") or "",
                "missingGiftDate": bool(item.get("has_missing_gift_date")),
                "missingGiftDateLabel": item.get("missing_gift_date_label") or "",
                "missingEvent": bool(item.get("has_missing_event")),
                "missingEventLabel": item.get("missing_event_label") or "",
            }

            rows.append(
                [
                    "",  # Checkbox placeholder
                    gift_data,
                    recipient_data,
                    event_data,
                    item.get("comment") or "",
                    str(status.value),
                    status.label,
                    gift_date_data,
                    attention_data,
                    relation_id,
                    reverse("gift_manager:relation_detail", args=[relation_id]),
                    reverse("gift_manager:relation_edit", args=[relation_id]),
                    reverse("gift_manager:relation_delete", args=[relation_id]),
                    reverse("gift_manager:relation_create") + f"?duplicate_of={relation_id}",
                ]
            )
        return rows

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["show_workspace"] = self.show_workspace
        context["show_advanced_list"] = self.show_advanced_list
        context["relation_statuses"] = RelationStatus

        if self.show_advanced_list:
            data_rows = self.add_advanced_list_row_state(list(context["data"]))
            context["data"] = data_rows
            context["object_list"] = data_rows
            context["grid_data"] = self.get_grid_data(data_rows)
        else:
            context["grid_data"] = []

        if self.show_workspace:
            workspace_groups = self.get_workspace_groups(self.get_workspace_queryset())
            context["workspace_filters"] = workspace_groups
            context["workspace_total"] = sum(len(group["cards"]) for group in workspace_groups)
            workspace_focus = self.request.GET.get("focus", "")
            focused_groups = [
                group for group in workspace_groups if group["key"] == workspace_focus
            ]
            # An unknown or empty group shows every gift plan
            context["workspace_focus"] = workspace_focus if focused_groups else ""
            context["workspace_groups"] = focused_groups or workspace_groups
        return context


class RelationAdvancedListView(RelationListView):
    object_type = gettext_noop("Advanced Gift Plans List")
    show_workspace = False
    show_advanced_list = True


class RelationCreateView(RevealOfferMixin, QueryStringPrefillMixin, BaseCreateView):
    model = Relation
    form_class = GiftPlanCreateForm
    url_name = "relation_create"
    success_url = reverse_lazy("gift_manager:relations")
    context_object_name = "relation"
    form_title = _("New gift plan")
    form_fields_template = "gift_manager/includes/forms/relation_create_fields.html"
    form_css_class = "relation-form"
    form_type = "relation"
    form_id = "relation-form"
    # The form has its own place for it
    show_sharing_section = False
    prefill_fields = {
        name: name
        for name in (
            "recipient",
            "new_person-first_name",
            "new_person-family_name",
            "new_gift-name",
            "new_gift-url",
            "new_gift-price",
            "gift_date",
            "comment",
        )
    }

    def get_initial(self):
        initial = super().get_initial()
        initial.update(self._birthday_initial())
        initial.update(
            expected_plan_initial(
                self.request.user,
                self.request.GET.get(EXPECTED_FOR_PARAM, ""),
                self.request.GET.get(FOR_EVENT_PARAM, ""),
                self.request.GET.get(OCCURRENCE_PARAM, ""),
            )
        )
        initial.update(self._duplicate_initial())
        return initial

    def _duplicate_initial(self) -> dict:
        """Pre-fill the form with a copy of a plan the user can see (no reaction, status Idea).

        Unknown, invalid or inaccessible plans are ignored, like any other bad query value.
        """
        source = parse_duplicate_source(
            self.request.user, self.request.GET.get(DUPLICATE_OF_PARAM, "")
        )
        return duplicate_initial(source, self.request.user) if source else {}

    def _birthday_initial(self) -> dict:
        """Pre-fill recipient, Birthday event and occasion for a person's next birthday.

        The occasion is computed from the person's birthday: no event is created for it.
        Unknown, invalid or inaccessible people are ignored, like any other bad query value.
        """
        try:
            person_id = uuid.UUID(self.request.GET.get(BIRTHDAY_FOR_PARAM, ""))
        except ValueError:
            return {}
        person = Person.objects.accessible_by(self.request.user).filter(person_id=person_id).first()
        if person is None or not person.has_birthday:
            return {}
        return {
            "recipient": f"person:{person.person_id}",
            "event": Event.objects.get_birthday_event().pk,
            "occasion_date": person.next_birthday(),
        }

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Not the path of the request: a new gift can be followed by this form in one answer
        context["form_action_url"] = reverse(f"gift_manager:{self.url_name}", kwargs=self.kwargs)
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        # The plan may have no date while a person created with it has a birthday
        offer_reminders(
            self.request.user,
            *(new_object.instance for new_object in form.new_objects if new_object.is_requested),
        )
        return response

    def get_created_message(self) -> str:
        return gettext("Gift plan created: {gift} for {recipient}").format(
            gift=self.object.gift, recipient=self.object.recipient_name
        )


class PersonRelationCreateView(RelationCreateView):
    """Create a gift plan from the page of a person."""

    url_name = "person_relation_create"

    def get_initial(self):
        person = get_object_or_404(
            Person.objects.accessible_by(self.request.user), person_id=self.kwargs["pk"]
        )
        return {**super().get_initial(), "recipient": f"person:{person.person_id}"}

    def get_success_url(self):
        return reverse("gift_manager:person_detail", kwargs={"pk": self.kwargs["pk"]})


class PersonGroupRelationCreateView(RelationCreateView):
    """Create a gift plan from the page of a group."""

    url_name = "person_group_relation_create"

    def get_initial(self):
        group = get_object_or_404(
            PersonGroup.objects.accessible_by(self.request.user), group_id=self.kwargs["pk"]
        )
        return {**super().get_initial(), "recipient": f"group:{group.group_id}"}

    def get_success_url(self):
        url = reverse("gift_manager:person_group_detail", kwargs={"pk": self.kwargs["pk"]})
        query = urlencode({"tab": "gifts"})
        return f"{url}?{query}"


class GiftRelationCreateView(RelationCreateView):
    """Create a gift plan from the page of a gift."""

    url_name = "gift_relation_create"

    def get_initial(self):
        gift = get_object_or_404(
            Gift.objects.accessible_by(self.request.user), gift_id=self.kwargs["pk"]
        )
        return {**super().get_initial(), "gift": gift.pk}

    def get_success_url(self):
        return reverse("gift_manager:gift_detail", kwargs={"pk": self.kwargs["pk"]})


class RelationUpdateView(RevealOfferMixin, BaseUpdateView):
    model = Relation
    form_class = RelationForm
    pk_name = "relation_id"
    context_object_name = "relation"
    object_type = gettext_noop("Gift Plan")
    form_title = _("Edit gift plan")
    detail_url_name = "relation_detail"
    form_fields_template = "gift_manager/includes/forms/relation_fields.html"
    form_css_class = "relation-form"
    form_type = "relation"
    form_id = "relation-form"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_success_url(self):
        if self.object.person_id is not None:
            pk = self.object.person.person_id
            url = "person_detail"
        else:
            pk = self.object.group.group_id
            url = "person_group_detail"
        return reverse(f"gift_manager:{url}", kwargs={"pk": pk})

    def form_valid(self, form):
        response = super().form_valid(form)
        # Not form.changed_data: it trusts the initial status that the browser sends back
        if form.initial["status"] != self.object.status:
            # The owners added in this form were not known yet when the plan was saved
            wishlist.sync_wish_on_plan_change(self.object)
            warning = wishlist.wish_reservation_warning([self.object], self.request.user)
            report_warning(self.request, response, warning)
        return response


class RelationDeleteView(BaseDeleteView):
    model = Relation
    success_url = reverse_lazy("gift_manager:relations")
    pk_name = "relation_id"
    object_type = "relation"
    display_object_type = gettext_noop("gift plan")


class RelationDetailView(BaseDetailView):
    model = Relation
    template_name = "gift_manager/relation_detail.html"
    context_object_name = "relation"
    pk_name = "relation_id"
    htmx_template_name = "gift_manager/includes/relation_detail_partial.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["gift_plan_status_class"] = gift_plan_status_class(self.object.status)
        context["gift_plan_urgency_key"] = gift_plan_urgency_key(self.object)
        context["is_abandoned"] = is_abandoned_status(self.object.status)
        context["gift_plan_is_given"] = is_given_status(self.object.status)
        context["price"] = (
            None if is_price_hidden(self.object, self.request.user) else self.object.effective_price
        )
        context["coordination"] = plan_coordination.coordination_context(
            self.object, self.request.user
        )
        if not group_gifts.is_recipient_of_plan(self.object, self.request.user):
            summary = group_gifts.get_group_gift_summary(self.object, self.request.user)
            context["group_gift"] = summary
            if summary.can_manage:
                context["contributor_form"] = GroupGiftContributorForm(relation=self.object)
        else:
            context["group_gift"] = None

        can_reveal = can_reveal_plan(self.object, self.request.user)
        context["can_reveal"] = can_reveal
        if can_reveal:
            context["reveal_url"] = reverse(
                "gift_manager:relation_reveal", kwargs={"pk": self.object.relation_id}
            )
        if self.request.GET.get("surface") == "page":
            context["full_page_detail"] = True
        # Reached from a stale reveal link: say why the reveal form did not open
        context["already_revealed_notice"] = bool(
            self.object.revealed_at and self.request.GET.get(ALREADY_REVEALED_PARAM)
        )

        is_editor = context["is_editor"]
        # The other quick actions of the cards need a picker: the edit form covers them here
        context["status_actions"] = [
            action
            for action in build_gift_plan_quick_actions(
                self.object,
                context["gift_plan_urgency_key"],
                can_edit=is_editor,
                is_claimer=self.object.claimed_by_id == self.request.user.pk,
            )
            if action["kind"] == "status"
        ]
        context["quick_action_url"] = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.object.relation_id}
        )

        # Add action buttons
        context["duplicate_url"] = duplicate_plan_url(self.object)
        context["action_buttons"] = [
            {
                "type": "edit",
                "url": reverse(
                    "gift_manager:relation_edit", kwargs={"pk": self.object.relation_id}
                ),
                "label": _("Edit gift plan"),
                "enabled": is_editor,
                "tooltip": _("You do not have permission to edit this object")
                if not is_editor
                else None,
            },
            {
                "type": "custom",
                "url": context["duplicate_url"],
                "label": _("Duplicate gift plan"),
                "icon": "fas fa-copy",
                "data_action": "create",
            },
            *share_action_buttons(context),
            delete_action_button(
                context,
                url=reverse("gift_manager:relation_delete", kwargs={"pk": self.object.relation_id}),
                label=_("Delete gift plan"),
            ),
        ]
        return context


def _relation_quick_action_response(
    message: str,
    *extra_events,
    undo: dict | None = None,
    list_update="list:update",
    message_type="success",
) -> HttpResponse:
    """Return a no-swap HTMX response that refreshes card lists."""
    notification = {"message": message, "type": message_type}
    if undo:
        notification["undo"] = undo
    response = HttpResponse("")
    response["HX-Reswap"] = "none"
    response["HX-Trigger"] = HTMXResponseMixin.build_hx_trigger_header(
        [
            {"showNotification": notification},
            *extra_events,
            # Last: refreshing the detail panel removes the form that htmx dispatches these from
            list_update,
        ]
    )
    return response


@login_required
@require_POST
def relation_quick_action(request, pk):
    """Apply a small gift-plan card action and trigger card list refreshes."""
    relation = get_object_or_404(Relation.objects.accessible_by(request.user), relation_id=pk)
    can_edit = (
        PermissionService.get_effective_permission(relation, request.user) >= PermissionLevel.EDITOR
    )
    is_claimer = relation.claimed_by_id == request.user.pk
    if not can_edit and not is_claimer:
        return JsonResponse({"error": gettext("You cannot edit this gift plan.")}, status=403)

    action = request.POST.get("action")
    if action not in available_relation_quick_action_names(
        relation, can_edit=can_edit, is_claimer=is_claimer
    ):
        return JsonResponse(
            {"error": gettext("This quick action is not available for this gift plan.")},
            status=400,
        )

    field = "gift_date" if action == "set_date" else "status"
    previous = relation_undo_state(relation, field=field)
    try:
        message = apply_relation_quick_action(relation, request.user, action, request.POST)
    except ValueError as exc:
        return HttpResponseBadRequest(str(exc))
    if action in {"set_date", "plan"}:
        offer_reminders(request.user, relation)
    undo = (
        build_quick_action_undo([(relation, previous)], request.user, action)
        if action in UNDOABLE_QUICK_ACTIONS
        else None
    )
    if can_edit and action in REACTION_PROMPT_ACTIONS:
        prompt_url = reverse("gift_manager:relation_reaction", kwargs={"pk": relation.relation_id})
        return _relation_quick_action_response(
            message, {"reaction:prompt": {"url": prompt_url}}, undo=undo
        )
    return _relation_quick_action_response(message, undo=undo)


@login_required
@require_POST
def relations_mark_given(request):
    """Mark the chosen gift plans of a past occasion as given, all at once."""
    changes = []
    try:
        with transaction.atomic():
            # Locked, so that Undo restores what each plan really was
            relations = list(
                Relation.objects.accessible_by(request.user)
                .with_related_objects()
                .select_for_update(of=("self",))
                .filter(relation_id__in=request.POST.getlist("relation"))
            )
            permissions = PermissionService.get_effective_permissions(relations, request.user)
            for relation in relations:
                # The page may be old: a plan that changed since is left as it is
                if (
                    permissions[relation.pk] < PermissionLevel.EDITOR
                    or gift_plan_urgency_key(relation) != "to_confirm"
                ):
                    continue
                previous = relation_undo_state(relation, field="status")
                set_relation_quick_action_status(relation, "given")
                changes.append((relation, previous))
    except ValidationError:
        return HttpResponseBadRequest()

    is_htmx = request.headers.get("HX-Request") == "true"
    if not changes:
        message = gettext("No gift was marked as given: choose gifts that are still to confirm.")
        if is_htmx:
            return _relation_quick_action_response(message, message_type="warning")
        messages.warning(request, message)
        return redirect("gift_manager:home")

    message = ngettext(
        "%(occasion)s: %(count)d gift marked as given.",
        "%(occasion)s: %(count)d gifts marked as given.",
        len(changes),
    ) % {"occasion": changes[0][0].occasion_label, "count": len(changes)}
    if is_htmx:
        undo = build_quick_action_undo(changes, request.user, "given")
        return _relation_quick_action_response(message, undo=undo)
    messages.success(request, message)
    return redirect("gift_manager:home")


@login_required
@require_POST
def relation_quick_action_undo(request):
    """Revert a quick action while its plans still have the values the action produced."""
    try:
        payload = signing.loads(
            request.POST.get("token", ""),
            salt=QUICK_ACTION_UNDO_SALT,
            max_age=QUICK_ACTION_UNDO_MAX_AGE,
        )
    except signing.BadSignature:
        payload = {}
    if payload.get("user") != request.user.pk:
        return JsonResponse({"error": gettext("This change can no longer be undone.")}, status=400)

    changes = {change["relation"]: change for change in payload["changes"]}
    relations = list(Relation.objects.accessible_by(request.user).filter(relation_id__in=changes))
    permissions = PermissionService.get_effective_permissions(relations, request.user)
    # The status is all that a user who only claimed the plan could change
    if len(relations) < len(changes) or any(
        permissions[relation.pk] < PermissionLevel.EDITOR
        and relation.claimed_by_id != request.user.pk
        for relation in relations
    ):
        return JsonResponse({"error": gettext("You cannot edit this gift plan.")}, status=403)

    with transaction.atomic():
        # Lock the rows so a concurrent edit cannot slip in between the check and the restore.
        relations = list(Relation.objects.select_for_update().filter(relation_id__in=changes))
        if not all(
            restore_relation_from_undo(relation, changes[str(relation.relation_id)])
            for relation in relations
        ):
            transaction.set_rollback(True)
            return JsonResponse(
                {
                    "error": ngettext(
                        "This gift plan changed since, so the change was not undone.",
                        "One of these gift plans changed since, so nothing was undone.",
                        len(changes),
                    )
                },
                status=409,
            )

    response = HttpResponse("")
    response["HX-Reswap"] = "none"
    response["HX-Trigger"] = HTMXResponseMixin.build_hx_trigger_header(
        [
            "list:update",
            "reaction:cancel",
            {"showNotification": {"message": gettext("Change undone."), "type": "success"}},
        ]
    )
    if any(change["field"] == "status" for change in changes.values()):
        warning = wishlist.wish_reservation_warning(relations, request.user)
        report_warning(request, response, warning)
    return response


def _reaction_form_response(request, relation, form, *, status=200) -> HttpResponse:
    """Render the reaction form: a fragment for HTMX requests, a full page otherwise."""
    is_htmx = request.headers.get("HX-Request") == "true"
    return render(
        request,
        "gift_manager/includes/relation_reaction_partial.html"
        if is_htmx
        else "gift_manager/relation_reaction.html",
        {
            "relation": relation,
            "form": form,
            "is_abandoned": is_abandoned_status(relation.status),
            "form_action_url": reverse(
                "gift_manager:relation_reaction", kwargs={"pk": relation.relation_id}
            ),
            "cancel_url": relation.get_absolute_url(),
            "full_page": not is_htmx,
            "form_type": "relation-reaction",
            "can_promote_to_profile": promotion_target(request.user, relation) is not None,
            "can_reveal": can_reveal_plan(relation, request.user),
        },
        status=status,
    )


def _reaction_guard_response(user, relation) -> JsonResponse | None:
    """Return an error response when the user cannot rate the gift plan."""
    if PermissionService.get_effective_permission(relation, user) < PermissionLevel.EDITOR:
        return JsonResponse({"error": gettext("You cannot edit this gift plan.")}, status=403)
    if not can_rate_status(relation.status):
        return JsonResponse(
            {"error": gettext("Only given or abandoned gift plans can be rated.")},
            status=400,
        )
    return None


@login_required
@require_GET
def gift_plan_dates(request):
    """Return the occasion and gift day fields for the event and recipient chosen in a plan form.

    A gift day that was only filled in from the occasion is filled in again, unless the plan being
    edited is finished: its day is a fact. The choice of another date keeps the current one, and
    opens the dates of the event on the page asked for.
    """
    values = request.GET
    asks_other = values.get("occasion_date") == OTHER_OCCASION or "occasion_page" in values
    plan = None
    if values.get("relation"):
        with contextlib.suppress(ValidationError):
            plan = (
                Relation.objects.accessible_by(request.user)
                .filter(relation_id=values["relation"])
                .first()
            )
    is_finished = plan is not None and is_terminal_status(plan.status)
    form_class = RelationForm if plan else GiftPlanCreateForm
    form = form_class(
        instance=plan,
        initial={
            # A new plan can be for a new event
            **{name: value for name, value in values.items() if name.startswith("new_event-")},
            "event": values.get("event"),
            "recipient": values.get("recipient", ""),
            "occasion_date": values.get("offered_occasion" if asks_other else "occasion_date"),
            "gift_date": values.get("gift_date") if is_finished else chosen_gift_day(values),
        },
        user=request.user,
    )
    page = form.other_occasions(parse_day(values.get("occasion_page"))) if asks_other else None
    return render(
        request,
        "gift_manager/includes/forms/gift_plan_dates_fields.html",
        {
            "dates_form": form,
            "occasion_page": page,
            "only_occasion": "only_occasion" in values,
            "moves_gift_day": plan is None and "only_occasion" not in values,
            "form_surface": values.get("form_surface"),
        },
    )


@login_required
@require_GET
def surprise_default_hint(request):
    """Return the surprise checkbox a new plan for the chosen recipient starts with.

    The plan form swaps it in when the recipient changes. A malformed value and a recipient the
    user cannot access get the same answer, so nothing is revealed about either.
    """
    if not request.GET.get("recipient"):
        # The recipient was cleared: back to the blank form's unchecked box (htmx does not swap
        # a 4xx answer, which would leave the previous recipient's checkbox in place)
        return render(
            request,
            "gift_manager/includes/forms/surprise_field.html",
            {"show": True, "checked": False},
        )
    try:
        person, group = resolve_recipient_choice(request.GET.get("recipient", ""), request.user)
    except ValidationError:
        return HttpResponseBadRequest()
    recipient = person or group
    return render(
        request,
        "gift_manager/includes/forms/surprise_field.html",
        {
            "show": can_be_surprise_for_owners(recipient, [request.user.id]),
            "checked": default_surprise_for(recipient, request.user),
        },
    )


def _reaction_after_save_response(request, relation: Relation, *, is_inline: bool) -> HttpResponse:
    """Return the response after saving a gift-plan reaction."""
    is_htmx = request.headers.get("HX-Request") == "true"
    wants_reveal = request.POST.get("after_save") == "reveal"
    if wants_reveal and not is_inline and can_reveal_plan(relation, request.user):
        if not is_htmx:
            messages.success(request, gettext("Reaction saved."))
            return redirect("gift_manager:relation_reveal", pk=relation.relation_id)
        response = render_relation_reveal_form(request, relation, form_surface="offcanvas")
        response["HX-Trigger"] = HTMXResponseMixin.build_hx_trigger_header(
            [
                "list:update",
                {"showNotification": {"message": gettext("Reaction saved."), "type": "success"}},
            ]
        )
        return response

    if not is_htmx:
        return redirect(relation.get_absolute_url())
    extra_events = () if is_inline else ("offcanvas:close",)
    list_update = {"list:update": {"source": "inline_reaction"}} if is_inline else "list:update"
    return _relation_quick_action_response(
        gettext("Reaction saved."), *extra_events, list_update=list_update
    )


@login_required
@require_http_methods(["GET", "POST"])
def relation_reaction(request, pk):
    """Show or save the reaction rating of a given or abandoned gift plan."""
    relation = get_object_or_404(Relation.objects.accessible_by(request.user), relation_id=pk)
    guard_response = _reaction_guard_response(request.user, relation)
    if guard_response is not None:
        return guard_response

    if request.method == "GET":
        return _reaction_form_response(request, relation, RelationReactionForm(instance=relation))

    is_inline = request.POST.get("inline") == "1"
    if is_inline and relation.reaction_rating is not None:
        return JsonResponse(
            {"error": gettext("This gift plan is already rated. Edit its reaction instead.")},
            status=409,
        )

    form = RelationReactionForm(request.POST, instance=relation)
    if not form.is_valid():
        response = _reaction_form_response(request, relation, form, status=422)
        response["HX-Trigger"] = HTMXResponseMixin.build_hx_trigger_header(
            [
                {
                    "showNotification": {
                        "message": gettext("Please correct the errors below.")
                        if "gift_date" in form.errors
                        else gettext("Choose a rating from 1 to 5."),
                        "type": "error",
                    }
                }
            ]
        )
        return response

    form.save()

    if request.POST.get("promote_to_profile") == "1":
        target_person = promotion_target(request.user, relation)
        if target_person:
            reaction_note = (relation.reaction_note or "").strip()
            item_name = relation.gift.name if relation.gift else ""
            if reaction_note:
                source_label = (
                    gettext("Abandoned gift plan")
                    if is_abandoned_status(relation.status)
                    else gettext("Gift plan")
                )
                append_person_provenance_note(
                    target_person,
                    source_label=source_label,
                    item_name=item_name,
                    text=reaction_note,
                )
            if (
                relation.gift
                and relation.reaction_rating
                and relation.reaction_rating >= 4
                and not is_abandoned_status(relation.status)
            ):
                promote_tags_to_person_interests(
                    target_person,
                    relation.gift.tags.all(),
                    request.user,
                )

    return _reaction_after_save_response(request, relation, is_inline=is_inline)


@login_required
@require_POST
def update_relation_status(request):
    relation_id = request.POST.get("relation_id")
    try:
        new_status = RelationStatus(int(request.POST.get("new_status")))
    except (TypeError, ValueError):
        return JsonResponse({"error": gettext("Choose a valid status.")}, status=400)

    try:
        relation = Relation.objects.accessible_by(request.user).get(relation_id=relation_id)
        if (
            PermissionService.get_effective_permission(relation, request.user)
            < PermissionLevel.EDITOR
        ):
            return JsonResponse({"error": gettext("You cannot edit this gift plan.")}, status=403)

        relation.status = new_status
        relation.save()

        # Build HTML manually to avoid template recursion issues
        options_html = ""
        for stat in RelationStatus:
            selected = "selected" if new_status == stat else ""
            options_html += (
                f'<option value="{stat.value}" {selected}>{conditional_escape(stat.label)}</option>'
            )

        status_class = gift_plan_status_class(relation.status)
        status_select_class = (
            f"form-select form-select-sm status-selector gift-plan-status-select {status_class}"
        )
        html = f"""<form id="status-form-{relation.relation_id}" class="gift-plan-status-form">
            <select class="{status_select_class}"
                    name="new_status"
                    data-relation-id="{relation.relation_id}"
                    data-update-url="{reverse("gift_manager:relation_status_update")}"
                    data-current-value="{new_status.value}">
                {options_html}
            </select>
        </form>"""

        response = HttpResponse(html)
        warning = wishlist.wish_reservation_warning([relation], request.user)
        report_warning(request, response, warning)

    except Relation.DoesNotExist:
        return JsonResponse({"error": gettext("Gift Plan not found")}, status=404)
    return response
