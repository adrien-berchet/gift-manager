"""Browser tests for the styles of the list search and filters."""

import pytest
from django.urls import reverse
from django.utils import translation
from playwright.sync_api import Page
from playwright.sync_api import expect

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.frontend,
    pytest.mark.e2e,
]

FILTER_STYLES_JS = """
() => Object.fromEntries(
  [
    ['.search-result-count', 'color'],
    ['.filters-section .filter-section-label', 'color'],
    ['.column-filter-label', 'color'],
    ['.clear-filters-btn', 'background-color'],
    ['.clear-filters-btn', 'color'],
    ['.filters-section', 'border-top-color'],
    ['.empty-state-message', 'color'],
  ].map(([selector, property]) => [
    `${selector} ${property}`,
    getComputedStyle(document.querySelector(selector)).getPropertyValue(property),
  ])
)
"""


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
    expect(page.locator(".column-filter-label").first).to_be_attached()


def _filter_styles(page: Page) -> dict:
    # Settled colours, not a mid-transition frame
    page.add_style_tag(content="*, *::before, *::after { transition: none !important; }")
    page.locator("input[id$='-search']").first.fill("no gift has this name")
    expect(page.locator(".empty-state-message")).to_be_attached()
    return page.evaluate(FILTER_STYLES_JS)


def test_search_dialog_shows_one_magnifier_on_list_pages(page: Page, live_server, seed_data_e2e):
    _open_gift_list(page, live_server, "light", "light")

    wrapper = page.locator("#searchModal .search-input-wrapper")

    expect(wrapper.locator("i.fa-search")).to_have_count(1)
    assert wrapper.evaluate("el => getComputedStyle(el, '::before').content") == "none"


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_system_dark_mode_does_not_override_the_application_theme(
    page: Page, live_server, seed_data_e2e, theme
):
    _open_gift_list(page, live_server, theme, "light")
    with_light_system = _filter_styles(page)

    page.emulate_media(color_scheme="dark")

    assert page.evaluate(FILTER_STYLES_JS) == with_light_system


def test_application_dark_theme_styles_the_filters(page: Page, live_server, seed_data_e2e):
    _open_gift_list(page, live_server, "dark", "light")

    styles = _filter_styles(page)

    assert styles[".search-result-count color"] == "rgb(148, 163, 184)"
    assert styles[".filters-section .filter-section-label color"] == "rgb(148, 163, 184)"
    assert styles[".column-filter-label color"] == "rgb(148, 163, 184)"


def test_empty_search_is_explained_in_french(page: Page, live_server, seed_data_e2e):
    _open_gift_list(page, live_server, "light", "light")
    with translation.override("fr"):
        french_gifts = reverse("gift_manager:gifts")
    page.goto(f"{live_server.url}{french_gifts}")

    page.locator("input[id$='-search']").first.fill("no gift has this name")

    expect(page.locator(".empty-state-message")).to_have_text(
        "Aucun résultat ne correspond à votre recherche"
    )
