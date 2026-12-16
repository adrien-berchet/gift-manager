"""Tests for the "Learn more" links to Help and the gifts empty state."""

import pytest
from django.urls import reverse

from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import RelationFactory


def _help(topic, anchor=None):
    url = reverse("gift_manager:help_topic", args=[topic])
    return f"{url}#{anchor}" if anchor else url


def _html(client, url_name, query=""):
    return client.get(reverse(f"gift_manager:{url_name}") + query).content.decode()


@pytest.mark.django_db
class TestHelpLinks:
    """Empty states and intro lines link to their Help topic."""

    @pytest.mark.parametrize(
        ("url_name", "topic", "anchor"),
        [
            ("relations", "how-it-works", "gift-plans"),
            ("recipients", "how-it-works", "recipients"),
            ("wishlist_list", "wishlist", None),
            ("received_gift_list", "received-gifts", None),
            ("secret_santa_list", "secret-santa", None),
            ("share_objects", "friends-and-sharing", None),
            ("profile_detail", "wishlist", None),
            ("profile_detail", "quick-capture", None),
            ("profile_detail", "received-gifts", None),
        ],
    )
    def test_page_links_to_its_help_topic(self, authenticated_client, url_name, topic, anchor):
        """An empty account sees a Learn more link to the matching topic."""
        html = _html(authenticated_client, url_name)

        assert f'href="{_help(topic, anchor)}"' in html
        assert "help-learn-more" in html

    def test_event_page_links_to_the_event_recipients_topic(self, authenticated_client, user):
        """The recipients section of an event carries the Learn more link, on both surfaces."""
        event = EventFactory(shared_with=[user])
        url = reverse("gift_manager:event_detail", kwargs={"pk": event.event_id})

        for extra in ({}, {"HTTP_HX_REQUEST": "true"}):
            html = authenticated_client.get(url, **extra).content.decode()

            assert html.count(f'href="{_help("event-recipients")}"') == 1

    def test_how_it_works_links_to_the_event_recipients_topic(self, client):
        """The events section of the core page points to the dedicated topic."""
        html = client.get(_help("how-it-works")).content.decode()

        assert f'href="{_help("event-recipients")}"' in html

    def test_wishlist_has_a_single_learn_more_when_empty(self, authenticated_client):
        """The intro line carries the link, so the empty state does not repeat it."""
        html = _html(authenticated_client, "wishlist_list")

        assert html.count(f'href="{_help("wishlist")}"') == 1

    def test_received_gifts_has_a_single_learn_more_when_empty(self, authenticated_client):
        """Same for received gifts."""
        html = _html(authenticated_client, "received_gift_list")

        assert html.count(f'href="{_help("received-gifts")}"') == 1


LIST_BODY_HIDDEN = '<div id="gift-list-body" hidden>'
LIST_BODY_SHOWN = '<div id="gift-list-body">'
EMPTY_STATE_HIDDEN = 'id="gift-empty-state" hidden'


@pytest.mark.django_db
class TestGiftListEmptyState:
    """The gift list renders both its grid and its empty state, and shows one of them."""

    def test_gift_list_shows_empty_state_without_gifts(self, authenticated_client):
        """No accessible gift: the empty state shows, the grid is there but hidden."""
        html = _html(authenticated_client, "gifts")

        assert LIST_BODY_HIDDEN in html
        assert 'id="gift-grid"' in html
        assert "No gifts yet." in html
        assert EMPTY_STATE_HIDDEN not in html
        assert f'href="{reverse("gift_manager:gift_create")}"' in html
        assert f'href="{_help("how-it-works", "gifts")}"' in html

    def test_gift_list_shows_grid_with_gifts(self, authenticated_client, user):
        """With an accessible gift the grid shows and the empty state is hidden."""
        GiftFactory(shared_with=[user])

        html = _html(authenticated_client, "gifts")

        assert LIST_BODY_SHOWN in html
        assert EMPTY_STATE_HIDDEN in html

    def test_unassigned_filter_with_no_match_keeps_grid(self, authenticated_client, user):
        """The empty state depends on accessible gifts, not on the filter."""
        gift = GiftFactory()
        create_or_update_permission(user, gift, permission_level=PermissionLevel.OWNER)
        plan = RelationFactory(gift=gift)
        create_or_update_permission(user, plan, permission_level=PermissionLevel.OWNER)

        html = _html(authenticated_client, "gifts", "?unassigned=1")

        assert LIST_BODY_SHOWN in html
        assert EMPTY_STATE_HIDDEN in html

    def test_grid_scripts_load_without_gifts(self, authenticated_client):
        """The grid is set up even when empty, so a first gift can appear without a reload."""
        html = _html(authenticated_client, "gifts")

        assert 'id="grid-data"' in html
        assert "gift-empty-state.js" in html
        assert "location.reload" not in html
