import re
from datetime import timedelta
from unittest.mock import Mock
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from gift_manager.gift_plan_cards import DASHBOARD_MAX_RENDERED_ACTIONS_PER_GROUP
from gift_manager.models import Event
from gift_manager.models import GiftTagPermission
from gift_manager.models import PermissionLevel
from gift_manager.models import RelationComment
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import GroupRelationFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.views import home


def hide_getting_started(user):
    """Show the dashboard of an established user: a new account only sees its first steps."""
    user.profile.getting_started_hidden_at = timezone.now()
    user.profile.save()


@pytest.mark.django_db
@patch("gift_manager.views.common.render")
def test_home_view(mock_render, user):
    """Test that home view renders correct template."""
    # Arrange
    mock_request = Mock()
    mock_request.user = user

    # Act
    result = home(mock_request)

    # Assert
    mock_render.assert_called_once()
    assert mock_render.call_args[0][0] == mock_request
    assert mock_render.call_args[0][1] == "gift_manager/home.html"
    assert result == mock_render.return_value


@pytest.mark.django_db
class TestHomeDashboard:
    """Tests for the action-oriented authenticated dashboard."""

    @pytest.fixture(autouse=True)
    def setup_user(self, client, user):
        self.client = client
        self.user = user
        self.client.force_login(user)

    @pytest.mark.parametrize(
        "permission", [PermissionLevel.VIEWER, PermissionLevel.EDITOR, PermissionLevel.OWNER]
    )
    @pytest.mark.parametrize(
        ("due_in_days", "has_event"),
        [(-1, True), (2, True), (None, False)],
        ids=["overdue", "due_soon", "needs_details"],
    )
    def test_dashboard_and_workspace_share_card_presentation(
        self, permission, due_in_days, has_event
    ):
        """Both pages should present the same plan and respect the same edit permission."""
        relation = RelationFactory(
            status=RelationStatus.PLANNED,
            event=EventFactory() if has_event else None,
            gift_date=(
                timezone.localdate() + timedelta(days=due_in_days)
                if due_in_days is not None
                else None
            ),
        )
        create_or_update_permission(self.user, relation, permission_level=permission)

        dashboard = self.client.get(reverse("gift_manager:home"))
        workspace = self.client.get(reverse("gift_manager:relations"))
        assert dashboard.status_code == workspace.status_code == 200
        dashboard_card = next(
            card
            for group in dashboard.context["dashboard_attention_groups"]
            for card in group["items"]
            if card["relation"] == relation
        )
        workspace_card = next(
            card
            for group in workspace.context["workspace_groups"]
            for card in group["cards"]
            if card["relation"] == relation
        )

        assert dashboard_card == workspace_card
        assert dashboard_card["can_edit"] is (permission >= PermissionLevel.EDITOR)

    def test_dashboard_prioritizes_action_groups_and_filters_private_plans(self):
        today = timezone.localdate()
        idea = RelationStatus.IDEA
        planned = RelationStatus.PLANNED
        abandoned = RelationStatus.ABANDONED
        completed = RelationStatus.GIVEN
        stale_event = EventFactory(
            name="Winter party",
            schedule_type=Event.ScheduleType.RECURRING,
            date=today + timedelta(days=60),
            recurrence="yearly",
            shared_with=[self.user],
        )

        RelationFactory(
            gift=GiftFactory(name="Overdue scarf"),
            status=planned,
            gift_date=today - timedelta(days=1),
            shared_with=[self.user],
        )
        RelationFactory(
            gift=GiftFactory(name="Soon puzzle"),
            status=idea,
            gift_date=today + timedelta(days=3),
            shared_with=[self.user],
        )
        RelationFactory(
            gift=GiftFactory(name="Missing date"),
            event=None,
            status=planned,
            gift_date=None,
            shared_with=[self.user],
        )
        RelationFactory(
            gift=GiftFactory(name="Someday telescope"),
            event=None,
            status=idea,
            gift_date=None,
            shared_with=[self.user],
        )
        RelationFactory(
            gift=GiftFactory(name="Past idea"),
            status=idea,
            gift_date=today - timedelta(days=1),
            shared_with=[self.user],
        )
        RelationFactory(
            gift=GiftFactory(name="Loose future idea"),
            event=None,
            status=idea,
            gift_date=today + timedelta(days=70),
            shared_with=[self.user],
        )
        RelationFactory(
            gift=GiftFactory(name="Later planned gift"),
            event=stale_event,
            status=planned,
            gift_date=today + timedelta(days=20),
            shared_with=[self.user],
        )
        RelationFactory(
            gift=GiftFactory(name="Rejected gadget"),
            status=abandoned,
            gift_date=today - timedelta(days=5),
            shared_with=[self.user],
        )
        stale_plan = RelationFactory(
            gift=GiftFactory(name="Old plan"),
            event=stale_event,
            status=planned,
            gift_date=today + timedelta(days=70),
            shared_with=[self.user],
        )
        stale_plan.__class__.objects.filter(pk=stale_plan.pk).update(
            creation_date=timezone.now() - timedelta(days=45)
        )
        RelationFactory(
            gift=GiftFactory(name="Already done"),
            status=completed,
            gift_date=today - timedelta(days=2),
            shared_with=[self.user],
        )
        RelationFactory(
            gift=GiftFactory(name="Private plan"),
            status=idea,
            gift_date=today - timedelta(days=2),
        )

        response = self.client.get(reverse("gift_manager:home"))

        assert response.status_code == 200
        groups = response.context["dashboard_attention_groups"]
        assert response.context["dashboard_reaction_group"] is None
        assert [group["key"] for group in groups] == [
            "overdue",
            "upcoming",
            "incomplete",
            "stale",
        ]

        content = response.content.decode()
        groups_by_key = {group["key"]: group for group in groups}
        assert groups_by_key["overdue"]["workspace_focus"] == "overdue"
        assert groups_by_key["overdue"]["display_items"] == groups_by_key["overdue"]["items"]
        assert groups_by_key["upcoming"]["workspace_focus"] == "due_soon"
        assert groups_by_key["upcoming"]["display_items"] == groups_by_key["upcoming"]["items"]
        assert groups_by_key["incomplete"]["workspace_focus"] == "needs_details"
        assert groups_by_key["incomplete"]["display_items"] == groups_by_key["incomplete"]["items"]
        assert "Overdue scarf" in content
        assert "Soon puzzle" in content
        assert "Missing date" in content
        assert "Someday telescope" not in content
        assert "Loose future idea" not in content
        assert "Later planned gift" not in content
        assert "Rejected gadget" not in content
        assert "Old plan" in content
        assert "Already done" not in content
        assert "Private plan" not in content
        assert "gift-plan-card gift-plan-card--due_soon" in content
        assert "gift-plan-card gift-plan-card--needs_details" in content
        assert "gift-plan-card-topline" in content
        assert "gift-plan-card-meta-row" in content
        assert "recipient-type-marker" in content
        assert "recipient-type-badge" not in content
        assert (
            "dashboard-action-list gift-plan-card-grid gift-plan-card-grid--paginated"
        ) in content
        assert 'data-dashboard-rows-per-page="1"' in content
        assert "?focus=due_soon" in content
        assert "?focus=needs_details" in content
        assert "dashboard-action-list--scrollable" not in content
        assert "dashboard-action-list--short-page" not in content
        assert "measureStablePageHeight" not in content
        assert "gift-plan-card-grid--paginated" in content
        assert "dashboard-action-item" not in content
        assert "data-dashboard-action-paginated" in content
        assert "data-dashboard-pagination" in content
        assert "?focus=overdue" in content
        assert 'id="dashboard-live"' in content
        assert "data-list-container" in content
        assert 'hx-trigger="refresh"' in content
        assert 'hx-select="#dashboard-live"' in content

    def test_dashboard_paginated_action_groups_render_all_items(self):
        today = timezone.localdate()
        planned = RelationStatus.PLANNED

        for index in range(5):
            RelationFactory(
                gift=GiftFactory(name=f"Overdue paginated item {index}"),
                status=planned,
                gift_date=today - timedelta(days=index + 1),
                shared_with=[self.user],
            )
            RelationFactory(
                gift=GiftFactory(name=f"Due soon paginated item {index}"),
                status=planned,
                gift_date=today + timedelta(days=index + 1),
                shared_with=[self.user],
            )
            RelationFactory(
                gift=GiftFactory(name=f"Needs details paginated item {index}"),
                event=None,
                status=planned,
                gift_date=None,
                shared_with=[self.user],
            )
            stale_plan = RelationFactory(
                gift=GiftFactory(name=f"Stale paginated item {index}"),
                status=planned,
                gift_date=today + timedelta(days=70),
                shared_with=[self.user],
            )
            stale_plan.__class__.objects.filter(pk=stale_plan.pk).update(
                creation_date=timezone.now() - timedelta(days=45)
            )

        response = self.client.get(reverse("gift_manager:home"))

        assert response.status_code == 200
        groups_by_key = {
            group["key"]: group for group in response.context["dashboard_attention_groups"]
        }
        assert len(groups_by_key["overdue"]["display_items"]) == 5
        assert len(groups_by_key["upcoming"]["display_items"]) == 5
        assert len(groups_by_key["incomplete"]["display_items"]) == 5
        assert len(groups_by_key["stale"]["display_items"]) == 5

        content = response.content.decode()
        assert "Overdue paginated item 4" in content
        assert "Due soon paginated item 4" in content
        assert "Needs details paginated item 4" in content
        assert "Stale paginated item 4" in content
        # Each group has the buttons that lead to the cards of its other pages
        assert content.count("data-dashboard-pagination hidden") == len(groups_by_key) == 4

    def test_dashboard_caps_rendered_paginated_cards_per_group(self):
        today = timezone.localdate()
        planned = RelationStatus.PLANNED

        for index in range(DASHBOARD_MAX_RENDERED_ACTIONS_PER_GROUP + 3):
            RelationFactory(
                gift=GiftFactory(name=f"Overdue capped item {index}"),
                status=planned,
                gift_date=today - timedelta(days=index + 1),
                shared_with=[self.user],
            )
            RelationFactory(
                gift=GiftFactory(name=f"Due soon capped item {index}"),
                status=planned,
                gift_date=today + timedelta(days=(index % 7) + 1),
                shared_with=[self.user],
            )
            RelationFactory(
                gift=GiftFactory(name=f"Needs details capped item {index}"),
                event=None,
                status=planned,
                gift_date=None,
                shared_with=[self.user],
            )

        response = self.client.get(reverse("gift_manager:home"))

        assert response.status_code == 200
        groups_by_key = {
            group["key"]: group for group in response.context["dashboard_attention_groups"]
        }
        for group_key in ("overdue", "upcoming", "incomplete"):
            assert len(groups_by_key[group_key]["items"]) == (
                DASHBOARD_MAX_RENDERED_ACTIONS_PER_GROUP + 3
            )
            assert (
                len(groups_by_key[group_key]["display_items"])
                == DASHBOARD_MAX_RENDERED_ACTIONS_PER_GROUP
            )

    def test_dashboard_cards_expose_editor_quick_actions(self):
        today = timezone.localdate()
        planned = RelationStatus.PLANNED
        event = EventFactory(shared_with=[self.user])
        overdue_relation = RelationFactory(
            gift=GiftFactory(name="Dashboard overdue action"),
            event=event,
            status=planned,
            gift_date=today - timedelta(days=1),
            shared_with=[self.user],
        )
        due_soon_relation = RelationFactory(
            gift=GiftFactory(name="Dashboard soon action"),
            event=event,
            status=planned,
            gift_date=today + timedelta(days=2),
            shared_with=[self.user],
        )
        later_upcoming_relation = RelationFactory(
            gift=GiftFactory(name="Dashboard later upcoming action"),
            event=event,
            status=planned,
            gift_date=today + timedelta(days=20),
            shared_with=[self.user],
        )
        missing_event_upcoming_relation = RelationFactory(
            gift=GiftFactory(name="Dashboard missing event upcoming action"),
            event=None,
            status=planned,
            gift_date=today + timedelta(days=20),
            shared_with=[self.user],
        )
        needs_details_relation = RelationFactory(
            gift=GiftFactory(name="Dashboard details action"),
            event=None,
            status=planned,
            gift_date=None,
            shared_with=[self.user],
        )
        stale_relation = RelationFactory(
            gift=GiftFactory(name="Dashboard stale action"),
            event=event,
            status=planned,
            gift_date=today + timedelta(days=60),
            shared_with=[self.user],
        )
        stale_relation.__class__.objects.filter(pk=stale_relation.pk).update(
            creation_date=timezone.now() - timedelta(days=45)
        )

        for relation in (
            overdue_relation,
            due_soon_relation,
            later_upcoming_relation,
            missing_event_upcoming_relation,
            needs_details_relation,
            stale_relation,
        ):
            create_or_update_permission(
                self.user,
                relation,
                permission_level=PermissionLevel.EDITOR,
            )

        response = self.client.get(reverse("gift_manager:home"))

        assert response.status_code == 200
        cards_by_gift_name = {
            card["relation"].gift.name: card
            for group in response.context["dashboard_attention_groups"]
            for card in group["items"]
        }
        assert [
            action["name"]
            for action in cards_by_gift_name["Dashboard overdue action"]["quick_actions"]
        ] == ["given", "purchased"]
        assert [
            action["name"]
            for action in cards_by_gift_name["Dashboard soon action"]["quick_actions"]
        ] == ["given", "purchased"]
        assert "Dashboard later upcoming action" not in cards_by_gift_name
        assert [
            action["name"]
            for action in cards_by_gift_name["Dashboard missing event upcoming action"][
                "quick_actions"
            ]
        ] == ["add_details"]
        assert (
            cards_by_gift_name["Dashboard missing event upcoming action"]["urgency_key"]
            == "needs_details"
        )
        assert (
            cards_by_gift_name["Dashboard missing event upcoming action"]["has_missing_event"]
            is True
        )
        assert (
            cards_by_gift_name["Dashboard missing event upcoming action"]["missing_event_label"]
            == "Missing event"
        )
        assert [
            action["name"]
            for action in cards_by_gift_name["Dashboard details action"]["quick_actions"]
        ] == ["add_details", "set_date"]
        assert [
            action["name"]
            for action in cards_by_gift_name["Dashboard stale action"]["quick_actions"]
        ] == ["purchased"]

        content = response.content.decode()
        assert 'data-action="quick-given"' in content
        assert 'data-action="quick-purchased"' in content
        assert "Dashboard missing event upcoming action" in content
        assert "gift-plan-missing-data-badge" in content
        assert "Missing event" in content
        assert "gift-plan-date-action-button" in content
        assert "data-gift-plan-date-picker-button" in content
        assert "gift-plan-quick-actions.js" in content
        assert 'type="date"' not in content
        assert "gift-plan-date-action-input" not in content
        assert "form-control form-control-sm gift-plan-date-action-input" not in content

    def test_dashboard_leaves_out_gifts_without_a_plan(self):
        today = timezone.localdate()
        idea = RelationStatus.IDEA
        GiftFactory(name="Loose puzzle", shared_with=[self.user])
        assigned_gift = GiftFactory(name="Assigned candle", shared_with=[self.user])
        event = EventFactory(
            name="Birthday",
            schedule_type=Event.ScheduleType.RECURRING,
            date=today + timedelta(days=5),
            recurrence="yearly",
            shared_with=[self.user],
        )
        person = PersonFactory(
            first_name="Ada",
            family_name="Lovelace",
            shared_with=[self.user],
        )
        RelationFactory(
            person=person,
            gift=assigned_gift,
            event=event,
            status=idea,
            gift_date=today + timedelta(days=4),
            shared_with=[self.user],
        )

        response = self.client.get(reverse("gift_manager:home"))

        assert response.status_code == 200
        assert "upcoming_occasion_recipients" not in response.context
        assert "unassigned_gifts" not in response.context

        content = response.content.decode()
        assert "dashboard-support-grid" not in content
        assert "Gift ideas without a plan" not in content
        assert "Upcoming occasions" not in content
        assert "Loose puzzle" not in content
        assert "Assigned candle" in content
        assert "Ada Lovelace" in content
        assert "Birthday" in content

    def test_empty_dashboard_offers_to_create_a_plan(self):
        hide_getting_started(self.user)
        response = self.client.get(reverse("gift_manager:home"))

        assert response.status_code == 200
        assert "status_counts" not in response.context
        content = response.content.decode()
        assert "No gift plans need attention." in content
        # In the page header and in the empty state
        assert (
            len(re.findall(r'class="btn btn-primary"[^>]*>[^>]*></i>New gift plan', content)) == 2
        )
        assert "status-list" not in content
        assert "status-pill" not in content


