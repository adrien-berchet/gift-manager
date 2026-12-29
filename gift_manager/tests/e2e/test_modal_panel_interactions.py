"""End-to-end tests for modal and panel interactions.

These tests verify that modals and slide panels work correctly with proper
animations, keyboard navigation, and accessibility features.
"""

import re

import pytest
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.tests.e2e.base_test import BaseE2ETest


class TestModalInteractions(BaseE2ETest):
    """Test modal dialog interactions and behaviors."""

    def test_delete_confirmation_modal_display(
        self, page: Page, live_server, test_user, sample_persons
    ):
        """Test that delete confirmation modal displays correctly."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Click delete button for first person
        self.click_quick_action(page, 0, "delete")

        # Wait for modal to appear
        self.wait_for_modal(page)

        # Verify modal structure and content
        modal = page.locator("#confirmModal")
        expect(modal).to_have_class(re.compile(r"\bmodal\b"))
        expect(modal).to_have_class(re.compile(r"\bshow\b"))

        # Check modal header
        modal_title = modal.locator(".modal-title")
        expect(modal_title).to_be_visible()
        expect(modal_title).to_contain_text("Confirm")

        # Check modal body contains entity information
        modal_body = modal.locator(".modal-body")
        expect(modal_body).to_be_visible()
        expect(modal_body).to_contain_text("delete")

        # Check modal footer has correct buttons
        cancel_btn = modal.locator(".btn-secondary")
        expect(cancel_btn).to_be_visible()
        expect(cancel_btn).to_contain_text("Cancel")

        confirm_btn = modal.locator(".btn-danger")
        expect(confirm_btn).to_be_visible()
        expect(confirm_btn).to_contain_text(re.compile("Delete|Confirm", re.IGNORECASE))

    def test_modal_cancel_behavior(self, page: Page, live_server, test_user, sample_persons):
        """Test that canceling a modal works correctly."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Get initial count
        initial_count = self.get_list_item_count(page)

        # Click delete button
        self.click_quick_action(page, 0, "delete")
        self.wait_for_modal(page)

        # Click cancel button
        modal = page.locator("#confirmModal")
        cancel_btn = modal.locator(".btn-secondary")
        cancel_btn.click()

        # Verify modal closes
        expect(modal).not_to_be_visible()

        # Verify no deletion occurred
        final_count = self.get_list_item_count(page)
        assert final_count == initial_count, "Item was deleted despite canceling"

    def test_modal_escape_key_closes(self, page: Page, live_server, test_user, sample_persons):
        """Test that Escape key closes modal."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Open modal
        self.click_quick_action(page, 0, "delete")
        self.wait_for_modal(page)

        # Press Escape key
        page.keyboard.press("Escape")

        # Verify modal closes
        modal = page.locator("#confirmModal")
        expect(modal).not_to_be_visible()

    def test_modal_backdrop_click_closes(self, page: Page, live_server, test_user, sample_persons):
        """Test that clicking modal backdrop closes modal."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Open modal
        self.click_quick_action(page, 0, "delete")
        self.wait_for_modal(page)

        # Click on backdrop (outside modal content)
        modal = page.locator("#confirmModal")
        modal_backdrop = modal.locator(".modal-backdrop")
        if modal_backdrop.count() > 0:
            modal_backdrop.click()
        else:
            # Click on modal itself but outside the content area
            modal.click(position={"x": 10, "y": 10})

        # Verify modal closes
        expect(modal).not_to_be_visible()


