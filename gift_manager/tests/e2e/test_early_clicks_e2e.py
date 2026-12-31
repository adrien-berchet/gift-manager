"""End-to-end tests of buttons clicked as soon as they appear, while the page still loads."""

import re

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Page
from playwright.sync_api import Route
from playwright.sync_api import expect

from gift_manager.secret_santa import service
from gift_manager.tests.e2e.base_test import BaseE2ETest

DESKTOP = {"width": 1400, "height": 900}
PHONE = {"width": 390, "height": 844}

# Clicks inside the page: Playwright's own click only comes once the button is stable on screen,
# when the scripts of a fast local server may already be there.
CLICK_WHEN_PARSED = """
    (selector) => {
        new MutationObserver((mutations, observer) => {
            const button = document.querySelector(selector);
            if (!button) return;
            observer.disconnect();
            button.click();
        }).observe(document, { childList: true, subtree: true });
    }
"""


def open_page_stalled_at(page: Page, url: str, marker: str) -> list[Route]:
    """Open a page whose HTML has only arrived up to the marker.

    The browser stops reading the page at a script that has no answer yet: the returned list
    holds its request, and answering it lets the rest of the page in.
    """
    html = page.request.get(url).text()
    before, found, after = html.partition(marker)
    assert found, f"{marker} is not in the page"
    held: list[Route] = []

    def hold(route: Route) -> None:
        held.append(route)

    page.route("**/stalled.js", hold)
    stalled_html = f'{before}<script src="/stalled.js"></script>{marker}{after}'
    page.route(url, lambda route: route.fulfill(body=stalled_html, content_type="text/html"))
    page.goto(url, wait_until="commit")
    return held


class TestEarlyClicksE2E(BaseE2ETest):
    @pytest.mark.parametrize(
        ("viewport", "button", "opened"),
        [
            pytest.param(
                DESKTOP, "#navbarMoreDropdown", "[aria-labelledby=navbarMoreDropdown]", id="menu"
            ),
            pytest.param(DESKTOP, ".navbar-collapse .search-trigger", "#searchModal", id="modal"),
            pytest.param(PHONE, "button.navbar-toggler", "#navbarSupportedContent", id="collapse"),
            pytest.param(PHONE, "#bottom-nav-create", "#quickCreateSheet", id="offcanvas"),
        ],
    )
    def test_button_of_every_page(
        self, page: Page, live_server, seed_data_e2e, viewport, button, opened
    ):
        self.login_as_user(page, live_server, seed_data_e2e.alice, "alice_password")
        page.set_viewport_size(viewport)

        page.add_init_script(f"({CLICK_WHEN_PARSED})({button!r})")
        page.goto(f"{live_server.url}{reverse('gift_manager:home')}")

        expect(page.locator(opened)).to_be_visible()

    @pytest.mark.parametrize(
        ("viewport", "button", "next_html", "opened"),
        [
            pytest.param(
                DESKTOP, ".navbar-collapse .search-trigger", "</nav>", "#searchModal", id="search"
            ),
            pytest.param(
                PHONE,
                "#bottom-nav-create",
                '<i class="fas fa-users" aria-hidden="true"></i><span>',
                "#quickCreateSheet",
                id="create",
            ),
        ],
    )
    def test_button_when_nothing_after_it_has_arrived(
        self, page: Page, live_server, seed_data_e2e, viewport, button, next_html, opened
    ):
        self.login_as_user(page, live_server, seed_data_e2e.alice, "alice_password")
        page.set_viewport_size(viewport)

        open_page_stalled_at(page, f"{live_server.url}{reverse('gift_manager:home')}", next_html)
        page.locator(button).click()

        expect(page.locator(opened)).to_be_visible()

    def test_button_while_the_page_still_arrives(self, page: Page, live_server, seed_data_e2e):
        exchange = service.create_exchange(
            seed_data_e2e.alice, name="Office 2026", exchange_date=timezone.localdate()
        )
        for name in ("Ann", "Ben", "Cid"):
            service.add_participant(exchange, name=name)
        service.run_draw(exchange)
        self.login_as_user(page, live_server, seed_data_e2e.alice, "alice_password")
        detail = reverse("gift_manager:secret_santa_detail", args=[exchange.exchange_id])

        open_page_stalled_at(page, f"{live_server.url}{detail}", "</main>")
        page.locator(".secret-santa-close-button").click()

        expect(page.locator("#closeModal")).to_be_visible()

    def test_tab_whose_pane_has_not_arrived(self, page: Page, live_server, seed_data_e2e):
        family = seed_data_e2e.groups["family"]
        self.login_as_user(page, live_server, seed_data_e2e.alice, "alice_password")
        detail = reverse("gift_manager:person_group_detail", args=[family.group_id])
        held = open_page_stalled_at(page, f"{live_server.url}{detail}", "<!-- Tabs content -->")

        page.locator("#gifts-tab").click()
        expect(page.locator("#gifts-tab")).to_have_class(re.compile(r"\bactive\b"))
        assert page.locator("#gifts-list").count() == 0
        held[0].fulfill(body="", content_type="text/javascript")

        expect(page.locator("#gifts-list")).to_be_visible()
        # A pane that has not faded in counts as visible
        expect(page.locator("#gifts-list")).to_have_css("opacity", "1")
        expect(page.locator("#persons-list")).to_be_hidden()
