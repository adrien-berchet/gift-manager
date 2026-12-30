"""Sharing a surprise plan with someone who cannot see it warns the sharer, and the list says so."""

import json

import pytest
from django.contrib.messages import WARNING
from django.contrib.messages import get_messages
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.services import PermissionService
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

HX = {"HTTP_HX_REQUEST": "true"}


def _grant(obj, user, level, attr=None):
    PermissionService.create_or_update_permission(
        user, obj, permission_level=level, object_attr=attr
    )


@pytest.fixture
def owner(client):
    user = UserFactory()
    client.force_login(user)
    return user


@pytest.fixture
def recipient(owner):
    user = UserFactory()
    owner.profile.friends.add(user.profile)
    return user


@pytest.fixture
def surprise(owner, recipient):
    gift = GiftFactory(name="Secret Gift")
    _grant(gift, owner, PermissionLevel.OWNER)
    relation = RelationFactory(
        person=PersonFactory(owner=owner, account=recipient),
        gift=gift,
        event=None,
        is_surprise=True,
    )
    _grant(relation, owner, PermissionLevel.OWNER, "relation")
    return relation


def _warnings(response):
    return [str(m) for m in get_messages(response.wsgi_request) if m.level == WARNING]


def test_share_page_warns_about_a_recipient(client, surprise, recipient):
    response = client.post(
        reverse("gift_manager:share_objects"),
        {
            "relations": [surprise.relation_id],
            "friends": [recipient.id],
            "permission_level": PermissionLevel.VIEWER,
        },
    )

    assert response.status_code == 302
    (warning,) = _warnings(response)
    assert recipient.username in warning
    assert "Secret Gift" in warning


def test_share_page_does_not_warn_for_a_friend_who_can_see_the_plan(client, surprise, owner):
    friend = UserFactory()
    owner.profile.friends.add(friend.profile)

    response = client.post(
        reverse("gift_manager:share_objects"),
        {
            "relations": [surprise.relation_id],
            "friends": [friend.id],
            "permission_level": PermissionLevel.VIEWER,
        },
    )

    assert _warnings(response) == []


def test_shared_with_list_marks_the_people_who_cannot_see_the_plan(client, surprise, recipient):
    friend = UserFactory()
    _grant(surprise, recipient, PermissionLevel.VIEWER, "relation")
    _grant(surprise, friend, PermissionLevel.VIEWER, "relation")

    response = client.get(
        reverse("gift_manager:relation_detail", kwargs={"pk": surprise.relation_id})
    )

    flags = {
        item["user"].username: item["hidden_surprise"] for item in response.context["shared_users"]
    }
    assert flags == {recipient.username: True, friend.username: False}
    assert "Can't see it" in response.content.decode()


def test_shared_with_list_query_count_does_not_grow_with_the_sharees(client, surprise, recipient):
    url = reverse("gift_manager:relation_detail", kwargs={"pk": surprise.relation_id})

    def queries() -> int:
        with CaptureQueriesContext(connection) as context:
            assert client.get(url).status_code == 200
        return len(context)

    _grant(surprise, recipient, PermissionLevel.VIEWER, "relation")
    few = queries()
    for _ in range(6):
        _grant(surprise, UserFactory(), PermissionLevel.VIEWER, "relation")

    assert queries() == few


# --- the warning must actually reach the sharer ----------------------------------------------


def _edit_form_data(relation, **extra):
    return {
        "recipient": f"person:{relation.person.person_id}",
        "gift": str(relation.gift_id),
        "comment": "",
        "event": "",
        "status": str(relation.status),
        "gift_date": "",
        "is_surprise": "on",
        **extra,
    }


def test_the_warning_is_rendered_on_the_page_after_sharing(client, surprise, recipient):
    response = client.post(
        reverse("gift_manager:share_objects"),
        {
            "relations": [surprise.relation_id],
            "friends": [recipient.id],
            "permission_level": PermissionLevel.VIEWER,
        },
        follow=True,
    )

    content = response.content.decode()
    assert f"{recipient.username} will not be able to see" in content
    assert "alert-warning" in content


def test_a_queued_warning_is_shown_once(client, surprise, recipient):
    client.post(
        reverse("gift_manager:share_objects"),
        {
            "relations": [surprise.relation_id],
            "friends": [recipient.id],
            "permission_level": PermissionLevel.VIEWER,
        },
        follow=True,
    )

    again = client.get(reverse("gift_manager:share_objects")).content.decode()

    assert "will not be able to see" not in again


