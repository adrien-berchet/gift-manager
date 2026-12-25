"""Mobile device interaction tests for the modern UX interface.

These tests verify that the application works correctly on mobile devices
with touch interactions, responsive design, and mobile-specific behaviors.
"""

import re

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.tests.e2e.base_test import BaseE2ETest


def tap_or_click(locator):
    """Use touch tap when available, otherwise fall back to mouse click."""
    try:
        locator.tap()
    except PlaywrightError as exc:
        if "does not support tap" not in str(exc):
            raise
        locator.click()


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.mobile
class TestMobileDeviceInteractions(BaseE2ETest):
    """Test mobile device interactions and responsive behavior."""

    def setup_method(self):
        """Set up mobile-specific test configuration."""
        super().setup_method()
        self.mobile_timeout = 8000  # Mobile may be slower

    def test_mobile_modal_behavior(self, page: Page, live_server, test_user, sample_persons):
        """Test that modals work correctly on mobile devices."""
        # Set mobile viewport
        page.set_viewport_size({"width": 375, "height": 667})

        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Test delete confirmation modal on mobile
        self.click_quick_action(page, 0, "delete")
        self.wait_for_modal(page)

        modal = page.locator("#confirmModal")
        expect(modal).to_be_visible()

        # Verify modal adapts to mobile screen
        modal_dialog = modal.locator(".modal-dialog")
        dialog_box = modal_dialog.bounding_box()
        viewport_size = page.viewport_size

        # Modal should fit within mobile viewport with margins
        assert dialog_box["width"] <= viewport_size["width"], "Modal should fit mobile width"
        assert dialog_box["x"] >= 0, "Modal should not overflow the left edge"

        # Test touch interaction to close modal
        page.keyboard.press("Escape")
        expect(modal).not_to_be_visible()

    def test_mobile_slide_panel_behavior(self, page: Page, live_server, test_user, sample_persons):
        """Test that slide panels adapt to mobile screens."""
        # Set mobile viewport
        page.set_viewport_size({"width": 375, "height": 667})

        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Test edit panel on mobile
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)

        panel = page.locator("#editPanel")
        expect(panel).to_be_visible()

        # Verify panel adapts to mobile (should be full-screen or nearly full-screen)
        panel_box = panel.bounding_box()
        viewport_size = page.viewport_size

        # On mobile, panel should take most or all of the screen width
        width_ratio = panel_box["width"] / viewport_size["width"]
        assert width_ratio >= 0.8, (
            f"Panel should take at least 80% of mobile width, got {width_ratio:.2f}"
        )

        # Test form interaction on mobile
        first_name_field = panel.locator("[name='first_name']")
        expect(first_name_field).to_be_visible()

        # Test touch interaction
        tap_or_click(first_name_field)
        expect(first_name_field).to_be_focused()

        # Test virtual keyboard handling
        first_name_field.fill("Mobile Test User")
        expect(first_name_field).to_have_value("Mobile Test User")

        # Close panel
        self.close_panel(page)

    def test_mobile_keyboard_handling(self, page: Page, live_server, test_user):
        """Test virtual keyboard handling on mobile devices."""
        # Set mobile viewport
        page.set_viewport_size({"width": 375, "height": 667})

        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Open create form
        create_btn = self.get_create_button(page)
        tap_or_click(create_btn)
        self.wait_for_panel(page)

        panel = page.locator("#editPanel")
        expect(panel).to_be_visible()

        # Test form field interaction with virtual keyboard
        first_name_field = panel.locator("[name='first_name']")
        tap_or_click(first_name_field)
        expect(first_name_field).to_be_focused()

        # Simulate virtual keyboard appearance by checking viewport changes
        # Note: Playwright may not fully simulate virtual keyboard behavior
        first_name_field.fill("Mobile User")
        expect(first_name_field).to_have_value("Mobile User")

        # Test moving between fields
        family_name_field = panel.locator("[name='family_name']")
        tap_or_click(family_name_field)
        expect(family_name_field).to_be_focused()

        family_name_field.fill("Test")
        expect(family_name_field).to_have_value("Test")

        # Test form submission
        submit_btn = panel.locator("button[type='submit']")
        tap_or_click(submit_btn)

        # Wait for form submission
        self.wait_for_ajax_complete(page)
        expect(panel).not_to_be_visible()

    def test_mobile_navigation_menu(self, page: Page, live_server, test_user):
        """The menu button opens the navigation, whose links change the page."""
        page.set_viewport_size({"width": 375, "height": 667})
        self.login_as_user(page, live_server, test_user)
        page.goto(f"{live_server.url}/")

        tap_or_click(page.locator(".navbar-toggler"))
        tap_or_click(page.locator(".navbar-collapse.show #navbarMoreDropdown"))
        tap_or_click(page.locator(".dropdown-menu.show a[href$='/events/']"))

        expect(page).to_have_url(re.compile(r"/events/$"))

    def test_mobile_list_interactions(self, page: Page, live_server, test_user, sample_persons):
        """Rows are tall enough to touch and can be searched."""
        page.set_viewport_size({"width": 375, "height": 667})
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        rows = self.get_list_items(page)
        expect(rows).to_have_count(len(sample_persons))
        assert rows.first.bounding_box()["height"] >= 40

        search_input = page.locator("#person-grid-search")
        tap_or_click(search_input)
        expect(search_input).to_be_focused()
        search_input.fill("Alice")

        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("Alice")

    def test_mobile_bulk_operations(self, page: Page, live_server, test_user, sample_persons):
        """The bulk toolbar fits the screen of a phone."""
        page.set_viewport_size({"width": 375, "height": 667})
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        self.select_bulk_items(page, [0, 1, 2])

        toolbar = self.get_bulk_toolbar(page)
        expect(toolbar).to_be_visible()
        assert toolbar.bounding_box()["width"] <= 375

    def test_mobile_touch_targets(self, page: Page, live_server, test_user, sample_persons):
        """The buttons of a row are large enough to touch."""
        page.set_viewport_size({"width": 375, "height": 667})
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        buttons = self.get_list_items(page).first.locator(".btn:visible")
        expect(buttons.first).to_be_visible()
        for button in buttons.all():
            box = button.bounding_box()
            assert box["width"] >= 40
            assert box["height"] >= 40

    @pytest.mark.slow
    def test_mobile_performance(
        self, page: Page, live_server, test_user, sample_persons, browser_name: str
    ):
        """Test performance characteristics on mobile devices."""
        if browser_name != "chromium":
            pytest.skip("CDP CPU throttling is only supported by Chromium")

        # Set mobile viewport with slower CPU simulation
        page.set_viewport_size({"width": 375, "height": 667})

        # Simulate slower mobile CPU
        client = page.context.new_cdp_session(page)
        client.send("Emulation.setCPUThrottlingRate", {"rate": 4})  # 4x slower

        try:
            self.login_as_user(page, live_server, test_user)

            # Measure page load time on mobile
            start_time = page.evaluate("performance.now()")
            self.navigate_to_entity_list(page, live_server, "persons")
            end_time = page.evaluate("performance.now()")

            load_time = end_time - start_time
            # Mobile should still load reasonably fast even with throttling
            assert load_time < 10000, (
                f"Mobile page load took {load_time}ms, should be under 10000ms"
            )

            # Time the app in the page, from the Delete click to the end of the modal's fade-in, so
            # neither the overflow menu, the Playwright round trips nor wait_for_modal's settle
            # delay counts against the budget
            delete_btn = self.reveal_row_action(self.get_list_items(page).nth(0), "delete")
            expect(delete_btn).to_be_enabled()
            delete_btn.evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")
            delete_btn.evaluate(
                """button => {
                    window.modalOpenTime = new Promise(resolve => {
                        let clickedAt;
                        button.addEventListener('click', () => { clickedAt = performance.now(); },
                                                {capture: true, once: true});
                        document.getElementById('confirmModal').addEventListener(
                            'shown.bs.modal', () => resolve(performance.now() - clickedAt), {once: true});
                    });
                }"""
            )
            delete_btn.click()
            self.wait_for_modal(page)
            # null if the modal never reported its end of transition
            modal_time = page.evaluate(
                "Promise.race([window.modalOpenTime,"
                " new Promise(resolve => setTimeout(() => resolve(null), 5000))])"
            )
            assert modal_time is not None, "#confirmModal never fired shown.bs.modal"
            assert modal_time < 2000, (
                f"Mobile modal open took {modal_time}ms, should be under 2000ms"
            )

        finally:
            # Reset CPU throttling
            client.send("Emulation.setCPUThrottlingRate", {"rate": 1})

    def test_mobile_orientation_changes(self, page: Page, live_server, test_user, sample_persons):
        """Test behavior during orientation changes."""
        self.login_as_user(page, live_server, test_user)

        # Start in portrait orientation before navigating to avoid a desktop-to-mobile resize race
        page.set_viewport_size({"width": 375, "height": 667})
        self.navigate_to_entity_list(page, live_server, "persons")
        page.wait_for_selector('#person-grid:not([aria-busy="true"]) .gridjs-tbody .gridjs-tr')

        # Open edit panel in portrait
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)

        panel = page.locator("#editPanel")
        expect(panel).to_be_visible()

        portrait_box = panel.bounding_box()

        # Change to landscape orientation
        page.set_viewport_size({"width": 667, "height": 375})
        page.wait_for_timeout(500)  # Allow for orientation change

        # Panel should still be visible and adapt
        expect(panel).to_be_visible()
        landscape_box = panel.bounding_box()

        # Panel dimensions should adapt to new orientation
        assert (
            landscape_box["width"] != portrait_box["width"]
            or landscape_box["height"] != portrait_box["height"]
        ), "Panel should adapt to orientation change"

        # Form should still be functional
        first_name_field = panel.locator("[name='first_name']")
        expect(first_name_field).to_be_visible()
        expect(first_name_field).to_be_editable()

    def test_mobile_network_conditions(
        self, page: Page, live_server, test_user, sample_persons, browser_name: str
    ):
        """Test behavior under mobile network conditions."""
        if browser_name != "chromium":
            pytest.skip("CDP network emulation is only supported by Chromium")

        # Set mobile viewport
        page.set_viewport_size({"width": 375, "height": 667})

        # Simulate slow 3G network
        client = page.context.new_cdp_session(page)
        client.send(
            "Network.emulateNetworkConditions",
            {
                "offline": False,
                "downloadThroughput": 1.5 * 1024 * 1024 / 8,  # 1.5 Mbps
                "uploadThroughput": 750 * 1024 / 8,  # 750 Kbps
                "latency": 40,  # 40ms latency
            },
        )

        try:
            self.login_as_user(page, live_server, test_user)
            self.navigate_to_entity_list(page, live_server, "persons")

            self.click_quick_action(page, 0, "edit")

            expect(page.locator("#editPanel [name='first_name']")).to_be_visible(
                timeout=self.mobile_timeout
            )

        finally:
            # Reset network conditions
            client.send(
                "Network.emulateNetworkConditions",
                {"offline": False, "downloadThroughput": -1, "uploadThroughput": -1, "latency": 0},
            )


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.mobile
class TestTabletInteractions(BaseE2ETest):
    """Test tablet-specific interactions and responsive behavior."""

    def test_tablet_layout_adaptation(self, page: Page, live_server, test_user, sample_persons):
        """Test that the interface adapts properly to tablet screens."""
        # Set tablet viewport (iPad size)
        page.set_viewport_size({"width": 820, "height": 1024})

        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Test that layout uses tablet space effectively
        list_container = page.locator(".list-container")
        expect(list_container).to_be_visible()

        container_box = list_container.bounding_box()
        viewport_size = page.viewport_size

        # Should use most of the tablet width
        width_ratio = container_box["width"] / viewport_size["width"]
        assert width_ratio >= 0.8, (
            f"List should use at least 80% of tablet width, got {width_ratio:.2f}"
        )

        # Test slide panel behavior on tablet
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)

        panel = page.locator("#editPanel")
        expect(panel).to_be_visible()

        panel_box = panel.bounding_box()

        # Panel should be appropriately sized for tablet (not full-screen like mobile)
        panel_width_ratio = panel_box["width"] / viewport_size["width"]
        assert 0.3 <= panel_width_ratio <= 0.7, (
            f"Panel width ratio {panel_width_ratio:.2f} should be between 0.3 and 0.7 on tablet"
        )

    def test_tablet_multitasking_behavior(self, page: Page, live_server, test_user, sample_persons):
        """Test behavior when tablet is in multitasking mode (split screen)."""
        # Simulate split-screen by using a narrower but tall viewport
        page.set_viewport_size({"width": 400, "height": 1024})

        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Interface should adapt to narrow width
        list_container = page.locator(".list-container")
        expect(list_container).to_be_visible()

        # Test that modals and panels work in constrained space
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)

        panel = page.locator("#editPanel")
        expect(panel).to_be_visible()

        panel_box = panel.bounding_box()
        viewport_size = page.viewport_size

        # Panel should fit within the constrained width
        assert panel_box["width"] <= viewport_size["width"], (
            "Panel should fit within split-screen width"
        )
        assert panel_box["x"] >= 0, "Panel should not extend beyond left edge"
        assert panel_box["x"] + panel_box["width"] <= viewport_size["width"], (
            "Panel should not extend beyond right edge"
        )
