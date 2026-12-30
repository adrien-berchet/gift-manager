"""End-to-end tests of buttons clicked as soon as they appear, while the page still loads."""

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

    def test_button_whose_page_is_still_arriving(self, page: Page, live_server, seed_data_e2e):
        exchange = service.create_exchange(
            seed_data_e2e.alice, name="Office 2026", exchange_date=timezone.localdate()
        )
        for name in ("Ann", "Ben", "Cid"):
            service.add_participant(exchange, name=name)
        service.run_draw(exchange)
        self.login_as_user(page, live_server, seed_data_e2e.alice, "alice_password")
        detail = reverse("gift_manager:secret_santa_detail", args=[exchange.exchange_id])

        def send_up_to_the_content(route: Route) -> None:
            response = route.fetch()
            route.fulfill(response=response, body=response.text().partition("</main>")[0])

        page.route(f"**{detail}", send_up_to_the_content)
        page.goto(f"{live_server.url}{detail}")

        page.locator(".secret-santa-close-button").click()

        expect(page.locator("#closeModal")).to_be_visible()
