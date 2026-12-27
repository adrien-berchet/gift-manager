"""The create-plan shortcut of expected recipients: ``relation_create?expected_for=...``."""

from datetime import date

import pytest
from django.urls import reverse
from django.utils import timezone

from gift_manager.expected_recipients.service import expected_plan_url
from gift_manager.models import Event
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

CREATE_URL = reverse("gift_manager:relation_create")


@pytest.fixture
def user(client):
    user = UserFactory()
    client.force_login(user)
    return user


@pytest.fixture
def anna(user):
    return PersonFactory(first_name="Anna", shared_with=[user])


@pytest.fixture
def christmas(user):
    return EventFactory(name="Christmas", date=date(2020, 12, 25), shared_with=[user])


def initial_for(client, **params):
    response = client.get(CREATE_URL, params)
    assert response.status_code == 200
    return response.context["form"].initial


def test_prefills_recipient_event_and_gift_date(client, anna, christmas):
    initial = initial_for(
        client,
        expected_for=str(anna.person_id),
        for_event=str(christmas.event_id),
        occurrence="2026-12-25",
    )

    assert initial["recipient"] == f"person:{anna.person_id}"
    assert initial["event"] == christmas.pk
    assert initial["gift_date"] == date(2026, 12, 25)


def test_url_built_by_the_status_list_prefills_the_form(client, anna, christmas):
    response = client.get(expected_plan_url(anna, christmas, date(2025, 12, 25)))

    initial = response.context["form"].initial
    assert initial["recipient"] == f"person:{anna.person_id}"
    assert initial["event"] == christmas.pk
    assert initial["gift_date"] == date(2025, 12, 25)


def test_prefills_a_group_recipient(client, user, christmas):
    family = PersonGroupFactory(shared_with=[user])

    response = client.get(expected_plan_url(family, christmas, date(2026, 12, 25)))

    initial = response.context["form"].initial
    assert initial["recipient"] == f"group:{family.group_id}"
    assert initial["event"] == christmas.pk
    assert initial["gift_date"] == date(2026, 12, 25)


@pytest.mark.parametrize("prefix", ["group:", "person:", "unknown:"])
def test_inaccessible_or_invalid_typed_recipient_is_ignored(client, christmas, prefix):
    hidden = PersonGroupFactory()

    initial = initial_for(
        client, expected_for=f"{prefix}{hidden.group_id}", for_event=str(christmas.event_id)
    )

    assert "recipient" not in initial
    assert initial["event"] == christmas.pk


def test_typed_person_recipient(client, anna, christmas):
    initial = initial_for(client, expected_for=f"person:{anna.person_id}")

    assert initial["recipient"] == f"person:{anna.person_id}"


def test_prefilled_fields_are_rendered_in_the_offcanvas(client, anna, christmas):
    content = client.get(
        CREATE_URL,
        {
            "expected_for": str(anna.person_id),
            "for_event": str(christmas.event_id),
            "occurrence": "2026-12-25",
        },
        HTTP_HX_REQUEST="true",
    ).content.decode()

    assert f'value="person:{anna.person_id}" selected' in content
    assert f'value="{christmas.pk}" selected' in content
    assert "2026-12-25" in content


def test_undated_event_has_no_gift_date(client, user, anna):
    someday = EventFactory(
        schedule_type=Event.ScheduleType.UNSCHEDULED,
        date=None,
        recurrence=None,
        shared_with=[user],
    )

    initial = initial_for(client, expected_for=str(anna.person_id), for_event=str(someday.event_id))

    assert initial["recipient"] == f"person:{anna.person_id}"
    assert initial["event"] == someday.pk
    assert initial["gift_date"] is None


def test_date_that_is_not_an_occurrence_is_replaced_by_the_next_one(client, anna, christmas):
    initial = initial_for(
        client,
        expected_for=str(anna.person_id),
        for_event=str(christmas.event_id),
        occurrence="2026-12-24",
    )

    assert initial["event"] == christmas.pk
    assert initial["occasion_date"] == christmas.next_occurrence(timezone.localdate())


def test_inaccessible_person_is_ignored(client, christmas):
    stranger = PersonFactory()

    initial = initial_for(
        client,
        expected_for=str(stranger.person_id),
        for_event=str(christmas.event_id),
        occurrence="2026-12-25",
    )

    assert "recipient" not in initial
    assert initial["event"] == christmas.pk


def test_inaccessible_event_is_ignored_with_its_date(client, anna):
    hidden = EventFactory(date=date(2020, 12, 25))

    initial = initial_for(
        client,
        expected_for=str(anna.person_id),
        for_event=str(hidden.event_id),
        occurrence="2026-12-25",
    )

    assert initial["recipient"] == f"person:{anna.person_id}"
    assert "event" not in initial
    assert "gift_date" not in initial


def test_birthday_event_is_ignored(client, anna):
    birthday = Event.objects.get_birthday_event()

    initial = initial_for(
        client, expected_for=str(anna.person_id), for_event=str(birthday.event_id)
    )

    assert "event" not in initial


@pytest.mark.parametrize(
    ("expected_for", "for_event", "occurrence"),
    [("", "", ""), ("not-a-uuid", "12345", "tomorrow"), ("x", "y", "2026-13-45")],
)
def test_invalid_values_are_ignored(client, user, expected_for, for_event, occurrence):
    initial = initial_for(
        client, expected_for=expected_for, for_event=for_event, occurrence=occurrence
    )

    assert "recipient" not in initial
    assert "event" not in initial
    assert "gift_date" not in initial


def test_date_alone_is_ignored(client, user):
    assert "gift_date" not in initial_for(client, occurrence="2026-12-25")


def test_url_without_a_recipient_prefills_the_event_and_gift_date(client, christmas):
    response = client.get(expected_plan_url(None, christmas, date(2026, 12, 25)))

    initial = response.context["form"].initial
    assert "recipient" not in initial
    assert initial["event"] == christmas.pk
    assert initial["gift_date"] == date(2026, 12, 25)
