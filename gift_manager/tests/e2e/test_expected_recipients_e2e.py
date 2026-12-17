"""Browser test for expected recipients: expect someone on an event, then plan from the dashboard."""

import re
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
# Vertical spread of the boxes of a link's content (icon and label): about 0 on one line
CONTENT_SPREAD = """el => {
    const range = document.createRange();
    range.selectNodeContents(el);
    const tops = [...range.getClientRects()].filter(r => r.width > 0).map(r => r.top);
    return Math.max(...tops) - Math.min(...tops);
}"""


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

    def test_event_overlay_reopens_after_the_plan_form_closes(
        self, page: Page, live_server, seed_data_e2e, housewarming
    ):
        colleague = seed_data_e2e.persons["colleague"]
        friend = seed_data_e2e.persons["best_friend"]
        service.add_people(seed_data_e2e.alice, housewarming, [colleague, friend])
        login(page, live_server.url)
        page.goto(f"{live_server.url}/events/", wait_until="networkidle")
        page.add_style_tag(content=HIDE_DEBUG_TOOLBAR)
        page.wait_for_function("typeof window.htmx?.process === 'function'")
        page.locator(
            f'[data-action="detail"][data-detail-url*="{housewarming.event_id}"]'
        ).first.click()
        detail = page.locator("#detailPanel")
        recipients = detail.locator(f"#event-recipients-{housewarming.event_id}")
        row = recipients.locator(".event-recipient-row", has_text="Colleague Work")
        expect(row).to_contain_text("Plan expected")

        # The form replaces the overlay while it is open...
        row.get_by_role("link", name="Create a gift plan for Colleague Work").click()
        panel = page.locator("#editPanel")
        expect(panel.locator("#id_new_gift_name")).to_be_visible()
        expect(detail).to_be_hidden()

        # ...and the overlay comes back once it closes, up to date
        panel.locator("#id_new_gift_name").fill("Plant pot")
        panel.get_by_role("button", name="Save").click()
        expect(panel).to_be_hidden()
        expect(detail).to_be_visible()
        expect(row).to_contain_text("Covered")
        expect(recipients).to_contain_text("1 of 2 recipients covered")
        # The page behind stays locked, as for any open modal
        page.wait_for_timeout(300)  # past the edit panel's cleanup
        assert page.evaluate("getComputedStyle(document.body).overflow") == "hidden"

        # Closing the form without saving brings it back too
        recipients.get_by_role("link", name=re.compile("Create a gift plan for")).click()
        expect(panel.locator("#id_new_gift_name")).to_be_visible()
        expect(detail).to_be_hidden()
        panel.locator(".btn-close").first.click()
        expect(panel).to_be_hidden()
        expect(detail).to_be_visible()

        # On the full event page, a form opened from the page brings back no overlay, not
        # even one shown and closed earlier
        page.goto(f"{live_server.url}/events/{housewarming.event_id}/", wait_until="networkidle")
        page.add_style_tag(content=HIDE_DEBUG_TOOLBAR)
        page.locator('.event-plan-item [data-action="detail"]').first.click()
        expect(detail.locator(".detail-content")).to_be_visible()
        detail.locator(".btn-close").first.click()
        expect(detail).to_be_hidden()
        page.locator(".event-recipient-create").first.click()
        expect(panel.locator("#id_new_gift_name")).to_be_visible()
        panel.locator(".btn-close").first.click()
        expect(panel).to_be_hidden()
        page.wait_for_timeout(500)  # past the moment the overlay would come back
        expect(detail).to_be_hidden()

    @pytest.mark.parametrize("width", [1280, 390])
    def test_dashboard_wraps_a_long_name_beside_its_button(
        self, page: Page, live_server, seed_data_e2e, housewarming, width
    ):
        colleague = seed_data_e2e.persons["colleague"]
        colleague.first_name = "Maximiliana-Josephina"
        colleague.family_name = "Van Der Berghe-Oudenaarde de la Tour"
        colleague.save()
        service.add_people(seed_data_e2e.alice, housewarming, [colleague])
        page.set_viewport_size({"width": width, "height": 900})
        login(page, live_server.url)
        page.goto(f"{live_server.url}/", wait_until="networkidle")
        page.add_style_tag(content=HIDE_DEBUG_TOOLBAR)

        item = page.locator(".dashboard-expected-events .expected-event-missing li").first
        name = item.locator(".expected-event-missing-name")
        button = item.get_by_role("link", name=re.compile("Create a gift plan for"))
        item_box, name_box, button_box = (
            item.bounding_box(),
            name.bounding_box(),
            button.bounding_box(),
        )

        # The name wraps; the button stays on the right, beside it, on one line
        assert name_box["height"] > button_box["height"]
        assert button_box["x"] > name_box["x"] + name_box["width"] - 1
        assert abs(button_box["x"] + button_box["width"] - (item_box["x"] + item_box["width"])) < 1
        assert button_box["y"] < name_box["y"] + name_box["height"]
        assert button.evaluate(CONTENT_SPREAD) < 5
