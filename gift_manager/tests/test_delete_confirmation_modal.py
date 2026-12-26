"""The text of the panel, and of the full page, that ask to confirm a deletion."""

import pytest
from django.urls import reverse

from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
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


@pytest.mark.parametrize("headers", [{}, {"HX-Request": "true"}], ids=["page", "panel"])
@pytest.mark.parametrize(
    ("factory", "plan_field", "url_name", "id_field"),
    [
        (GiftFactory, "gift", "gift_delete", "gift_id"),
        (EventFactory, "event", "event_delete", "event_id"),
    ],
    ids=["gift", "event"],
)
def test_confirmation_counts_only_the_plans_the_user_may_see(
    authenticated_client, user, factory, plan_field, url_name, id_field, headers
):
    planned = factory()
    visible_plan, _hidden_plan = RelationFactory.create_batch(2, **{plan_field: planned})
    for obj in (planned, visible_plan):
        PermissionService.create_or_update_permission(
            user, obj, permission_level=PermissionLevel.OWNER
        )
    url = reverse(f"gift_manager:{url_name}", kwargs={"pk": getattr(planned, id_field)})

    content = authenticated_client.get(url, headers=headers).content.decode()

    assert "This will also affect:" in content
    assert "1 gift plan<" in content


def test_confirmation_declares_its_labels_without_inline_script(authenticated_client, user):
    """Scripts injected through innerHTML never run: app-shell.js reads the data attributes."""
    person = PersonFactory()

    content = _confirmation(authenticated_client, user, person, "person_delete", person.person_id)

    assert "<script" not in content
    assert 'data-confirm-title="Confirm Deletion"' in content
    assert 'data-confirm-label="Delete"' in content
    assert 'id="deleteForm"' in content
