import json
import uuid
from datetime import timedelta

import pytest
from django.conf import settings
from django.test import Client
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from gift_manager.permissions import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import RelationFactory


@pytest.mark.django_db
class TestUpdateRelationStatus:
    """Tests for update_relation_status view."""

    @pytest.fixture(autouse=True)
    def setup(self, user, person_relation):
        """Setup test fixtures."""
        self.user = user
        self.client = Client()
        self.client.force_login(user)

        # Create a test status
        self.new_status = RelationStatus.GIVEN

        # Create a test relation
        self.relation = person_relation
        create_or_update_permission(user, self.relation, permission_level=PermissionLevel.OWNER)

    @override_settings(USE_I18N=False)
    def test_update_relation_status_success(self):
        """Test updating a relation status successfully via HTMX."""
        url = reverse("gift_manager:relation_status_update")
        data = {
            "relation_id": self.relation.relation_id,
            "new_status": self.new_status,
        }

        # Act
        response = self.client.post(url, data)

        # Assert
        assert response.status_code == 200
        # The response is HTML (HTMX partial), not JSON
        content = response.content.decode("utf-8")
        assert "status-form-" in content
        assert "gift-plan-status-form" in content
        assert "gift-plan-status-select gift-plan-status--given" in content
        assert f'value="{self.new_status}"' in content
        assert f'data-current-value="{self.new_status}"' in content
        assert "selected" in content

        # Check database
        self.relation.refresh_from_db()
        assert self.relation.status == self.new_status

    @override_settings(USE_I18N=False)
    def test_update_relation_status_not_found(self):
        """Test updating a non-existent relation status."""
        import json

        url = reverse("gift_manager:relation_status_update")
        fake_uuid = str(uuid.uuid4())
        data = {
            "relation_id": fake_uuid,
            "new_status": self.new_status,
        }

        # Act
        response = self.client.post(url, data)

        # Assert
        assert response.status_code == 404
        response_data = json.loads(response.content)
        assert "error" in response_data

    @pytest.mark.parametrize("new_status", ["", "not-a-status", "99"])
    def test_update_relation_status_rejects_an_unknown_status(self, new_status):
        response = self.client.post(
            reverse("gift_manager:relation_status_update"),
            {"relation_id": self.relation.relation_id, "new_status": new_status},
        )

        assert response.status_code == 400
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.IDEA

    @override_settings(USE_I18N=False)
    def test_update_relation_status_requires_edit_permission(self):
        """Viewers can see a gift plan but cannot update its status."""
        create_or_update_permission(
            self.user,
            self.relation,
            permission_level=PermissionLevel.VIEWER,
        )

        response = self.client.post(
            reverse("gift_manager:relation_status_update"),
            {
                "relation_id": self.relation.relation_id,
                "new_status": self.new_status,
            },
        )

        assert response.status_code == 403
        self.relation.refresh_from_db()
        assert self.relation.status != self.new_status


