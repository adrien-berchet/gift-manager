"""The gifts to confirm of one occasion share a card and are marked as given together."""

import json
from datetime import timedelta

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse
from django.utils import timezone

from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory
from gift_manager.tests.factories import WishFactory

pytestmark = pytest.mark.django_db

URL = reverse("gift_manager:relations_mark_given")
HX = {"HX-Request": "true"}


@pytest.fixture
def user(client):
    user = UserFactory()
    client.force_login(user)
    return user


@pytest.fixture
def party(user):
    return EventFactory(
        name="Party",
        schedule_type="one_time",
        recurrence=None,
        date=timezone.localdate() - timedelta(days=3),
        shared_with=[user],
    )


def _plan(user, event, *, days_ago=3, status=RelationStatus.PURCHASED, **kwargs):
    plan = RelationFactory(
        person=PersonFactory(shared_with=[user]),
        event=event,
        gift_date=timezone.localdate() - timedelta(days=days_ago),
        status=status,
        **kwargs,
    )
    create_or_update_permission(user, plan, permission_level=PermissionLevel.EDITOR)
    return plan


def _view_only(user, plan):
    create_or_update_permission(user, plan, permission_level=PermissionLevel.VIEWER)


def _mark(client, plans):
    return client.post(URL, {"relation": [str(plan.relation_id) for plan in plans]}, headers=HX)


def _notification(response) -> dict:
    return json.loads(response["HX-Trigger"])["showNotification"]


def _undo(client, notification):
    undo = notification["undo"]
    return client.post(undo["url"], {"token": undo["token"]}, headers=HX)


def _statuses(plans) -> list[RelationStatus]:
    for plan in plans:
        plan.refresh_from_db()
    return [plan.status for plan in plans]


def _shown(client) -> tuple[list[set], set]:
    """Return the plans of each occasion card, and those that have their own card."""
    home = client.get(reverse("gift_manager:home"))
    [group] = [g for g in home.context["dashboard_attention_groups"] if g["key"] == "to_confirm"]
    occasions = [
        {card["relation"] for card in entry["cards"]}
        for entry in group["display_items"]
        if "cards" in entry
    ]
    alone = {entry["relation"] for entry in group["display_items"] if "cards" not in entry}
    return occasions, alone


def test_only_editable_gifts_of_the_same_occasion_share_a_card(client, user, party):
    together = {_plan(user, party, days_ago=days) for days in (9, 3, 1)}
    viewed = _plan(user, party)
    _view_only(user, viewed)
    lonely = _plan(user, EventFactory(shared_with=[user]))
    without_event = {_plan(user, None), _plan(user, None)}
    _plan(user, party, status=RelationStatus.PLANNED)

    occasions, alone = _shown(client)

    assert occasions == [together]
    assert alone == {viewed, lonely, *without_event}


def test_two_dates_of_an_event_have_a_card_each(client, user):
    today = timezone.localdate()
    christmas = EventFactory(
        schedule_type="recurring",
        recurrence="yearly",
        date=today - timedelta(days=1000),
        shared_with=[user],
    )
    last = christmas.previous_occurrence(today)
    before = christmas.previous_occurrence(last)
    plans = {
        occasion: {
            _plan(user, christmas, occasion_date=occasion, days_ago=(today - occasion).days)
            for _ in range(2)
        }
        for occasion in (before, last)
    }

    occasions, alone = _shown(client)

    assert occasions == [plans[before], plans[last]]
    assert not alone


def test_chosen_gifts_are_marked_given_on_their_own_day_and_undone_together(client, user, party):
    plans = [_plan(user, party, days_ago=days) for days in (9, 3, 1)]
    days = [plan.gift_date for plan in plans]

    response = _mark(client, plans[:2])

    notification = _notification(response)
    assert notification["message"] == "Party: 2 gifts marked as given."
    assert "reaction:prompt" not in response["HX-Trigger"]
    assert _statuses(plans) == [
        RelationStatus.GIVEN,
        RelationStatus.GIVEN,
        RelationStatus.PURCHASED,
    ]
    assert [plan.gift_date for plan in plans] == days

    assert _undo(client, notification).status_code == 200
    assert _statuses(plans) == [RelationStatus.PURCHASED] * 3


def test_nothing_is_undone_when_one_of_the_gifts_changed_since(client, user, party):
    plans = [_plan(user, party) for _ in range(3)]
    notification = _notification(_mark(client, plans))
    plans[1].refresh_from_db()
    plans[1].reaction_rating = 5
    plans[1].save()

    response = _undo(client, notification)

    assert response.status_code == 409
    assert "nothing was undone" in response.json()["error"]
    assert _statuses(plans) == [RelationStatus.GIVEN] * 3


def test_undo_needs_the_permission_on_every_gift(client, user, party):
    plans = [_plan(user, party) for _ in range(2)]
    notification = _notification(_mark(client, plans))
    _view_only(user, plans[1])

    assert _undo(client, notification).status_code == 403
    assert _statuses(plans) == [RelationStatus.GIVEN] * 2


def test_gifts_that_are_not_to_confirm_or_not_editable_are_left(client, user, party):
    abandoned = _plan(user, party, status=RelationStatus.ABANDONED)
    to_come = _plan(user, party, days_ago=-2)
    viewed = _plan(user, party)
    _view_only(user, viewed)
    hidden = _plan(UserFactory(), party)
    left = [abandoned, to_come, viewed, hidden]
    before = _statuses(left)

    notification = _notification(_mark(client, left))

    assert notification["type"] == "warning"
    assert "undo" not in notification
    assert _statuses(left) == before


def test_choosing_nothing_without_javascript_says_so(client, user):
    response = client.post(URL)

    [message] = get_messages(response.wsgi_request)
    assert "No gift was marked as given" in str(message)


def test_the_wish_of_a_gift_follows_the_mark_and_its_undo(client, user, party):
    wisher = UserFactory()
    user.profile.friends.add(wisher.profile)
    wish = WishFactory(wisher=wisher, claimed_by=user, claimed_at=timezone.now())
    plan = _plan(user, party, wish=wish)
    plan.person.account = wisher
    plan.person.save()

    notification = _notification(_mark(client, [plan, _plan(user, party)]))
    wish.refresh_from_db()
    assert wish.is_fulfilled

    assert _undo(client, notification).status_code == 200
    wish.refresh_from_db()
    assert not wish.is_fulfilled


def test_an_invalid_choice_is_refused(client, user):
    assert client.post(URL, {"relation": "nope"}, headers=HX).status_code == 400


def test_the_undo_of_a_full_card_fits_in_a_response_header(client, user, party):
    """The reverse proxy refuses the headers that exceed its buffer of 4 KB."""
    response = _mark(client, [_plan(user, party) for _ in range(24)])

    assert "undo" in _notification(response)
    assert len(str(response.headers)) < 4096


def test_without_javascript_the_home_page_comes_back_with_the_result(client, user, party):
    plan = _plan(user, party)

    response = client.post(URL, {"relation": str(plan.relation_id)})

    assert response.url == reverse("gift_manager:home")
    [message] = get_messages(response.wsgi_request)
    assert str(message) == "Party: 1 gift marked as given."
