"""Tests for changing the gift day or the occasion of several gift plans at once."""

import json
from datetime import date
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

GIFT_DAY_URL = reverse("gift_manager:bulk_gift_day")
OCCASION_URL = reverse("gift_manager:bulk_occasion")


@pytest.fixture
def user(client):
    user = UserFactory()
    client.force_login(user)
    return user


@pytest.fixture
def christmas(user):
    return _own(user, EventFactory(name="Christmas", date=date(2020, 12, 25), recurrence="yearly"))


def _own(user, obj, level=PermissionLevel.OWNER):
    create_or_update_permission(user, obj, permission_level=level)
    return obj


def _plan(user, level=PermissionLevel.OWNER, **kwargs):
    kwargs.setdefault("status", RelationStatus.PLANNED)
    kwargs.setdefault("event", None)
    kwargs.setdefault("gift_date", None)
    return _own(user, RelationFactory(**kwargs), level)


def _ids(*plans):
    return ",".join(str(plan.relation_id) for plan in plans)


def _save(client, url, plans, **data):
    return client.post(url, {"plans": _ids(*plans), **data}, HTTP_HX_REQUEST="true")


def _dates(plan):
    plan = Relation.objects.get(pk=plan.pk)
    return plan.occasion_date, plan.gift_date


def test_the_same_day_is_given_to_plans_that_keep_their_occasion(client, user, christmas):
    plans = [_plan(user, event=christmas), _plan(user)]
    occasion = plans[0].occasion_date
    day = occasion + timedelta(days=3)

    response = _save(client, GIFT_DAY_URL, plans, gift_date=day)

    assert [_dates(plan) for plan in plans] == [(occasion, day), (None, day)]
    events = json.loads(response["HX-Trigger"])
    assert events["showNotification"]["message"] == "2 gift plans updated"
    assert {"bulk:saved", "offcanvas:close", "list:update"} <= events.keys()


def test_nothing_is_saved_when_a_plan_refuses_the_day(client, user):
    planned = _plan(user)
    given = _plan(user, status=RelationStatus.GIVEN, gift__name="Merino scarf")
    tomorrow = timezone.localdate() + timedelta(days=1)

    response = _save(client, GIFT_DAY_URL, [planned, given], gift_date=tomorrow)

    assert response.status_code == 422
    content = response.content.decode()
    assert "Merino scarf" in content
    assert "cannot have a day to come" in content
    assert f'value="{tomorrow.isoformat()}"' in content
    assert _dates(planned) == (None, None)


@pytest.mark.parametrize("url", [GIFT_DAY_URL, OCCASION_URL])
@pytest.mark.parametrize("value", ["", "soon", "9999-01-01"])
def test_a_wrong_value_is_not_blamed_on_a_plan(client, user, url, value):
    plan = _plan(user, gift_date=date(2026, 1, 1))

    response = _save(client, url, [plan], gift_date=value, event=value)

    assert response.status_code == 422
    assert "Please correct the errors below." in response.content.decode()
    assert plan.gift.name not in response.content.decode()
    assert _dates(plan) == (None, date(2026, 1, 1))


@pytest.mark.parametrize("url", [GIFT_DAY_URL, OCCASION_URL])
def test_plans_the_user_cannot_edit_are_skipped(client, user, christmas, url):
    mine = _plan(user)
    read_only = _plan(user, PermissionLevel.VIEWER)
    hidden = RelationFactory(event=None, gift_date=None)
    plans = [mine, read_only, hidden]

    content = client.get(url, {"plans": _ids(*plans)}).content.decode()
    assert "1 gift plan will be changed." in content
    assert "2 others cannot be" in content
    # The panel sends the whole selection back, so that the message counts what was skipped
    assert f'name="plans" value="{_ids(*plans)}"' in content

    response = _save(client, url, plans, event=christmas.pk, gift_date="2026-12-28")
    message = json.loads(response["HX-Trigger"])["showNotification"]["message"]
    assert message == "1 gift plan updated, 2 skipped (insufficient permissions)"
    assert _dates(mine)[1] is not None
    assert _dates(read_only) == _dates(hidden) == (None, None)


