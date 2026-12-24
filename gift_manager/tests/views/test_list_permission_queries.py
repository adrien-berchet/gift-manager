"""List pages give the rights on each row without querying permissions once per row."""

import pytest
from django.db import connection
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from gift_manager.mixins.permissions import PermissionContextMixin
from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import PersonGroupPermission
from gift_manager.models import RelationStatus
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

NOT_ALLOWED = "You do not have permission to delete this object."
LAST_OWNER = "At least one owner is required."


def _grant(user, obj, level):
    PermissionService.create_or_update_permission(user, obj, permission_level=level)
    return obj


@pytest.fixture
def user(client):
    user = UserFactory(username="me")
    client.force_login(user)
    return user


@pytest.fixture
def stranger():
    return UserFactory(username="stranger")


def _count_queries(client, url) -> int:
    with CaptureQueriesContext(connection) as queries:
        assert client.get(url).status_code == 200
    return len(queries)


def _assert_same_queries_for_2_and_12_objects(client, url, create):
    for _ in range(2):
        create()
    _count_queries(client, url)  # warm the session so both measured requests do the same work
    with_two = _count_queries(client, url)
    for _ in range(10):
        create()
    assert _count_queries(client, url) == with_two


def _rows_per_level(factory, user, stranger) -> dict:
    """Return one row per level, alone and shared with ``stranger``, keyed by a label."""
    levels = {
        "viewer": PermissionLevel.VIEWER,
        "editor": PermissionLevel.EDITOR,
        "owner": PermissionLevel.OWNER,
    }
    rows = {}
    for label, level in levels.items():
        rows[f"{label}_alone"] = _grant(user, factory(), level)
        shared = _grant(stranger, factory(), PermissionLevel.OWNER)
        rows[f"{label}_shared"] = _grant(user, shared, level)
    stuck = _grant(stranger, factory(), PermissionLevel.VIEWER)
    rows["last_owner"] = _grant(user, stuck, PermissionLevel.OWNER)
    return rows


EXPECTED_LEVELS = {
    "viewer_alone": PermissionLevel.VIEWER,
    "viewer_shared": PermissionLevel.VIEWER,
    "editor_alone": PermissionLevel.EDITOR,
    "editor_shared": PermissionLevel.EDITOR,
    "owner_alone": PermissionLevel.OWNER,
    "owner_shared": PermissionLevel.OWNER,
    "last_owner": PermissionLevel.OWNER,
}
EXPECTED_DELETE_MODES = {
    "viewer_alone": "none",
    "viewer_shared": "leave",
    "editor_alone": "delete",
    "editor_shared": "leave",
    "owner_alone": "delete",
    "owner_shared": "leave",
    "last_owner": "none",
}
EXPECTED_REASONS = {"viewer_alone": NOT_ALLOWED, "last_owner": LAST_OWNER}


def _by_label(values, rows, id_field) -> dict:
    """Key a context mapping (public id -> value) by the labels of ``rows``."""
    labels = {str(getattr(obj, id_field)): label for label, obj in rows.items()}
    return {labels[object_id]: value for object_id, value in values.items()}


class TestEventList:
    def test_queries_do_not_grow_with_the_number_of_events(self, client, user):
        _assert_same_queries_for_2_and_12_objects(
            client,
            reverse("gift_manager:events"),
            lambda: _grant(user, EventFactory(), PermissionLevel.OWNER),
        )

    def test_each_row_gives_the_rights_of_the_user(self, client, user, stranger):
        rows = _rows_per_level(EventFactory, user, stranger)
        rows["global"] = Event.objects.get_birthday_event()
        _grant(stranger, EventFactory(), PermissionLevel.OWNER)  # not visible to the user

        context = client.get(reverse("gift_manager:events")).context

        assert _by_label(context["user_permissions"], rows, "event_id") == {
            **EXPECTED_LEVELS,
            "global": PermissionLevel.VIEWER,
        }
        assert _by_label(context["user_delete_modes"], rows, "event_id") == {
            **EXPECTED_DELETE_MODES,
            "global": "none",
        }
        assert _by_label(context["user_delete_reasons"], rows, "event_id") == {
            **EXPECTED_REASONS,
            "global": "This object is available to everyone and cannot be removed.",
        }


