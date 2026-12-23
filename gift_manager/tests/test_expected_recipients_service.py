"""Tests for managing a user's expected recipients of an event."""

from datetime import date

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from gift_manager.expected_recipients import service
from gift_manager.models import Event
from gift_manager.models import ExpectedRecipientList
from gift_manager.models import Relation
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory


@pytest.fixture
def owner():
    return UserFactory()


@pytest.fixture
def event(owner):
    return EventFactory(name="Christmas", date=date(2020, 12, 25), shared_with=[owner])


@pytest.mark.django_db
class TestReading:
    def test_no_list_yet(self, owner, event):
        assert service.recipient_list_for(owner, event) is None
        assert service.expected_people(owner, event) == []

    def test_expected_people_are_sorted_and_limited_to_people_the_user_can_see(self, owner, event):
        zoe = PersonFactory(first_name="Zoé", family_name="A", shared_with=[owner])
        anna = PersonFactory(first_name="anna", family_name="B", shared_with=[owner])
        service.add_people(owner, event, [zoe, anna])
        # Access to Zoé is lost: she drops out, her entry stays
        zoe.personpermission_set.all().delete()

        assert service.expected_people(owner, event) == [anna]

    def test_another_user_sharing_the_event_does_not_see_the_list(self, owner, event):
        other = UserFactory()
        person = PersonFactory(shared_with=[owner, other])
        service.add_people(owner, event, [person])

        assert service.expected_people(other, event) == []
        assert service.recipient_list_for(other, event) is None


@pytest.mark.django_db
class TestAddPeople:
    def test_adds_people_once(self, owner, event):
        anna = PersonFactory(shared_with=[owner])
        bob = PersonFactory(shared_with=[owner])

        assert service.add_people(owner, event, [anna, bob]) == 2
        assert service.add_people(owner, event, [anna]) == 0
        assert set(service.expected_people(owner, event)) == {anna, bob}

    def test_people_the_user_cannot_see_are_ignored(self, owner, event):
        hidden = PersonFactory()

        assert service.add_people(owner, event, [hidden]) == 0
        assert service.expected_people(owner, event) == []

    def test_each_user_has_their_own_list(self, owner, event):
        other = UserFactory()
        person = PersonFactory(shared_with=[owner, other])
        service.add_people(owner, event, [person])
        service.add_people(other, event, [person])

        assert ExpectedRecipientList.objects.filter(event=event).count() == 2

    def test_the_birthday_event_has_no_expected_recipients(self, owner):
        birthday = Event.objects.get_birthday_event()
        person = PersonFactory(shared_with=[owner])

        with pytest.raises(service.ExpectedRecipientsUnavailableError):
            service.add_people(owner, birthday, [person])
        assert not ExpectedRecipientList.objects.exists()


@pytest.mark.django_db
class TestAddGroupMembers:
    def test_adds_the_members_of_the_group_and_its_subgroups_once(self, owner, event):
        family = PersonGroupFactory(shared_with=[owner])
        kids = PersonGroupFactory(shared_with=[owner])
        kids.parent_groups.add(family)
        parent = PersonFactory(groups=[family], shared_with=[owner])
        child = PersonFactory(groups=[kids], shared_with=[owner])

        assert service.add_group_members(owner, event, family) == 2
        assert set(service.expected_people(owner, event)) == {parent, child}

    def test_the_group_is_not_kept_as_a_live_link(self, owner, event):
        family = PersonGroupFactory(shared_with=[owner])
        PersonFactory(groups=[family], shared_with=[owner])
        service.add_group_members(owner, event, family)

        PersonFactory(groups=[family], shared_with=[owner])

        assert len(service.expected_people(owner, event)) == 1

    def test_hidden_group_adds_nobody(self, owner, event):
        hidden = PersonGroupFactory()
        PersonFactory(groups=[hidden], shared_with=[owner])

        assert service.add_group_members(owner, event, hidden) == 0