class TestPanelInteractions(BaseE2ETest):
    """Test slide panel (offcanvas) interactions and behaviors."""

    def test_edit_panel_display(self, page: Page, live_server, test_user, sample_persons):
        """Test that edit panel displays correctly."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Click edit button for first person
        self.click_quick_action(page, 0, "edit")

        # Wait for panel to appear
        self.wait_for_panel(page)

        # Verify panel structure and content
        panel = page.locator("#editPanel")
        expect(panel).to_have_class(re.compile(r"\boffcanvas\b"))
        expect(panel).to_have_class(re.compile(r"\bshow\b"))

        # Check panel header
        panel_title = panel.locator(".offcanvas-title")
        expect(panel_title).to_be_visible()
        expect(panel_title).to_contain_text("Edit person")

        # Check panel body contains form
        panel_body = panel.locator(".offcanvas-body")
        expect(panel_body).to_be_visible()

        form = panel_body.locator("form")
        expect(form).to_be_visible()

        # Check form has required fields
        first_name_field = form.locator("[name='first_name']")
        expect(first_name_field).to_be_visible()
        expect(first_name_field).not_to_have_value("")

        family_name_field = form.locator("[name='family_name']")
        expect(family_name_field).to_be_visible()
        expect(family_name_field).not_to_have_value("")

    def test_panel_form_submission(self, page: Page, live_server, test_user, sample_persons):
        """Test that panel form submission works correctly."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Click edit button
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)

        # Update form fields
        panel = page.locator("#editPanel")
        first_name_field = panel.locator("[name='first_name']")
        first_name_field.fill("Updated Name")

        # Submit form
        self.submit_panel_form(page)

        # Wait for panel to close and list to update
        self.wait_for_ajax_complete(page)
        expect(panel).not_to_be_visible()

        # Verify update was successful
        self.wait_for_list_update(page)
        expect(page.locator(".list-container")).to_contain_text("Updated Name")

    def test_panel_cancel_behavior(self, page: Page, live_server, test_user, sample_persons):
        """Test that canceling panel form works correctly."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Get original name
        original_name = page.locator(".list-container .entity-name").first.text_content()

        # Click edit button
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)

        # Make changes to form
        panel = page.locator("#editPanel")
        first_name_field = panel.locator("[name='first_name']")
        first_name_field.fill("Changed Name")

        # Close panel without saving
        self.close_panel(page)

        # Verify changes were not saved
        current_name = page.locator(".list-container .entity-name").first.text_content()
        assert current_name == original_name, "Changes were saved despite canceling"

    def test_panel_escape_key_closes(self, page: Page, live_server, test_user, sample_persons):
        """Test that Escape key closes panel."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Open panel
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)

        # Press Escape key
        page.keyboard.press("Escape")

        # Verify panel closes
        panel = page.locator("#editPanel")
        expect(panel).not_to_be_visible()

    def test_create_panel_display(self, page: Page, live_server, test_user):
        """Test that create panel displays correctly."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Click create button
        create_btn = self.get_create_button(page)
        create_btn.click()

        # Wait for panel to appear
        self.wait_for_panel(page)

        # Verify panel structure
        panel = page.locator("#editPanel")
        expect(panel).to_have_class(re.compile(r"\boffcanvas\b"))
        expect(panel).to_have_class(re.compile(r"\bshow\b"))

        # Check panel title indicates creation
        panel_title = panel.locator(".offcanvas-title")
        expect(panel_title).to_contain_text("New person")
        expect(panel_title).not_to_contain_text("Edit")

        # Check form fields are empty
        form = panel.locator("form")
        first_name_field = form.locator("[name='first_name']")
        expect(first_name_field).to_have_value("")

        family_name_field = form.locator("[name='family_name']")
        expect(family_name_field).to_have_value("")

    def test_panel_actions_stay_at_the_bottom_while_fields_scroll(
        self, page: Page, live_server, test_user
    ):
        """The Cancel/Save bar is flush with the panel bottom and nothing shows under it."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        page.set_viewport_size({"width": 1280, "height": 600})

        self.get_create_button(page).click()
        self.wait_for_panel(page)

        page.locator("#editPanel .form-fields").evaluate(
            "el => { el.scrollTop = el.scrollHeight; }"
        )
        geometry = page.evaluate(
            """() => {
                const bottom = (selector) =>
                    document.querySelector(selector).getBoundingClientRect().bottom;
                const body = document.querySelector("#editPanel .offcanvas-body");
                return {
                    panel: bottom("#editPanel"),
                    bar: bottom("#editPanel .panel-form-actions"),
                    bodyScrolls: body.scrollHeight > body.clientHeight + 1,
                };
            }"""
        )

        assert geometry["bar"] == geometry["panel"]
        # Only the fields scroll: a scrolling body would show content under the bar
        assert geometry["bodyScrolls"] is False


