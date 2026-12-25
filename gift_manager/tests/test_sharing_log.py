"""The server log tells who gave or removed whose access, whatever page the change comes from."""

from contextlib import contextmanager

import pytest
from django.urls import reverse

from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import Relation
from gift_manager.services import PermissionService
from gift_manager.sharing_service import SharingService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

NONE = PermissionLevel.NONE
VIEWER = PermissionLevel.VIEWER
EDITOR = PermissionLevel.EDITOR
OWNER = PermissionLevel.OWNER


@pytest.fixture
def owner(client):
    user = UserFactory()
    client.force_login(user)
    return user


@pytest.fixture
def friend(owner):
    user = UserFactory()
    owner.profile.friends.add(user.profile)
    return user


def grant(user, level: int, *objs) -> None:
    for obj in objs:
        PermissionService.create_or_update_permission(user, obj, permission_level=level)


@pytest.fixture
def plan(owner) -> Relation:
    relation = RelationFactory()
    grant(owner, OWNER, relation, *SharingService.related_objects(relation))
    return relation


@pytest.fixture
def sharing_log(caplog, django_capture_on_commit_callbacks):
    """Collect the lines that a block writes to the sharing log once its changes are saved."""

    @contextmanager
    def collect():
        lines = []
        with (
            caplog.at_level("INFO", "gift_manager.sharing"),
            django_capture_on_commit_callbacks(execute=True),
        ):
            yield lines
        lines += [
            record.getMessage()
            for record in caplog.records
            if record.name == "gift_manager.sharing"
        ]

    return collect


def line(actor, user, obj, before: int, after: int) -> str:
    return (
        f"Sharing change: user {actor.pk} set user {user.pk} on "
        f"{type(obj).__name__} {obj.pk} from {before} to {after}"
    )


def plan_form_data(plan: Relation) -> dict:
    return {
        "recipient": plan.recipient_key,
        "gift": plan.gift_id,
        "event": plan.event_id,
        "status": plan.status_id,
        "due_date": "2030-01-01",
    }


def edit_plan(client, plan: Relation, **changes):
    url = reverse("gift_manager:relation_edit", kwargs={"pk": plan.relation_id})
    response = client.post(url, {**plan_form_data(plan), **changes})
    assert response.status_code == 302


def share(client, friend, level: int, **selection):
    """Submit the share page with lists of public ids by type, and its options."""
    data = {"friends": [friend.pk], "permission_level": level, **selection}
    return client.post(reverse("gift_manager:share_objects"), data)


# --- giving access ---------------------------------------------------------------------------


@pytest.mark.parametrize("source", ["edit form", "share page"])
def test_sharing_a_plan_logs_the_plan_and_each_item_it_shows(
    client, owner, friend, plan, source, sharing_log
):
    with sharing_log() as lines:
        if source == "edit form":
            edit_plan(client, plan, **{f"permission_{friend.pk}": VIEWER})
        else:
            share(client, friend, VIEWER, relations=[plan.relation_id])

    assert lines == [
        line(owner, friend, obj, NONE, VIEWER) for obj in (plan, plan.gift, plan.person, plan.event)
    ]


def test_sharing_a_plan_while_creating_it_logs_the_same_lines(
    client, owner, friend, plan, sharing_log
):
    # Another event: the same plan would be a duplicate
    event = EventFactory()
    grant(owner, OWNER, event)
    data = {**plan_form_data(plan), "event": event.pk, f"share_with_{friend.pk}": VIEWER}

    with sharing_log() as lines:
        response = client.post(reverse("gift_manager:relation_create"), data)

    assert response.status_code == 302
    created = Relation.objects.exclude(pk=plan.pk).get()
    assert lines == [
        line(owner, friend, obj, NONE, VIEWER) for obj in (created, plan.gift, plan.person, event)
    ]


def test_only_the_items_whose_access_grows_are_logged(client, owner, friend, plan, sharing_log):
    grant(friend, VIEWER, plan, plan.gift)
    grant(friend, OWNER, plan.person)

    with sharing_log() as lines:
        share(client, friend, EDITOR, relations=[plan.relation_id])

    assert lines == [
        line(owner, friend, plan, VIEWER, EDITOR),
        line(owner, friend, plan.gift, VIEWER, EDITOR),
        line(owner, friend, plan.event, NONE, EDITOR),
    ]


def test_items_of_an_already_shared_plan_are_logged(client, owner, friend, plan, sharing_log):
    """The share page keeps the access to the plan but still gives the items it shows."""
    grant(friend, VIEWER, plan, plan.gift, plan.person)

    with sharing_log() as lines:
        share(client, friend, VIEWER, relations=[plan.relation_id])

    assert lines == [line(owner, friend, plan.event, NONE, VIEWER)]


