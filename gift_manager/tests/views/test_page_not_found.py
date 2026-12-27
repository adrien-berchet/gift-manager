"""An address that leads nowhere shows a page of the application, not a bare message."""

import pytest
from django.urls import reverse
from django.utils import translation

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("path", ["/fr/no-such-page/", "/fr/persons/999999/"])
def test_page_not_found_is_translated_and_leads_home(client, user, path):
    client.force_login(user)

    response = client.get(path)

    content = response.content.decode()
    assert response.status_code == 404
    assert "<h1>Page introuvable</h1>" in content
    assert 'id="navigation"' in content
    with translation.override("fr"):
        home = reverse("gift_manager:home")
    assert f'<a href="{home}" class="btn btn-primary">' in content


def test_page_not_found_works_without_an_account(client):
    response = client.get("/fr/no-such-page/")

    assert response.status_code == 404
    assert "<h1>Page introuvable</h1>" in response.content.decode()
