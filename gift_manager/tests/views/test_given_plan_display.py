"""A given gift plan shows when it was given instead of a missing due date."""

import re
from datetime import UTC
from datetime import date
from datetime import datetime
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from pytest_django.asserts import assertInHTML

from gift_manager import plan_coordination
from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import RelationStatusFactory
from gift_manager.tests.factories import UserFactory

GIVEN_AT = datetime(2026, 3, 14, 12, 0, tzinfo=UTC)


@pytest.fixture
def user(client):
    user = UserFactory()
    client.force_login(user)
    return user


def _plan(user, status_name, **kwargs):
    kwargs.setdefault("due_date", None)
    return RelationFactory(
        person=PersonFactory(first_name="Ada", family_name="Lovelace", shared_with=[user]),
        gift=GiftFactory(name="Book", shared_with=[user]),
        status=RelationStatusFactory(status=status_name),
        shared_with=[user],
        **kwargs,
    )


def _set_status_date(relation, value):
    Relation.objects.filter(pk=relation.pk).update(status_changed_at=value)
    relation.refresh_from_db()


@pytest.mark.django_db
def test_given_on_is_the_day_the_plan_became_given(user):
    relation = _plan(user, "Given", due_date=date(2026, 3, 1))
    _set_status_date(relation, GIVEN_AT)
    assert relation.given_on == date(2026, 3, 14)


@pytest.mark.django_db
def test_given_on_falls_back_to_the_due_date_then_to_nothing(user):
    relation = _plan(user, "Given", due_date=date(2026, 3, 1))
    _set_status_date(relation, None)
    assert relation.given_on == date(2026, 3, 1)

    undated = _plan(user, "Given", event=None)
    _set_status_date(undated, None)
    assert undated.given_on is None


def _undated_given_plan(user, event, created_on, **kwargs):
    """Return a Given plan without due date nor status change, created on ``created_on``."""
    relation = _plan(user, "Given", event=event, **kwargs)
    Relation.objects.filter(pk=relation.pk).update(
        status_changed_at=None,
        creation_date=datetime.combine(created_on, datetime.min.time(), tzinfo=UTC)
        + timedelta(hours=12),
    )
    relation.refresh_from_db()
    return relation


@pytest.mark.django_db
def test_given_on_falls_back_to_a_one_time_event_date(user):
    event = EventFactory(schedule_type=Event.ScheduleType.ONE_TIME, date=date(2025, 6, 20))
    relation = _undated_given_plan(user, event, date(2025, 3, 1))
    assert relation.given_on == date(2025, 6, 20)


@pytest.mark.django_db
def test_given_on_falls_back_to_the_recurring_occurrence_the_plan_was_made_for(user):
    christmas = EventFactory(date=date(2020, 12, 25), recurrence="yearly")
    relation = _undated_given_plan(user, christmas, date(2024, 11, 2))
    assert relation.given_on == date(2024, 12, 25)


@pytest.mark.django_db
def test_given_on_falls_back_to_the_birthday_the_plan_was_made_for(user):
    birthday = Event.objects.get_birthday_event()
    relation = _undated_given_plan(user, birthday, date(2025, 2, 10))
    relation.person.birthday_day, relation.person.birthday_month = 14, 4
    assert relation.given_on == date(2025, 4, 14)

    relation.person.birthday_day = relation.person.birthday_month = None
    assert relation.given_on is None


@pytest.mark.django_db
def test_given_on_skips_an_event_occasion_still_to_come(user):
    today = timezone.localdate()
    upcoming = EventFactory(
        schedule_type=Event.ScheduleType.ONE_TIME, date=today + timedelta(days=10)
    )
    relation = _undated_given_plan(user, upcoming, today - timedelta(days=5))
    assert relation.given_on is None


@pytest.mark.django_db
def test_given_on_prefers_the_due_date_over_the_event(user):
    event = EventFactory(schedule_type=Event.ScheduleType.ONE_TIME, date=date(2025, 6, 20))
    relation = _undated_given_plan(user, event, date(2025, 3, 1), due_date=date(2025, 6, 1))
    assert relation.given_on == date(2025, 6, 1)


@pytest.mark.django_db
def test_given_on_is_empty_for_an_unscheduled_event(user):
    someday = EventFactory(schedule_type=Event.ScheduleType.UNSCHEDULED, date=None, recurrence=None)
    relation = _undated_given_plan(user, someday, date(2025, 3, 1))
    assert relation.given_on is None


@pytest.mark.django_db
def test_given_on_is_empty_while_the_plan_is_not_given(user):
    relation = _plan(user, "Planned", due_date=date(2026, 3, 1))
    assert relation.given_on is None