@pytest.mark.django_db
class TestRelationQuickAction:
    """Tests for gift-plan card quick actions."""

    @pytest.fixture(autouse=True)
    def setup(self, user, person_relation, event_factory):
        self.user = user
        self.client = Client()
        self.client.force_login(user)
        self.relation = person_relation
        self.relation.event = event_factory(schedule_type="unscheduled", date=None, recurrence=None)
        self.relation.gift_date = timezone.localdate() + timedelta(days=2)
        self.relation.status = RelationStatus.PLANNED
        self.relation.save()

        create_or_update_permission(
            user,
            self.relation,
            permission_level=PermissionLevel.EDITOR,
        )

    def make_relation_idea(self):
        idea_status = RelationStatus.IDEA
        self.relation.status = idea_status
        self.relation.event = None
        self.relation.gift_date = None
        self.relation.save(update_fields=["status", "event", "gift_date"])

    @override_settings(USE_I18N=False)
    @pytest.mark.parametrize("due_in_days", [-1, 2], ids=["overdue", "due_soon"])
    @pytest.mark.parametrize("action", ["given", "purchased"])
    def test_status_quick_action_updates_relation_and_refreshes_cards(self, due_in_days, action):
        self.relation.gift_date = timezone.localdate() + timedelta(days=due_in_days)
        self.relation.save(update_fields=["gift_date"])
        url = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.relation.relation_id}
        )
        response = self.client.post(
            url,
            {"action": action},
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 200
        assert response["HX-Reswap"] == "none"
        triggers = json.loads(response["HX-Trigger"])
        assert "list:update" in triggers
        assert triggers["showNotification"]["type"] == "success"

        self.relation.refresh_from_db()
        assert RelationStatus(self.relation.status).slug == action

    @override_settings(USE_I18N=False)
    def test_set_date_quick_action_updates_gift_date(self):
        self.relation.gift_date = None
        self.relation.save(update_fields=["gift_date"])

        url = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.relation.relation_id}
        )
        response = self.client.post(
            url,
            {"action": "set_date", "gift_date": "2026-08-15"},
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 200
        assert "list:update" in json.loads(response["HX-Trigger"])

        self.relation.refresh_from_db()
        assert self.relation.gift_date.isoformat() == "2026-08-15"

    @override_settings(USE_I18N=False)
    def test_plan_quick_action_sets_status_event_and_gift_date(self, event_factory):
        self.make_relation_idea()
        event = event_factory(shared_with=[self.user])

        url = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.relation.relation_id}
        )
        response = self.client.post(
            url,
            {
                "action": "plan",
                "event": str(event.event_id),
                "gift_date": "2026-08-15",
            },
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 200
        assert "list:update" in json.loads(response["HX-Trigger"])

        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.PLANNED
        assert self.relation.event == event
        assert self.relation.gift_date.isoformat() == "2026-08-15"

    def test_plan_quick_action_rejects_inaccessible_event(self, event_factory):
        self.make_relation_idea()
        private_event = event_factory()

        url = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.relation.relation_id}
        )
        response = self.client.post(
            url,
            {
                "action": "plan",
                "event": str(private_event.event_id),
                "gift_date": "2026-08-15",
            },
        )

        assert response.status_code == 400
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.IDEA
        assert self.relation.event is None
        assert self.relation.gift_date is None

    def test_plan_quick_action_rejects_missing_gift_date(self, event_factory):
        self.make_relation_idea()
        event = event_factory(shared_with=[self.user])

        url = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.relation.relation_id}
        )
        response = self.client.post(
            url,
            {
                "action": "plan",
                "event": str(event.event_id),
                "gift_date": "",
            },
        )

        assert response.status_code == 400
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.IDEA
        assert self.relation.event is None
        assert self.relation.gift_date is None

    def test_plan_quick_action_requires_edit_permission(self, event_factory):
        self.make_relation_idea()
        event = event_factory(shared_with=[self.user])
        create_or_update_permission(
            self.user,
            self.relation,
            permission_level=PermissionLevel.VIEWER,
        )

        url = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.relation.relation_id}
        )
        response = self.client.post(
            url,
            {
                "action": "plan",
                "event": str(event.event_id),
                "gift_date": "2026-08-15",
            },
        )

        assert response.status_code == 403
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.IDEA

    def test_plan_quick_action_rejects_non_idea_relation(self, event_factory):
        self.relation.gift_date = None
        self.relation.event = None
        self.relation.save(update_fields=["gift_date", "event"])
        event = event_factory(shared_with=[self.user])

        url = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.relation.relation_id}
        )
        response = self.client.post(
            url,
            {
                "action": "plan",
                "event": str(event.event_id),
                "gift_date": "2026-08-15",
            },
        )

        assert response.status_code == 400
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.PLANNED
        assert self.relation.event is None
        assert self.relation.gift_date is None

    def test_set_date_quick_action_requires_csrf_token_in_middleware_flow(self):
        self.relation.gift_date = None
        self.relation.save(update_fields=["gift_date"])

        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        url = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.relation.relation_id}
        )

        response = csrf_client.post(
            url,
            {"action": "set_date", "gift_date": "2026-08-15"},
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 403
        self.relation.refresh_from_db()
        assert self.relation.gift_date is None

        csrf_client.cookies[settings.CSRF_COOKIE_NAME] = "a" * 32
        response = csrf_client.post(
            url,
            {"action": "set_date", "gift_date": "2026-08-15"},
            HTTP_HX_REQUEST="true",
            HTTP_X_CSRFTOKEN="a" * 32,
        )

        assert response.status_code == 200
        self.relation.refresh_from_db()
        assert self.relation.gift_date.isoformat() == "2026-08-15"

    def test_quick_action_rejects_unavailable_action(self):
        self.relation.gift_date = None
        self.relation.save(update_fields=["gift_date"])

        url = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.relation.relation_id}
        )
        response = self.client.post(
            url,
            {"action": "purchased"},
        )

        assert response.status_code == 400
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.PLANNED

    def test_quick_action_requires_edit_permission(self):
        create_or_update_permission(
            self.user,
            self.relation,
            permission_level=PermissionLevel.VIEWER,
        )

        url = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.relation.relation_id}
        )
        response = self.client.post(
            url,
            {"action": "given"},
        )

        assert response.status_code == 403
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.PLANNED

    @pytest.mark.parametrize("gift_date", ["not-a-date", "9999-12-31", ""])
    @pytest.mark.parametrize("action", ["set_date", "plan"])
    def test_quick_action_rejects_invalid_date(self, event_factory, action, gift_date):
        event = event_factory(recurrence="yearly", shared_with=[self.user])
        if action == "plan":
            self.make_relation_idea()
        self.relation.gift_date = None
        self.relation.save(update_fields=["gift_date"])

        url = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.relation.relation_id}
        )
        response = self.client.post(
            url,
            {"action": action, "event": str(event.event_id), "gift_date": gift_date},
        )

        assert response.status_code == 400
        self.relation.refresh_from_db()
        assert self.relation.gift_date is None