def test_a_person_selected_twice_on_the_share_page_is_logged_once(
    client, owner, friend, sharing_log
):
    """Selected alone and as a member of a selected group."""
    group, person = PersonGroupFactory(), PersonFactory()
    person.groups.add(group)
    grant(owner, OWNER, group, person)

    with sharing_log() as lines:
        share(
            client,
            friend,
            VIEWER,
            persons=[person.person_id],
            person_groups=[group.group_id],
            share_group_persons="on",
        )

    assert lines == [
        line(owner, friend, person, NONE, VIEWER),
        line(owner, friend, group, NONE, VIEWER),
    ]


def test_giving_a_shared_plan_another_gift_logs_who_can_now_see_it(
    client, owner, friend, plan, sharing_log
):
    grant(friend, VIEWER, plan, *SharingService.related_objects(plan))
    gift = GiftFactory()
    grant(owner, OWNER, gift)

    with sharing_log() as lines:
        edit_plan(client, plan, gift=gift.pk)

    assert lines == [line(owner, friend, gift, NONE, VIEWER)]


def test_sharing_what_is_already_shared_logs_nothing(client, friend, plan, sharing_log):
    grant(friend, EDITOR, plan, *SharingService.related_objects(plan))

    with sharing_log() as lines:
        share(client, friend, VIEWER, relations=[plan.relation_id], gifts=[plan.gift.gift_id])

    assert lines == []


def test_a_refused_share_logs_nothing(client, owner, friend, plan, sharing_log):
    """The gift is shared first, then the plan is refused, which cancels both."""
    gift = GiftFactory()
    grant(owner, OWNER, gift)
    grant(owner, EDITOR, plan.event)

    with sharing_log() as lines:
        share(client, friend, VIEWER, gifts=[gift.gift_id], relations=[plan.relation_id])

    assert PermissionService.get_permission(gift, friend) == NONE
    assert lines == []


def test_creating_an_item_without_sharing_it_logs_nothing(client, owner, sharing_log):
    with sharing_log() as lines:
        client.post(reverse("gift_manager:gift_create"), {"name": "New gift"})

    assert PermissionService.get_permission(Gift.objects.get(), owner) == OWNER
    assert lines == []


# --- losing access ---------------------------------------------------------------------------


def leave(client, person: Person, **data):
    url = reverse("gift_manager:person_delete", kwargs={"pk": person.person_id})
    return client.post(url, {"intent": "leave_access", **data})


def test_leaving_an_item_is_logged(client, owner, friend, sharing_log):
    person = PersonFactory()
    grant(friend, OWNER, person)
    grant(owner, VIEWER, person)

    with sharing_log() as lines:
        leave(client, person)

    assert lines == [line(owner, owner, person, VIEWER, NONE)]


def test_leaving_an_item_from_a_list_is_logged(client, owner, friend, sharing_log):
    person = PersonFactory()
    grant(friend, OWNER, person)
    grant(owner, EDITOR, person)

    with sharing_log() as lines:
        client.post(
            reverse("gift_manager:bulk_operations"),
            {
                "action": "bulk_delete",
                "entity_type": "person",
                "entity_ids": [str(person.person_id)],
            },
            content_type="application/json",
        )

    assert lines == [line(owner, owner, person, EDITOR, NONE)]


def test_handing_an_item_over_logs_the_new_owner_then_the_leave(client, owner, friend, sharing_log):
    person = PersonFactory()
    grant(owner, OWNER, person)
    grant(friend, VIEWER, person)

    with sharing_log() as lines:
        leave(client, person, new_owner=friend.pk)

    assert lines == [
        line(owner, friend, person, VIEWER, OWNER),
        line(owner, owner, person, OWNER, NONE),
    ]


def test_a_refused_leave_logs_nothing(client, owner, friend, sharing_log):
    person = PersonFactory()
    grant(owner, OWNER, person)
    grant(friend, VIEWER, person)

    with sharing_log() as lines:
        response = leave(client, person)

    assert response.status_code == 403
    assert lines == []


def test_ending_a_friendship_logs_the_access_lost_on_both_sides(client, owner, friend, sharing_log):
    mine, theirs, common = PersonFactory(), GiftFactory(), EventFactory()
    grant(owner, OWNER, mine, common)
    grant(friend, OWNER, theirs, common)
    grant(friend, EDITOR, mine)
    grant(owner, VIEWER, theirs)

    with sharing_log() as lines:
        client.post(reverse("gift_manager:remove_friend", kwargs={"friend_id": friend.profile.pk}))

    assert lines == [
        line(owner, friend, mine, EDITOR, NONE),
        line(owner, owner, theirs, VIEWER, NONE),
    ]
