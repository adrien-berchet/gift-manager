"""Browser test for expected recipients: expect someone on an event, then plan from the dashboard."""

from datetime import timedelta

import pytest
from django.utils import timezone
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.expected_recipients import service
from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.services import PermissionService
from gift_manager.tests.e2e.test_dashboard_layout import login

HIDE_DEBUG_TOOLBAR = "#djDebug { display: none !important; }"


@pytest.fixture
def housewarming(seed_data_e2e):
    """A one-time event of Alice's, ten days from now (inside the default 30-day window)."""
    event = Event.objects.create(
        name="Housewarming",
        schedule_type=Event.ScheduleType.ONE_TIME,
        date=timezone.localdate() + timedelta(days=10),
    )
    PermissionService.create_or_update_permission(
        seed_data_e2e.alice, event, permission_level=PermissionLevel.OWNER
    )
    return event


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
class TestExpectedRecipientsWorkflow:
    def test_expect_someone_then_create_the_missing_plan_from_the_dashboard(
        self, page: Page, live_server, seed_data_e2e, housewarming
    ):
        colleague = seed_data_e2e.persons["colleague"]
        alice = seed_data_e2e.alice
        login(page, live_server.url)

        # The full event page: add the colleague to the expected recipients
        page.goto(f"{live_server.url}/events/{housewarming.event_id}/", wait_until="networkidle")
        page.add_style_tag(content=HIDE_DEBUG_TOOLBAR)
        card = page.locator(".expected-recipients-card")
        card.locator("select[name=people]").select_option(str(colleague.person_id))
        card.get_by_role("button", name="Add", exact=True).first.click()
        page.wait_for_load_state("networkidle")

        recipients = page.locator(f"#event-recipients-{housewarming.event_id}")
        row = recipients.locator(".event-recipient-row", has_text="Colleague Work")
        expect(row).to_contain_text("Plan expected")
        expect(recipients).to_contain_text("0 of 1 recipient covered")
        assert service.expected_people(alice, housewarming) == [colleague]

        # The dashboard lists the missing plan, with a shortcut
        page.goto(f"{live_server.url}/", wait_until="networkidle")
        page.add_style_tag(content=HIDE_DEBUG_TOOLBAR)
        entry = page.locator(".dashboard-expected-events .birthday-card", has_text="Housewarming")
        expect(entry).to_contain_text("In 10 days")
        entry.get_by_role("link", name="Create a gift plan for Colleague Work").click()

        # The form opens pre-filled: recipient, event and the event's date as due date
        panel = page.locator("#editPanel")
        form = panel.locator("form")
        expect(form.locator("#id_recipient")).to_have_value(f"person:{colleague.person_id}")
        expect(form.locator("#id_event")).to_have_value(str(housewarming.pk))
        form.locator("#id_new_gift_name").fill("Plant pot")
        panel.get_by_role("button", name="Save").click()
        expect(panel).to_be_hidden()

        plan = Relation.objects.get(gift__name="Plant pot")
        assert plan.person == colleague
        assert plan.event == housewarming
        assert plan.due_date == housewarming.date

        # Everyone is covered now: the event leaves the dashboard section
        expect(entry).to_have_count(0)

    def test_panel_keeps_the_keyboard_focus_after_a_change(
        self, page: Page, live_server, seed_data_e2e, housewarming
    ):
        login(page, live_server.url)
        page.goto(f"{live_server.url}/events/", wait_until="networkidle")
        page.add_style_tag(content=HIDE_DEBUG_TOOLBAR)
        page.wait_for_function("typeof window.htmx?.process === 'function'")
        page.locator(
            f'[data-action="detail"][data-detail-url*="{housewarming.event_id}"]'
        ).first.click()
        section = page.locator(f"#detailPanel #event-recipients-{housewarming.event_id}")
        section.locator("details summary").click()

        section.locator("input[name=days]").fill("12")
        save = section.locator(f"#expected-window-{housewarming.event_id}")
        save.focus()
        with page.expect_response(lambda response: "/window/" in response.url):
            page.keyboard.press("Enter")

        # The section is replaced: wait for the new one (its form is no longer locked)
        expect(section.locator("details[open]")).to_have_count(1)
        expect(save).to_be_enabled()
        expect(save).to_be_focused()
        assert service.dashboard_window_days(seed_data_e2e.alice, housewarming) == 12