def test_saving_the_plan_form_with_a_new_sharee_warns_after_the_redirect(
    client, surprise, recipient
):
    response = client.post(
        reverse("gift_manager:relation_edit", kwargs={"pk": surprise.relation_id}),
        _edit_form_data(surprise, **{f"permission_{recipient.id}": str(PermissionLevel.VIEWER)}),
        follow=True,
    )

    assert f"{recipient.username} will not be able to see" in response.content.decode()


def test_saving_the_plan_form_through_htmx_warns_in_a_notification(client, surprise, recipient):
    response = client.post(
        reverse("gift_manager:relation_edit", kwargs={"pk": surprise.relation_id}),
        _edit_form_data(surprise, **{f"permission_{recipient.id}": str(PermissionLevel.VIEWER)}),
        **HX,
    )

    triggers = json.loads(response["HX-Trigger"])
    assert recipient.username in triggers["showWarning"]["message"]
    assert "showNotification" not in triggers  # a visible save has no success toast
    assert _warnings(response) == []  # nothing is left queued for a later page load


@pytest.mark.parametrize("headers", [{}, HX], ids=["normal", "htmx"])
class TestPlanFormWarnings:
    """The plan forms warn the sharer about each change that concerns a hidden recipient."""

    def _warning(self, response, headers) -> str:
        """Return the warning, which HTMX saves carry in a notification instead of a message."""
        if not headers:
            return " ".join(_warnings(response))
        assert _warnings(response) == []
        triggers = json.loads(response["HX-Trigger"])
        return triggers.get("showWarning", {}).get("message", "")

    def _save(self, client, relation, headers, **extra):
        data = _edit_form_data(relation, **extra)
        if not relation.is_surprise:
            del data["is_surprise"]
        url = reverse("gift_manager:relation_edit", kwargs={"pk": relation.relation_id})
        response = client.post(url, data, **headers)
        assert response.status_code == (200 if headers else 302)
        return response

    def test_changing_the_level_of_the_recipient_warns(self, client, surprise, recipient, headers):
        _grant(surprise, recipient, PermissionLevel.VIEWER, "relation")

        response = self._save(
            client, surprise, headers, **{f"permission_{recipient.id}": PermissionLevel.EDITOR}
        )

        assert PermissionService.get_permission(surprise, recipient) == PermissionLevel.EDITOR
        assert recipient.username in self._warning(response, headers)

    def test_an_unchanged_level_does_not_warn_again(self, client, surprise, recipient, headers):
        _grant(surprise, recipient, PermissionLevel.VIEWER, "relation")

        response = self._save(
            client, surprise, headers, **{f"permission_{recipient.id}": PermissionLevel.VIEWER}
        )

        assert self._warning(response, headers) == ""

    def test_a_plan_that_is_no_surprise_does_not_warn(self, client, surprise, recipient, headers):
        surprise.is_surprise = False
        surprise.save(update_fields=["is_surprise"])

        response = self._save(
            client,
            surprise,
            headers,
            confirm_recipient_sharing="on",
            **{f"permission_{recipient.id}": PermissionLevel.VIEWER},
        )

        assert PermissionService.get_permission(surprise, recipient) == PermissionLevel.VIEWER
        assert self._warning(response, headers) == ""

    def test_creating_a_surprise_shared_with_its_recipient_warns(
        self, client, surprise, recipient, headers
    ):
        data = _edit_form_data(
            surprise, **{f"share_with_{recipient.id}": str(PermissionLevel.VIEWER)}
        )

        response = client.post(reverse("gift_manager:relation_create"), data, **headers)

        assert response.status_code == (200 if headers else 302)
        assert recipient.username in self._warning(response, headers)


# --- a plan that is no surprise shows the recipient their gift: sharing it is confirmed ------


@pytest.fixture
def open_plan(surprise):
    surprise.is_surprise = False
    surprise.save(update_fields=["is_surprise"])
    return surprise


def _share(client, plan, recipient, **extra):
    data = {
        "relations": [plan.relation_id],
        "friends": [recipient.id],
        "permission_level": PermissionLevel.EDITOR,
        **extra,
    }
    return client.post(reverse("gift_manager:share_objects"), data)


