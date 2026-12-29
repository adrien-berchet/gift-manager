"""Browser tests of the sign-up form."""

import re

import pytest
from django.urls import reverse
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.tests.e2e.test_received_gift_e2e import open_page


@pytest.mark.frontend
@pytest.mark.e2e
def test_password_can_be_shown_and_hidden(page: Page, live_server, db):
    page.set_viewport_size({"width": 320, "height": 640})
    open_page(page, live_server.url + reverse("account_signup"))
    password = page.locator("#id_password1")
    expect(password).to_have_attribute("type", "password")

    page.get_by_role("button", name="Show the password").click()
    expect(password).to_have_attribute("type", "text")

    page.get_by_role("button", name="Hide the password").click()
    expect(password).to_have_attribute("type", "password")
    assert page.evaluate("document.documentElement.scrollWidth") <= 320


@pytest.mark.frontend
@pytest.mark.e2e
def test_shown_password_is_readable_on_a_small_phone(page: Page, live_server, db):
    page.set_viewport_size({"width": 320, "height": 640})
    open_page(page, live_server.url + reverse("account_signup"))
    password = page.locator("#id_password1")

    password.fill("a-password-14c")
    page.get_by_role("button", name="Show the password").click()

    # The text scrolls inside the field when it does not fit
    assert password.evaluate("input => input.scrollWidth <= input.clientWidth")


@pytest.mark.frontend
@pytest.mark.e2e
def test_only_the_server_says_that_a_new_password_is_valid(page: Page, live_server, db):
    open_page(page, live_server.url + reverse("account_signup"))

    page.locator("#id_username").fill("camille")
    password = page.locator("#id_password1")
    password.fill("123")
    password.blur()

    expect(page.locator("#id_username")).to_have_class(re.compile("is-valid"))
    expect(password).not_to_have_class(re.compile("is-valid"))


@pytest.mark.frontend
@pytest.mark.e2e
def test_error_of_the_password_leaves_the_button_next_to_the_field(page: Page, live_server, db):
    open_page(page, live_server.url + reverse("account_signup"))

    for _ in range(2):
        page.get_by_role("button", name="Create my account").click()

    group = page.locator(".form-group", has=page.locator("#id_password1"))
    expect(group.get_by_text("This field is required")).to_have_count(1)
    field = page.locator("#id_password1").bounding_box()
    button = page.get_by_role("button", name="Show the password").bounding_box()
    assert button["y"] == pytest.approx(field["y"], abs=1)