@pytest.mark.django_db
class TestRelationQuickActionUndo:
    """Tests for undoing gift-plan card quick actions."""

    @pytest.fixture(autouse=True)
    def setup(self, user, person_relation, event_factory):
        self.user = user
        self.client = Client()
        self.client.force_login(user)
        self.relation = person_relation
        self.relation.event = event_factory(schedule_type="unscheduled", date=None, recurrence=None)
        self.relation.gift_date = timezone.localdate() + timedelta(days=2)
        self.relation.status = RelationStatus.PLANNED
        self.relation.save()
        # Backdate so a restore that stamps "now" would be detected
        self.original_changed_at = timezone.now() - timedelta(days=3)
        type(self.relation).objects.filter(pk=self.relation.pk).update(
            status_changed_at=self.original_changed_at
        )
        create_or_update_permission(user, self.relation, permission_level=PermissionLevel.EDITOR)
        self.action_url = reverse(
            "gift_manager:relation_quick_action", kwargs={"pk": self.relation.relation_id}
        )
        self.undo_url = reverse(
            "gift_manager:relation_quick_action_undo", kwargs={"pk": self.relation.relation_id}
        )

    def do_action(self, **data):
        response = self.client.post(self.action_url, data, HTTP_HX_REQUEST="true")
        assert response.status_code == 200
        return json.loads(response["HX-Trigger"])["showNotification"]["undo"]

    def undo(self, undo):
        return self.client.post(self.undo_url, {"token": undo["token"]}, HTTP_HX_REQUEST="true")

    @override_settings(USE_I18N=False)
    def test_status_action_response_carries_undo(self):
        undo = self.do_action(action="given")

        assert undo["url"] == self.undo_url
        assert undo["token"]
        assert undo["label"] == "Undo"

    @override_settings(USE_I18N=False)
    def test_plan_action_has_no_undo(self, event_factory):
        idea = RelationStatus.IDEA
        self.relation.status = idea
        self.relation.event = None
        self.relation.gift_date = None
        self.relation.save(update_fields=["status", "event", "gift_date"])
        event = event_factory(shared_with=[self.user])

        response = self.client.post(
            self.action_url,
            {"action": "plan", "event": str(event.event_id), "gift_date": "2026-08-15"},
            HTTP_HX_REQUEST="true",
        )

        assert "undo" not in json.loads(response["HX-Trigger"])["showNotification"]

    @override_settings(USE_I18N=False)
    def test_undo_restores_status_and_dates(self):
        planned_day = self.relation.gift_date
        undo = self.do_action(action="given")
        self.relation.refresh_from_db()
        assert self.relation.gift_date == timezone.localdate()
        assert self.relation.status_changed_at > self.original_changed_at

        response = self.undo(undo)

        assert response.status_code == 200
        triggers = json.loads(response["HX-Trigger"])
        assert "list:update" in triggers
        assert "reaction:cancel" in triggers
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.PLANNED
        assert self.relation.status_changed_at == self.original_changed_at
        assert self.relation.gift_date == planned_day

    @override_settings(USE_I18N=False)
    def test_undo_restores_empty_gift_date(self):
        # "Set date" is only offered to plans without a gift day
        self.relation.gift_date = None
        self.relation.save(update_fields=["gift_date"])
        undo = self.do_action(action="set_date", gift_date="2026-08-15")
        self.relation.refresh_from_db()
        assert self.relation.gift_date is not None

        response = self.undo(undo)

        assert response.status_code == 200
        self.relation.refresh_from_db()
        assert self.relation.gift_date is None

    @override_settings(USE_I18N=False)
    def test_undo_fails_when_status_changed_meanwhile(self):
        undo = self.do_action(action="purchased")
        self.relation.refresh_from_db()
        self.relation.status = RelationStatus.GIVEN
        self.relation.save(update_fields=["status"])

        response = self.undo(undo)

        assert response.status_code == 409
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.GIVEN

    @override_settings(USE_I18N=False)
    def test_undo_fails_when_gift_date_changed_meanwhile(self):
        self.relation.gift_date = None
        self.relation.save(update_fields=["gift_date"])
        undo = self.do_action(action="set_date", gift_date="2026-08-15")
        self.relation.refresh_from_db()
        self.relation.gift_date = timezone.localdate() + timedelta(days=30)
        self.relation.save(update_fields=["gift_date"])

        response = self.undo(undo)

        assert response.status_code == 409
        self.relation.refresh_from_db()
        assert self.relation.gift_date == timezone.localdate() + timedelta(days=30)

    @override_settings(USE_I18N=False)
    def test_undo_fails_when_permission_lost(self):
        undo = self.do_action(action="given")
        create_or_update_permission(
            self.user, self.relation, permission_level=PermissionLevel.VIEWER
        )

        response = self.undo(undo)

        assert response.status_code == 403
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.GIVEN

    @override_settings(USE_I18N=False)
    def test_undo_rejects_invalid_token(self):
        response = self.client.post(self.undo_url, {"token": "nope"}, HTTP_HX_REQUEST="true")

        assert response.status_code == 400

    @override_settings(USE_I18N=False)
    def test_undo_rejects_expired_token(self):
        undo = self.do_action(action="given")

        with override_settings(), pytest.MonkeyPatch.context() as patch:
            patch.setattr("gift_manager.views.relation.QUICK_ACTION_UNDO_MAX_AGE", -1)
            response = self.undo(undo)

        assert response.status_code == 400
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.GIVEN

    @override_settings(USE_I18N=False)
    def test_undo_rejects_token_of_another_user(self, django_user_model):
        undo = self.do_action(action="given")
        other = django_user_model.objects.create_user(
            username="other", email="other@example.com", password="pw"
        )
        create_or_update_permission(other, self.relation, permission_level=PermissionLevel.EDITOR)
        other_client = Client()
        other_client.force_login(other)

        response = other_client.post(self.undo_url, {"token": undo["token"]})

        assert response.status_code == 400
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.GIVEN

    @override_settings(USE_I18N=False)
    def test_undo_token_cannot_be_replayed(self):
        undo = self.do_action(action="given")

        assert self.undo(undo).status_code == 200
        response = self.undo(undo)

        assert response.status_code == 409
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.PLANNED

    @override_settings(USE_I18N=False)
    def test_undo_token_is_bound_to_its_relation(self):
        undo = self.do_action(action="given")
        other = RelationFactory(person=self.relation.person)
        create_or_update_permission(self.user, other, permission_level=PermissionLevel.EDITOR)
        other_url = reverse(
            "gift_manager:relation_quick_action_undo", kwargs={"pk": other.relation_id}
        )

        response = self.client.post(other_url, {"token": undo["token"]})

        assert response.status_code == 400
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.GIVEN

    @override_settings(USE_I18N=False)
    def test_undo_restores_missing_status_changed_at(self):
        type(self.relation).objects.filter(pk=self.relation.pk).update(status_changed_at=None)
        undo = self.do_action(action="given")
        self.relation.refresh_from_db()
        assert self.relation.status_changed_at is not None

        assert self.undo(undo).status_code == 200

        self.relation.refresh_from_db()
        assert self.relation.status_changed_at is None

    @override_settings(USE_I18N=False)
    def test_undo_fails_when_reaction_was_saved_meanwhile(self):
        undo = self.do_action(action="given")
        reaction = self.client.post(
            reverse("gift_manager:relation_reaction", kwargs={"pk": self.relation.relation_id}),
            {"reaction_rating": 5, "reaction_note": "Loved it"},
            HTTP_HX_REQUEST="true",
        )
        assert reaction.status_code == 200

        response = self.undo(undo)

        assert response.status_code == 409
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.GIVEN
        assert self.relation.reaction_rating == 5

    @override_settings(USE_I18N=False)
    def test_undo_requires_post(self):
        assert self.client.get(self.undo_url).status_code == 405

    def test_undo_resyncs_wish_fulfilled_status(self):
        from gift_manager.tests.factories import UserFactory
        from gift_manager.tests.factories import WishFactory

        wisher = UserFactory()
        self.user.profile.friends.add(wisher.profile)
        wisher.profile.friends.add(self.user.profile)
        self.relation.person.account = wisher
        self.relation.person.save()

        wish = WishFactory(wisher=wisher, claimed_by=self.user, claimed_at=timezone.now())
        self.relation.wish = wish
        self.relation.save()

        undo = self.do_action(action="given")
        wish.refresh_from_db()
        assert wish.is_fulfilled is True

        response = self.undo(undo)
        assert response.status_code == 200
        wish.refresh_from_db()
        assert wish.is_fulfilled is False

    def test_undo_refused_when_wish_claimed_by_other(self):
        from gift_manager import wishlist
        from gift_manager.tests.factories import UserFactory
        from gift_manager.tests.factories import WishFactory

        wisher = UserFactory()
        other = UserFactory()
        self.user.profile.friends.add(wisher.profile)
        wisher.profile.friends.add(self.user.profile)
        other.profile.friends.add(wisher.profile)
        wisher.profile.friends.add(other.profile)
        self.relation.person.account = wisher
        self.relation.person.save()

        idea_status = RelationStatus.IDEA
        self.relation.status = idea_status
        self.relation.gift_date = None
        create_or_update_permission(
            self.user, self.relation, permission_level=PermissionLevel.OWNER
        )
        wish = WishFactory(wisher=wisher, claimed_by=self.user, claimed_at=timezone.now())
        self.relation.wish = wish
        self.relation.save()

        undo = self.do_action(action="abandoned")
        wish.refresh_from_db()
        assert wish.claimed_by is None

        # Other friend claims the wish in the meantime
        wishlist.claim_wish(wish, other)
        wish.refresh_from_db()
        assert wish.claimed_by == other

        # Undoing abandoned fails because wish is claimed by someone else
        response = self.undo(undo)
        assert response.status_code == 409
        self.relation.refresh_from_db()
        assert self.relation.status == RelationStatus.ABANDONED

    def test_abandoned_plan_cannot_be_abandoned_again(self):
        """The undo of "Abandon" relies on it: the plan it restores was not abandoned."""
        self.relation.status = RelationStatus.ABANDONED
        self.relation.gift_date = None
        self.relation.save()

        response = self.client.post(
            self.action_url, {"action": "abandoned"}, HTTP_HX_REQUEST="true"
        )

        assert response.status_code == 400