def test_share_page_asks_before_showing_the_recipient_their_gift(client, open_plan, recipient):
    response = _share(client, open_plan, recipient)

    assert response.status_code == 200
    assert PermissionService.get_permission(open_plan, recipient) == PermissionLevel.NONE
    content = response.content.decode()
    assert "Secret Gift" in content
    assert recipient.username in content

    form = dict(response.context["choices"])
    confirmed = client.post(
        reverse("gift_manager:share_objects"), {**form, "confirm_recipient_sharing": "1"}
    )

    assert confirmed.status_code == 302
    assert PermissionService.get_permission(open_plan, recipient) == PermissionLevel.EDITOR


def test_share_page_does_not_ask_when_the_recipient_already_sees_the_plan(
    client, open_plan, recipient
):
    _grant(open_plan, recipient, PermissionLevel.VIEWER, "relation")

    assert _share(client, open_plan, recipient).status_code == 302


def test_edit_form_asks_before_showing_the_recipient_their_gift(client, open_plan, recipient):
    data = _edit_form_data(open_plan, **{f"permission_{recipient.id}": PermissionLevel.VIEWER})
    del data["is_surprise"]
    url = reverse("gift_manager:relation_edit", kwargs={"pk": open_plan.relation_id})

    response = client.post(url, data)

    assert response.status_code == 200
    assert 'name="confirm_recipient_sharing"' in response.content.decode()
    assert PermissionService.get_permission(open_plan, recipient) == PermissionLevel.NONE
    # The chosen level is still selected: confirming is enough
    (choice,) = response.context["friends_list"]
    assert choice["permission"] == str(PermissionLevel.VIEWER)

    client.post(url, {**data, "confirm_recipient_sharing": "on"})
    assert PermissionService.get_permission(open_plan, recipient) == PermissionLevel.VIEWER


def test_create_form_asks_even_for_a_new_gift(client, open_plan, recipient):
    data = _edit_form_data(
        open_plan,
        gift="",
        **{"new_gift-name": "Kite", f"share_with_{recipient.id}": PermissionLevel.VIEWER},
    )
    del data["is_surprise"]
    url = reverse("gift_manager:relation_create")

    response = client.post(url, data)

    assert 'name="confirm_recipient_sharing"' in response.content.decode()
    assert not Relation.objects.filter(gift__name="Kite").exists()

    client.post(url, {**data, "confirm_recipient_sharing": "on"})
    plan = Relation.objects.get(gift__name="Kite")
    assert PermissionService.get_permission(plan, recipient) == PermissionLevel.VIEWER


def test_linking_says_how_many_plans_became_surprises(client, owner, open_plan, recipient):
    open_plan.person.account = None
    open_plan.person.save(update_fields=["account"])

    response = client.post(
        reverse("gift_manager:person_link_account", kwargs={"pk": open_plan.person.person_id}),
        {"account": recipient.pk},
        follow=True,
    )

    assert (
        f"1 open gift plan is now a surprise: {recipient.username} cannot see it."
        in response.content.decode()
    )


def test_edit_form_asks_before_a_shared_surprise_is_shown(client, surprise, recipient):
    _grant(surprise, recipient, PermissionLevel.VIEWER, "relation")
    data = _edit_form_data(surprise, **{f"permission_{recipient.id}": PermissionLevel.VIEWER})
    del data["is_surprise"]
    url = reverse("gift_manager:relation_edit", kwargs={"pk": surprise.relation_id})

    client.post(url, data)

    surprise.refresh_from_db()
    assert surprise.is_surprise

    client.post(url, {**data, "confirm_recipient_sharing": "on"})
    surprise.refresh_from_db()
    assert not surprise.is_surprise


@pytest.mark.parametrize("sharing_is_posted", [True, False])
def test_edit_form_asks_before_a_plan_becomes_for_someone_who_sees_it(
    client, open_plan, owner, recipient, sharing_is_posted
):
    other = PersonFactory(owner=owner)
    for_recipient = open_plan.recipient_key
    open_plan.person = other
    open_plan.save()
    _grant(open_plan, recipient, PermissionLevel.VIEWER, "relation")
    data = {**_edit_form_data(open_plan), "recipient": for_recipient}
    del data["is_surprise"]
    if sharing_is_posted:
        data[f"permission_{recipient.id}"] = PermissionLevel.VIEWER
    url = reverse("gift_manager:relation_edit", kwargs={"pk": open_plan.relation_id})

    response = client.post(url, data)

    assert 'name="confirm_recipient_sharing"' in response.content.decode()
    open_plan.refresh_from_db()
    assert open_plan.person == other

    client.post(url, {**data, "confirm_recipient_sharing": "on"})
    open_plan.refresh_from_db()
    assert open_plan.person != other
