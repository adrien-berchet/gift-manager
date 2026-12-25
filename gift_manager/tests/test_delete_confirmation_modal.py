"""The text of the panel that asks to confirm a deletion."""

import pytest
from django.urls import reverse

from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory

pytestmark = pytest.mark.django_db


def _confirmation(client, user, obj, url_name, public_id) -> str:
    PermissionService.create_or_update_permission(user, obj, permission_level=PermissionLevel.OWNER)
    url = reverse(f"gift_manager:{url_name}", kwargs={"pk": public_id})
    return client.get(url, HTTP_HX_REQUEST="true").content.decode()


def test_person_confirmation_describes_the_person(authenticated_client, user):
    person = PersonFactory(
        first_name="Test", family_name="Person", email_address="test@example.com"
    )

    content = _confirmation(authenticated_client, user, person, "person_delete", person.person_id)

    assert "Are you sure you want to delete this Person?" in content
    assert "Test Person" in content
    assert "Email: test@example.com" in content


def test_relation_confirmation_uses_the_gift_plan_label(authenticated_client, user):
    relation = RelationFactory()

    content = _confirmation(
        authenticated_client, user, relation, "relation_delete", relation.relation_id
    )

    assert "Are you sure you want to delete this Gift Plan?" in content
    assert "Are you sure you want to delete this Relation?" not in content


def test_confirmation_declares_its_labels_without_inline_script(authenticated_client, user):
    """Scripts injected through innerHTML never run: app-shell.js reads the data attributes."""
    person = PersonFactory()

    content = _confirmation(authenticated_client, user, person, "person_delete", person.person_id)

    assert "<script" not in content
    assert 'data-confirm-title="Confirm Deletion"' in content
    assert 'data-confirm-label="Delete"' in content
    assert 'id="deleteForm"' in content
