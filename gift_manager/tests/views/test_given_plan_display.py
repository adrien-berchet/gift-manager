"""A given gift plan shows when it was given instead of a missing gift day."""

import re
from datetime import date
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from pytest_django.asserts import assertInHTML

from gift_manager import plan_coordination
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

GIVEN_ON = date(2026, 3, 14)


@pytest.fixture
def user(client):
    user = UserFactory()
    client.force_login(user)
    return user


def _plan(user, status_name, **kwargs):
    kwargs.setdefault("gift_date", None)
    return RelationFactory(
        person=PersonFactory(first_name="Ada", family_name="Lovelace", shared_with=[user]),
        gift=GiftFactory(name="Book", shared_with=[user]),
        status=RelationStatus[status_name.upper()],
        shared_with=[user],
        **kwargs,
    )


@pytest.mark.django_db
def test_given_on_is_the_gift_day_of_a_given_plan(user):
    assert _plan(user, "Given", gift_date=GIVEN_ON).given_on == GIVEN_ON


@pytest.mark.django_db
def test_given_on_is_empty_while_the_plan_is_not_given(user):
    relation = _plan(user, "Planned", gift_date=date(2026, 3, 1))
    assert relation.given_on is None


@pytest.mark.django_db
def test_detail_page_shows_given_on_instead_of_no_date(client, user):
    relation = _plan(user, "Given", gift_date=GIVEN_ON)

    content = client.get(
        reverse("gift_manager:relation_detail", args=[relation.relation_id])
    ).content.decode()

    assert "Given on" in content
    assert "March 14, 2026" in content
    assert "No date" not in content
    assert "Gift day" not in content


@pytest.mark.django_db
def test_detail_page_of_a_plan_in_progress_still_asks_for_a_date(client, user):
    relation = _plan(user, "Planned", event=None)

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
    relation = _plan(user, "Given", gift_date=GIVEN_ON)

    card = _card_html(client.get(reverse("gift_manager:relations")).content.decode())

    assertInHTML(_given_on_badge(relation), card)
    assert "gift-plan-due-badge" not in card
    assert "No date" not in card


@pytest.mark.django_db
def test_workspace_card_of_a_given_plan_without_a_date_shows_the_plain_status(client, user):
    relation = _plan(user, "Given", event=None)
    relation.gift_date = None
    relation.save()

    card = _card_html(client.get(reverse("gift_manager:relations")).content.decode())

    assertInHTML('<span class="gift-plan-status-badge gift-plan-status--given">Given</span>', card)
    assert "Given on" not in card
    assert "gift-plan-due-badge" not in card
    assert "No date" not in card


@pytest.mark.django_db
def test_dashboard_reaction_card_shows_given_on_in_the_status_badge(client, user):
    relation = _plan(user, "Given", gift_date=timezone.localdate() - timedelta(days=2))
    # Only editors are asked for a reaction on the dashboard
    create_or_update_permission(user, relation, permission_level=PermissionLevel.EDITOR)

    card = _card_html(client.get(reverse("gift_manager:home")).content.decode())

    assertInHTML(_given_on_badge(relation), card)
    assert "gift-plan-due-badge" not in card


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status_name, expected", [("Planned", True), ("Given", False), ("Abandoned", False)]
)
def test_claim_is_only_offered_while_the_plan_is_in_progress(user, status_name, expected):
    relation = _plan(user, status_name)
    create_or_update_permission(UserFactory(), relation)
    assert plan_coordination.coordination_context(relation, user)["can_claim"] is expected


@pytest.mark.django_db
def test_surprise_badge_is_hidden_once_the_plan_is_revealed(client, user):
    relation = _plan(user, "Given", is_surprise=True)
    url = reverse("gift_manager:relation_detail", args=[relation.relation_id])
    assert "Surprise" in client.get(url).content.decode()

    Relation.objects.filter(pk=relation.pk).update(revealed_at=timezone.now())
    assert 'fa-gift me-1" aria-hidden="true"></i>Surprise' not in client.get(url).content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize(("status_name", "to_confirm"), [("Purchased", True), ("Planned", False)])
def test_a_gift_ready_for_a_past_day_is_asked_about(client, user, status_name, to_confirm):
    relation = _plan(user, status_name, gift_date=timezone.localdate() - timedelta(days=2))

    detail = client.get(reverse("gift_manager:relation_detail", args=[relation.relation_id]))
    home = client.get(reverse("gift_manager:home"))

    assert ("Given?" in detail.content.decode()) is to_confirm
    assert ("?focus=to_confirm" in home.content.decode()) is to_confirm
