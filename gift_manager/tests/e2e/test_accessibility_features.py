"""Accessibility feature tests for the modern UX interface.

These tests verify that the application meets accessibility standards
including keyboard navigation, screen reader support, and ARIA compliance.
"""

import re

import pytest
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.tests.e2e.base_test import BaseE2ETest


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.accessibility
class TestKeyboardAccessibility(BaseE2ETest):
    """Test keyboard navigation and accessibility features."""

    def test_modal_keyboard_navigation(self, page: Page, live_server, test_user, sample_persons):
        """The keyboard reaches both buttons of a modal, and Escape closes it."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        self.click_quick_action(page, 0, "delete")
        self.wait_for_modal(page)

        modal = page.locator("#confirmModal")
        expect(modal.locator(":focus")).to_have_count(1)

        reached = set()
        for _ in range(5):
            page.keyboard.press("Tab")
            reached.add(modal.locator(":focus").inner_text().strip())
        assert {"Cancel", "Delete"} <= reached

        page.keyboard.press("Escape")
        expect(modal).not_to_be_visible()

    def test_panel_keyboard_navigation(self, page: Page, live_server, test_user, sample_persons):
        """Test keyboard navigation within slide panels."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Open edit panel
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)

        panel = page.locator("#editPanel")
        expect(panel).to_be_visible()

        # Opening the panel keeps focus on Close to avoid scrolling or opening a keyboard.
        first_name_field = panel.locator("[name='first_name']")
        expect(first_name_field).to_be_visible()
        expect(panel.locator(".btn-close")).to_be_focused()

        # Tab enters the loaded form and then moves through its fields.
        page.keyboard.press("Tab")
        expect(first_name_field).to_be_focused()
        page.keyboard.press("Tab")

        family_name_field = panel.locator("[name='family_name']")
        expect(family_name_field).to_be_focused()

        # Test Escape key closes panel
        page.keyboard.press("Escape")
        expect(panel).not_to_be_visible()

    def test_enter_opens_the_focused_action(
        self, page: Page, live_server, test_user, sample_persons
    ):
        """Pressing Enter on an action of a row opens its panel."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        self.get_list_items(page).first.locator("[data-action='edit']").focus()
        page.keyboard.press("Enter")

        self.wait_for_panel(page)

    def test_enter_submits_the_form(self, page: Page, live_server, test_user):
        """Pressing Enter in a field saves the form of the panel."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        self.get_create_button(page).click()
        self.wait_for_panel(page)

        panel = page.locator("#editPanel")
        panel.locator("[name='first_name']").fill("Keyboard Test")
        panel.locator("[name='family_name']").fill("User")
        page.keyboard.press("Enter")

        expect(panel).not_to_be_visible()
        expect(self.get_list_items(page).filter(has_text="Keyboard Test")).to_have_count(1)

    def test_skip_links(self, page: Page, live_server, test_user):
        """Test skip links for keyboard navigation."""
        self.login_as_user(page, live_server, test_user)
        page.goto(f"{live_server.url}/")

        # Test skip to main content link
        skip_link = page.locator("a[href='#main-content'], a[href='#main']").first
        # Skip links are often hidden until focused
        skip_link.focus()
        expect(skip_link).to_be_visible()

        # Activate skip link
        page.keyboard.press("Enter")

        # Focus should move to main content
        main_content = page.locator("#main-content, #main, main, .main-content")
        # Focus should be within or on main content area
        focus_is_in_main = main_content.first.evaluate(
            "main => main === document.activeElement || main.contains(document.activeElement)"
        )
        assert focus_is_in_main


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.accessibility
class TestARIACompliance(BaseE2ETest):
    """Test ARIA attributes and screen reader support."""

    def test_modal_aria_attributes(self, page: Page, live_server, test_user, sample_persons):
        """Test ARIA attributes on modal dialogs."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        self.click_quick_action(page, 0, "delete")
        self.wait_for_modal(page)

        dialog = page.get_by_role("dialog", name="Confirm Deletion")
        expect(dialog).to_be_visible()
        expect(dialog).to_have_attribute("aria-modal", "true")

    def test_form_fields_have_accessible_names(self, page: Page, live_server, test_user):
        """Every visible field of the panel has a label."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        self.get_create_button(page).click()
        self.wait_for_panel(page)

        fields = page.locator("#editPanel form").locator(
            "input:visible, select:visible, textarea:visible"
        )
        expect(fields.first).to_be_visible()
        for field in fields.all():
            expect(field).to_have_accessible_name(re.compile(r"\w"))

    def test_button_aria_attributes(self, page: Page, live_server, test_user, sample_persons):
        """Test ARIA attributes on buttons and interactive elements."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Test action buttons
        action_buttons = page.locator("[data-action]")
        for i in range(min(5, action_buttons.count())):
            button = action_buttons.nth(i)

            # Buttons should have accessible names
            aria_label = button.get_attribute("aria-label")
            button_text = button.text_content()
            title = button.get_attribute("title")

            assert aria_label or button_text or title, "Buttons should have accessible names"

        # Test toggle buttons (if any)
        toggle_buttons = page.locator("[aria-pressed], .btn-toggle")
        for i in range(toggle_buttons.count()):
            button = toggle_buttons.nth(i)
            aria_pressed = button.get_attribute("aria-pressed")
            if aria_pressed:
                assert aria_pressed in ["true", "false"], (
                    "Toggle buttons should have aria-pressed='true' or 'false'"
                )

    def test_bulk_checkboxes_have_accessible_names(
        self, page: Page, live_server, test_user, sample_persons
    ):
        """Every checkbox of a bulk selection says which row it selects."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        checkboxes = self.show_bulk_selection_checkboxes(page)

        expect(checkboxes).to_have_count(len(sample_persons))
        for checkbox in checkboxes.all():
            expect(checkbox).to_have_accessible_name(re.compile(r"\w"))


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.accessibility
class TestScreenReaderSupport(BaseE2ETest):
    """Test screen reader support and announcements."""

    def test_form_error_announcements(self, page: Page, live_server, test_user):
        """Test that form validation errors are announced to screen readers."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        self.get_create_button(page).click()
        self.wait_for_panel(page)

        panel = page.locator("#editPanel")
        # Let the empty form reach Django rather than stop at the validation of the browser
        panel.locator("form").evaluate("form => { form.noValidate = true; }")
        self.submit_panel_form(page)

        expect(panel.get_by_role("alert").filter(visible=True)).to_contain_text(
            "Please correct the errors below."
        )
        expect(panel.locator("#id_first_name_error")).to_be_visible()


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.accessibility
class TestVisibility(BaseE2ETest):
    """Test visual accessibility features."""

    def test_focus_indicators(self, page: Page, live_server, test_user, sample_persons):
        """A button focused with the keyboard has an outline."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        button = self.get_list_items(page).first.locator("[data-action='edit']")
        expect(button).to_have_css("outline-style", "none")

        # Browsers show the focus ring only once the keyboard is in use
        page.keyboard.press("Tab")
        button.focus()

        expect(button).to_have_css("outline-style", "solid")

    def test_button_sizing(self, page: Page, live_server, test_user, sample_persons):
        """The buttons of the page and of a row are not too small to click."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        for area in (page.locator(".page-header-actions"), self.get_list_items(page).first):
            buttons = area.locator(".btn:visible")
            expect(buttons.first).to_be_visible()
            for button in buttons.all():
                box = button.bounding_box()
                assert box["width"] >= 24
                assert box["height"] >= 24
