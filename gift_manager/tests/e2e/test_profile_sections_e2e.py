"""Browser tests for the profile menu: next to a section on a computer, alone on a phone."""

import pytest
from django.urls import reverse
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.tests.e2e.test_plan_coordination import login_as
from gift_manager.tests.e2e.test_plan_coordination import open_page

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.frontend,
    pytest.mark.e2e,
]


def test_a_computer_shows_the_menu_next_to_the_section(page: Page, live_server, seed_data_e2e):
    page.set_viewport_size({"width": 1280, "height": 800})
    login_as(page, live_server.url, "alice")
    open_page(page, live_server.url + reverse("gift_manager:profile_detail"))
    menu = page.get_by_role("navigation", name="Profile sections")

    expect(page.locator("#profile-preferences-form")).to_be_visible()
    menu.get_by_role("link", name="Reminders").click()

    expect(page.locator("#reminder-preferences-form")).to_be_visible()
    expect(menu).to_be_visible()


@pytest.mark.mobile
def test_a_phone_shows_the_menu_then_one_section(page: Page, live_server, seed_data_e2e):
    page.set_viewport_size({"width": 390, "height": 844})
    login_as(page, live_server.url, "alice")
    open_page(page, live_server.url + reverse("gift_manager:profile_detail"))
    menu = page.get_by_role("navigation", name="Profile sections")

    expect(page.locator("#profile-preferences-form")).to_be_hidden()
    menu.get_by_role("link", name="My tastes").click()

    expect(page.locator("#profile-preferences-form")).to_be_visible()
    expect(menu).to_be_hidden()
    page.locator("main").get_by_role("link", name="My profile").click()

    expect(menu).to_be_visible()


@pytest.mark.mobile
def test_the_list_display_choices_stay_in_their_card_on_a_narrow_phone(
    page: Page, live_server, seed_data_e2e
):
    page.set_viewport_size({"width": 320, "height": 640})
    login_as(page, live_server.url, "alice")
    open_page(page, live_server.url + reverse("gift_manager:profile_preferences"))

    overflow = page.locator(".view-preference-grid").evaluate(
        "el => el.scrollWidth - el.clientWidth"
    )

    assert overflow <= 0
