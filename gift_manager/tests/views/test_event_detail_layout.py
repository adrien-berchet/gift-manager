"""Event detail layout: the event's own details come first, then the recipients and plans."""

import re
from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils.formats import date_format

from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

SURFACES = [
    pytest.param({}, id="page"),
    pytest.param({"HTTP_HX_REQUEST": "true"}, id="panel"),
]


@pytest.fixture
def owner(client):
    user = UserFactory()
    client.force_login(user)
    return user


@pytest.fixture
def christmas(owner):
    """A yearly event with a comment, shared with someone else and with a priced plan."""
    event = EventFactory(
        name="Christmas",
        comment="Everyone arrives on the 24th.",
        date=date(2020, 12, 25),
        schedule_type=Event.ScheduleType.RECURRING,
        recurrence="yearly",
        shared_with=[owner, UserFactory()],
    )
    relation = RelationFactory(
        person=PersonFactory(shared_with=[owner]), event=event, price=Decimal("20.00")
    )
    PermissionService.create_or_update_permission(
        owner, relation, permission_level=PermissionLevel.VIEWER
    )
    return event


def get_content(client, event, headers):
    url = reverse("gift_manager:event_detail", kwargs={"pk": event.event_id})
    return client.get(url, **headers).content.decode()


@pytest.mark.parametrize("headers", SURFACES)
def test_event_details_come_before_the_recipients(client, christmas, headers):
    content = get_content(client, christmas, headers)

    positions = [
        content.index(marker)
        for marker in (
            'class="event-overview"',
            "Basic Information",
            "fa-clock me-2",
            "Shared With",
            'class="budget-summary',
            f'id="event-recipients-{christmas.event_id}"',
        )
    ]
    assert positions == sorted(positions)


def test_expected_recipients_follow_the_plans_on_the_page(client, christmas):
    content = get_content(client, christmas, {})

    recipients = content.index(f'id="event-recipients-{christmas.event_id}"')
    assert recipients < content.index("expected-recipients-card")


@pytest.mark.parametrize("headers", SURFACES)
def test_overview_does_not_repeat_the_title_or_the_schedule(client, christmas, headers):
    content = get_content(client, christmas, headers)

    overview = content[
        content.index('class="event-overview"') : content.index(
            f'id="event-recipients-{christmas.event_id}"'
        )
    ]
    assert christmas.comment in overview
    assert christmas.date_summary in overview
    # The name is the title; the summary already gives the date and the recurrence
    assert christmas.name not in overview
    assert overview.count(date_format(christmas.date, "DATE_FORMAT")) == 1
    assert christmas.get_recurrence_display() not in overview


def test_birthday_event_shows_its_plans_in_full_width(client, owner):
    birthday = Event.objects.get_birthday_event()

    content = get_content(client, birthday, {})

    # No expected recipients for this event: no empty second column
    assert f'id="event-recipients-{birthday.event_id}"' in content
    assert "expected-recipients-card" not in content
    assert "col-lg-8" not in content
    assert "next birthday." in content


@pytest.mark.parametrize("headers", SURFACES)
def test_shared_with_section_hides_its_icons_from_screen_readers(client, christmas, headers):
    content = get_content(client, christmas, headers)

    section = content[content.index("<!-- Shared With -->") :]
    for icon in ("fa-share-nodes", "fa-user "):
        tag = re.search(rf'<i class="fas {icon}[^>]*>', section).group()
        assert 'aria-hidden="true"' in tag