@pytest.mark.django_db
def test_detail_page_shows_given_on_instead_of_no_date(client, user):
    relation = _plan(user, "Given")
    _set_status_date(relation, GIVEN_AT)

    content = client.get(
        reverse("gift_manager:relation_detail", args=[relation.relation_id])
    ).content.decode()

    assert "Given on" in content
    assert "March 14, 2026" in content
    assert "No date" not in content
    assert "Due Date" not in content


@pytest.mark.django_db
def test_detail_page_keeps_the_due_date_of_a_given_plan(client, user):
    relation = _plan(user, "Given", due_date=date(2026, 3, 1))
    _set_status_date(relation, GIVEN_AT)

    content = client.get(
        reverse("gift_manager:relation_detail", args=[relation.relation_id])
    ).content.decode()

    assert "Given on" in content
    assert "Due Date" in content
    assert "March 1, 2026" in content


@pytest.mark.django_db
def test_detail_page_does_not_repeat_a_given_date_taken_from_the_due_date(client, user):
    relation = _plan(user, "Given", due_date=date(2026, 3, 1))
    _set_status_date(relation, None)

    content = client.get(
        reverse("gift_manager:relation_detail", args=[relation.relation_id])
    ).content.decode()

    assert "Given on" in content
    assert "Due Date" not in content
    assert content.count("March 1, 2026") == 1


@pytest.mark.django_db
def test_detail_page_of_a_plan_in_progress_still_asks_for_a_date(client, user):
    relation = _plan(user, "Planned")

    content = client.get(
        reverse("gift_manager:relation_detail", args=[relation.relation_id])
    ).content.decode()

    assert "No date" in content
    assert "Given on" not in content


def _card_html(content):
    """Return the single gift plan card rendered in *content*."""
    cards = re.findall(r'<article class="gift-plan-card .*?</article>', content, re.DOTALL)
    assert len(cards) == 1
    return cards[0]


def _given_on_badge(relation):
    date = date_format(relation.given_on, "DATE_FORMAT")
    return (
        '<span class="gift-plan-status-badge gift-plan-status--given">'
        '<i class="fas fa-calendar-check" aria-hidden="true"></i>'
        f'<span class="text-truncate">Given on {date}</span>'
        "</span>"
    )


@pytest.mark.django_db
def test_workspace_card_shows_given_on_in_the_status_badge(client, user):
    relation = _plan(user, "Given")
    _set_status_date(relation, GIVEN_AT)

    card = _card_html(client.get(reverse("gift_manager:relations")).content.decode())

    assertInHTML(_given_on_badge(relation), card)
    assert "gift-plan-due-badge" not in card
    assert "No date" not in card


@pytest.mark.django_db
def test_workspace_card_of_a_given_plan_without_a_date_shows_the_plain_status(client, user):
    relation = _plan(user, "Given")
    _set_status_date(relation, None)

    card = _card_html(client.get(reverse("gift_manager:relations")).content.decode())

    assertInHTML('<span class="gift-plan-status-badge gift-plan-status--given">Given</span>', card)
    assert "Given on" not in card
    assert "gift-plan-due-badge" not in card
    assert "No date" not in card


@pytest.mark.django_db
def test_dashboard_reaction_card_shows_given_on_in_the_status_badge(client, user):
    relation = _plan(user, "Given")
    # Only editors are asked for a reaction on the dashboard
    create_or_update_permission(user, relation, permission_level=PermissionLevel.EDITOR)
    _set_status_date(relation, timezone.now() - timedelta(days=2))

    card = _card_html(client.get(reverse("gift_manager:home")).content.decode())

    assertInHTML(_given_on_badge(relation), card)
    assert "gift-plan-due-badge" not in card


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status_name, expected", [("Planned", True), ("Given", False), ("Abandoned", False)]
)
def test_claim_is_only_offered_while_the_plan_is_in_progress(user, status_name, expected):
    relation = _plan(user, status_name)
    assert plan_coordination.coordination_context(relation, user)["can_claim"] is expected


@pytest.mark.django_db
def test_surprise_badge_is_hidden_once_the_plan_is_revealed(client, user):
    relation = _plan(user, "Given", is_surprise=True)
    url = reverse("gift_manager:relation_detail", args=[relation.relation_id])
    assert "Surprise" in client.get(url).content.decode()

    Relation.objects.filter(pk=relation.pk).update(revealed_at=timezone.now())
    assert 'fa-gift me-1" aria-hidden="true"></i>Surprise' not in client.get(url).content.decode()
