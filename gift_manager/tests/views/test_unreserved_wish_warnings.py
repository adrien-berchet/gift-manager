"""Restarting an abandoned plan warns the user when its wish cannot be reserved again."""

import json

import pytest
from django.contrib.messages import WARNING
from django.contrib.messages import get_messages
from django.urls import reverse
from django.utils.translation import override

from gift_manager.gift_plan_actions import build_quick_action_undo
from gift_manager.gift_plan_actions import relation_undo_state
from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import RelationStatusFactory
from gift_manager.tests.factories import UserFactory
from gift_manager.tests.factories import WishFactory

pytestmark = pytest.mark.django_db

HX = {"HX-Request": "true"}


def _own(user, obj):
    PermissionService.create_or_update_permission(user, obj, permission_level=PermissionLevel.OWNER)


@pytest.fixture
def user(client):
    user = UserFactory()
    client.force_login(user)
    return user


@pytest.fixture
def idea():
    return RelationStatusFactory(status="Idea")


@pytest.fixture
def plan(user):
    """An abandoned plan of ``user``, who is no friend of the wisher."""
    wish = WishFactory()
    person = PersonFactory(account=wish.wisher)
    plan = RelationFactory(
        person=person, wish=wish, event=None, status=RelationStatusFactory(status="Abandoned")
    )
    for obj in (plan, person, plan.gift):
        _own(user, obj)
    return plan


def _edit(client, plan, status, headers=HX, **extra):
    data = {
        "recipient": plan.recipient_key,
        "gift": plan.gift_id,
        "status": status.pk,
        "comment": "Edited",
        **extra,
    }
    url = reverse("gift_manager:relation_edit", kwargs={"pk": plan.relation_id})
    return client.post(url, data, headers=headers)


def _select_in_list(client, plan, status):
    data = {"relation_id": plan.relation_id, "new_status": status.pk}
    return client.post(reverse("gift_manager:relation_status_update"), data, headers=HX)


def _bulk_update(client, plan, status):
    data = {
        "action": "bulk_update_status",
        "entity_type": "relation",
        "entity_ids": [str(plan.relation_id)],
        "new_status": status.pk,
    }
    url = reverse("gift_manager:bulk_operations")
    return client.post(url, json.dumps(data), content_type="application/json", headers=HX)


def _undo_abandon(client, plan, status):
    previous = {**relation_undo_state(plan, field="status"), "status": status.pk}
    [owner] = plan.shared_with.all()
    undo = build_quick_action_undo(plan, owner, "abandoned", previous)
    return client.post(undo["url"], {"token": undo["token"]}, headers=HX)


def _warning(response) -> str:
    if response["Content-Type"] == "application/json":
        return response.json().get("warning", "")
    triggers = json.loads(response.headers.get("HX-Trigger", "{}"))
    return triggers.get("showWarning", {}).get("message", "")


@pytest.mark.parametrize("restart", [_edit, _select_in_list, _bulk_update, _undo_abandon])
@pytest.mark.parametrize("is_friend", [False, True])
def test_restarting_a_plan_warns_only_when_its_wish_stays_free(
    client, user, plan, idea, restart, is_friend
):
    if is_friend:
        user.profile.friends.add(plan.wish.wisher.profile)

    response = restart(client, plan, idea)

    assert response.status_code == 200
    plan.refresh_from_db()
    assert plan.status == idea
    assert plan.wish.claimed_by == (user if is_friend else None)
    if is_friend:
        assert _warning(response) == ""
    else:
        assert _warning(response).startswith(f"Wish not reserved: {plan.gift.name}.")


def test_an_owner_added_in_the_same_save_reserves_the_wish(client, user, plan, idea):
    friend = UserFactory()
    friend.profile.friends.add(user.profile, plan.wish.wisher.profile)

    response = _edit(client, plan, idea, **{f"permission_{friend.pk}": PermissionLevel.OWNER})

    plan.wish.refresh_from_db()
    assert plan.wish.claimed_by == friend
    assert _warning(response) == ""


def test_the_warning_follows_the_redirect_without_htmx(client, plan, idea):
    response = _edit(client, plan, idea, headers={})

    assert response.status_code == 302
    [message] = [m for m in get_messages(response.wsgi_request) if m.level == WARNING]
    assert str(message).startswith("Wish not reserved")


def test_editing_something_else_does_not_repeat_the_warning(client, plan, idea):
    _edit(client, plan, idea)

    assert _warning(_edit(client, plan, idea, comment="Another edit")) == ""


def test_both_warnings_of_one_save_are_shown(client, plan, idea):
    """The other one says that the wisher cannot see this surprise shared with them."""
    wisher = plan.wish.wisher
    PermissionService.create_or_update_permission(
        wisher, plan, permission_level=PermissionLevel.EDITOR
    )
    sharing = {"is_surprise": "on", f"permission_{wisher.pk}": PermissionLevel.VIEWER}

    warning = _warning(_edit(client, plan, idea, **sharing))

    assert f"{wisher.username} will not be able to see" in warning
    assert "Wish not reserved" in warning


def test_the_warning_is_translated(client, plan, idea):
    with override("fr"):
        response = _select_in_list(client, plan, idea)

    assert _warning(response).startswith(f"Souhait non réservé : {plan.gift.name}.")