GROUP_PAGES = [("person_groups", ""), ("recipients", "?view=groups")]


@pytest.mark.parametrize("url_name, query", GROUP_PAGES)
class TestGroupList:
    def test_queries_do_not_grow_with_the_number_of_groups(self, client, user, url_name, query):
        _assert_same_queries_for_2_and_12_objects(
            client,
            reverse(f"gift_manager:{url_name}") + query,
            lambda: _grant(user, PersonGroupFactory(), PermissionLevel.OWNER),
        )

    def test_queries_do_not_grow_with_the_depth_of_the_tree(self, client, user, url_name, query):
        branch = [_grant(user, PersonGroupFactory(), PermissionLevel.OWNER)]

        def add_nested_group():
            group = _grant(user, PersonGroupFactory(), PermissionLevel.OWNER)
            group.parent_groups.add(branch[-1])
            branch.append(group)

        _assert_same_queries_for_2_and_12_objects(
            client, reverse(f"gift_manager:{url_name}") + query, add_nested_group
        )

    def test_each_row_gives_the_rights_of_the_user(self, client, user, stranger, url_name, query):
        rows = _rows_per_level(PersonGroupFactory, user, stranger)
        # The user sees the nested group only through the cascading permission on its parent
        rows["parent"] = _grant(stranger, PersonGroupFactory(), PermissionLevel.OWNER)
        rows["inherited"] = _grant(stranger, PersonGroupFactory(), PermissionLevel.OWNER)
        rows["inherited"].parent_groups.add(rows["parent"])
        PersonGroupPermission.objects.create(
            user=user,
            group=rows["parent"],
            permission_type=PermissionLevel.EDITOR,
            inherit_permissions=True,
        )
        _grant(stranger, PersonGroupFactory(), PermissionLevel.OWNER)  # not visible to the user
        levels = {
            **EXPECTED_LEVELS,
            "parent": PermissionLevel.EDITOR,
            "inherited": PermissionLevel.EDITOR,
        }
        delete_modes = {**EXPECTED_DELETE_MODES, "parent": "leave", "inherited": "none"}

        context = client.get(reverse(f"gift_manager:{url_name}") + query).context

        assert _by_label(context["user_permissions"], rows, "group_id") == levels
        assert _by_label(context["user_delete_modes"], rows, "group_id") == delete_modes
        assert _by_label(context["user_delete_reasons"], rows, "group_id") == {
            **EXPECTED_REASONS,
            "inherited": "This group access is inherited from a parent group.",
        }
        tree = context["tree_data" if url_name == "person_groups" else "person_group_tree_data"]
        nodes = _by_label({node["group_id"]: node for node in tree}, rows, "group_id")
        assert {
            label: (node["can_edit"], node["can_share"], node["delete_mode"])
            for label, node in nodes.items()
        } == {
            label: (
                level >= PermissionLevel.EDITOR,
                level == PermissionLevel.OWNER,
                delete_modes[label],
            )
            for label, level in levels.items()
        }


def _row_permissions(user, objects) -> dict:
    mixin = PermissionContextMixin()
    mixin.request = RequestFactory().get("/")
    mixin.request.user = user
    return mixin.get_permission_context(objects)["user_permissions"]


def test_rows_of_a_model_without_sharing_get_no_permissions(user):
    status = RelationStatus.objects.create(status="Unshared model")

    assert _row_permissions(user, [status]) == {}


@pytest.mark.parametrize("error", [AttributeError, TypeError])
def test_a_failing_permission_lookup_is_not_hidden(user, monkeypatch, error):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(PermissionService, "get_effective_permissions", fail)

    with pytest.raises(error):
        _row_permissions(user, [EventFactory()])
