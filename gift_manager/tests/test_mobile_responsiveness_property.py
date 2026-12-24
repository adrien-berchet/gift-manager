"""Pages keep the viewport declaration that phones need."""

import pytest
from django.urls import reverse


@pytest.mark.django_db
@pytest.mark.parametrize("url_name", ["home", "persons", "gifts", "events"])
def test_page_declares_a_responsive_viewport(authenticated_client, url_name):
    response = authenticated_client.get(reverse(f"gift_manager:{url_name}"))

    assert response.status_code == 200
    assert 'name="viewport" content="width=device-width' in response.content.decode()
