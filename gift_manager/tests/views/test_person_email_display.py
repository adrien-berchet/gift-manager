"""GM-AUD-006: person emails are displayed decoded, never as stored ciphertext."""

import pytest
from django.test import override_settings
from django.urls import reverse

from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import UserFactory
from gift_manager.views.person import PersonDeleteView

PLAIN_EMAIL = "visible@example.com"

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner():
    return UserFactory()


@pytest.fixture
def person(owner):
    person = PersonFactory(first_name="Ada", family_name="Lovelace")
    person.set_email(PLAIN_EMAIL)
    person.save()
    PermissionService.create_or_update_permission(
        owner, person, permission_level=PermissionLevel.OWNER
    )
    assert person.email_address.startswith("gAAAA")
    return person


def test_person_list_shows_decoded_email(client, owner, person):
    client.force_login(owner)

    response = client.get(reverse("gift_manager:persons"))

    assert response.status_code == 200
    (row,) = response.context["grid_data"]
    assert row[3] == PLAIN_EMAIL
    content = response.content.decode()
    assert PLAIN_EMAIL in content
    assert person.email_address not in content


def test_person_search_does_not_match_the_stored_ciphertext(client, owner, person):
    client.force_login(owner)
    fragment = person.email_address[10:30]

    found = client.get(reverse("gift_manager:global_search"), {"q": fragment})

    assert found.json()["results"] == []

    # Control: the same search does find this person by name
    by_name = client.get(reverse("gift_manager:global_search"), {"q": "Lovelace"})
    assert [result["title"] for result in by_name.json()["results"]] == ["Ada Lovelace"]


def test_person_list_renders_blank_for_missing_email(client, owner):
    person = PersonFactory(email_address=None)
    PermissionService.create_or_update_permission(
        owner, person, permission_level=PermissionLevel.OWNER
    )
    client.force_login(owner)

    response = client.get(reverse("gift_manager:persons"))

    (row,) = response.context["grid_data"]
    assert row[3] == ""


def test_entity_details_use_decoded_email(person):
    view = PersonDeleteView()
    view.object = person

    details = view.get_entity_details()

    assert any(PLAIN_EMAIL in detail for detail in details)
    assert not any(person.email_address in detail for detail in details)


@override_settings(USE_I18N=False)
def test_delete_confirmation_shows_decoded_email(client, owner, person):
    client.force_login(owner)
    url = reverse("gift_manager:person_delete", kwargs={"pk": person.person_id})

    response = client.get(url, HTTP_HX_REQUEST="true")
    content = response.content.decode()
    assert response.status_code == 200
    assert f"Email: {PLAIN_EMAIL}" in content
    assert person.email_address not in content

    response = client.get(url)
    content = response.content.decode()
    assert response.status_code == 200
    assert person.email_address not in content