@pytest.mark.django_db
class TestGlobalSearchView:
    """Tests for global_search view.

    Note: These tests may fail with 404 errors if the gift_manager URLs are wrapped
    in i18n_patterns without proper language prefix handling in tests. If tests fail,
    ensure the test client is properly configured to handle internationalized URLs.
    """

    @pytest.fixture(autouse=True)
    def setup_user(self, user):
        """Create a test user and authenticate the client."""
        self.user = user
        self.client = Client()
        self.client.force_login(self.user)

    def test_search_finds_gifts(self):
        """Test that search finds gifts by name."""
        # Arrange
        gift = GiftFactory(name="Awesome Book", shared_with=[self.user])
        url = reverse("gift_manager:global_search")

        # Act
        response = self.client.get(url, {"q": "book"})

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert len(data["results"]) > 0

        gift_results = [r for r in data["results"] if r["type"] == "gift"]
        assert len(gift_results) == 1
        assert gift_results[0]["title"] == "Awesome Book"
        assert gift_results[0]["icon"] == "fa-gift"
        assert f"/gifts/{gift.gift_id}/" in gift_results[0]["url"]

    def test_search_finds_gifts_by_comment(self):
        """Test that search finds gifts by comment."""
        # Arrange
        GiftFactory(
            name="Generic Gift", comment="This is a special vintage item", shared_with=[self.user]
        )
        url = reverse("gift_manager:global_search")

        # Act
        response = self.client.get(url, {"q": "vintage"})

        # Assert
        assert response.status_code == 200
        data = response.json()

        gift_results = [r for r in data["results"] if r["type"] == "gift"]
        assert len(gift_results) == 1
        assert gift_results[0]["title"] == "Generic Gift"

    def test_search_finds_persons(self):
        """Test that search finds persons by first name."""
        # Arrange
        person = PersonFactory(first_name="John", family_name="Doe", shared_with=[self.user])
        url = reverse("gift_manager:global_search")

        # Act
        response = self.client.get(url, {"q": "john"})

        # Assert
        assert response.status_code == 200
        data = response.json()

        person_results = [
            r for r in data["results"] if r["type"] == "recipient" and r["subtitle"] == "Person"
        ]
        assert len(person_results) == 1
        assert person_results[0]["icon"] == "fa-user"
        assert f"/persons/{person.person_id}/" in person_results[0]["url"]

    def test_search_finds_persons_by_family_name(self):
        """Test that search finds persons by family name."""
        # Arrange
        PersonFactory(first_name="Jane", family_name="Smith", shared_with=[self.user])
        url = reverse("gift_manager:global_search")

        # Act
        response = self.client.get(url, {"q": "smith"})

        # Assert
        assert response.status_code == 200
        data = response.json()

        person_results = [
            r for r in data["results"] if r["type"] == "recipient" and r["subtitle"] == "Person"
        ]
        assert len(person_results) == 1

    def test_search_finds_person_groups(self):
        """Test that search finds person groups by name."""
        # Arrange
        group = PersonGroupFactory(name="Family Friends", shared_with=[self.user])
        url = reverse("gift_manager:global_search")

        # Act
        response = self.client.get(url, {"q": "family"})

        # Assert
        assert response.status_code == 200
        data = response.json()

        group_results = [
            r for r in data["results"] if r["type"] == "recipient" and r["subtitle"] == "Group"
        ]
        assert len(group_results) == 1
        assert group_results[0]["title"] == "Family Friends"
        assert group_results[0]["icon"] == "fa-layer-group"
        assert f"/person_groups/{group.group_id}/" in group_results[0]["url"]

    def test_search_finds_events(self):
        """Test that search finds events by name."""
        # Arrange
        event = EventFactory(name="Birthday Party", shared_with=[self.user])
        url = reverse("gift_manager:global_search")

        # Act
        response = self.client.get(url, {"q": "birthday"})

        # Assert
        assert response.status_code == 200
        data = response.json()

        # The global Birthday event also matches "birthday" and is visible to every user
        event_results = [
            r for r in data["results"] if r["type"] == "event" and r["title"] == "Birthday Party"
        ]
        assert len(event_results) == 1
        assert event_results[0]["title"] == "Birthday Party"
        assert event_results[0]["icon"] == "fa-calendar-alt"
        assert f"/events/{event.event_id}/" in event_results[0]["url"]

    def test_search_finds_tags(self):
        """Test that search finds tags by name."""
        # Arrange
        # Note: Tags don't use shared_with pattern in the current implementation
        # They're created and queried directly
        tag = GiftTagFactory(name="Electronics")
        GiftTagPermission.objects.create(
            user=self.user, gift_tag=tag, permission_type=PermissionLevel.OWNER
        )
        url = reverse("gift_manager:global_search")

        # Act
        response = self.client.get(url, {"q": "electronics"})

        # Assert
        assert response.status_code == 200
        data = response.json()

        tag_results = [r for r in data["results"] if r["type"] == "tag"]
        assert len(tag_results) == 1
        assert tag_results[0]["title"] == "Electronics"
        assert tag_results[0]["icon"] == "fa-tag"
        assert f"/gift-tag/{tag.tag_id}/" in tag_results[0]["url"]

    def test_search_case_insensitive(self):
        """Test that search is case-insensitive."""
        # Arrange
        GiftFactory(name="Awesome Book", shared_with=[self.user])
        url = reverse("gift_manager:global_search")

        # Act
        response = self.client.get(url, {"q": "AWESOME"})

        # Assert
        assert response.status_code == 200
        data = response.json()

        gift_results = [r for r in data["results"] if r["type"] == "gift"]
        assert len(gift_results) == 1

    def test_search_respects_permissions(self):
        """Test that search only returns accessible items."""
        # Arrange
        # Create another user and their gift
        other_user = User.objects.create_user(
            username="otheruser", email="other@example.com", password="testpass123"
        )
        GiftFactory(name="Private Gift", shared_with=[other_user])

        # Create a gift accessible to current user
        GiftFactory(name="My Gift", shared_with=[self.user])

        url = reverse("gift_manager:global_search")

        # Act
        response = self.client.get(url, {"q": "gift"})

        # Assert
        assert response.status_code == 200
        data = response.json()

        gift_results = [r for r in data["results"] if r["type"] == "gift"]
        # Should only find "My Gift", not "Private Gift"
        assert len(gift_results) == 1
        assert gift_results[0]["title"] == "My Gift"

    def test_search_limits_results_per_category(self):
        """Test that search limits results to max_per_category."""
        # Arrange
        # Create 7 gifts with "test" in the name
        for i in range(7):
            GiftFactory(name=f"Test Gift {i}", shared_with=[self.user])

        url = reverse("gift_manager:global_search")

        # Act
        response = self.client.get(url, {"q": "test"})

        # Assert
        assert response.status_code == 200
        data = response.json()

        gift_results = [r for r in data["results"] if r["type"] == "gift"]
        # Should be limited to 5 per category
        assert len(gift_results) == 5

    def _search_comment(self, query, result_type):
        response = self.client.get(reverse("gift_manager:global_search"), {"q": query})
        [result] = [r for r in response.json()["results"] if r["type"] == result_type]
        return result["comment"]

    @pytest.mark.parametrize(
        ("comment", "expected"),
        [
            (None, ""),
            ("Ask for\n gift wrapping", "Ask for gift wrapping"),
            ("Ask for a large box. " * 10, "Ask for a large box. " * 4 + "Ask for a large…"),
            (
                "He wears a lot of grey, so take the dark blue scarf",
                "…so take the dark blue scarf",
            ),
            ("aaaa bbbb cccc dddd eeee ffff blue", "…cccc dddd eeee ffff blue"),
            ("x" * 60 + "blue scarf", "…" + "x" * 20 + "blue scarf"),
        ],
    )
    def test_search_shows_the_part_of_a_gift_comment_that_matches(self, comment, expected):
        """The comment is always shown: around the match, or else from its start."""
        # Arrange
        GiftFactory(name="Present in blue", comment=comment, shared_with=[self.user])

        # Act / Assert
        assert self._search_comment("BLUE", "gift") == expected

    def test_search_shows_the_comment_that_matches_a_gift_plan(self):
        """A plan shows the comment that matches, or else its own comment."""
        # Arrange
        plan = RelationFactory(
            gift=GiftFactory(name="Telescope", comment="Needs a tripod"),
            comment="Hidden in the attic",
            shared_with=[self.user],
        )
        for text in ("I can pay half", "Found a discount", "Maybe at half  price"):
            RelationComment.objects.create(relation=plan, text=text)

        for query, expected in (
            ("telescope", "Hidden in the attic"),
            ("attic", "Hidden in the attic"),
            ("tripod", "Needs a tripod"),
            ("discount", "Found a discount"),
            ("half  price", "Maybe at half price"),
        ):
            # Act / Assert
            assert self._search_comment(query, "gift_plan") == expected, query

    def test_search_shows_the_gift_comment_of_a_plan_without_comment(self):
        """The comment of the gift stands in for the missing comment of the plan."""
        # Arrange
        RelationFactory(
            gift=GiftFactory(name="Telescope", comment="Needs a tripod"),
            comment="",
            shared_with=[self.user],
        )

        # Act / Assert
        assert self._search_comment("telescope", "gift_plan") == "Needs a tripod"

    def test_recent_items_are_returned_in_their_current_version(self):
        """Recent gifts and plans come back up to date, without the ones that are not shared."""
        # Arrange
        gift = GiftFactory(name="Telescope", comment="Needs a tripod", shared_with=[self.user])
        plan = RelationFactory(
            gift=gift,
            person=PersonFactory(first_name="Ada", family_name="Lovelace"),
            comment="Hidden in the attic",
            event=None,
            shared_with=[self.user],
        )
        private = RelationFactory(comment="Private")
        ids = [gift.gift_id, plan.relation_id, private.relation_id, private.gift.gift_id]

        # Act
        response = self.client.get(reverse("gift_manager:recent_search_items"), {"id": ids})

        # Assert
        assert [
            (r["type"], r["title"], r["subtitle"], r["comment"], r["url"])
            for r in response.json()["results"]
        ] == [
            (
                "gift_plan",
                "Telescope",
                "Ada Lovelace",
                "Hidden in the attic",
                plan.get_absolute_url(),
            ),
            ("gift", "Telescope", "", "Needs a tripod", gift.get_absolute_url()),
        ]

    def test_recent_items_reject_an_invalid_id(self):
        """A malformed id is a bad request, not a server error."""
        response = self.client.get(reverse("gift_manager:recent_search_items"), {"id": "x"})

        assert response.status_code == 400

    def test_search_returns_multiple_types(self):
        """Test that search can return results from multiple types."""
        # Arrange
        GiftFactory(name="Party Supplies", shared_with=[self.user])
        EventFactory(name="Birthday Party", shared_with=[self.user])
        PersonFactory(first_name="Party", family_name="Planner", shared_with=[self.user])

        url = reverse("gift_manager:global_search")

        # Act
        response = self.client.get(url, {"q": "party"})

        # Assert
        assert response.status_code == 200
        data = response.json()

        # Should have results from multiple types
        types_found = {r["type"] for r in data["results"]}
        assert "gift" in types_found
        assert "event" in types_found
        assert "recipient" in types_found

    def test_search_finds_gift_plans_by_gift_recipient_and_event(self):
        """Gift plans match on their gift, recipient and event names."""
        # Arrange
        plan = RelationFactory(
            gift=GiftFactory(name="Telescope"),
            person=PersonFactory(first_name="Ada", family_name="Lovelace"),
            event=EventFactory(name="Solstice"),
            shared_with=[self.user],
        )
        url = reverse("gift_manager:global_search")

        for query in ("telescope", "lovelace", "solstice"):
            # Act
            response = self.client.get(url, {"q": query})

            # Assert
            plan_results = [r for r in response.json()["results"] if r["type"] == "gift_plan"]
            assert len(plan_results) == 1, query
            assert plan_results[0]["title"] == "Telescope"
            assert plan_results[0]["subtitle"] == "Ada Lovelace · Solstice"
            assert plan_results[0]["icon"] == "fa-hand-holding-heart"
            assert plan_results[0]["url"] == reverse(
                "gift_manager:relation_detail", kwargs={"pk": plan.relation_id}
            )

    def test_search_finds_gift_plans_by_group_name(self):
        """Group-recipient gift plans match on the group name."""
        # Arrange
        GroupRelationFactory(
            gift=GiftFactory(name="Board game"),
            group=PersonGroupFactory(name="Cousins"),
            shared_with=[self.user],
        )

        # Act
        response = self.client.get(reverse("gift_manager:global_search"), {"q": "cousins"})

        # Assert
        plan_results = [r for r in response.json()["results"] if r["type"] == "gift_plan"]
        assert [r["title"] for r in plan_results] == ["Board game"]

    def _gift_plan_titles(self, query):
        response = self.client.get(reverse("gift_manager:global_search"), {"q": query})
        return [r["title"] for r in response.json()["results"] if r["type"] == "gift_plan"]

    def test_search_finds_gift_plans_by_comments(self):
        """Gift plans match on every comment shown on their page, and are listed once."""
        # Arrange
        plan = RelationFactory(
            gift=GiftFactory(name="Telescope", comment="Needs a tripod"),
            comment="Hidden in the attic",
            shared_with=[self.user],
        )
        for text in ("Found a discount", "Another discount"):
            RelationComment.objects.create(relation=plan, text=text)

        for query in ("TRIPOD", "attic", "discount"):
            # Act / Assert
            assert self._gift_plan_titles(query) == ["Telescope"], query

    def test_search_excludes_comments_of_inaccessible_gift_plans(self):
        """A comment never reveals a plan that is not shared with the user."""
        # Arrange
        gift = GiftFactory(name="Telescope", comment="Needs a tripod")
        for index, shared_with in enumerate(([self.user], [])):
            plan = RelationFactory(
                gift=gift, comment=f"Attic number {index}", shared_with=shared_with
            )
            RelationComment.objects.create(relation=plan, text=f"Discount number {index}")

        # Act / Assert
        assert self._gift_plan_titles("tripod") == ["Telescope"]
        for query in ("Attic number", "Discount number"):
            assert self._gift_plan_titles(f"{query} 0") == ["Telescope"]
            assert self._gift_plan_titles(f"{query} 1") == []

    def test_search_excludes_inaccessible_gift_plans(self):
        """Gift plans the user cannot access are never returned."""
        # Arrange
        RelationFactory(gift=GiftFactory(name="Secret telescope"))

        # Act
        response = self.client.get(reverse("gift_manager:global_search"), {"q": "telescope"})

        # Assert
        assert [r for r in response.json()["results"] if r["type"] == "gift_plan"] == []

    def test_search_gift_plan_titles_are_returned_unescaped_for_client_side_escaping(self):
        """Markup in a gift name is returned as plain JSON data (the client escapes it)."""
        # Arrange
        RelationFactory(
            gift=GiftFactory(name="<img src=x onerror=alert(1)>"), shared_with=[self.user]
        )

        # Act
        response = self.client.get(reverse("gift_manager:global_search"), {"q": "onerror"})

        # Assert
        assert response["Content-Type"].startswith("application/json")
        titles = [r["title"] for r in response.json()["results"] if r["type"] == "gift_plan"]
        assert titles == ["<img src=x onerror=alert(1)>"]

    def test_search_limits_gift_plans_per_category(self):
        """Gift plan results are capped like the other categories."""
        # Arrange
        for index in range(7):
            RelationFactory(gift=GiftFactory(name=f"Kite {index}"), shared_with=[self.user])

        # Act
        response = self.client.get(reverse("gift_manager:global_search"), {"q": "kite"})

        # Assert
        assert len([r for r in response.json()["results"] if r["type"] == "gift_plan"]) == 5


