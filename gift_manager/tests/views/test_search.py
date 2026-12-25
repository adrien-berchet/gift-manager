import pytest
from django.urls import reverse
from django.utils import translation

from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory


@pytest.mark.django_db
def test_person_search_serializes_current_group_id(client):
    user = UserFactory()
    client.force_login(user)
    group = PersonGroupFactory(name="Family", shared_with=[user])
    person = PersonFactory(first_name="Ada", family_name="Lovelace", shared_with=[user])
    person.groups.add(group)

    response = client.get(reverse("gift_manager:person_search"), {"search": "Ada"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["data"][0]["groups_info"] == [{"id": str(group.group_id), "name": "Family"}]


@pytest.mark.django_db
def test_gift_search_serializes_current_tag_id(client):
    user = UserFactory()
    client.force_login(user)
    tag = GiftTagFactory(name="Books", shared_with=[user])
    gift = GiftFactory(name="Novel", shared_with=[user])
    gift.tags.add(tag)

    response = client.get(reverse("gift_manager:gift_search"), {"search": "Novel"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["data"][0]["tags_info"] == [{"id": str(tag.tag_id), "name": "Books"}]


@pytest.mark.django_db
def test_event_search_serializes_schedule_contract(client):
    user = UserFactory()
    client.force_login(user)
    event = EventFactory(
        name="Graduation",
        schedule_type="one_time",
        recurrence="yearly",
        shared_with=[user],
    )

    response = client.get(reverse("gift_manager:event_search"), {"search": "Graduation"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["data"][0] == {
        "event_id": str(event.event_id),
        "name": "Graduation",
        "comment": event.comment,
        "schedule_type": "one_time",
        "schedule_type_label": event.get_schedule_type_display(),
        "date": event.date.isoformat(),
        "date_summary": event.date_summary,
        "schedule_display": event.date_summary,
        "recurrence": "",
        "recurrence_label": "",
    }


@pytest.mark.django_db
def test_person_search_returns_decoded_email_not_ciphertext(client):
    """GM-AUD-006: the endpoint must serialize the displayed email, not the stored value."""
    user = UserFactory()
    client.force_login(user)
    person = PersonFactory(first_name="Ada", family_name="Lovelace", shared_with=[user])

    response = client.get(reverse("gift_manager:person_search"), {"search": "Ada"})

    (result,) = response.json()["data"]
    assert result["email_address"] == "ada.lovelace@example.com"
    assert result["email_address"] != person.email_address


@pytest.mark.django_db
def test_person_search_does_not_match_on_stored_ciphertext(client):
    user = UserFactory()
    client.force_login(user)
    person = PersonFactory(first_name="Ada", family_name="Lovelace", shared_with=[user])
    ciphertext_fragment = person.email_address[10:30]

    response = client.get(reverse("gift_manager:person_search"), {"search": ciphertext_fragment})

    assert response.json()["count"] == 0


@pytest.mark.django_db
def test_person_search_without_email_serializes_empty_string(client):
    user = UserFactory()
    client.force_login(user)
    PersonFactory(first_name="Ada", family_name="Lovelace", email_address=None, shared_with=[user])

    response = client.get(reverse("gift_manager:person_search"), {"search": "Ada"})

    assert response.json()["data"][0]["email_address"] == ""


@pytest.fixture
def viewer(client):
    user = UserFactory()
    client.force_login(user)
    return user


def _search(client, route, term):
    response = client.get(reverse(f"gift_manager:{route}"), {"search": term})
    assert response.status_code == 200
    return response.json()["data"]


@pytest.mark.django_db
def test_gift_search_hides_private_tags(client, viewer):
    gift = GiftFactory(name="Shared gift", shared_with=[viewer])
    gift.tags.add(
        GiftTagFactory(name="VisibleTag", shared_with=[viewer]),
        GiftTagFactory(name="PrivateTag", shared_with=[UserFactory()]),
    )

    (row,) = _search(client, "gift_search", "Shared")

    assert [tag["name"] for tag in row["tags_info"]] == ["VisibleTag"]


@pytest.mark.django_db
def test_person_search_hides_private_groups(client, viewer):
    person = PersonFactory(first_name="Ada", shared_with=[viewer])
    person.groups.add(
        PersonGroupFactory(name="VisibleGroup", shared_with=[viewer]),
        PersonGroupFactory(name="PrivateGroup", shared_with=[UserFactory()]),
    )

    (row,) = _search(client, "person_search", "Ada")

    assert [group["name"] for group in row["groups_info"]] == ["VisibleGroup"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("route", "factory", "name_field"),
    [
        ("person_search", PersonFactory, "first_name"),
        ("gift_search", GiftFactory, "name"),
        ("event_search", EventFactory, "name"),
        ("person_group_search", PersonGroupFactory, "name"),
        ("gift_tag_search", GiftTagFactory, "name"),
    ],
)
def test_search_returns_only_accessible_objects(client, viewer, route, factory, name_field):
    factory(shared_with=[viewer], **{name_field: "Needle mine"})
    factory(shared_with=[UserFactory()], **{name_field: "Needle other"})

    rows = _search(client, route, "Needle")

    assert [row[name_field] for row in rows] == ["Needle mine"]


@pytest.mark.django_db
def test_relation_search_returns_only_accessible_plans(client, viewer):
    mine = RelationFactory(gift=GiftFactory(name="Needle mine"), shared_with=[viewer])
    RelationFactory(gift=GiftFactory(name="Needle other"), shared_with=[UserFactory()])

    rows = _search(client, "relation_search", "Needle")

    assert [row["relation_id"] for row in rows] == [str(mine.relation_id)]


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["person", "group"])
def test_relation_search_hides_a_surprise_from_its_recipient_only(client, kind):
    owner = UserFactory()
    recipient = UserFactory()
    person = PersonFactory(account=recipient)
    if kind == "group":
        group = PersonGroupFactory()
        person.groups.add(group)
        target = {"group": group, "person": None}
    else:
        target = {"person": person}
    plan = RelationFactory(gift=GiftFactory(name="Surprise gift"), is_surprise=True, **target)
    PermissionService.create_or_update_permission(
        owner, plan, permission_level=PermissionLevel.OWNER, object_attr="relation"
    )
    PermissionService.create_or_update_permission(
        recipient, plan, permission_level=PermissionLevel.VIEWER, object_attr="relation"
    )

    client.force_login(owner)
    assert [row["relation_id"] for row in _search(client, "relation_search", "Surprise")] == [
        str(plan.relation_id)
    ]

    client.force_login(recipient)
    assert _search(client, "relation_search", "Surprise") == []


@pytest.mark.django_db
def test_event_search_carries_the_birthday_summary(client, viewer):
    birthday = Event.objects.get_birthday_event()

    rows = _search(client, "event_search", "Birthday")

    row = next(row for row in rows if row["event_id"] == str(birthday.event_id))
    assert row["date_summary"] == "Repeats yearly, on the recipient's birthday"
    assert row["schedule_display"] == row["date_summary"]


@pytest.mark.django_db
def test_event_search_by_translated_name(client, viewer):
    Event.objects.get_birthday_event()

    with translation.override("fr"):
        rows = _search(client, "event_search", "anniv")

    assert [row["name"] for row in rows] == ["Anniversaire"]


@pytest.mark.django_db
def test_relation_search_by_translated_event_name(client, viewer):
    RelationFactory(event=Event.objects.get_birthday_event(), shared_with=[viewer])

    with translation.override("fr"):
        rows = _search(client, "relation_search", "anniv")

    assert [row["event_name"] for row in rows] == ["Anniversaire"]
