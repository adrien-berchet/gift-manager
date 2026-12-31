"""Sharing one object from the short form of its page."""

import json
import re

import pytest
from django.urls import reverse

from gift_manager.models import PermissionLevel
from gift_manager.plan_coordination import CONFIRM_RECIPIENTS_PARAM
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory
from gift_manager.views.sharing import object_share_url

pytestmark = pytest.mark.django_db

HX = {"HTTP_HX_REQUEST": "true"}


def _own(user, obj, level=PermissionLevel.OWNER):
    PermissionService.create_or_update_permission(user, obj, permission_level=level)
    return obj


@pytest.fixture
def owner(client):
    user = UserFactory()
    client.force_login(user)
    return user


@pytest.fixture
def friend(owner):
    user = UserFactory(username="thomas")
    owner.profile.friends.add(user.profile)
    return user


@pytest.fixture
def plan(owner):
    gift = _own(owner, GiftFactory(name="Telescope"))
    person = _own(owner, PersonFactory(owner=owner))
    return _own(owner, RelationFactory(gift=gift, person=person, event=None))


def _data(*friends, level=PermissionLevel.VIEWER, **extra):
    return {"friends": [user.pk for user in friends], "permission_level": int(level), **extra}


@pytest.mark.parametrize(
    "factory", [PersonFactory, PersonGroupFactory, GiftFactory, EventFactory, RelationFactory]
)
def test_each_kind_of_object_is_shared_and_its_page_comes_back(client, owner, friend, factory):
    obj = _own(owner, factory())
    if factory is RelationFactory:
        for part in (obj.gift, obj.person, obj.event):
            if part is not None:
                _own(owner, part)
    url = object_share_url(obj)
    assert client.get(url).status_code == 200

    response = client.post(url, _data(friend, level=PermissionLevel.EDITOR), follow=True)

    assert response.redirect_chain == [(obj.get_absolute_url(), 302)]
    assert "Shared with thomas." in response.content.decode()
    assert PermissionService.get_permission(obj, friend) == PermissionLevel.EDITOR


def test_the_side_panel_closes_with_a_message(client, plan, friend):
    url = object_share_url(plan)
    form = client.get(url, **HX).content.decode()
    assert "<html" not in form
    assert f'hx-post="{url}"' in form

    response = client.post(url, _data(friend), **HX)

    events = json.loads(response["HX-Trigger"])
    assert {"list:update", "offcanvas:close"} <= set(events)
    assert events["showNotification"] == {"message": "Shared with thomas.", "type": "success"}
    assert PermissionService.get_permission(plan.gift, friend) == PermissionLevel.VIEWER


def test_someone_must_be_chosen(client, plan, friend):
    response = client.post(object_share_url(plan), _data(), **HX)

    assert response.status_code == 422
    assert "Please select at least one friend." in response.content.decode()


@pytest.mark.parametrize("level", [PermissionLevel.OWNER, 99])
def test_only_the_offered_levels_are_accepted(client, plan, friend, level):
    assert client.post(object_share_url(plan), _data(friend, level=level)).status_code == 422
    assert PermissionService.get_permission(plan, friend) == PermissionLevel.NONE


def test_only_friends_are_accepted(client, plan, friend):
    stranger = UserFactory()

    assert client.post(object_share_url(plan), _data(stranger)).status_code == 422
    assert PermissionService.get_permission(plan, stranger) == PermissionLevel.NONE


def test_the_recipient_only_gets_their_plan_after_a_confirmation_that_names_them(
    client, owner, friend, plan
):
    plan.person.account = friend
    plan.person.save()
    url = object_share_url(plan)

    warned = client.post(url, _data(friend), **HX)

    assert warned.status_code == 422
    warning = warned.context["warning"]
    assert "thomas" in warning
    assert "Share anyway" in warned.content.decode()
    assert PermissionService.get_permission(plan, friend) == PermissionLevel.NONE

    # A confirmation given for someone else does not count
    client.post(url, _data(friend, **{CONFIRM_RECIPIENTS_PARAM: "This gift is for julie"}), **HX)
    assert PermissionService.get_permission(plan, friend) == PermissionLevel.NONE

    client.post(url, _data(friend, **{CONFIRM_RECIPIENTS_PARAM: warning}), **HX)
    assert PermissionService.get_permission(plan, friend) == PermissionLevel.VIEWER


def test_an_access_is_shown_and_never_lowered(client, plan, friend):
    _own(friend, plan, PermissionLevel.EDITOR)
    url = object_share_url(plan)
    assert "thomas (can already edit it)" in client.get(url).content.decode()

    client.post(url, _data(friend))

    assert PermissionService.get_permission(plan, friend) == PermissionLevel.EDITOR


def test_a_group_can_be_shared_with_its_members(client, owner, friend):
    group = _own(owner, PersonGroupFactory())
    member = _own(owner, PersonFactory(owner=owner))
    group.person_set.add(member)

    url = object_share_url(group)
    # The choice is kept when the form comes back with an error
    refused = client.post(url, _data(share_group_persons="on")).content.decode()
    assert re.search(r'name="share_group_persons" checked', refused)

    client.post(url, _data(friend, share_group_persons="on"))

    assert PermissionService.get_permission(member, friend) == PermissionLevel.VIEWER


def test_only_an_owner_can_share(client, owner, friend):
    editable = _own(owner, GiftFactory(), PermissionLevel.EDITOR)
    hidden = GiftFactory()

    assert client.get(object_share_url(editable)).status_code == 403
    assert client.post(object_share_url(editable), _data(friend)).status_code == 403
    assert client.get(object_share_url(hidden)).status_code == 404
    unknown = reverse("gift_manager:share_object", args=["user", hidden.gift_id])
    assert client.get(unknown).status_code == 404


def test_without_friends_the_forms_offer_to_invite_one(client, plan):
    invite = reverse("gift_manager:send_invitation")

    panel = client.get(object_share_url(plan), **HX).content.decode()

    assert invite in panel
    assert 'type="submit"' not in panel
    assert invite in client.get(reverse("gift_manager:share_objects")).content.decode()
