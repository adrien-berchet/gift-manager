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

    @pytest.mark.parametrize("width", [1280, 390])
    def test_dashboard_button_matches_the_gift_plan_card_buttons(
        self, page: Page, live_server, seed_data_e2e, housewarming, width
    ):
        service.add_people(seed_data_e2e.alice, housewarming, [seed_data_e2e.persons["colleague"]])
        page.set_viewport_size({"width": width, "height": 900})
        login(page, live_server.url)
        page.goto(f"{live_server.url}/", wait_until="networkidle")

        button = page.locator(".dashboard-expected-events .expected-event-missing a").first
        style = button.evaluate(
            "el => ({height: el.getBoundingClientRect().height,"
            " fontSize: parseFloat(getComputedStyle(el).fontSize),"
            " rem: parseFloat(getComputedStyle(document.documentElement).fontSize)})"
        )

        # The small button of the gift plan cards: about 1.75rem high, 0.78rem text
        assert abs(style["height"] - 1.75 * style["rem"]) < 3
        assert abs(style["fontSize"] - 0.78 * style["rem"]) < 0.5


def _missing_names(card):
    """Names of the missing people shown (not hidden) in a dashboard event card."""
    return card.locator(".expected-event-missing li:visible .expected-event-missing-name")


def _create_plan_from_dashboard(page: Page, card, name: str, gift_name: str):
    card.get_by_role("link", name=f"Create a gift plan for {name}").click()
    panel = page.locator("#editPanel")
    panel.locator("#id_new_gift_name").fill(gift_name)
    panel.get_by_role("button", name="Save").click()
    expect(panel).to_be_hidden()
    expect(card.get_by_text(name, exact=True)).to_have_count(0)


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
class TestDashboardEventCardPager:
    """An event card shows at most 3 missing people and pages through the rest."""

    @pytest.fixture
    def card(self, page: Page, live_server, seed_data_e2e, housewarming):
        # Five missing people, sorted by name: Best Friend, Colleague, Dad | Mom, Sister
        service.add_people(seed_data_e2e.alice, housewarming, list(seed_data_e2e.persons.values()))
        login(page, live_server.url)
        page.goto(f"{live_server.url}/", wait_until="networkidle")
        page.add_style_tag(content=HIDE_DEBUG_TOOLBAR)
        return page.locator(".dashboard-expected-events .birthday-card", has_text="Housewarming")

    def test_shows_three_people_and_pages_through_the_rest(self, page: Page, card):
        pager = card.locator(".expected-event-pager")
        status = pager.locator("[aria-live=polite]")
        previous = pager.get_by_role("button", name="Previous recipients")
        following = pager.get_by_role("button", name="Next recipients")

        # Every row is rendered; only the first three show
        expect(card.locator(".expected-event-missing li")).to_have_count(5)
        expect(_missing_names(card)).to_have_text(["Best Friend Pal", "Colleague Work", "Dad Seed"])
        expect(pager).to_be_visible()
        expect(status).to_have_text("1 / 2")
        expect(previous).to_be_disabled()

        following.click()
        expect(_missing_names(card)).to_have_text(["Mom Seed", "Sister Seed"])
        expect(status).to_have_text("2 / 2")
        expect(following).to_be_disabled()

        previous.click()
        expect(_missing_names(card)).to_have_text(["Best Friend Pal", "Colleague Work", "Dad Seed"])

        # The list sits right under the event's details, the pager at the bottom of the card
        header_box = card.locator(".birthday-card-header").bounding_box()
        list_box = card.locator(".expected-event-missing").bounding_box()
        card_box, pager_box = card.bounding_box(), pager.bounding_box()
        assert list_box["y"] - (header_box["y"] + header_box["height"]) < 20
        assert (card_box["y"] + card_box["height"]) - (pager_box["y"] + pager_box["height"]) < 20

    def test_no_pager_for_three_people_or_fewer(
        self, page: Page, live_server, seed_data_e2e, housewarming
    ):
        persons = seed_data_e2e.persons
        service.add_people(
            seed_data_e2e.alice, housewarming, [persons["mom"], persons["dad"], persons["sister"]]
        )
        login(page, live_server.url)
        page.goto(f"{live_server.url}/", wait_until="networkidle")

        card = page.locator(".dashboard-expected-events .birthday-card", has_text="Housewarming")
        expect(_missing_names(card)).to_have_text(["Dad Seed", "Mom Seed", "Sister Seed"])
        expect(card.get_by_role("button", name="Next recipients")).to_have_count(0)

    def test_creating_a_plan_keeps_the_page_until_it_is_empty(self, page: Page, card):
        status = card.locator(".expected-event-pager [aria-live=polite]")
        card.get_by_role("button", name="Next recipients").click()
        expect(status).to_have_text("2 / 2")

        # Mom leaves the list: the card stays on page 2, where Sister moved up
        _create_plan_from_dashboard(page, card, "Mom Seed", "Scarf")
        expect(_missing_names(card)).to_have_text(["Sister Seed"])
        expect(status).to_have_text("2 / 2")

        # Sister was the last one of page 2: the card goes back to page 1
        _create_plan_from_dashboard(page, card, "Sister Seed", "Book")
        expect(_missing_names(card)).to_have_text(["Best Friend Pal", "Colleague Work", "Dad Seed"])
        expect(card.locator(".expected-event-pager")).to_be_hidden()

    def test_creating_a_plan_from_page_one_moves_the_next_person_up(self, page: Page, card):
        _create_plan_from_dashboard(page, card, "Colleague Work", "Mug")

        expect(_missing_names(card)).to_have_text(["Best Friend Pal", "Dad Seed", "Mom Seed"])
        expect(card.locator(".expected-event-pager [aria-live=polite]")).to_have_text("1 / 2")