class TestPanelFormValidation(BaseE2ETest):
    """Test form validation within panels."""

    def test_required_field_validation(self, page: Page, live_server, test_user):
        """Test that required field validation works in panels."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Open create panel
        create_btn = self.get_create_button(page)
        create_btn.click()
        self.wait_for_panel(page)

        # Try to submit empty form
        self.submit_panel_form(page)

        # Verify validation errors appear
        panel = page.locator("#editPanel")
        expect(panel).to_be_visible()  # Panel should remain open

        # Native browser validation keeps the panel open and marks the required field invalid.
        first_name_field = panel.locator("[name='first_name']")
        expect(first_name_field).to_have_attribute("required", re.compile(r".*"))
        assert first_name_field.evaluate("field => field.validity.valueMissing")

    def test_form_validation_clears_on_correction(self, page: Page, live_server, test_user):
        """Test that validation errors clear when fields are corrected."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Open create panel
        create_btn = self.get_create_button(page)
        create_btn.click()
        self.wait_for_panel(page)

        # Submit empty form to trigger validation
        self.submit_panel_form(page)

        # Verify native validation blocks submission.
        panel = page.locator("#editPanel")
        first_name_field = panel.locator("[name='first_name']")
        assert first_name_field.evaluate("field => field.validity.valueMissing")

        # Fill required field
        first_name_field.fill("John")

        # Verify the native validation state clears.
        first_name_field.blur()
        assert first_name_field.evaluate("field => field.checkValidity()")


