"""Migration 0063 turns the open plans for people with an account into surprises."""

from datetime import date
from importlib import import_module

import pytest
from django.apps import apps

from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.services import PermissionService
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import GroupRelationFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


def _grant(plan, user, level):
    PermissionService.create_or_update_permission(
        user, plan, permission_level=level, object_attr="relation"
    )


def test_only_the_open_plans_that_no_recipient_sees_become_surprises():
    giver = UserFactory()
    recipient = UserFactory()
    person = PersonFactory(account=recipient)
    giver_person = PersonFactory(account=giver)
    family = PersonGroupFactory()
    children = PersonGroupFactory()
    children.parent_groups.add(family)
    person.groups.add(children)
    giver_person.groups.add(family)

    hidden = [
        RelationFactory(person=person, event=None),
        GroupRelationFactory(group=children, event=None),
        GroupRelationFactory(group=family, event=None),
    ]
    shared = [
        RelationFactory(person=person, event=None),
        GroupRelationFactory(group=family, event=None),
    ]
    own = RelationFactory(person=person, event=None)
    others = [
        RelationFactory(event=None),
        GroupRelationFactory(event=None),
        RelationFactory(
            person=person, event=None, status=RelationStatus.GIVEN, gift_date=date.today()
        ),
        RelationFactory(person=person, event=None, status=RelationStatus.ABANDONED),
    ]
    for plan in (*hidden, *shared, *others):
        _grant(plan, giver, PermissionLevel.OWNER)
    for plan in shared:
        _grant(plan, recipient, PermissionLevel.VIEWER)
    _grant(own, recipient, PermissionLevel.OWNER)

    migration = import_module("gift_manager.migrations.0063_open_plans_for_users_are_surprises")
    migration.mark_surprises(apps, None)

    assert set(Relation.objects.filter(is_surprise=True)) == set(hidden)
