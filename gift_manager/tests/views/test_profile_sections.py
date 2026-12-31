"""The profile is split into sections, each with its own address."""

import pytest
from django.urls import reverse

from gift_manager.models import Profile
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

SECTIONS = ["tastes", "friends", "reminders", "preferences", "account"]


def _url(section):
    return reverse(f"gift_manager:profile_{section}")


@pytest.mark.parametrize("section", SECTIONS)
def test_a_section_links_to_all_the_others_and_marks_itself(authenticated_client, section):
    content = authenticated_client.get(_url(section)).content.decode()

    for other in SECTIONS:
        assert f'href="{_url(other)}"' in content
    assert content.count('aria-current="page"') == 1
    assert f'href="{_url(section)}" aria-current="page"' in content


@pytest.mark.parametrize("section", ["detail", *SECTIONS])
def test_a_section_requires_login(client, section):
    response = client.get(_url(section))

    assert response.status_code == 302
    assert "login" in response.url


def _states(client):
    return [item["state"] for item in client.get(_url("detail")).context["sections"]]


def test_the_menu_shows_the_state_of_the_sections(authenticated_client, user):
    assert "0 friends" in _states(authenticated_client)
    assert "Emails off" in _states(authenticated_client)

    user.profile.friends.add(UserFactory().profile)
    Profile.objects.filter(user=user).update(digest_frequency=Profile.DIGEST_DAILY)

    assert "1 friend" in _states(authenticated_client)
    assert "Daily" in _states(authenticated_client)


def test_the_reminder_emails_section_shows_the_readable_address(authenticated_client, user):
    content = authenticated_client.get(_url("reminders")).content.decode()

    assert user.profile.email in content


def test_the_password_can_be_changed_from_the_account_section(authenticated_client):
    content = authenticated_client.get(_url("account")).content.decode()

    assert f'href="{reverse("account_change_password")}"' in content


def test_the_wishlist_is_in_the_more_menu(authenticated_client):
    content = authenticated_client.get(reverse("gift_manager:home")).content.decode()
    navigation = content[content.index('id="navigation"') : content.index('id="quickCreateSheet"')]

    assert f'href="{reverse("gift_manager:wishlist_list")}"' in navigation


def test_the_menu_page_is_not_named_after_a_section(authenticated_client):
    """A phone shows no section there."""
    content = authenticated_client.get(_url("detail")).content.decode()

    assert "<title>Gift Manager - My profile</title>" in content
    assert 'aria-current="page"' not in content


@pytest.mark.parametrize("url_name", ["account_change_password", "account_email"])
def test_the_account_pages_lead_back_to_the_account_section(authenticated_client, url_name):
    content = authenticated_client.get(reverse(url_name)).content.decode()

    assert f'href="{_url("account")}"' in content