@pytest.mark.parametrize("url", [GIFT_DAY_URL, OCCASION_URL])
@pytest.mark.parametrize("selection", ["", "nothing"])
def test_a_selection_without_a_plan_to_edit_is_refused(client, user, url, selection):
    assert client.get(url, {"plans": selection}).status_code == 403


def test_the_day_follows_the_new_occasion_unless_it_was_chosen(client, user, christmas):
    first = christmas.next_occasion(None)
    second = christmas.next_occasion(None, first + timedelta(days=1))
    chosen_day = first + timedelta(days=3)
    follows = _plan(user, event=christmas)
    chosen = _plan(user, event=christmas, gift_date=chosen_day)
    given = _plan(user, event=christmas, status=RelationStatus.GIVEN, gift_date=date(2026, 1, 2))
    plans = [follows, chosen, given]

    _save(client, OCCASION_URL, plans, event=christmas.pk, occasion_date=second)

    assert [_dates(plan) for plan in plans] == [
        (second, second),
        (second, chosen_day),
        (second, date(2026, 1, 2)),
    ]


def test_each_birthday_plan_is_for_the_birthday_of_its_recipient(client, user):
    birthday = Event.objects.get_birthday_event()
    people = [PersonFactory(birthday_day=day, birthday_month=6) for day in (1, 2)]
    plans = [_plan(user, person=person) for person in people]

    content = client.get(
        OCCASION_URL, {"plans": _ids(*plans), "event": birthday.pk}
    ).content.decode()
    assert "birthday of its own recipient" in content
    _save(client, OCCASION_URL, plans, event=birthday.pk, occasion_date="")

    assert [_dates(plan)[0] for plan in plans] == [
        birthday.next_occasion(person) for person in people
    ]


def test_the_occasion_panel_starts_with_what_the_plans_share(client, user, christmas):
    occasion = date(2024, 12, 25)
    plans = [_plan(user, event=christmas, occasion_date=occasion) for _ in range(2)]

    content = client.get(OCCASION_URL, {"plans": _ids(*plans)}).content.decode()

    assert f'<option value="{christmas.pk}" selected>' in content
    assert f'<option value="{occasion.isoformat()}" selected>' in content
    assert 'name="gift_date"' not in content


def test_the_occasion_panel_offers_the_dates_of_another_event_without_a_day(
    client, user, christmas
):
    response = client.get(
        reverse("gift_manager:gift_plan_dates"),
        {"event": christmas.pk, "occasion_date": "other", "only_occasion": "1"},
        HTTP_HX_REQUEST="true",
    )

    content = response.content.decode()
    assert "occasion-page" in content
    assert 'name="gift_date"' not in content


def test_an_event_the_user_cannot_see_is_refused(client, user):
    plan = _plan(user)

    response = _save(client, OCCASION_URL, [plan], event=EventFactory().pk)

    assert response.status_code == 422
    assert Relation.objects.get(pk=plan.pk).event is None


def test_the_users_of_a_shared_plan_see_its_new_event(client, user, christmas):
    reader = UserFactory()
    plan = _plan(user)
    _own(reader, plan, PermissionLevel.VIEWER)

    _save(client, OCCASION_URL, [plan], event=christmas.pk)

    assert Event.objects.accessible_by(reader).filter(pk=christmas.pk).exists()


def test_an_event_the_user_cannot_share_is_refused_for_all_the_plans(client, user):
    event = _own(user, EventFactory(), PermissionLevel.VIEWER)
    private = _plan(user)
    shared = _plan(user, PermissionLevel.EDITOR, gift__name="Shared scarf")
    _own(UserFactory(), shared)

    response = _save(client, OCCASION_URL, [private, shared], event=event.pk)

    assert response.status_code == 422
    assert "Shared scarf" in response.content.decode()
    assert not Relation.objects.filter(event=event).exists()
