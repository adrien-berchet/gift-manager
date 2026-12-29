"""Browser tests of the sign-up form."""

import pytest
from django.urls import reverse
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.tests.e2e.test_received_gift_e2e import open_page


@pytest.mark.frontend
@pytest.mark.e2e
def test_passwords_can_be_shown_and_hidden(page: Page, live_server, db):
    page.set_viewport_size({"width": 320, "height": 640})
    open_page(page, live_server.url + reverse("account_signup"))
    passwords = [page.locator(f"#id_password{number}") for number in (1, 2)]
    for password in passwords:
        expect(password).to_have_attribute("type", "password")

    page.get_by_role("button", name="Show the passwords").click()
    for password in passwords:
        expect(password).to_have_attribute("type", "text")

    page.get_by_role("button", name="Hide the passwords").click()
    for password in passwords:
        expect(password).to_have_attribute("type", "password")
    assert page.evaluate("document.documentElement.scrollWidth") <= 320