@pytest.mark.django_db
class TestRelationUpdateView:
    """Tests for editing gift plans."""

    @pytest.fixture(autouse=True)
    def setup(self, client, user, person_relation):
        self.client = client
        self.client.force_login(user)
        self.user = user
        self.relation = person_relation
        self.new_status = RelationStatus.PLANNED

        create_or_update_permission(
            user, self.relation.person, permission_level=PermissionLevel.OWNER
        )
        create_or_update_permission(
            user, self.relation.gift, permission_level=PermissionLevel.OWNER
        )
        create_or_update_permission(user, self.relation, permission_level=PermissionLevel.OWNER)

    @override_settings(USE_I18N=False)
    def test_htmx_relation_edit_closes_panel_and_refreshes_cards(self):
        """Successful offcanvas saves should close the panel and refresh live card lists."""
        response = self.client.post(
            reverse("gift_manager:relation_edit", kwargs={"pk": self.relation.relation_id}),
            {
                "recipient": self.relation.recipient_key,
                "gift": self.relation.gift.pk,
                "comment": "Updated from the edit panel",
                "event": "",
                "status": self.new_status,
                "gift_date": "2026-08-15",
            },
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 200
        assert response["HX-Reswap"] == "none"
        triggers = json.loads(response["HX-Trigger"])
        assert "list:update" in triggers
        assert "offcanvas:close" in triggers
        assert "showNotification" not in triggers

        self.relation.refresh_from_db()
        assert self.relation.comment == "Updated from the edit panel"
        assert self.relation.status == self.new_status


@pytest.mark.django_db
class TestRelationStatusDetailView:
    """Tests for the relation status detail view."""

    @pytest.fixture(autouse=True)
    def setup(self, user, django_user_model):
        self.user = user
        self.client = Client()
        self.client.force_login(user)
        self.status = RelationStatus.PURCHASED
        other_status = RelationStatus.PLANNED

        self.matching = [
            RelationFactory(status=self.status, gift__name=f"Matching gift {i}") for i in range(2)
        ]
        self.other_status_relation = RelationFactory(status=other_status, gift__name="Other gift")
        self.inaccessible = RelationFactory(status=self.status, gift__name="Hidden gift")
        for relation in [*self.matching, self.other_status_relation]:
            create_or_update_permission(user, relation, permission_level=PermissionLevel.OWNER)
        stranger = django_user_model.objects.create_user(username="stranger", password="x")
        create_or_update_permission(
            stranger, self.inaccessible, permission_level=PermissionLevel.OWNER
        )

    @override_settings(USE_I18N=False)
    def test_htmx_detail_panel_lists_accessible_gift_plans_with_status(self):
        """The details panel shows every accessible gift plan with the selected status."""
        response = self.client.get(
            reverse("gift_manager:relation_status_detail", kwargs={"pk": self.status}),
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 200
        assert [t.name for t in response.templates][0] == (
            "gift_manager/includes/relation_status_detail_partial.html"
        )
        content = response.content.decode("utf-8")
        assert "To give" in content
        for relation in self.matching:
            assert relation.gift.name in content
            assert (
                reverse("gift_manager:relation_detail", kwargs={"pk": relation.relation_id})
                in content
            )
        assert "Other gift" not in content
        assert "Hidden gift" not in content
        # Statuses are fixed: no edit/delete actions for the status itself.
        assert 'data-edit-url="#"' not in content
        assert 'data-delete-url="#"' not in content

    @override_settings(USE_I18N=False)
    def test_htmx_detail_panel_shows_empty_state(self):
        """The details panel explains when no gift plan has the selected status."""
        empty_status = RelationStatus.ABANDONED

        response = self.client.get(
            reverse("gift_manager:relation_status_detail", kwargs={"pk": empty_status}),
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 200
        assert "No gift plans with this status" in response.content.decode("utf-8")

    def test_unknown_status_is_not_found(self):
        assert self.client.get(self.status_detail_url(99)).status_code == 404

    def status_detail_url(self, status=None):
        return reverse("gift_manager:relation_status_detail", kwargs={"pk": status or self.status})

    @override_settings(USE_I18N=False)
    def test_htmx_detail_panel_links_back_to_the_status(self):
        """Gift plan details opened from the panel offer a way back to the status."""
        response = self.client.get(self.status_detail_url(), HTTP_HX_REQUEST="true")

        content = response.content.decode("utf-8")
        relation = self.matching[0]
        relation_url = reverse("gift_manager:relation_detail", kwargs={"pk": relation.relation_id})
        assert f'data-detail-url="{relation_url}?back={self.status_detail_url()}"' in content
        assert 'aria-label="View gift plan details"' in content

    @override_settings(USE_I18N=False)
    def test_htmx_detail_panel_shows_edit_only_for_editable_gift_plans(self):
        """Read-only gift plans are listed without an edit action."""
        read_only = self.matching[1]
        create_or_update_permission(self.user, read_only, permission_level=PermissionLevel.VIEWER)

        response = self.client.get(self.status_detail_url(), HTTP_HX_REQUEST="true")

        content = response.content.decode("utf-8")
        assert read_only.gift.name in content
        editable_edit_url = reverse(
            "gift_manager:relation_edit", kwargs={"pk": self.matching[0].relation_id}
        )
        read_only_edit_url = reverse(
            "gift_manager:relation_edit", kwargs={"pk": read_only.relation_id}
        )
        assert f'data-edit-url="{editable_edit_url}"' in content
        assert 'aria-label="Edit gift plan"' in content
        assert read_only_edit_url not in content

    def test_gift_plans_are_ordered_newest_first_then_gift_name(self):
        """Dated plans come first, latest first, then undated plans; ties sort by gift name."""
        status = RelationStatus.IDEA
        today = timezone.localdate()
        specs = [
            ("Undated", None),
            ("Later", today + timedelta(days=10)),
            ("Soon B", today + timedelta(days=2)),
            ("Soon A", today + timedelta(days=2)),
        ]
        for name, gift_date in specs:
            relation = RelationFactory(
                status=status, gift__name=name, gift_date=gift_date, event=None
            )
            create_or_update_permission(self.user, relation, permission_level=PermissionLevel.OWNER)

        response = self.client.get(self.status_detail_url(status), HTTP_HX_REQUEST="true")

        names = [relation.gift.name for relation in response.context["relations"]]
        assert names == ["Later", "Soon A", "Soon B", "Undated"]

    @override_settings(USE_I18N=False)
    def test_full_page_renders_status_page_with_gift_plans(self):
        """Non-HTMX requests still render the full status page."""
        response = self.client.get(self.status_detail_url())

        assert response.status_code == 200
        template_names = [t.name for t in response.templates]
        assert template_names[0] == "gift_manager/relation_status_detail.html"
        assert "gift_manager/includes/relation_status_detail_partial.html" not in template_names
        content = response.content.decode("utf-8")
        assert "Gift Plan status details" in content
        for relation in self.matching:
            assert relation.gift.name in content
        assert "Hidden gift" not in content

    @override_settings(USE_I18N=False)
    def test_htmx_detail_panel_shows_edit_to_superusers(self):
        """Superusers can edit every plan, matching the edit view's permission check."""
        read_only = self.matching[1]
        create_or_update_permission(self.user, read_only, permission_level=PermissionLevel.VIEWER)
        self.user.is_superuser = True
        self.user.save(update_fields=["is_superuser"])

        response = self.client.get(self.status_detail_url(), HTTP_HX_REQUEST="true")

        read_only_edit_url = reverse(
            "gift_manager:relation_edit", kwargs={"pk": read_only.relation_id}
        )
        assert f'data-edit-url="{read_only_edit_url}"' in response.content.decode("utf-8")
