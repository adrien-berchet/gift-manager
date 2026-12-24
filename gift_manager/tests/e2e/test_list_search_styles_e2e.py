"""Browser tests for the styles of the list search and filters."""

import pytest
from django.urls import reverse
from playwright.sync_api import Page
from playwright.sync_api import expect

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.frontend,
    pytest.mark.e2e,
]

def _open_gift_list(page: Page, live_server, theme: str, color_scheme: str) -> None:
    page.emulate_media(color_scheme=color_scheme)
    page.add_init_script(f"localStorage.setItem('theme', '{theme}')")
    page.goto(f"{live_server.url}/accounts/login/", wait_until="domcontentloaded")
    page.fill('input[name="login"]', "alice")
    page.fill('input[name="password"]', "alice_password")
    page.click('button[type="submit"]')
    page.wait_for_url(lambda url: "/accounts/login/" not in url, timeout=30_000)
    page.goto(f"{live_server.url}{reverse('gift_manager:gifts')}")
    page.locator("details[id$='-advanced-tools'] > summary").click()
    expect(page.locator(".search-result-count")).to_be_attached()


def test_search_dialog_shows_one_magnifier_on_list_pages(page: Page, live_server, seed_data_e2e):
    _open_gift_list(page, live_server, "light", "light")

    wrapper = page.locator("#searchModal .search-input-wrapper")

    expect(wrapper.locator("i.fa-search")).to_have_count(1)
    assert wrapper.evaluate("el => getComputedStyle(el, '::before').content") == "none"
