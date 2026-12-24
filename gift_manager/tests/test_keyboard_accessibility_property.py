"""Keyboard and screen reader support rendered by the server."""

import pytest
from django.urls import reverse

from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory


@pytest.mark.django_db
@pytest.mark.parametrize("entity_type", ["person", "gift", "event"])
def test_edit_panel_supports_keyboard_and_screen_readers(authenticated_client, user, entity_type):
    factory = {"person": PersonFactory, "gift": GiftFactory, "event": EventFactory}[entity_type]
    entity = factory()
    PermissionService.create_or_update_permission(
        user, entity, permission_level=PermissionLevel.OWNER
    )
    pk = getattr(entity, f"{entity_type}_id")

    response = authenticated_client.get(
        reverse(f"gift_manager:{entity_type}_edit", kwargs={"pk": pk}), HTTP_HX_REQUEST="true"
    )

    assert response.status_code == 200
    content = response.content.decode()
    assert "<form" in content
    assert "method=" in content
    assert "csrfmiddlewaretoken" in content
    assert 'type="submit"' in content
    assert 'data-keyboard-hint="Ctrl+S"' in content
    assert '(Ctrl+S)"' in content
    assert "aria-label=" in content
    assert 'role="status"' in content
    assert 'aria-live="polite"' in content


@pytest.mark.django_db
def test_pages_offer_skip_links_and_load_accessibility_assets(authenticated_client):
    response = authenticated_client.get(reverse("gift_manager:home"))

    assert response.status_code == 200
    content = response.content.decode()
    assert "accessibility.js" in content
    assert "accessibility.css" in content
    assert "skip-link" in content
    assert "Skip to main content" in content
    assert "Skip to navigation" in content