@pytest.mark.django_db
class TestGroups:
    def test_adds_groups_once(self, owner, event):
        family = PersonGroupFactory(name="Family", shared_with=[owner])
        friends = PersonGroupFactory(name="friends", shared_with=[owner])

        assert service.add_groups(owner, event, [friends, family]) == 2
        assert service.add_groups(owner, event, [family]) == 0
        assert service.expected_groups(owner, event) == [family, friends]

    def test_the_group_is_kept_without_its_members(self, owner, event):
        family = PersonGroupFactory(shared_with=[owner])
        PersonFactory(groups=[family], shared_with=[owner])

        service.add_groups(owner, event, [family])

        assert service.expected_people(owner, event) == []

    def test_groups_the_user_cannot_see_are_ignored_and_drop_out(self, owner, event):
        hidden = PersonGroupFactory()
        family = PersonGroupFactory(shared_with=[owner])

        assert service.add_groups(owner, event, [hidden, family]) == 1
        # Access to the group is lost: it drops out, its entry stays
        family.persongrouppermission_set.all().delete()

        assert service.expected_groups(owner, event) == []
        assert service.recipient_list_for(owner, event).entries.count() == 1

    def test_people_and_groups_live_side_by_side(self, owner, event):
        family = PersonGroupFactory(shared_with=[owner])
        anna = PersonFactory(groups=[family], shared_with=[owner])

        service.add_groups(owner, event, [family])
        service.add_people(owner, event, [anna])

        assert service.expected_people(owner, event) == [anna]
        assert service.expected_groups(owner, event) == [family]

    def test_remove_group_never_touches_gift_plans(self, owner, event):
        family = PersonGroupFactory(shared_with=[owner])
        plan = RelationFactory(person=None, group=family, event=event, shared_with=[owner])
        service.add_groups(owner, event, [family])

        assert service.remove_group(owner, event, family) is True
        assert service.remove_group(owner, event, family) is False
        assert service.expected_groups(owner, event) == []
        assert Relation.objects.filter(pk=plan.pk).exists()

    def test_the_birthday_event_has_no_expected_groups(self, owner):
        birthday = Event.objects.get_birthday_event()

        with pytest.raises(service.ExpectedRecipientsUnavailableError):
            service.add_groups(owner, birthday, [PersonGroupFactory(shared_with=[owner])])


@pytest.mark.django_db
class TestRemovePerson:
    def test_removing_never_touches_gift_plans(self, owner, event):
        person = PersonFactory(shared_with=[owner])
        plan = RelationFactory(person=person, event=event, shared_with=[owner])
        service.add_people(owner, event, [person])

        assert service.remove_person(owner, event, person) is True
        assert service.expected_people(owner, event) == []
        assert Relation.objects.filter(pk=plan.pk).exists()

    def test_removing_someone_not_expected(self, owner, event):
        assert service.remove_person(owner, event, PersonFactory(shared_with=[owner])) is False


@pytest.mark.django_db
class TestWindow:
    def test_default_window_without_a_list(self, owner, event):
        assert service.dashboard_window_days(owner, event) == 30

    def test_set_window(self, owner, event):
        service.set_window(owner, event, 7)

        assert service.dashboard_window_days(owner, event) == 7

    @pytest.mark.parametrize("days", [0, 366])
    def test_window_out_of_bounds(self, owner, event, days):
        with pytest.raises(ValidationError):
            service.set_window(owner, event, days)


@pytest.mark.django_db
class TestShortcutUrl:
    def test_with_an_occurrence(self, owner, event):
        person = PersonFactory(shared_with=[owner])

        url = service.expected_plan_url(person, event, date(2026, 12, 25))

        assert url.startswith(reverse("gift_manager:relation_create") + "?")
        assert f"expected_for={person.person_id}" in url
        assert f"for_event={event.event_id}" in url
        assert "occurrence=2026-12-25" in url

    def test_for_a_group(self, owner, event):
        group = PersonGroupFactory(shared_with=[owner])

        url = service.expected_plan_url(group, event, date(2026, 12, 25))

        assert f"expected_for=group%3A{group.group_id}" in url

    def test_without_an_occurrence(self, owner, event):
        person = PersonFactory(shared_with=[owner])

        assert "occurrence" not in service.expected_plan_url(person, event, None)

    def test_without_a_recipient(self, event):
        url = service.expected_plan_url(None, event, date(2026, 12, 25))

        assert "expected_for" not in url
        assert f"for_event={event.event_id}" in url
        assert "occurrence=2026-12-25" in url
