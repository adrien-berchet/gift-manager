"""Tests for the expected recipients models: defaults, uniqueness, bounds and deletion."""

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db import transaction

from gift_manager.models import ExpectedRecipient
from gift_manager.models import ExpectedRecipientList
from gift_manager.models import Relation
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory


@pytest.fixture
def recipient_list():
    return ExpectedRecipientList.objects.create(owner=UserFactory(), event=EventFactory())


@pytest.mark.django_db
class TestExpectedRecipientList:
    def test_dashboard_window_defaults_to_30_days(self, recipient_list):
        assert recipient_list.dashboard_window_days == 30

    def test_one_list_per_user_and_event(self, recipient_list):
        with pytest.raises(IntegrityError), transaction.atomic():
            ExpectedRecipientList.objects.create(
                owner=recipient_list.owner, event=recipient_list.event
            )

    def test_another_user_has_their_own_list_for_the_same_event(self, recipient_list):
        other = ExpectedRecipientList.objects.create(
            owner=UserFactory(), event=recipient_list.event
        )

        assert other.pk != recipient_list.pk

    @pytest.mark.parametrize("days", [1, 30, 365])
    def test_valid_windows(self, recipient_list, days):
        recipient_list.dashboard_window_days = days

        recipient_list.full_clean()

    @pytest.mark.parametrize("days", [0, 366])
    def test_window_out_of_bounds_is_invalid(self, recipient_list, days):
        recipient_list.dashboard_window_days = days

        with pytest.raises(ValidationError):
            recipient_list.full_clean()

    @pytest.mark.parametrize("days", [0, 366])
    def test_database_refuses_a_window_out_of_bounds(self, recipient_list, days):
        with pytest.raises(IntegrityError), transaction.atomic():
            ExpectedRecipientList.objects.filter(pk=recipient_list.pk).update(
                dashboard_window_days=days
            )


@pytest.mark.django_db
class TestExpectedRecipient:
    def test_a_person_is_expected_once_per_list(self, recipient_list):
        person = PersonFactory()
        ExpectedRecipient.objects.create(recipient_list=recipient_list, person=person)

        with pytest.raises(IntegrityError), transaction.atomic():
            ExpectedRecipient.objects.create(recipient_list=recipient_list, person=person)

    def test_a_group_is_expected_once_per_list(self, recipient_list):
        group = PersonGroupFactory()
        ExpectedRecipient.objects.create(recipient_list=recipient_list, group=group)

        with pytest.raises(IntegrityError), transaction.atomic():
            ExpectedRecipient.objects.create(recipient_list=recipient_list, group=group)

    @pytest.mark.parametrize("with_person", [True, False])
    def test_an_entry_is_either_a_person_or_a_group(self, recipient_list, with_person):
        """Both, or neither, are refused."""
        person = PersonFactory() if with_person else None
        group = PersonGroupFactory() if with_person else None

        with pytest.raises(IntegrityError), transaction.atomic():
            ExpectedRecipient.objects.create(
                recipient_list=recipient_list, person=person, group=group
            )

    def test_deleting_the_group_removes_the_entry_only(self, recipient_list):
        group = PersonGroupFactory()
        ExpectedRecipient.objects.create(recipient_list=recipient_list, group=group)

        group.delete()

        assert ExpectedRecipientList.objects.filter(pk=recipient_list.pk).exists()
        assert not ExpectedRecipient.objects.exists()

    def test_deleting_the_person_removes_the_entry_only(self, recipient_list):
        person = PersonFactory()
        ExpectedRecipient.objects.create(recipient_list=recipient_list, person=person)

        person.delete()

        assert ExpectedRecipientList.objects.filter(pk=recipient_list.pk).exists()
        assert not ExpectedRecipient.objects.exists()

    def test_deleting_the_event_removes_the_list_and_its_entries(self, recipient_list):
        ExpectedRecipient.objects.create(recipient_list=recipient_list, person=PersonFactory())

        recipient_list.event.delete()

        assert not ExpectedRecipientList.objects.exists()
        assert not ExpectedRecipient.objects.exists()

    def test_deleting_the_user_removes_their_list(self, recipient_list):
        ExpectedRecipient.objects.create(recipient_list=recipient_list, person=PersonFactory())

        recipient_list.owner.delete()

        assert not ExpectedRecipientList.objects.exists()
        assert not ExpectedRecipient.objects.exists()

    def test_deleting_an_entry_never_touches_gift_plans(self, recipient_list):
        person = PersonFactory()
        entry = ExpectedRecipient.objects.create(recipient_list=recipient_list, person=person)
        plan = RelationFactory(person=person, event=recipient_list.event)

        entry.delete()
        recipient_list.delete()

        assert Relation.objects.filter(pk=plan.pk).exists()
