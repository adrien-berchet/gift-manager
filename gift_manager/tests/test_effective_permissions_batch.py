"""PermissionService.get_effective_permissions gives lists the level of each row in few queries."""

import pytest

from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import PersonGroupPermission
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


def _grant(user, obj, level):
    PermissionService.create_or_update_permission(user, obj, permission_level=level)
    return obj


@pytest.fixture
def user():
    return UserFactory(username="me")


def _assert_matches_the_per_object_rule(objects, user):
    levels = PermissionService.get_effective_permissions(objects, user)
    assert levels == {
        obj.pk: PermissionService.get_effective_permission(obj, user) for obj in objects
    }
    return levels


def _one_object_per_level(factory, user):
    """Return a viewer, editor, owner and no-access object, each with another owner."""
    other = UserFactory(username="other")
    objects = {}
    for level in (PermissionLevel.VIEWER, PermissionLevel.EDITOR, PermissionLevel.OWNER):
        objects[level] = _grant(user, _grant(other, factory(), PermissionLevel.OWNER), level)
    objects[PermissionLevel.NONE] = _grant(other, factory(), PermissionLevel.OWNER)
    return objects


@pytest.mark.parametrize("factory", [EventFactory, GiftFactory, PersonFactory, PersonGroupFactory])
def test_levels_match_the_per_object_rule(factory, user):
    objects = _one_object_per_level(factory, user)

    levels = _assert_matches_the_per_object_rule(list(objects.values()), user)

    assert levels == {obj.pk: level for level, obj in objects.items()}


@pytest.mark.parametrize("factory", [EventFactory, PersonGroupFactory])
def test_a_superuser_owns_everything(factory, user):
    admin = UserFactory(username="admin", is_superuser=True)
    objects = list(_one_object_per_level(factory, user).values())

    levels = _assert_matches_the_per_object_rule(objects, admin)

    assert set(levels.values()) == {PermissionLevel.OWNER}


@pytest.mark.parametrize("is_superuser", [False, True])
def test_a_global_event_is_read_only_whatever_the_direct_permission(is_superuser):
    user = UserFactory(is_superuser=is_superuser)
    birthday = _grant(user, Event.objects.get_birthday_event(), PermissionLevel.OWNER)
    own = _grant(user, EventFactory(), PermissionLevel.OWNER)

    levels = _assert_matches_the_per_object_rule([birthday, own], user)

    assert levels == {birthday.pk: PermissionLevel.VIEWER, own.pk: PermissionLevel.OWNER}


def test_levels_of_a_list_are_read_in_one_query(user, django_assert_num_queries):
    events = [_grant(user, EventFactory(), PermissionLevel.EDITOR) for _ in range(12)]

    with django_assert_num_queries(1):
        levels = PermissionService.get_effective_permissions(events, user)

    assert levels == {event.pk: PermissionLevel.EDITOR for event in events}


def _nested_groups():
    """Return a root, a child and a grandchild group without any permission."""
    root, child, grandchild = (PersonGroupFactory() for _ in range(3))
    child.parent_groups.add(root)
    grandchild.parent_groups.add(child)
    return root, child, grandchild


def _grant_group(user, group, level, *, inherit):
    PersonGroupPermission.objects.create(
        user=user, group=group, permission_type=level, inherit_permissions=inherit
    )


def test_groups_get_the_highest_of_direct_and_cascading_levels(user):
    root, child, grandchild = _nested_groups()
    _grant_group(user, root, PermissionLevel.EDITOR, inherit=True)
    _grant_group(user, child, PermissionLevel.OWNER, inherit=False)
    _grant_group(user, grandchild, PermissionLevel.VIEWER, inherit=False)
    _grant_group(UserFactory(), root, PermissionLevel.OWNER, inherit=True)  # someone else's

    # The parents of a listed group count even when they are not listed themselves
    assert _assert_matches_the_per_object_rule([grandchild], user) == {
        grandchild.pk: PermissionLevel.EDITOR
    }
    assert _assert_matches_the_per_object_rule([root, child, grandchild], user) == {
        root.pk: PermissionLevel.EDITOR,
        child.pk: PermissionLevel.OWNER,
        grandchild.pk: PermissionLevel.EDITOR,
    }


def test_a_stored_cycle_does_not_loop(user):
    root, child, grandchild = _nested_groups()
    root.parent_groups.add(grandchild)
    _grant_group(user, child, PermissionLevel.EDITOR, inherit=True)

    levels = _assert_matches_the_per_object_rule([root, child, grandchild], user)

    assert set(levels.values()) == {PermissionLevel.EDITOR}


def test_levels_of_nested_groups_are_read_in_two_queries(user, django_assert_num_queries):
    groups = _nested_groups()
    _grant_group(user, groups[0], PermissionLevel.EDITOR, inherit=True)

    with django_assert_num_queries(2):
        levels = PermissionService.get_effective_permissions(list(groups), user)

    assert levels == {group.pk: PermissionLevel.EDITOR for group in groups}


def test_an_empty_list_needs_no_query(user, django_assert_num_queries):
    with django_assert_num_queries(0):
        assert PermissionService.get_effective_permissions([], user) == {}
