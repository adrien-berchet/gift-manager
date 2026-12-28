import re
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.template.loader import render_to_string
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from gift_manager.permissions import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.views import RelationAdvancedListView


@pytest.mark.django_db
class TestRelationList:
    """Tests for Relation List view."""

    @pytest.fixture(autouse=True)
    def setup(self, client, user, person_relation):
        self.client = client
        self.client.force_login(user)
        self.user = user
        self.relation = person_relation
        self.relation.comment = "Unique Comment for Testing"
        self.relation.save()

        # Grant access
        create_or_update_permission(user, self.relation, permission_level=PermissionLevel.VIEWER)

    def test_comment_column_presence(self):
        """Test that the comment column data is present in the advanced list template."""
        url = reverse("gift_manager:relation_advanced_list")

        factory = RequestFactory()
        request = factory.get(url)
        request.user = self.user

        view = RelationAdvancedListView()
        view.request = request
        view.kwargs = {}

        # We need to set the object list for the view context manually if we bypass setup() of
        # generic view
        # But BaseListView should handle get_queryset in get_context_data if structured correctly?
        # Actually BaseListView usually puts object_list in context.
        # Let's call get(request) to get full response or render manually.
        # Since we want to check rendered string (including JS loop), manual render is safer
        # to inspect context + template logic.

        view.object_list = view.get_queryset()
        context = view.get_context_data(object_list=view.object_list)
        content = render_to_string("gift_manager/relation_list.html", context, request=request)

        # Check for the Comment column header
        assert "Comment" in content

        # Check for the relation comment itself
        assert "Unique Comment for Testing" in content

    def test_workspace_cards_render_without_advanced_grid(self, event_factory, gift_tag_factory):
        """The gift-plan list opens on planning cards without the advanced Grid.js mode."""
        create_or_update_permission(
            self.user,
            self.relation,
            permission_level=PermissionLevel.EDITOR,
        )
        event = event_factory(name="Birthday")
        tag = gift_tag_factory(name="Books", shared_with=[self.user])
        self.relation.event = event
        self.relation.status = RelationStatus.PLANNED
        self.relation.gift_date = timezone.localdate() - timedelta(days=1)
        self.relation.gift.tags.add(tag)
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relations"))

        assert response.status_code == 200
        content = response.content.decode()
        assert 'class="gift-plan-workspace"' in content
        assert "gift-plan-urgency-section--overdue" in content
        assert "gift-plan-card--overdue" in content
        assert "gift-plan-status-badge gift-plan-status--planned" in content
        assert "gift-plan-due-badge gift-plan-due-badge--overdue" in content
        assert self.relation.gift.name in content
        assert self.relation.recipient_name in content
        assert "Birthday" in content
        assert "Books" in content
        assert "Unique Comment for Testing" in content
        assert 'data-action="quick-given"' in content
        assert 'data-action="detail"' in content
        assert 'data-action="edit"' in content
        assert "/relations/advanced/" in content
        assert "Advanced List" in content
        assert 'id="gift-plan-advanced-list"' not in content
        assert 'id="relation-grid"' not in content

    def test_workspace_focus_filters_to_requested_bucket(self, event_factory):
        """Dashboard links can focus a real workspace urgency bucket server-side."""
        planned_status = RelationStatus.PLANNED
        self.relation.status = planned_status
        self.relation.event = event_factory(name="Anniversary")
        self.relation.gift_date = timezone.localdate() + timedelta(days=2)
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relations"), {"focus": "due_soon"})

        assert response.status_code == 200
        assert response.context["workspace_focus"] == "due_soon"
        assert [group["key"] for group in response.context["workspace_groups"]] == ["due_soon"]
        content = response.content.decode()
        # Every group stays one click away, with the chosen one marked
        filters = re.findall(r'class="count-chip"(.*?)>(.*?) <strong>(\d+)</strong>', content)
        chosen = [(label, count) for state, label, count in filters if "aria-current" in state]
        assert chosen == [("Due soon", "1")]
        assert ("", "All", "1") in filters
        assert "gift-plan-urgency-section--due_soon" in content
        assert "gift-plan-urgency-section--ideas" not in content

    def test_workspace_renders_every_accessible_gift_plan_once(
        self, event_factory, group_factory, person_factory, relation_factory
    ):
        """Every accessible plan gets exactly one card, whatever its status, recipient or dates.

        Covers each status, person and group recipients, with and without event and gift day,
        and plans both owned by and only shared with the user.
        """
        today = timezone.localdate()
        event = event_factory(name="Anniversary")
        recipients = (
            {"person": person_factory(), "group": None},
            {"person": None, "group": group_factory()},
        )
        relations = [self.relation]
        for status in RelationStatus:
            for recipient in recipients:
                for gift_date in (None, today - timedelta(days=2), today + timedelta(days=40)):
                    for plan_event in (None, event):
                        for owned in (False, True):
                            relation = relation_factory(
                                status=status,
                                gift_date=gift_date,
                                event=plan_event,
                                shared_with=[self.user],
                                **recipient,
                            )
                            if owned:
                                create_or_update_permission(
                                    self.user, relation, permission_level=PermissionLevel.OWNER
                                )
                            relations.append(relation)
        relations.extend(
            relation_factory(
                status=RelationStatus.IDEA,
                gift_date=None,
                event=None,
                shared_with=[self.user],
            )
            for _ in range(30)
        )
        hidden_relation = relation_factory()

        response = self.client.get(reverse("gift_manager:relations"))

        assert response.status_code == 200
        workspace_groups = response.context["workspace_groups"]
        rendered_ids = [
            card["relation"].relation_id for group in workspace_groups for card in group["cards"]
        ]
        assert len(rendered_ids) == len(relations)
        assert set(rendered_ids) == {relation.relation_id for relation in relations}
        assert hidden_relation.relation_id not in rendered_ids
        assert {group["key"] for group in workspace_groups} == {
            "overdue",
            "to_confirm",
            "needs_details",
            "later",
            "ideas",
            "reaction",
            "completed",
        }
        assert response.context["workspace_total"] == len(relations)
        content = response.content.decode()
        assert content.count('<article class="gift-plan-card ') == len(relations)
        # Paged sections still announce their full size, not just the first page.
        for group in workspace_groups:
            count_badge = f'data-group-count="{group["key"]}">{len(group["cards"])}</span>'
            assert count_badge in content

    def test_workspace_sections_are_paginated(self):
        """Each urgency section pages its cards so later sections stay reachable."""
        response = self.client.get(reverse("gift_manager:relations"))

        assert response.status_code == 200
        content = response.content.decode()
        assert 'data-gift-plan-group-paginated="ideas"' in content
        assert "gift-plan-card-grid gift-plan-card-grid--paginated" in content
        assert "data-gift-plan-group-pagination hidden" in content
        assert 'data-gift-plan-group-page="previous"' in content
        assert 'data-gift-plan-group-page="next"' in content
        assert "js/gift-plan-group-pagination.js" in content

    def test_workspace_focus_shows_the_whole_section_without_pagination(self):
        """A focused section is alone on the page, so it lists all of its cards."""
        self.relation.gift_date = None
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relations"), {"focus": "ideas"})

        assert response.status_code == 200
        content = response.content.decode()
        assert "gift-plan-urgency-section--ideas" in content
        assert "data-gift-plan-group-paginated" not in content
        assert "gift-plan-card-grid--paginated" not in content
        assert "data-gift-plan-group-pagination" not in content

    def test_ideas_group_exposes_recipient_filter_options(self, person_factory, relation_factory):
        """The Ideas section offers a recipient filter built from its own cards."""
        self.relation.event = None
        self.relation.gift_date = None
        self.relation.save()
        other_person = person_factory(first_name="Alice", family_name="Zephyr")
        other_relation = relation_factory(
            person=other_person,
            status=self.relation.status,
            event=None,
            gift_date=None,
            shared_with=[self.user],
        )

        response = self.client.get(reverse("gift_manager:relations"))

        assert response.status_code == 200
        groups_by_key = {group["key"]: group for group in response.context["workspace_groups"]}
        ideas_group = groups_by_key["ideas"]
        assert ideas_group["recipient_options"] == [
            {"key": other_relation.recipient_key, "name": other_relation.recipient_name},
            {"key": self.relation.recipient_key, "name": self.relation.recipient_name},
        ]

        content = response.content.decode()
        assert 'data-group-recipient-filter="ideas"' in content
        assert f'data-recipient-key="{self.relation.recipient_key}"' in content
        assert f'data-recipient-key="{other_relation.recipient_key}"' in content
        assert "Filter by recipient" in content
        assert "All recipients" in content

    def test_non_ideas_group_also_renders_recipient_filter(self, event_factory):
        """Every urgency section, not just Ideas, offers the recipient filter."""
        planned_status = RelationStatus.PLANNED
        self.relation.status = planned_status
        self.relation.event = event_factory(name="Anniversary")
        self.relation.gift_date = timezone.localdate() + timedelta(days=2)
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relations"))

        assert response.status_code == 200
        groups_by_key = {group["key"]: group for group in response.context["workspace_groups"]}
        assert groups_by_key["due_soon"]["recipient_options"] == [
            {"key": self.relation.recipient_key, "name": self.relation.recipient_name}
        ]
        content = response.content.decode()
        assert 'data-group-recipient-filter="due_soon"' in content

    def test_workspace_cards_do_not_query_permissions_one_by_one(
        self, gift_factory, relation_factory
    ):
        """Workspace cards should not query permissions once per relation."""
        editor_relation = relation_factory(
            gift=gift_factory(name="Editor gift"),
            shared_with=[self.user],
        )
        owner_relation = relation_factory(
            gift=gift_factory(name="Owner gift"),
            shared_with=[self.user],
        )
        create_or_update_permission(
            self.user,
            editor_relation,
            permission_level=PermissionLevel.EDITOR,
        )
        create_or_update_permission(
            self.user,
            owner_relation,
            permission_level=PermissionLevel.OWNER,
        )

        with patch(
            "gift_manager.views.relation.PermissionService.get_permission"
        ) as get_permission:
            response = self.client.get(reverse("gift_manager:relations"))

        assert response.status_code == 200
        get_permission.assert_not_called()
        cards_by_relation_id = {
            card["relation"].relation_id: card
            for group in response.context["workspace_groups"]
            for card in group["cards"]
        }

        assert cards_by_relation_id[self.relation.relation_id]["can_edit"] is False
        assert cards_by_relation_id[self.relation.relation_id]["quick_actions"] == []
        assert cards_by_relation_id[editor_relation.relation_id]["can_edit"] is True
        assert cards_by_relation_id[owner_relation.relation_id]["can_edit"] is True

    @pytest.mark.parametrize("is_superuser", [False, True])
    @pytest.mark.parametrize(
        ("url_name", "groups_name", "cards_name"),
        [
            ("home", "dashboard_attention_groups", "items"),
            ("relations", "workspace_groups", "cards"),
        ],
    )
    def test_cards_offer_what_the_edit_view_allows(
        self, is_superuser, url_name, groups_name, cards_name
    ):
        """A superuser may edit a plan shared with them as a viewer, other users may not."""
        self.user.is_superuser = is_superuser
        self.user.save(update_fields=["is_superuser"])
        self.relation.status = RelationStatus.PLANNED
        self.relation.gift_date = timezone.localdate() - timedelta(days=1)
        self.relation.save()

        response = self.client.get(reverse(f"gift_manager:{url_name}"))

        (group,) = response.context[groups_name]
        (card,) = group[cards_name]
        assert card["can_edit"] is is_superuser

    def test_workspace_cards_expose_contextual_quick_actions(
        self,
        event_factory,
        gift_factory,
        relation_factory,
    ):
        """Workspace cards expose useful shortcuts for their current bucket."""
        today = timezone.localdate()
        idea_status = RelationStatus.IDEA
        planned_status = RelationStatus.PLANNED

        due_soon_relation = self.relation
        due_soon_relation.gift.name = "Due soon quick action gift"
        due_soon_relation.gift.save()
        due_soon_relation.status = planned_status
        due_soon_relation.event = event_factory()
        due_soon_relation.gift_date = today + timedelta(days=2)
        due_soon_relation.save()

        overdue_missing_event_relation = relation_factory(
            gift=gift_factory(name="Overdue missing event quick action gift"),
            event=None,
            status=planned_status,
            gift_date=today - timedelta(days=2),
        )
        due_soon_missing_event_relation = relation_factory(
            gift=gift_factory(name="Due soon missing event quick action gift"),
            event=None,
            status=planned_status,
            gift_date=today + timedelta(days=2),
        )
        later_relation = relation_factory(
            gift=gift_factory(name="Later quick action gift"),
            event=event_factory(),
            status=planned_status,
            gift_date=today + timedelta(days=20),
        )
        needs_details_relation = relation_factory(
            gift=gift_factory(name="Needs details quick action gift"),
            event=event_factory(schedule_type="unscheduled", date=None, recurrence=None),
            status=planned_status,
            gift_date=None,
        )
        idea_relation = relation_factory(
            gift=gift_factory(name="Idea quick action gift"),
            event=None,
            status=idea_status,
            gift_date=None,
        )
        planning_event = event_factory(name="Visible planning event", shared_with=[self.user])
        private_event = event_factory(name="Hidden planning event")

        for relation in (
            due_soon_relation,
            overdue_missing_event_relation,
            due_soon_missing_event_relation,
            later_relation,
            needs_details_relation,
            idea_relation,
        ):
            create_or_update_permission(
                self.user,
                relation,
                permission_level=PermissionLevel.EDITOR,
            )

        response = self.client.get(reverse("gift_manager:relations"))

        assert response.status_code == 200
        cards_by_gift_name = {
            card["relation"].gift.name: card
            for group in response.context["workspace_groups"]
            for card in group["cards"]
        }
        groups_by_key = {group["key"]: group for group in response.context["workspace_groups"]}
        assert overdue_missing_event_relation in [
            card["relation"] for card in groups_by_key["overdue"]["cards"]
        ]
        assert due_soon_missing_event_relation in [
            card["relation"] for card in groups_by_key["due_soon"]["cards"]
        ]
        assert overdue_missing_event_relation not in [
            card["relation"] for card in groups_by_key["needs_details"]["cards"]
        ]
        assert due_soon_missing_event_relation not in [
            card["relation"] for card in groups_by_key["needs_details"]["cards"]
        ]
        assert [
            action["name"]
            for action in cards_by_gift_name["Due soon quick action gift"]["quick_actions"]
        ] == ["given", "purchased"]
        assert [
            action["name"]
            for action in cards_by_gift_name["Overdue missing event quick action gift"][
                "quick_actions"
            ]
        ] == ["given", "purchased", "add_details"]
        assert [
            action["name"]
            for action in cards_by_gift_name["Due soon missing event quick action gift"][
                "quick_actions"
            ]
        ] == ["given", "purchased", "add_details"]
        assert (
            cards_by_gift_name["Overdue missing event quick action gift"]["has_missing_event"]
            is True
        )
        assert (
            cards_by_gift_name["Due soon missing event quick action gift"]["missing_event_label"]
            == "Missing event"
        )
        assert [
            action["name"]
            for action in cards_by_gift_name["Later quick action gift"]["quick_actions"]
        ] == ["purchased"]
        assert [
            action["name"]
            for action in cards_by_gift_name["Needs details quick action gift"]["quick_actions"]
        ] == ["add_details", "set_date"]
        assert [
            action["name"]
            for action in cards_by_gift_name["Idea quick action gift"]["quick_actions"]
        ] == ["plan", "abandoned"]
        assert planning_event in cards_by_gift_name["Idea quick action gift"]["event_options"]
        assert private_event not in cards_by_gift_name["Idea quick action gift"]["event_options"]

        content = response.content.decode()
        assert 'data-action="quick-given"' in content
        assert 'data-action="quick-purchased"' in content
        assert "Overdue missing event quick action gift" in content
        assert "Due soon missing event quick action gift" in content
        assert "gift-plan-missing-data-badge" in content
        assert "Missing event" in content
        assert 'data-action="quick-plan"' in content
        assert "data-gift-plan-planning-button" in content
        assert "Visible planning event" in content
        assert "Hidden planning event" not in content
        assert 'data-action="quick-abandoned"' in content
        assert "gift-plan-date-action-button" in content
        assert "data-gift-plan-date-picker-button" in content
        assert "gift-plan-quick-actions.js" in content
        assert 'type="date"' not in content
        assert "gift-plan-date-action-input" not in content
        assert "form-control form-control-sm gift-plan-date-action-input" not in content

    def test_advanced_grid_status_controls_are_permission_aware(self):
        """The retained Grid.js status control should not invite viewer-only edits."""
        response = self.client.get(reverse("gift_manager:relation_advanced_list"))

        assert response.status_code == 200
        content = response.content.decode()
        assert 'class="gift-plan-workspace"' not in content
        assert 'id="gift-plan-advanced-list"' in content
        assert 'id="relation-grid"' in content
        assert "Advanced Gift Plans List" in content
        assert "/relations/" in content
        relations_url = reverse("gift_manager:relations")
        assert f'<a href="{relations_url}" class="btn btn-outline-secondary">' in content
        assert "const canEditStatus = permission >= editorPermission" in content
        assert "disabledTitle: statusReadonlyMessage" in content
        assert "currentValue: statusPk" in content
        assert "inline-edit:success" in content
        assert "event.detail?.fieldName === 'gift_date'" in content
        assert "{ columnSelector: 'th:nth-child(6)' },  // Status" in content
        assert "{ columnSelector: 'th:nth-child(3)', shift: true }  // Recipient" in content
        assert "compare: GridUtils.sortNumber()" in content

    def test_advanced_grid_marks_overdue_rows_as_needing_attention(self):
        """The advanced list exposes row metadata for overdue attention styling."""
        self.relation.status = RelationStatus.PLANNED
        self.relation.gift_date = timezone.localdate() - timedelta(days=1)
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relation_advanced_list"))

        assert response.status_code == 200
        row = response.context["data"][0]
        content = response.content.decode()
        assert row["urgency_key"] == "overdue"
        assert row["needs_attention"] is True
        assert row["attention_label"] == "Overdue"
        assert '"urgencyKey": "overdue"' in content
        assert '"needsAttention": true' in content
        assert "data-grid-row-state" in content
        assert "rowStateMarkers" in content

    def test_advanced_grid_does_not_mark_open_ideas_without_gift_date(self):
        """Open-ended ideas without gift days should stay unmarked in the advanced list."""
        idea_status = RelationStatus.IDEA
        self.relation.status = idea_status
        self.relation.gift_date = None
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relation_advanced_list"))

        assert response.status_code == 200
        row = response.context["data"][0]
        content = response.content.decode()
        assert row["urgency_key"] == "ideas"
        assert row["needs_attention"] is False
        assert row["attention_label"] == ""
        assert row["has_missing_data"] is False
        assert row["missing_data_label"] == ""
        assert row["has_missing_gift_date"] is False
        assert row["missing_gift_date_label"] == ""
        assert row["has_missing_event"] is False
        assert row["missing_event_label"] == ""
        assert '"urgencyKey": "ideas"' in content
        assert '"needsAttention": false' in content
        assert '"missingData": false' in content

    def test_workspace_separates_open_ideas_from_needs_details(self, event_factory, gift_factory):
        """Open-ended ideas should not appear in the actionable details bucket."""
        planned_status = RelationStatus.PLANNED
        self.relation.status = RelationStatus.IDEA
        self.relation.gift_date = None
        self.relation.event = None
        self.relation.save()

        planned_relation = self.relation.__class__.objects.create(
            person=self.relation.person,
            gift=gift_factory(name="Deadline Needed Gift"),
            event=event_factory(
                name="Birthday", schedule_type="unscheduled", date=None, recurrence=None
            ),
            status=planned_status,
            gift_date=None,
        )
        create_or_update_permission(
            self.user,
            planned_relation,
            permission_level=PermissionLevel.VIEWER,
        )

        response = self.client.get(reverse("gift_manager:relations"))

        assert response.status_code == 200
        groups_by_key = {group["key"]: group for group in response.context["workspace_groups"]}
        assert self.relation in [card["relation"] for card in groups_by_key["ideas"]["cards"]]
        assert planned_relation in [
            card["relation"] for card in groups_by_key["needs_details"]["cards"]
        ]
        assert response.context["workspace_total"] == 2
        content = response.content.decode()
        assert "gift-plan-urgency-section--ideas" in content
        assert "gift-plan-urgency-section--needs_details" in content
        assert "Deadline Needed Gift" in content

    def test_advanced_grid_marks_planned_rows_without_gift_date_as_missing_data(
        self, event_factory
    ):
        """Active gift plans without gift days should show missing-data metadata."""
        planned_status = RelationStatus.PLANNED
        self.relation.status = planned_status
        self.relation.gift_date = None
        self.relation.event = event_factory(schedule_type="unscheduled", date=None, recurrence=None)
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relation_advanced_list"))

        assert response.status_code == 200
        row = response.context["data"][0]
        content = response.content.decode()
        assert row["urgency_key"] == "needs_details"
        assert row["needs_attention"] is False
        assert row["has_missing_data"] is True
        assert row["missing_data_label"] == "Missing gift day"
        assert row["has_missing_gift_date"] is True
        assert row["missing_gift_date_label"] == "Missing gift day"
        assert row["has_missing_event"] is False
        assert row["missing_event_label"] == ""
        assert '"missingData": true' in content
        assert '"missingDataLabel": "Missing gift day"' in content
        assert '"missingGiftDate": true' in content
        assert '"missingEvent": false' in content
        assert "gift-plan-missing-data-badge" in content
        assert "fa-triangle-exclamation" in content

    def test_advanced_grid_marks_purchased_rows_without_gift_date_as_missing_data(
        self, event_factory
    ):
        """Purchased gift plans should still expose missing gift-date data."""
        purchased_status = RelationStatus.PURCHASED
        self.relation.status = purchased_status
        self.relation.gift_date = None
        self.relation.event = event_factory(schedule_type="unscheduled", date=None, recurrence=None)
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relation_advanced_list"))

        assert response.status_code == 200
        row = response.context["data"][0]
        assert row["urgency_key"] == "needs_details"
        assert row["needs_attention"] is False
        assert row["has_missing_data"] is True
        assert row["has_missing_gift_date"] is True
        assert row["has_missing_event"] is False
        assert row["missing_gift_date_label"] == "Missing gift day"
        assert row["missing_event_label"] == ""

    def test_advanced_grid_marks_active_rows_with_gift_date_and_event_missing_data(self):
        """Rows missing both gift day and event should expose both column warnings."""
        planned_status = RelationStatus.PLANNED
        self.relation.status = planned_status
        self.relation.gift_date = None
        self.relation.event = None
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relation_advanced_list"))

        assert response.status_code == 200
        row = response.context["data"][0]
        content = response.content.decode()
        assert row["urgency_key"] == "needs_details"
        assert row["needs_attention"] is False
        assert row["has_missing_data"] is True
        assert row["missing_data_label"] == "Missing gift day, Missing event"
        assert row["has_missing_gift_date"] is True
        assert row["missing_gift_date_label"] == "Missing gift day"
        assert row["has_missing_event"] is True
        assert row["missing_event_label"] == "Missing event"
        assert '"missingGiftDate": true' in content
        assert '"missingEvent": true' in content
        assert '"missingEventLabel": "Missing event"' in content

    def test_advanced_grid_marks_planned_rows_without_event_as_missing_data(self):
        """Active gift plans with gift days should still show missing event data."""
        planned_status = RelationStatus.PLANNED
        self.relation.status = planned_status
        self.relation.gift_date = timezone.localdate() + timedelta(days=20)
        self.relation.event = None
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relation_advanced_list"))

        assert response.status_code == 200
        row = response.context["data"][0]
        content = response.content.decode()
        assert row["urgency_key"] == "needs_details"
        assert row["needs_attention"] is False
        assert row["has_missing_data"] is True
        assert row["missing_data_label"] == "Missing event"
        assert row["has_missing_gift_date"] is False
        assert row["missing_gift_date_label"] == ""
        assert row["has_missing_event"] is True
        assert row["missing_event_label"] == "Missing event"
        assert '"missingGiftDate": false' in content
        assert '"missingEvent": true' in content
        assert '"missingEventLabel": "Missing event"' in content

    def test_advanced_grid_does_not_mark_terminal_rows_without_gift_date(self):
        """Terminal gift plans should not ask for a gift day."""
        given_status = RelationStatus.GIVEN
        self.relation.status = given_status
        self.relation.gift_date = None
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relation_advanced_list"))

        assert response.status_code == 200
        row = response.context["data"][0]
        assert row["urgency_key"] == "completed"
        assert row["needs_attention"] is False
        assert row["has_missing_data"] is False
        assert row["missing_data_label"] == ""
        assert row["has_missing_gift_date"] is False
        assert row["has_missing_event"] is False

    def test_advanced_grid_does_not_mark_active_rows_with_gift_date_and_event_as_missing_data(
        self, event_factory
    ):
        """Active gift plans with gift day and event should not show a missing-data warning."""
        planned_status = RelationStatus.PLANNED
        self.relation.status = planned_status
        self.relation.gift_date = timezone.localdate() + timedelta(days=20)
        self.relation.event = event_factory()
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relation_advanced_list"))

        assert response.status_code == 200
        row = response.context["data"][0]
        assert row["urgency_key"] == "later"
        assert row["needs_attention"] is False
        assert row["has_missing_data"] is False
        assert row["missing_data_label"] == ""
        assert row["has_missing_gift_date"] is False
        assert row["has_missing_event"] is False

    def test_completed_workspace_group_wins_over_overdue_gift_date(self):
        """Completed statuses should not stay in the attention bucket."""
        completed_status = RelationStatus.GIVEN
        self.relation.status = completed_status
        self.relation.gift_date = timezone.localdate() - timedelta(days=3)
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relations"))

        assert response.status_code == 200
        workspace_groups = response.context["workspace_groups"]
        assert [group["key"] for group in workspace_groups] == ["completed"]
        content = response.content.decode()
        assert "gift-plan-urgency-section--completed" in content
        assert "gift-plan-card--completed" in content

    def test_completed_workspace_group_lists_the_latest_first(self, relation_factory):
        """Completed plans are listed from the most recently given or abandoned, undated last."""
        given = RelationStatus.GIVEN
        abandoned = RelationStatus.ABANDONED
        today = timezone.localdate()

        def plan(status, *, changed_days_ago=None, due_days_ago=None):
            relation = relation_factory(
                person=self.relation.person,
                status=status,
                event=None,
            )
            changed_at = (
                None
                if changed_days_ago is None
                else timezone.now() - timedelta(days=changed_days_ago)
            )
            relation.__class__.objects.filter(pk=relation.pk).update(
                status_changed_at=changed_at,
                gift_date=None if due_days_ago is None else today - timedelta(days=due_days_ago),
            )
            create_or_update_permission(
                self.user, relation, permission_level=PermissionLevel.VIEWER
            )
            return relation

        self.relation.delete()
        undated = plan(given)
        oldest = plan(given, due_days_ago=300)
        latest = plan(given, changed_days_ago=50, due_days_ago=2)
        dropped = plan(abandoned, changed_days_ago=40)
        middle = plan(given, changed_days_ago=1, due_days_ago=10)

        response = self.client.get(reverse("gift_manager:relations"))

        assert response.status_code == 200
        (completed,) = response.context["workspace_groups"]
        assert [card["relation"].pk for card in completed["cards"]] == [
            latest.pk,
            middle.pk,
            dropped.pk,
            oldest.pk,
            undated.pk,
        ]

    def test_abandoned_workspace_group_wins_over_missing_gift_date(self):
        """Abandoned ideas should stay visible without requiring attention."""
        abandoned_status = RelationStatus.ABANDONED
        self.relation.status = abandoned_status
        self.relation.gift_date = None
        self.relation.save()

        response = self.client.get(reverse("gift_manager:relations"))

        assert response.status_code == 200
        workspace_groups = response.context["workspace_groups"]
        assert [group["key"] for group in workspace_groups] == ["completed"]
        content = response.content.decode()
        assert "gift-plan-urgency-section--completed" in content
        assert "gift-plan-card--completed" in content
        assert "gift-plan-card--needs_details" not in content

    def test_detail_panel_uses_shared_status_and_due_badges(self):
        """Quick details should match the workspace card visual language."""
        self.relation.gift_date = timezone.localdate() + timedelta(days=2)
        self.relation.save()

        response = self.client.get(
            reverse("gift_manager:relation_detail", kwargs={"pk": self.relation.relation_id}),
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 200
        content = response.content.decode()
        assert "gift-plan-status-badge gift-plan-status--idea" in content
        assert "gift-plan-due-badge gift-plan-due-badge--due_soon" in content
        assert 'data-action="edit"' not in content
        assert 'data-action="delete"' not in content
        assert "You do not have permission to edit this object" in content