@pytest.mark.django_db
class TestCreateFormPrefill:
    """Create forms can be prefilled from the command palette's create actions."""

    @pytest.fixture(autouse=True)
    def setup_user(self, client, user):
        self.client = client
        client.force_login(user)

    @pytest.mark.parametrize(
        ("url_name", "field"),
        [
            ("gift_manager:gift_create", "name"),
            ("gift_manager:event_create", "name"),
            ("gift_manager:person_create", "first_name"),
        ],
    )
    def test_name_query_parameter_prefills_form(self, url_name, field):
        response = self.client.get(reverse(url_name), {"name": "Prefilled value"})

        assert response.status_code == 200
        assert response.context["form"].initial[field] == "Prefilled value"

    @pytest.mark.parametrize(
        ("url_name", "input_name"),
        [
            ("gift_manager:gift_create", "name"),
            ("gift_manager:event_create", "name"),
            ("gift_manager:person_create", "first_name"),
        ],
    )
    def test_prefilled_value_is_rendered_in_htmx_partial(self, url_name, input_name):
        response = self.client.get(
            reverse(url_name), {"name": 'Quote " <b>'}, HTTP_HX_REQUEST="true"
        )

        content = response.content.decode()
        assert response.status_code == 200
        assert f'name="{input_name}"' in content
        assert "Quote &quot; &lt;b&gt;" in content
        assert "<b>" not in content

    @pytest.mark.parametrize(
        "url_name",
        ["gift_manager:gift_create", "gift_manager:event_create", "gift_manager:person_create"],
    )
    def test_blank_name_does_not_prefill(self, url_name):
        response = self.client.get(reverse(url_name), {"name": "   "})

        assert response.status_code == 200
        assert "name" not in response.context["form"].initial
        assert "first_name" not in response.context["form"].initial


