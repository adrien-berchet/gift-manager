"""PermissionService.get_effective_permissions gives lists the level of each row in few queries."""

import pytest

from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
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


@pytest.mark.parametrize("factory", [EventFactory, GiftFactory, PersonFactory])
def test_levels_match_the_per_object_rule(factory, user):
    objects = _one_object_per_level(factory, user)

    levels = _assert_matches_the_per_object_rule(list(objects.values()), user)

    assert levels == {obj.pk: level for level, obj in objects.items()}


def test_a_superuser_owns_everything(user):
    admin = UserFactory(username="admin", is_superuser=True)
    events = list(_one_object_per_level(EventFactory, user).values())

    levels = _assert_matches_the_per_object_rule(events, admin)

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


def test_an_empty_list_needs_no_query(user, django_assert_num_queries):
    with django_assert_num_queries(0):
        assert PermissionService.get_effective_permissions([], user) == {}
