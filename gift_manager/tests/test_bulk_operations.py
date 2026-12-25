"""Tests for the actions on several selected objects."""

import pytest
from django.test import Client
from django.urls import reverse

from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import RelationStatusFactory
from gift_manager.tests.factories import UserFactory
from gift_manager.views.bulk_operations import BulkOperationView

FACTORIES = {
    "person": PersonFactory,
    "gift": GiftFactory,
    "event": EventFactory,
    "relation": RelationFactory,
    "persongroup": PersonGroupFactory,
    "gifttag": GiftTagFactory,
}
every_entity_type = pytest.mark.parametrize("entity_type", list(FACTORIES))


@pytest.mark.django_db
class TestBulkOperationsProperty:
    """Tests for the actions on several selected objects."""

    @pytest.fixture(autouse=True)
    def setup_method(self):
        """Set up test client and user."""
        self.client = Client()
        self.user = UserFactory()
        self.client.force_login(self.user)

    def get_entity_id(self, entity_type, entity):
        """Return the public UUID field used by bulk-operation requests."""
        return str(getattr(entity, BulkOperationView.ENTITY_UUID_FIELDS[entity_type]))

    def bulk(self, action, entity_type, entity_ids, **extra):
        """Send a bulk request as the page does."""
        return self.client.post(
            reverse("gift_manager:bulk_operations"),
            data={
                "action": action,
                "entity_type": entity_type,
                "entity_ids": entity_ids,
                **extra,
            },
            content_type="application/json",
            HTTP_HX_REQUEST="true",
        )

    def create_entities(self, entity_type, count):
        """Create objects that the user can edit."""
        entities = FACTORIES[entity_type].create_batch(count)
        for entity in entities:
            PermissionService.create_or_update_permission(
                self.user, entity, permission_level=PermissionLevel.EDITOR
            )
        return entities

    def test_bulk_delete_keeps_last_owner_on_shared_object(self):
        """Bulk delete must not remove the final owner permission."""
        viewer = UserFactory()
        gift = GiftFactory()
        PermissionService.create_or_update_permission(
            self.user, gift, permission_level=PermissionLevel.OWNER
        )
        PermissionService.create_or_update_permission(
            viewer, gift, permission_level=PermissionLevel.VIEWER
        )

        response = self.bulk("bulk_delete", "gift", [str(gift.gift_id)])

        response_data = response.json()
        assert response.status_code == 200
        assert response_data["success"] is False
        assert str(gift.gift_id) in response_data["permission_denied"]
        assert PermissionService.get_permission(gift, self.user) == PermissionLevel.OWNER
        assert PermissionService.get_permission(gift, viewer) == PermissionLevel.VIEWER

    def test_bulk_delete_allows_non_owner_to_remove_own_share(self):
        """Bulk delete can remove current user's non-owner access to a shared object."""
        owner = UserFactory()
        gift = GiftFactory()
        PermissionService.create_or_update_permission(
            owner, gift, permission_level=PermissionLevel.OWNER
        )
        PermissionService.create_or_update_permission(
            self.user, gift, permission_level=PermissionLevel.EDITOR
        )

        response = self.bulk("bulk_delete", "gift", [str(gift.gift_id)])

        response_data = response.json()
        assert response.status_code == 200
        assert response_data["success"] is True
        assert str(gift.gift_id) in response_data["shared_removed"]
        assert PermissionService.get_permission(gift, self.user) == PermissionLevel.NONE
        assert PermissionService.get_permission(gift, owner) == PermissionLevel.OWNER

    def test_bulk_delete_preserves_person_with_other_owner(self):
        """Bulk delete must unshare rather than delete when another owner exists."""
        other_owner = UserFactory()
        person = PersonFactory(owner=other_owner)
        PermissionService.create_or_update_permission(
            self.user, person, permission_level=PermissionLevel.EDITOR
        )

        response = self.bulk("bulk_delete", "person", [str(person.person_id)])

        response_data = response.json()
        assert response.status_code == 200
        assert response_data["success"] is True
        assert str(person.person_id) in response_data["shared_removed"]
        person.refresh_from_db()
        assert PermissionService.get_permission(person, self.user) == PermissionLevel.NONE

    def test_bulk_delete_deletes_person_when_only_linked_account_remains(self):
        """A link alone does not count as an access holder, so editor deletion deletes the record."""
        linked_account = UserFactory()
        person = PersonFactory(account=linked_account)
        PermissionService.create_or_update_permission(
            self.user, person, permission_level=PermissionLevel.EDITOR
        )

        response = self.bulk("bulk_delete", "person", [str(person.person_id)])

        response_data = response.json()
        assert response.status_code == 200
        assert response_data["success"] is True
        assert str(person.person_id) in response_data["deleted"]
        assert not Person.objects.filter(pk=person.pk).exists()

    def test_bulk_update_status_updates_editor_relations_by_public_id(self):
        """Bulk status updates should update editable gift plans by relation_id."""
        new_status = RelationStatusFactory(status="Purchased")
        relations = self.create_entities("relation", 2)
        relation_ids = [self.get_entity_id("relation", relation) for relation in relations]

        response = self.bulk(
            "bulk_update_status", "relation", relation_ids, new_status=new_status.pk
        )

        response_data = response.json()
        assert response.status_code == 200
        assert response_data["success"] is True
        assert set(response_data["updated"]) == set(relation_ids)

        for relation in relations:
            relation.refresh_from_db()
            assert relation.status == new_status

    def test_bulk_update_status_skips_reader_relations(self):
        """Reader-shared gift plans should remain unchanged during bulk status updates."""
        new_status = RelationStatusFactory(status="Given")
        relation = self.create_entities("relation", 1)[0]
        original_status = relation.status
        PermissionService.create_or_update_permission(
            self.user,
            relation,
            permission_level=PermissionLevel.VIEWER,
        )
        relation_id = self.get_entity_id("relation", relation)

        response = self.bulk(
            "bulk_update_status", "relation", [relation_id], new_status=new_status.pk
        )

        response_data = response.json()
        assert response.status_code == 200
        assert response_data["success"] is False
        assert response_data["updated"] == []
        assert response_data["permission_denied"] == [relation_id]
        assert "error" in response_data

        relation.refresh_from_db()
        assert relation.status == original_status

    def test_bulk_update_status_partially_updates_mixed_selection(self):
        """Bulk status updates should update editable rows and report skipped rows."""
        new_status = RelationStatusFactory(status="Given")
        editable_relation = self.create_entities("relation", 1)[0]
        viewer_relation = self.create_entities("relation", 1)[0]
        inaccessible_relation = RelationFactory()
        viewer_original_status = viewer_relation.status
        inaccessible_original_status = inaccessible_relation.status
        PermissionService.create_or_update_permission(
            self.user,
            viewer_relation,
            permission_level=PermissionLevel.VIEWER,
        )

        editable_id = self.get_entity_id("relation", editable_relation)
        viewer_id = self.get_entity_id("relation", viewer_relation)
        inaccessible_id = self.get_entity_id("relation", inaccessible_relation)

        response = self.bulk(
            "bulk_update_status",
            "relation",
            [editable_id, viewer_id, inaccessible_id],
            new_status=new_status.pk,
        )

        response_data = response.json()
        assert response.status_code == 200
        assert response_data["success"] is True
        assert response_data["updated"] == [editable_id]
        assert response_data["permission_denied"] == [viewer_id]
        assert response_data["failed"][0]["id"] == inaccessible_id

        editable_relation.refresh_from_db()
        viewer_relation.refresh_from_db()
        inaccessible_relation.refresh_from_db()
        assert editable_relation.status == new_status
        assert viewer_relation.status == viewer_original_status
        assert inaccessible_relation.status == inaccessible_original_status

    def test_bulk_update_status_rejects_invalid_status(self):
        """Bulk status updates should reject missing or invalid statuses."""
        relation = self.create_entities("relation", 1)[0]

        response = self.bulk(
            "bulk_update_status",
            "relation",
            [self.get_entity_id("relation", relation)],
            new_status="not-a-status",
        )

        response_data = response.json()
        assert response.status_code == 400
        assert response_data["success"] is False
        assert "error" in response_data

    def test_bulk_update_status_rejects_non_relation_entities(self):
        """Bulk status updates should be limited to gift plans."""
        person = PersonFactory()
        new_status = RelationStatusFactory(status="Given")
        PermissionService.create_or_update_permission(
            self.user,
            person,
            permission_level=PermissionLevel.EDITOR,
        )

        response = self.bulk(
            "bulk_update_status",
            "person",
            [self.get_entity_id("person", person)],
            new_status=new_status.pk,
        )

        response_data = response.json()
        assert response.status_code == 400
        assert response_data["success"] is False
        assert "error" in response_data

    @every_entity_type
    def test_bulk_delete_asks_for_confirmation_then_deletes_every_object(self, entity_type):
        entities = self.create_entities(entity_type, 3)
        entity_ids = [self.get_entity_id(entity_type, entity) for entity in entities]
        model = type(entities[0])

        confirmation = self.client.get(
            reverse("gift_manager:bulk_delete_confirmation"),
            {"entity_type": entity_type, "entity_ids": ",".join(entity_ids)},
            HTTP_HX_REQUEST="true",
        )

        content = confirmation.content.decode()
        assert "Confirm Bulk Delete" in content
        assert "You are about to delete 3 " in content
        assert model.objects.filter(pk__in=[entity.pk for entity in entities]).count() == 3

        response = self.bulk("bulk_delete", entity_type, entity_ids)

        assert response.status_code == 200
        assert response.json()["success"] is True
        assert response.json()["message"]
        assert set(response.json()["deleted"]) == set(entity_ids)
        assert not model.objects.filter(pk__in=[entity.pk for entity in entities]).exists()

    @every_entity_type
    def test_bulk_share_opens_the_share_page_with_the_selection(self, entity_type):
        entities = self.create_entities(entity_type, 2)
        entity_ids = [self.get_entity_id(entity_type, entity) for entity in entities]

        response = self.bulk("bulk_share", entity_type, entity_ids)

        assert response.status_code == 200
        assert response.json()["success"] is True
        redirect_url = response.json()["redirect_url"]
        assert "/share/" in redirect_url
        assert entity_type in redirect_url
        assert all(entity_id in redirect_url for entity_id in entity_ids)

    @every_entity_type
    @pytest.mark.parametrize("level", [PermissionLevel.NONE, PermissionLevel.VIEWER])
    def test_bulk_delete_leaves_objects_the_user_cannot_edit(self, entity_type, level):
        entity = FACTORIES[entity_type]()
        if level:
            PermissionService.create_or_update_permission(self.user, entity, permission_level=level)

        response = self.bulk("bulk_delete", entity_type, [self.get_entity_id(entity_type, entity)])

        assert response.json()["success"] is False
        assert response.json()["error"]
        assert PermissionService.get_permission(entity, self.user) == level
        assert type(entity).objects.filter(pk=entity.pk).exists()

    @pytest.mark.parametrize("action", ["", "delete", "bulk_unknown"])
    def test_unknown_action_is_rejected(self, action):
        person = self.create_entities("person", 1)[0]

        response = self.bulk(action, "person", [self.get_entity_id("person", person)])

        assert response.status_code == 400
        assert response.json()["success"] is False
        assert response.json()["error"]

    def test_empty_selection_is_rejected(self):
        response = self.bulk("bulk_delete", "person", [])

        assert response.status_code == 400
        assert response.json()["success"] is False
        assert response.json()["error"]
