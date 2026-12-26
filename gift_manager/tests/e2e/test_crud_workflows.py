"""End-to-end tests for complete CRUD workflows using the modern UX interface.

These tests verify that the entire user experience works correctly for creating,
reading, updating, and deleting entities using modals and slide panels.
"""

from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.tests.e2e.base_test import BaseCRUDTest


class TestPersonCRUDWorkflow(BaseCRUDTest):
    """Test complete CRUD workflows for Person entities."""

    def test_person_create_workflow(self, page: Page, live_server, test_user):
        """Test creating a new person through the slide panel interface."""
        form_data = {
            "first_name": "John",
            "family_name": "Doe",
            "email_address": "john.doe@example.com",
        }

        self.run_create_workflow(page, live_server, test_user, "persons", form_data)

    def test_person_edit_workflow(self, page: Page, live_server, test_user, sample_persons):
        """Test editing an existing person through the slide panel interface."""
        form_data = {
            "first_name": "Jane",
            "family_name": "Smith",
            "email_address": "jane.smith@example.com",
        }

        self.run_edit_workflow(page, live_server, test_user, "persons", 0, form_data)

    def test_person_delete_workflow(self, page: Page, live_server, test_user, sample_persons):
        """Test deleting a person through the modal confirmation interface."""
        self.run_delete_workflow(page, live_server, test_user, "persons", 0)

    def test_person_detail_view(self, page: Page, live_server, test_user, sample_persons):
        """Test viewing person details in a slide panel."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")

        person_name = page.locator(".list-container .entity-name").first.text_content()
        self.click_quick_action(page, 0, "detail")

        # Wait for detail panel to open
        self.wait_for_panel(page, "detailPanel")

        # Verify person details are displayed
        detail_panel = page.locator("#detailPanel")
        expect(detail_panel).to_contain_text(person_name)
        expect(detail_panel).to_contain_text("Basic Information")

        # Test quick actions in detail panel
        edit_btn = detail_panel.locator("[data-action='edit']").first
        expect(edit_btn).to_be_visible()

        delete_btn = detail_panel.locator("[data-action='delete']").first
        expect(delete_btn).to_be_visible()

    def test_edit_from_the_detail_modal_loads_the_form_once(
        self, page: Page, live_server, test_user, sample_persons
    ):
        """A second load of the form would replace it, and what the user typed, when it lands."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        self.click_quick_action(page, 0, "detail")
        self.wait_for_panel(page, "detailPanel")

        edit_btn = page.locator("#detailPanel [data-action='edit']").first
        edit_url = edit_btn.get_attribute("data-edit-url") or edit_btn.get_attribute("href")
        form_loads = []
        page.on(
            "request",
            lambda request: (
                form_loads.append(request.url)
                if request.method == "GET" and request.url.endswith(edit_url)
                else None
            ),
        )
        edit_btn.click()

        self.wait_for_panel(page, "editPanel")
        expect(page.locator("#editPanel form")).to_be_visible()
        expect(page.locator("#detailPanel")).not_to_be_visible()
        # Both loads would start on the click: the form showing means both were sent
        assert form_loads == [f"{live_server.url}{edit_url}"]


class TestGiftCRUDWorkflow(BaseCRUDTest):
    """Test complete CRUD workflows for Gift entities."""

    def test_gift_create_workflow(self, page: Page, live_server, test_user):
        """Test creating a new gift through the slide panel interface."""
        form_data = {
            "name": "Smartphone",
            "comment": "Latest iPhone model",
        }

        self.run_create_workflow(page, live_server, test_user, "gifts", form_data)

    def test_gift_edit_workflow(self, page: Page, live_server, test_user, sample_gifts):
        """Test editing an existing gift through the slide panel interface."""
        form_data = {
            "name": "Updated Smartphone",
            "comment": "Updated description",
        }

        self.run_edit_workflow(page, live_server, test_user, "gifts", 0, form_data)

    def test_gift_delete_workflow(self, page: Page, live_server, test_user, sample_gifts):
        """Test deleting a gift through the modal confirmation interface."""
        self.run_delete_workflow(page, live_server, test_user, "gifts", 0)


class TestEventCRUDWorkflow(BaseCRUDTest):
    """Test complete CRUD workflows for Event entities."""

    def test_event_create_workflow(self, page: Page, live_server, test_user):
        """Test creating a new event through the slide panel interface."""
        form_data = {
            "name": "Birthday Party",
            "comment": "Annual celebration",
            "schedule_type": "recurring",
            "date": "2026-08-15",
            "recurrence": "yearly",
        }

        self.run_create_workflow(page, live_server, test_user, "events", form_data)

    def test_event_edit_workflow(self, page: Page, live_server, test_user, sample_events):
        """Test editing an existing event through the slide panel interface."""
        form_data = {
            "name": "Updated Birthday Party",
            "comment": "Updated celebration details",
            "schedule_type": "recurring",
            "date": "2026-08-15",
            "recurrence": "yearly",
        }

        self.run_edit_workflow(page, live_server, test_user, "events", 0, form_data)

    def test_event_delete_workflow(self, page: Page, live_server, test_user, sample_events):
        """Test deleting an event through the modal confirmation interface."""
        self.run_delete_workflow(page, live_server, test_user, "events", 0)


class TestBulkOperationsWorkflow(BaseCRUDTest):
    """Test bulk operations workflows."""

    def test_bulk_delete_workflow(self, page: Page, live_server, test_user, sample_persons):
        """Test bulk delete operation with multiple persons."""
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, "persons")
        initial_count = self.get_list_item_count(page)

        self.select_bulk_items(page, [0, 1, 2])
        self.get_bulk_toolbar(page).locator("[data-action='bulk-delete']").click()
        modal_id = self.wait_for_bulk_delete_modal(page)
        expect(page.locator(f"#{modal_id}")).to_contain_text("3")
        self.confirm_modal_action(page, modal_id)

        self.wait_for_list_item_count(page, initial_count - 3)