class TestUnsavedChangesProtection(BaseE2ETest):
    """Test unsaved changes protection in panels."""

    @pytest.mark.parametrize(
        "viewport", [{"width": 1280, "height": 800}, {"width": 390, "height": 844}]
    )
    def test_navigation_after_saving_does_not_warn(
        self, page: Page, live_server, test_user, sample_persons, viewport
    ):
        """A saved, closed panel must not leave a stale dirty form behind."""
        page.set_viewport_size(viewport)
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)

        panel = page.locator("#editPanel")
        page.clock.install()
        panel.locator("[name='first_name']").fill("Saved Name")
        panel.locator("button[type='submit'].btn-primary").click()
        expect(panel).not_to_be_visible()
        expect(page.locator(".gridjs-table")).to_contain_text("Saved Name")

        # Let the loading manager restore temporarily disabled form controls.
        page.clock.fast_forward(31000)
        home_link = page.locator("a.navbar-brand")
        home_url = home_link.get_attribute("href")
        home_link.click()
        expect(page).to_have_url(f"{live_server.url}{home_url}")
        expect(page.locator("#unsaved-changes-modal")).not_to_be_visible()

    def test_warns_again_after_saving_on_a_slow_device(
        self, page: Page, live_server, test_user, sample_persons
    ):
        """A save that closed the panel must not let the next close skip the warning.

        On a slow device the save response's events fired long before the fallback that
        dispatches them when htmx did not: it closed the hidden panel a second time, which left
        it allowed to close without asking.
        """
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)
        panel = page.locator("#editPanel")
        edit_url = panel.locator("form").get_attribute("action")
        page.evaluate("""() => {
            window.__listRefreshes = 0;
            document.addEventListener('list:update', () => { window.__listRefreshes += 1; });
            // Keep the page busy for a moment after the save response, as a slow device is
            document.body.addEventListener('htmx:afterRequest', () => {
                setTimeout(() => {
                    const until = performance.now() + 400;
                    while (performance.now() < until) { /* busy */ }
                }, 10);
            }, { once: true });
        }""")
        panel.locator("[name='first_name']").fill("Saved Name")
        panel.locator("button[type='submit'].btn-primary").click()
        expect(panel).not_to_be_visible()
        self.wait_for_list_update(page)
        page.wait_for_timeout(600)  # past the fallback's delay and the busy moment
        assert page.evaluate("window.__listRefreshes") == 1

        page.locator(f'[data-action="edit"][href="{edit_url}"]').first.click()
        self.wait_for_panel(page)
        expect(panel.locator("[name='first_name']")).to_have_value("Saved Name")
        panel.locator("[name='first_name']").fill("Unsaved Name")
        panel.locator(".btn-close").click()

        unsaved_modal = page.locator("#unsaved-changes-modal")
        expect(unsaved_modal).to_be_visible()
        unsaved_modal.locator("#discard-changes-btn").click()
        expect(panel).not_to_be_visible()

    def test_discard_clicked_while_the_warning_still_opens(
        self, page: Page, live_server, test_user, sample_persons
    ):
        """Discarding closes the warning too, even before it has finished opening.

        Bootstrap ignores a close while a modal opens: the panel closed but the warning stayed,
        over the page, catching every later click (seen on a slow CI run).
        """
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        page.add_style_tag(
            content="#unsaved-changes-modal .modal-dialog { transition-duration: 3s !important; }"
        )
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)
        panel = page.locator("#editPanel")
        panel.locator("[name='first_name']").fill("Unsaved Name")
        panel.locator(".btn-close").click()

        unsaved_modal = page.locator("#unsaved-changes-modal")
        discard = unsaved_modal.locator("#discard-changes-btn")
        # Playwright waits for a moving button to settle, a person does not: click it right away
        discard.wait_for()
        discard.dispatch_event("click")
        expect(panel).not_to_be_visible()
        expect(unsaved_modal).not_to_be_visible(timeout=10000)

    def test_unsaved_changes_warning(self, page: Page, live_server, test_user, sample_persons):
        """Test that unsaved changes trigger the custom warning when closing panel."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Open edit panel
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)

        # Make changes to form
        panel = page.locator("#editPanel")
        first_name_field = panel.locator("[name='first_name']")
        first_name_field.fill("Modified Name")

        # Try to close panel
        close_btn = panel.locator(".btn-close")
        close_btn.click(timeout=5000)

        unsaved_modal = page.locator("#unsaved-changes-modal")
        expect(unsaved_modal).to_be_visible()
        expect(unsaved_modal.locator(".modal-title")).to_contain_text("Unsaved changes")
        expect(unsaved_modal.locator("#save-changes-btn")).to_be_visible()

        unsaved_modal.locator("#keep-editing-btn").click()
        expect(unsaved_modal).not_to_be_visible()
        expect(panel).to_be_visible()

        close_btn.click(timeout=5000)
        expect(unsaved_modal).to_be_visible()
        unsaved_modal.locator("#discard-changes-btn").click()
        expect(panel).not_to_be_visible()

    def test_unsaved_changes_visual_indicators(
        self, page: Page, live_server, test_user, sample_persons
    ):
        """Test that modified fields show visual indicators."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        # Open edit panel
        self.click_quick_action(page, 0, "edit")
        self.wait_for_panel(page)

        # Make changes to form
        panel = page.locator("#editPanel")
        first_name_field = panel.locator("[name='first_name']")
        first_name_field.fill("Modified Name")

        # Verify field shows modified indicator
        expect(first_name_field).to_have_class(re.compile(r"\bfield-unsaved\b"))

        expect(panel.locator(".unsaved-changes-badge")).to_be_visible()
        expect(panel.locator(".panel-form-actions")).to_have_class(
            re.compile(r"\bhas-unsaved-changes\b")
        )
        expect(panel.locator(".unsaved-changes-status")).to_be_visible()


LAYOUT_ANCHORS_SCRIPT = """() => {
    const right = (selector) => document.querySelector(selector).getBoundingClientRect().right;
    return {
        navbar: right("#navigation .navbar-collapse"),
        content: right(".page-header-actions"),
    };
}"""


