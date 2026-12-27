"""Relation forms scope their own choices to the user (GM-AUD-018)."""

import pytest

from gift_manager.forms import RelationForm
from gift_manager.gift_plan_creation import GiftPlanCreateForm
from gift_manager.models import Event
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

FORMS = [RelationForm, GiftPlanCreateForm]


@pytest.fixture
def user():
    return UserFactory()


@pytest.fixture
def events(user):
    return EventFactory(shared_with=[user]), EventFactory()


@pytest.fixture
def gifts(user):
    return GiftFactory(shared_with=[user]), GiftFactory()


@pytest.mark.parametrize("form_class", FORMS)
def test_event_choices_are_limited_to_accessible_events(form_class, user, events):
    mine, someone_elses = events

    form = form_class(user=user)

    # The global Birthday event is visible to everyone, on top of the user's own events
    assert set(form.fields["event"].queryset) == {mine, Event.objects.get_birthday_event()}
    assert someone_elses not in form.fields["event"].queryset


@pytest.mark.parametrize("form_class", FORMS)
def test_event_choices_are_empty_without_a_user(form_class, events):
    form = form_class(user=None)

    assert not form.fields["event"].queryset.exists()


@pytest.mark.parametrize("form_class", FORMS)
def test_gift_choices_are_limited_to_accessible_gifts(form_class, user, gifts):
    mine, someone_elses = gifts

    form = form_class(user=user)

    assert set(form.fields["gift"].queryset) == {mine}
    assert someone_elses not in form.fields["gift"].queryset


@pytest.mark.parametrize("form_class", FORMS)
def test_gift_choices_are_empty_without_a_user(form_class, gifts):
    assert not form_class(user=None).fields["gift"].queryset.exists()


def test_forged_event_id_is_rejected_by_the_form(user, events):
    _mine, someone_elses = events

    form = GiftPlanCreateForm(data={"event": someone_elses.pk}, user=user)

    assert not form.is_valid()
    assert "event" in form.errors
