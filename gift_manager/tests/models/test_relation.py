# pylint: disable=redefined-outer-name
import uuid
from datetime import datetime

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db import transaction

from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.models import RelationPermission


@pytest.mark.django_db
class TestRelation:
    """Tests for the Relation model."""

    def test_relation_creation_with_person(self, person, gift, status):
        """Test creating a relation with a person."""
        relation = Relation.objects.create(person=person, gift=gift, status=status)
        assert relation.person == person
        assert relation.group is None
        assert relation.gift == gift
        assert relation.status == status
        assert relation.relation_id is not None
        assert isinstance(relation.relation_id, uuid.UUID)
        assert isinstance(relation.creation_date, datetime)

    def test_relation_creation_with_group(self, group, gift, status):
        """Test creating a relation with a group."""
        relation = Relation.objects.create(group=group, gift=gift, status=status)
        assert relation.group == group
        assert relation.person is None
        assert relation.gift == gift
        assert relation.status == status

    def test_relation_with_event(self, person, gift, event, status):
        """Test creating a relation with an event."""
        relation = Relation.objects.create(person=person, gift=gift, event=event, status=status)
        assert relation.event == event

    def test_relation_string_representation(self, person, gift, status):
        """Test the string representation of a relation."""
        relation = Relation.objects.create(person=person, gift=gift, status=status)
        expected = f"{person} - {gift} ({status.label})"
        assert str(relation) == expected

    def test_relation_validation_error(self, person, group, gift, status):
        """Test that validation error is raised when both person and group are None or not None."""
        # Both None
        relation = Relation(gift=gift, status=status)
        with pytest.raises(ValidationError):
            relation.clean()

        # Both set
        relation = Relation(person=person, group=group, gift=gift, status=status)
        with pytest.raises(ValidationError):
            relation.clean()

    def test_relation_database_rejects_missing_recipient(self, gift, status):
        """The database enforces that a relation has exactly one recipient."""
        with pytest.raises(IntegrityError), transaction.atomic():
            Relation.objects.create(gift=gift, status=status)

    def test_relation_database_rejects_two_recipients(self, person, group, gift, status):
        """The database rejects rows with both person and group recipients."""
        with pytest.raises(IntegrityError), transaction.atomic():
            Relation.objects.create(person=person, group=group, gift=gift, status=status)

    def test_relation_permission(self, user, username, person, gift, status):
        """Test adding a permission to a relation."""
        relation = Relation.objects.create(person=person, gift=gift, status=status)
        permission = RelationPermission.objects.create(
            user=user, relation=relation, permission_type=PermissionLevel.OWNER
        )
        assert permission.permission_type == PermissionLevel.OWNER
        assert permission.user == user
        assert permission.relation == relation
        assert str(permission) == f"{username} - {person} - {gift} ({status.label}) -> owner"
        assert user in relation.shared_with.all()


@pytest.mark.django_db
class TestRelationManagerMethods:
    """Tests for RelationManager query methods."""

    def test_with_related_objects(self, person, gift, status):
        """Test with_related_objects prefetches related objects."""
        relation = Relation.objects.create(person=person, gift=gift, status=status)

        relations = Relation.objects.with_related_objects().filter(pk=relation.pk)
        fetched = relations.first()

        # Verify related objects are accessible
        assert fetched.person == person
        assert fetched.gift == gift
        assert fetched.status == status

    def test_with_related_object_name_person(self, person, gift, status):
        """Test with_related_object_name with person relation."""
        relation = Relation.objects.create(person=person, gift=gift, status=status)

        relations = Relation.objects.with_related_object_name().filter(pk=relation.pk)
        fetched = relations.first()

        assert hasattr(fetched, "related_object")
        # Should contain person's name
        assert person.first_name in fetched.related_object

    def test_with_related_object_name_group(self, group, gift, status):
        """Test with_related_object_name with group relation."""
        relation = Relation.objects.create(group=group, gift=gift, status=status)

        relations = Relation.objects.with_related_object_name().filter(pk=relation.pk)
        fetched = relations.first()

        assert hasattr(fetched, "related_object")
        assert fetched.related_object == group.name