class TestClosingAModalThatStillOpens(BaseE2ETest):
    """Bootstrap ignores hide() while a modal opens: the close must not get lost."""

    # The modal slides in until finish_opening(), however slow the machine is
    ENDLESS_OPENING = ".modal .modal-dialog { transition-duration: 60s !important; }"

    def start_opening(self, page: Page, live_server, test_user, action: str, modal_id: str):
        """Open a modal from the first person's row; return it while it still slides in."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        page.add_style_tag(content=self.ENDLESS_OPENING)
        page.evaluate("""() => {
            window.__shown = 0;
            document.addEventListener('shown.bs.modal', () => { window.__shown += 1; });
        }""")
        self.click_quick_action(page, 0, action)
        modal = page.locator(f"#{modal_id}")
        expect(modal).to_have_class(re.compile(r"\bshow\b"))
        assert page.evaluate("window.__shown") == 0
        return modal

    def finish_opening(self, modal) -> None:
        modal.locator(".modal-dialog").evaluate(
            "el => el.dispatchEvent(new Event('transitionend', { bubbles: true }))"
        )

    @pytest.mark.parametrize("how", ["close button", "escape", "script"])
    def test_detail_modal(self, page: Page, live_server, test_user, sample_persons, how):
        modal = self.start_opening(page, live_server, test_user, "detail", "detailPanel")
        # Playwright waits for a moving button to settle, a person does not: act right away
        if how == "close button":
            modal.locator(".btn-close").dispatch_event("click")
        elif how == "escape":
            page.keyboard.press("Escape")
        else:
            modal.evaluate("el => bootstrap.Modal.getInstance(el).hide()")
        self.finish_opening(modal)
        expect(modal).to_be_hidden()

    def test_cancel_button(self, page: Page, live_server, test_user, sample_persons):
        modal = self.start_opening(page, live_server, test_user, "delete", "confirmModal")
        modal.locator(".modal-footer [data-bs-dismiss='modal']").first.dispatch_event("click")
        self.finish_opening(modal)
        expect(modal).to_be_hidden()

    def test_search_does_not_take_the_keyboard_from_the_form_it_opened(
        self, page: Page, live_server, test_user
    ):
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        page.add_style_tag(content=self.ENDLESS_OPENING)
        page.keyboard.press("Control+k")
        search = page.locator("#searchModal")
        expect(search).to_have_class(re.compile(r"\bshow\b"))
        search.locator("a[href$='/gifts/create/']").dispatch_event("click")
        name = page.locator("#editPanel #id_name")
        name.focus()

        self.finish_opening(search)
        page.keyboard.type("Blue scarf")

        expect(name).to_have_value("Blue scarf")
        expect(search).to_be_hidden()

    def test_second_click_of_a_double_click_keeps_it_open(
        self, page: Page, live_server, test_user, sample_persons
    ):
        """The second click lands on the backdrop, which has just covered the button."""
        modal = self.start_opening(page, live_server, test_user, "detail", "detailPanel")
        page.mouse.click(3, 3)
        self.finish_opening(modal)
        page.wait_for_function("window.__shown === 1")
        page.wait_for_timeout(500)  # past the closing animation, had it closed
        expect(modal).to_be_visible()
        expect(modal).to_have_class(re.compile(r"\bshow\b"))


class TestPanelLayoutStability(BaseE2ETest):
    """Opening a panel or modal must not shift the page under it."""

    def open_list_with_classic_scrollbar(self, page: Page, live_server, test_user):
        """Open a list page as a browser with a classic 15px scrollbar measures it."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "gifts")
        # Headless Chromium uses overlay scrollbars, so report the root width the way
        # desktop browsers do when the stable scrollbar gutter takes 15px.
        page.evaluate("""() => {
            Object.defineProperty(document.documentElement, "clientWidth", {
                configurable: true,
                get: () => window.innerWidth - 15,
            });
        }""")

    def test_edit_panel_does_not_shift_page(self, page: Page, live_server, test_user):
        """The offcanvas edit panel keeps the navbar and content in place."""
        self.open_list_with_classic_scrollbar(page, live_server, test_user)
        initial = page.evaluate(LAYOUT_ANCHORS_SCRIPT)

        self.get_create_button(page).click()
        self.wait_for_panel(page)
        assert page.evaluate(LAYOUT_ANCHORS_SCRIPT) == initial

        page.keyboard.press("Escape")
        self.wait_for_panel_close(page)
        assert page.evaluate(LAYOUT_ANCHORS_SCRIPT) == initial

    def test_modal_does_not_shift_page(self, page: Page, live_server, test_user):
        """Bootstrap modals keep the navbar and content in place."""
        self.open_list_with_classic_scrollbar(page, live_server, test_user)
        initial = page.evaluate(LAYOUT_ANCHORS_SCRIPT)

        page.evaluate("bootstrap.Modal.getOrCreateInstance('#detailPanel').show()")
        expect(page.locator("#detailPanel")).to_have_class(re.compile(r"\bshow\b"))
        page.wait_for_timeout(self.animation_timeout)
        assert page.evaluate(LAYOUT_ANCHORS_SCRIPT) == initial
