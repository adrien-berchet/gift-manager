"""Create, show, edit and delete every type of object, from its page and from its panel."""

import json
from dataclasses import dataclass
from dataclasses import field

import pytest
from django.urls import reverse
from django.utils.html import escape

from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import GiftTag
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Relation
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import RelationStatusFactory

pytestmark = pytest.mark.django_db

# Every character that HTML escapes
HOSTILE_TEXT = 'O\'Neil & "Sons" <b>x</b>'


@dataclass
class Kind:
    """A type of object: its name, its URLs, how to make one and what its form accepts."""

    label: str
    route: str
    model: type
    id_field: str
    factory: type
    text_field: str
    required: str
    extra: dict = field(default_factory=dict)

    def url(self, action: str, obj=None) -> str:
        kwargs = {"pk": getattr(obj, self.id_field)} if obj else None
        return reverse(f"gift_manager:{self.route}_{action}", kwargs=kwargs)


KINDS = {
    "person": Kind(
        "Person",
        "person",
        Person,
        "person_id",
        PersonFactory,
        "first_name",
        "first_name",
        {"family_name": "Doe"},
    ),
    "group": Kind(
        "Group", "person_group", PersonGroup, "group_id", PersonGroupFactory, "name", "name"
    ),
    "gift": Kind("Gift", "gift", Gift, "gift_id", GiftFactory, "name", "name"),
    "tag": Kind("Gift Tag", "gift_tag", GiftTag, "tag_id", GiftTagFactory, "name", "name"),
    "event": Kind(
        "Event",
        "event",
        Event,
        "event_id",
        EventFactory,
        "name",
        "name",
        {"schedule_type": Event.ScheduleType.UNSCHEDULED},
    ),
    "plan": Kind(
        "Gift Plan",
        "relation",
        Relation,
        "relation_id",
        RelationFactory,
        "comment",
        "recipient",
    ),
}


@pytest.fixture(params=list(KINDS))
def kind(request) -> Kind:
    return KINDS[request.param]


@pytest.fixture(params=[{}, {"HX-Request": "true"}], ids=["page", "panel"])
def headers(request) -> dict:
    return request.param


@pytest.fixture
def owned(user, kind):
    """An object with a text that HTML must escape, owned by the user with what it links to."""
    obj = kind.factory(**{kind.text_field: HOSTILE_TEXT})
    linked = [obj.person, obj.gift, obj.event] if kind.model is Relation else []
    for owned_obj in filter(None, [obj, *linked]):
        PermissionService.create_or_update_permission(
            user, owned_obj, permission_level=PermissionLevel.OWNER
        )
    return obj


@pytest.fixture
def valid_data(user, kind) -> dict:
    """What the form of the type needs, with a text to recognize."""
    data = {**kind.extra, kind.text_field: "Typed text"}
    if kind.model is Relation:
        person, gift = PersonFactory(), GiftFactory()
        for obj in (person, gift):
            PermissionService.create_or_update_permission(
                user, obj, permission_level=PermissionLevel.OWNER
            )
        data |= {
            "recipient": f"person:{person.person_id}",
            "gift": gift.pk,
            "status": RelationStatusFactory().pk,
        }
    return data


def assert_saved(response, headers: dict) -> None:
    """A page redirects; a panel stays on the page and tells its lists to refresh."""
    if headers:
        assert response.status_code == 200
        assert "list:update" in json.loads(response["HX-Trigger"])
        assert "<html" not in response.content.decode()
    else:
        assert response.status_code == 302


def assert_holds(obj, kind: Kind, data: dict) -> None:
    """The object has every value of the submitted form."""
    assert getattr(obj, kind.text_field) == data[kind.text_field]
    for name, value in kind.extra.items():
        assert getattr(obj, name) == value
    if kind.model is Relation:
        assert obj.recipient_key == data["recipient"]
        assert obj.gift_id == data["gift"]
        assert obj.status_id == data["status"]


def test_create_saves_what_was_typed_for_its_new_owner(
    authenticated_client, user, kind, valid_data, headers
):
    response = authenticated_client.post(kind.url("create"), valid_data, headers=headers)

    assert_saved(response, headers)
    created = kind.model.objects.get(**{kind.text_field: "Typed text"})
    assert_holds(created, kind, valid_data)
    assert PermissionService.get_permission(created, user) == PermissionLevel.OWNER


def test_create_without_a_required_field_saves_nothing_and_says_why(
    authenticated_client, kind, valid_data, headers
):
    existing = kind.model.objects.count()

    response = authenticated_client.post(
        kind.url("create"), {**valid_data, kind.required: ""}, headers=headers
    )

    assert response.status_code == (422 if headers else 200)
    assert kind.required in response.context["form"].errors
    assert "offcanvas:close" not in response.headers.get("HX-Trigger", "")
    assert kind.model.objects.count() == existing


def test_detail_shows_the_text_of_the_object_escaped(authenticated_client, kind, owned, headers):
    response = authenticated_client.get(kind.url("detail", owned), headers=headers)

    assert response.status_code == 200
    content = response.content.decode()
    assert escape(HOSTILE_TEXT) in content
    assert HOSTILE_TEXT not in content


def test_edit_form_holds_the_current_text_escaped(authenticated_client, kind, owned, headers):
    response = authenticated_client.get(kind.url("edit", owned), headers=headers)

    assert response.status_code == 200
    assert response.context["form"][kind.text_field].value() == HOSTILE_TEXT
    content = response.content.decode()
    assert escape(HOSTILE_TEXT) in content
    assert HOSTILE_TEXT not in content


def test_edit_saves_what_was_typed(authenticated_client, kind, owned, valid_data, headers):
    response = authenticated_client.post(kind.url("edit", owned), valid_data, headers=headers)

    assert_saved(response, headers)
    assert_holds(kind.model.objects.get(pk=owned.pk), kind, valid_data)


def test_delete_asks_first_then_deletes(authenticated_client, kind, owned, headers):
    url = kind.url("delete", owned)

    confirmation = authenticated_client.get(url, headers=headers)

    assert confirmation.status_code == 200
    content = confirmation.content.decode()
    assert f"Are you sure you want to delete this {kind.label}?" in content
    assert escape(str(owned)) in content
    assert HOSTILE_TEXT not in content
    assert "This action cannot be undone." in content
    if headers:
        assert f'action="{url}"' in content
        # The scripts of the panel find the form by its id
        assert 'id="deleteForm"' in content
    assert kind.model.objects.filter(pk=owned.pk).exists()

    response = authenticated_client.post(url, headers=headers)

    assert_saved(response, headers)
    assert not kind.model.objects.filter(pk=owned.pk).exists()