@pytest.mark.django_db
class TestDashboardEmptyState:
    """The dashboard's "all caught up" state and unused-data cleanup."""

    @pytest.fixture(autouse=True)
    def setup_user(self, client, user):
        self.client = client
        self.user = user
        client.force_login(user)
        hide_getting_started(user)

    @staticmethod
    def _new_plan_button_count(content):
        return len(re.findall(r'class="btn btn-primary"[^>]*>[^>]*></i>New gift plan', content))

    def test_empty_state_without_upcoming_item_guides_to_create(self):
        response = self.client.get(reverse("gift_manager:home"))

        assert response.context["dashboard_attention_groups"] == []
        assert response.context["dashboard_reaction_group"] is None
        assert response.context["next_upcoming_item"] is None
        # In the page header and in the empty state
        assert self._new_plan_button_count(response.content.decode()) == 2

    def test_empty_state_shows_next_gift_plan(self):
        today = timezone.localdate()
        plan = RelationFactory(
            gift=GiftFactory(name="Far plan"),
            status=RelationStatus.PLANNED,
            gift_date=today + timedelta(days=90),
            shared_with=[self.user],
        )
        RelationFactory(
            gift=GiftFactory(name="Farther plan"),
            status=RelationStatus.PLANNED,
            gift_date=today + timedelta(days=120),
            shared_with=[self.user],
        )

        response = self.client.get(reverse("gift_manager:home"))

        item = response.context["next_upcoming_item"]
        assert item["kind"] == "gift_plan"
        assert item["days_until"] == 90
        assert item["url"] == reverse(
            "gift_manager:relation_detail", kwargs={"pk": plan.relation_id}
        )
        assert "Far plan" in response.content.decode()

    def test_empty_state_prefers_sooner_event(self):
        today = timezone.localdate()
        RelationFactory(
            gift=GiftFactory(name="Far plan"),
            status=RelationStatus.PLANNED,
            gift_date=today + timedelta(days=90),
            shared_with=[self.user],
        )
        event = EventFactory(
            name="Garden party",
            schedule_type=Event.ScheduleType.ONE_TIME,
            date=today + timedelta(days=45),
            shared_with=[self.user],
        )

        response = self.client.get(reverse("gift_manager:home"))

        item = response.context["next_upcoming_item"]
        assert item["kind"] == "event"
        assert item["url"] == reverse("gift_manager:event_detail", kwargs={"pk": event.event_id})

    def test_next_upcoming_item_not_computed_when_actions_exist(self):
        RelationFactory(
            status=RelationStatus.PLANNED,
            gift_date=timezone.localdate() - timedelta(days=1),
            shared_with=[self.user],
        )

        response = self.client.get(reverse("gift_manager:home"))

        assert response.context["dashboard_attention_groups"]
        assert "next_upcoming_item" not in response.context

    def test_home_does_not_load_unused_recent_lists(self):
        GiftFactory(shared_with=[self.user])
        PersonFactory(shared_with=[self.user])

        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse("gift_manager:home"))

        assert "recent_gifts" not in response.context
        assert "recent_persons" not in response.context
        assert not [q for q in queries if "LIMIT 5" in q["sql"] and "gift_manager_gift" in q["sql"]]

    def test_empty_state_keeps_create_button_with_upcoming_item(self):
        EventFactory(
            name="Garden party",
            schedule_type=Event.ScheduleType.ONE_TIME,
            date=timezone.localdate() + timedelta(days=45),
            shared_with=[self.user],
        )

        content = self.client.get(reverse("gift_manager:home")).content.decode()

        assert "Coming up next:" in content
        assert self._new_plan_button_count(content) == 2

    @pytest.mark.parametrize(
        ("offset_days", "label"), [(0, "Today"), (1, "Tomorrow"), (3, "In 3 days")]
    )
    def test_empty_state_relative_day_label(self, offset_days, label):
        EventFactory(
            name="Soon event",
            schedule_type=Event.ScheduleType.ONE_TIME,
            date=timezone.localdate() + timedelta(days=offset_days),
            shared_with=[self.user],
        )

        response = self.client.get(reverse("gift_manager:home"))

        assert response.context["next_upcoming_item"]["days_until"] == offset_days
        assert f"({label})" in response.content.decode()

    def test_empty_state_uses_next_occurrence_of_recurring_event(self):
        today = timezone.localdate()
        event = EventFactory(
            name="Anniversary",
            schedule_type=Event.ScheduleType.RECURRING,
            recurrence="yearly",
            date=today - timedelta(days=400),
            shared_with=[self.user],
        )
        expected = event.next_occurrence(today)
        assert expected > today

        item = self.client.get(reverse("gift_manager:home")).context["next_upcoming_item"]

        assert item["kind"] == "event"
        assert item["date"] == expected
        assert item["days_until"] == (expected - today).days

    def test_empty_state_ignores_terminal_status_plans(self):
        RelationFactory(
            gift=GiftFactory(name="Already given"),
            status=RelationStatus.GIVEN,
            gift_date=timezone.localdate() + timedelta(days=90),
            shared_with=[self.user],
        )

        response = self.client.get(reverse("gift_manager:home"))

        assert response.context["dashboard_attention_groups"] == []
        assert response.context["dashboard_reaction_group"] is None
        assert response.context["next_upcoming_item"] is None

    def test_empty_state_ignores_inaccessible_plans_and_events(self):
        today = timezone.localdate()
        RelationFactory(
            gift=GiftFactory(name="Private plan"),
            status=RelationStatus.PLANNED,
            gift_date=today + timedelta(days=90),
        )
        EventFactory(
            name="Private event",
            schedule_type=Event.ScheduleType.ONE_TIME,
            date=today + timedelta(days=40),
        )

        response = self.client.get(reverse("gift_manager:home"))

        assert response.context["next_upcoming_item"] is None
        assert "Private" not in response.content.decode()
