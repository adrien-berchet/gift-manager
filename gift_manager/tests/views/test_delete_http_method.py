"""An HTTP DELETE request must not bypass the permission rules of the delete views.

Django's DeleteView answers DELETE by deleting the object directly, without going through
``PermissionService.delete_or_leave``: a viewer could destroy an object owned by someone else.
"""

import pytest
from django.urls import reverse

from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

ENTITIES = [
    ("person", PersonFactory, "person_id"),
    ("person_group", PersonGroupFactory, "group_id"),
    ("gift", GiftFactory, "gift_id"),
    ("gift_tag", GiftTagFactory, "tag_id"),
    ("event", EventFactory, "event_id"),
    ("relation", RelationFactory, "relation_id"),
]


@pytest.mark.parametrize("headers", [{}, {"HX-Request": "true"}], ids=["plain", "htmx"])
@pytest.mark.parametrize(
    "level", [PermissionLevel.VIEWER, PermissionLevel.EDITOR, PermissionLevel.OWNER]
)
@pytest.mark.parametrize(("route", "factory", "uuid_field"), ENTITIES)
def test_delete_request_never_deletes_a_shared_object(
    client, route, factory, uuid_field, level, headers
):
    obj = factory()
    create_or_update_permission(UserFactory(), obj, permission_level=PermissionLevel.OWNER)
    user = UserFactory()
    create_or_update_permission(user, obj, permission_level=level)
    client.force_login(user)

    url = reverse(f"gift_manager:{route}_delete", kwargs={"pk": getattr(obj, uuid_field)})
    response = client.delete(url, headers=headers)

    assert type(obj).objects.filter(pk=obj.pk).exists()
    assert response.status_code == 405


@pytest.mark.parametrize("action", ["detail", "edit"])
def test_delete_request_is_refused_by_the_other_object_pages(client, action):
    gift = GiftFactory()
    user = UserFactory()
    create_or_update_permission(user, gift, permission_level=PermissionLevel.OWNER)
    client.force_login(user)

    response = client.delete(reverse(f"gift_manager:gift_{action}", kwargs={"pk": gift.gift_id}))

    assert response.status_code == 405
