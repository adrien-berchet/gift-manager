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
from gift_manager.tests.e2e.test_new_gift_plan_e2e import name_new

HIDE_DEBUG_TOOLBAR = "#djDebug { display: none !important; }"
# Vertical spread of the boxes of a link's content (icon and label): about 0 on one line
CONTENT_SPREAD = """el => {
    const range = document.createRange();
    range.selectNodeContents(el);
    const tops = [...range.getClientRects()].filter(r => r.width > 0).map(r => r.top);
    return Math.max(...tops) - Math.min(...tops);
}"""
# Whether every word of an element's text sits on a single line (no break inside a word). The
# parts of a hyphenated word count as words: browsers may break after its hyphen, as Firefox and
# WebKit do where their overlay scrollbars leave the text more room than Chromium's.
WORDS_KEPT_WHOLE = """el => {
    const text = el.firstChild;
    const range = document.createRange();
    return [...text.textContent.matchAll(/[^\\s-]+/g)].every((match) => {
        range.setStart(text, match.index);
        range.setEnd(text, match.index + match[0].length);
        const tops = [...range.getClientRects()].filter(r => r.width > 0).map(r => r.top);
        return Math.max(...tops) - Math.min(...tops) < 1;
    });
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
        card.locator("select[name=recipients]").select_option(f"person:{colleague.person_id}")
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
        entry.get_by_role("link", name="New gift plan for Colleague Work").click()

        # The form opens pre-filled: recipient, event and the event's date as gift day
        panel = page.locator("#editPanel")
        form = panel.locator("form")
        expect(form.locator("#id_recipient")).to_have_value(f"person:{colleague.person_id}")
        expect(form.locator("#id_event")).to_have_value(str(housewarming.pk))
        name_new(form, "gift", "Plant pot")
        panel.get_by_role("button", name="Save").click()
        expect(panel).to_be_hidden()

        plan = Relation.objects.get(gift__name="Plant pot")
        assert plan.person == colleague
        assert plan.event == housewarming
        assert plan.gift_date == housewarming.date

        # Everyone is covered now: the event leaves the dashboard section
        expect(entry).to_have_count(0)

    def test_new_plan_for_someone_who_is_not_expected(
        self, page: Page, live_server, seed_data_e2e, housewarming
    ):
        colleague = seed_data_e2e.persons["colleague"]
        login(page, live_server.url)
        page.goto(f"{live_server.url}/events/{housewarming.event_id}/", wait_until="networkidle")
        page.add_style_tag(content=HIDE_DEBUG_TOOLBAR)
        recipients = page.locator(f"#event-recipients-{housewarming.event_id}")
        recipients.get_by_role("link", name="New gift plan", exact=True).click()

        # The event and its date are filled in; the recipient is left to choose
        panel = page.locator("#editPanel")
        form = panel.locator("form")
        expect(form.locator("#id_event")).to_have_value(str(housewarming.pk))
        expect(form.locator("#id_recipient")).to_have_value("")
        form.locator("#id_recipient").select_option(f"person:{colleague.person_id}")
        name_new(form, "gift", "Plant pot")
        panel.get_by_role("button", name="Save").click()

        # The list shows the new plan without a reload
        row = recipients.locator(".event-recipient-row", has_text="Colleague Work")
        expect(row).to_contain_text("Plant pot")
        plan = Relation.objects.get(gift__name="Plant pot")
        assert (plan.event, plan.gift_date) == (housewarming, housewarming.date)

    def test_expect_a_group_then_create_its_plan(
        self, page: Page, live_server, seed_data_e2e, housewarming
    ):
        friends = seed_data_e2e.groups["friends"]
        alice = seed_data_e2e.alice
        login(page, live_server.url)

        # The group itself is expected, not its members
        page.goto(f"{live_server.url}/events/{housewarming.event_id}/", wait_until="networkidle")
        page.add_style_tag(content=HIDE_DEBUG_TOOLBAR)
        card = page.locator(".expected-recipients-card")
        card.locator("select[name=recipients]").select_option(f"group:{friends.group_id}")
        card.get_by_role("button", name="Add", exact=True).first.click()
        page.wait_for_load_state("networkidle")

        recipients = page.locator(f"#event-recipients-{housewarming.event_id}")
        row = recipients.locator('.event-recipient-row[data-recipient-kind="group"]')
        expect(row).to_contain_text("Friends")
        expect(row).to_contain_text("Plan expected")
        expect(recipients).to_contain_text("0 of 1 recipient covered")
        assert service.expected_groups(alice, housewarming) == [friends]
        assert service.expected_people(alice, housewarming) == []

        # Its shortcut pre-fills the group as the recipient
        row.get_by_role("link", name="New gift plan for Friends").click()
        panel = page.locator("#editPanel")
        form = panel.locator("form")
        expect(form.locator("#id_recipient")).to_have_value(f"group:{friends.group_id}")
        name_new(form, "gift", "Board game")
        panel.get_by_role("button", name="Save").click()
        expect(panel).to_be_hidden()

        plan = Relation.objects.get(gift__name="Board game")
        assert (plan.group, plan.event) == (friends, housewarming)
        page.goto(f"{live_server.url}/events/{housewarming.event_id}/", wait_until="networkidle")
        expect(row).to_contain_text("Covered")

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

    @pytest.mark.parametrize("opened", ["during the save", "after the save"])
    def test_panel_keeps_the_keyboard_focus_after_a_change_made_while_it_slides_in(
        self, page: Page, live_server, seed_data_e2e, housewarming, opened
    ):
        """Bootstrap focuses a modal once it has opened: the button in use must get it back."""
        login(page, live_server.url)
        page.goto(f"{live_server.url}/events/", wait_until="networkidle")
        # The overlay slides in until finishOpening(), however slow the machine is
        page.add_style_tag(
            content=HIDE_DEBUG_TOOLBAR
            + " #detailPanel .modal-dialog { transition-duration: 60s !important; }"
        )
        page.wait_for_function("typeof window.htmx?.process === 'function'")
        page.evaluate("""() => {
            const { open, send } = XMLHttpRequest.prototype;
            window.finishOpening = () => document.querySelector('#detailPanel .modal-dialog')
                .dispatchEvent(new Event('transitionend', { bubbles: true }));
            document.addEventListener('shown.bs.modal', () => { window.__opened = true; });
            XMLHttpRequest.prototype.open = function(method, ...rest) {
                this.isSave = method.toUpperCase() === 'POST';
                return open.call(this, method, ...rest);
            };
            XMLHttpRequest.prototype.send = function(body) {
                if (!this.isSave) return send.call(this, body);
                window.sendSave = () => send.call(this, body);
            };
        }""")
        page.locator(
            f'[data-action="detail"][data-detail-url*="{housewarming.event_id}"]'
        ).first.click()
        section = page.locator(f"#detailPanel #event-recipients-{housewarming.event_id}")
        # Playwright waits for a moving element to settle, a person does not
        summary = section.locator("details summary")
        summary.wait_for()
        summary.dispatch_event("click")
        section.locator("input[name=days]").fill("12")
        save = section.locator(f"#expected-window-{housewarming.event_id}")
        save.focus()
        page.keyboard.press("Enter")
        page.wait_for_function("typeof window.sendSave === 'function'")
        expect(save).to_be_disabled()
        assert not page.evaluate("window.__opened")

        if opened == "during the save":
            page.evaluate("finishOpening()")
            page.wait_for_function("window.__opened")
        with page.expect_response(lambda response: "/window/" in response.url):
            page.evaluate("sendSave()")
        expect(save).to_be_enabled()
        if opened == "after the save":
            expect(save).to_be_focused()
            page.evaluate("finishOpening()")
            page.wait_for_function("window.__opened")
        expect(save).to_be_focused()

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
        row.get_by_role("link", name="New gift plan for Colleague Work").click()
        panel = page.locator("#editPanel")
        expect(panel.locator("#id_gift_filter")).to_be_visible()
        expect(detail).to_be_hidden()

        # ...and the overlay comes back once it closes, up to date
        name_new(panel, "gift", "Plant pot")
        panel.get_by_role("button", name="Save").click()
        expect(panel).to_be_hidden()
        expect(detail).to_be_visible()
        expect(row).to_contain_text("Covered")
        expect(recipients).to_contain_text("1 of 2 recipients covered")
        # The page behind stays locked, as for any open modal
        page.wait_for_timeout(300)  # past the edit panel's cleanup
        assert page.evaluate("getComputedStyle(document.body).overflow") == "hidden"

        # Closing the form without saving brings it back too
        recipients.get_by_role("link", name=re.compile("New gift plan for")).click()
        expect(panel.locator("#id_gift_filter")).to_be_visible()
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
        expect(panel.locator("#id_gift_filter")).to_be_visible()
        panel.locator(".btn-close").first.click()
        expect(panel).to_be_hidden()
        page.wait_for_timeout(500)  # past the moment the overlay would come back
        expect(detail).to_be_hidden()

    def test_event_overlay_hides_for_a_form_opened_while_it_still_slides_in(
        self, page: Page, live_server, seed_data_e2e, housewarming
    ):
        # A slow device: the overlay's opening animation outlasts its content's load
        colleague = seed_data_e2e.persons["colleague"]
        service.add_people(seed_data_e2e.alice, housewarming, [colleague])
        login(page, live_server.url)
        page.goto(f"{live_server.url}/events/", wait_until="networkidle")
        page.add_style_tag(
            content=HIDE_DEBUG_TOOLBAR
            + " #detailPanel .modal-dialog { transition-duration: 3s !important; }"
        )
        page.wait_for_function("typeof window.htmx?.process === 'function'")
        page.locator(
            f'[data-action="detail"][data-detail-url*="{housewarming.event_id}"]'
        ).first.click()
        detail = page.locator("#detailPanel")
        link = detail.get_by_role("link", name="New gift plan for Colleague Work")
        # Playwright waits for a moving link to settle, a person does not: click it right away
        link.wait_for()
        link.dispatch_event("click")

        panel = page.locator("#editPanel")
        expect(panel.locator("#id_gift_filter")).to_be_visible()
        expect(detail).to_be_hidden(timeout=10000)

    @pytest.mark.parametrize("width", [1280, 390])
    def test_dashboard_frames_a_long_name_above_its_button(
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
        button = item.get_by_role("link", name=re.compile("New gift plan for"))
        item_box, name_box, button_box = (
            item.bounding_box(),
            name.bounding_box(),
            button.bounding_box(),
        )

        # The name has its own row and wraps between words inside the frame; the button sits
        # below it, on the same left edge, with its whole label on one line
        assert name_box["height"] > button_box["height"]
        assert name.evaluate("el => el.scrollWidth <= el.clientWidth")
        assert name.evaluate(WORDS_KEPT_WHOLE)
        assert button_box["y"] >= name_box["y"] + name_box["height"]
        assert abs(button_box["x"] - name_box["x"]) < 1
        assert button_box["x"] + button_box["width"] <= item_box["x"] + item_box["width"]
        assert button.evaluate(CONTENT_SPREAD) < 5

    @pytest.mark.parametrize("width", [1280, 390])
    def test_dashboard_caps_a_very_long_name_at_two_lines(
        self, page: Page, live_server, seed_data_e2e, housewarming, width
    ):
        colleague = seed_data_e2e.persons["colleague"]
        colleague.first_name = "Maximiliana-Josephina Anna-Katharina Elisabeth"
        colleague.family_name = "Van Der Berghe-Oudenaarde de la Tour du Pin-Montmorency"
        colleague.save()
        full_name = f"{colleague.first_name} {colleague.family_name}"
        service.add_people(seed_data_e2e.alice, housewarming, [colleague])
        page.set_viewport_size({"width": width, "height": 900})
        login(page, live_server.url)
        page.goto(f"{live_server.url}/", wait_until="networkidle")

        name = page.locator(".dashboard-expected-events .expected-event-missing-name").first
        lines = name.evaluate(
            "el => ({height: el.clientHeight, scrollHeight: el.scrollHeight,"
            " lineHeight: parseFloat(getComputedStyle(el).lineHeight)})"
        )

        # Two lines shown, the rest cut; the full name stays in the tooltip
        assert abs(lines["height"] - 2 * lines["lineHeight"]) < 1, lines
        assert lines["scrollHeight"] > lines["height"], lines
        expect(name).to_have_attribute("title", full_name)

    @pytest.mark.parametrize(
        ("width", "height_rem", "font_rem"), [(1280, 1.75, 0.78), (390, 2.75, 0.875)]
    )
    def test_dashboard_button_matches_the_gift_plan_card_buttons(
        self, page: Page, live_server, seed_data_e2e, housewarming, width, height_rem, font_rem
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

        # The button of the gift plan cards: small, but finger-sized on phones
        assert abs(style["height"] - height_rem * style["rem"]) < 3
        assert abs(style["fontSize"] - font_rem * style["rem"]) < 0.5


def _missing_names(card):
    """Names of the missing people shown (not hidden) in a dashboard event card."""
    return card.locator(".expected-event-missing li:visible .expected-event-missing-name")


def _create_plan_from_dashboard(page: Page, card, name: str, gift_name: str):
    card.get_by_role("link", name=f"New gift plan for {name}").click()
    panel = page.locator("#editPanel")
    name_new(panel, "gift", gift_name)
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
        _create_plan_from_dashboard(page, card, "Mom Seed", "Wool hat")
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


# Where the pager sits in its card, the card's height, the list's height, and the height
# the list's shown rows take (top of the first to bottom of the last)
CARD_GEOMETRY = """card => {
    const list = card.querySelector('.expected-event-missing');
    const pager = card.querySelector('.expected-event-pager');
    const rows = [...list.children].filter(row => !row.hidden);
    const cardBox = card.getBoundingClientRect();
    return {
        pagerOffset: pager && !pager.hidden ? pager.getBoundingClientRect().top - cardBox.top : null,
        cardHeight: cardBox.height,
        listHeight: list.getBoundingClientRect().height,
        rowsHeight: rows.at(-1).getBoundingClientRect().bottom - rows[0].getBoundingClientRect().top,
    };
}"""
# A few frames: enough for a resize observer and the frame it hands its work to
SETTLE_FRAMES = """() => new Promise(resolve => {
    let frames = 4;
    const tick = () => (--frames ? requestAnimationFrame(tick) : resolve());
    requestAnimationFrame(tick);
})"""
LONG_NAME = ("Maximiliana-Josephina", "Van Der Berghe-Oudenaarde de la Tour")
# On one line in a wide frame, on two in a narrow one
MEDIUM_NAME = ("Maximiliana-Josephina", "Van Der Berghe")


def _geometry_of_each_page(card):
    """Page through the card from page 1 and return its geometry on each page."""
    status = card.locator(".expected-event-pager [aria-live=polite]")
    page_count = int(status.inner_text().split("/")[1])
    geometries = []
    for number in range(1, page_count + 1):
        if number > 1:
            card.get_by_role("button", name="Next recipients").click()
        expect(status).to_have_text(f"{number} / {page_count}")
        geometries.append(card.evaluate(CARD_GEOMETRY))
    for number in range(page_count - 1, 0, -1):
        card.get_by_role("button", name="Previous recipients").click()
        expect(status).to_have_text(f"{number} / {page_count}")
    return geometries


def _assert_pager_stays_in_place(geometries):
    offsets = [geometry["pagerOffset"] for geometry in geometries]
    heights = [geometry["cardHeight"] for geometry in geometries]
    assert max(offsets) - min(offsets) < 1, geometries
    assert max(heights) - min(heights) < 1, geometries
    # The list keeps the height of its tallest page, no more
    tallest_page = max(geometry["rowsHeight"] for geometry in geometries)
    assert all(abs(geometry["listHeight"] - tallest_page) < 1.5 for geometry in geometries), (
        geometries
    )


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
class TestDashboardEventCardPagerPlace:
    """An event card keeps the height of its tallest page, so its pager does not move."""

    @pytest.fixture
    def open_card(self, page: Page, live_server, seed_data_e2e, housewarming):
        def open_card(
            width: int, *, long_name_on_page: int | None = None, long_name: tuple = LONG_NAME
        ):
            if long_name_on_page:
                # Sorted by name, with the long name on page 1:
                # Best Friend, Colleague, Maximiliana-Josephina | Mom, Sister
                # or on page 2: Best Friend, Colleague, Dad | Maximiliana-Josephina, Mom
                renamed = seed_data_e2e.persons["dad" if long_name_on_page == 1 else "sister"]
                renamed.first_name, renamed.family_name = long_name
                renamed.save()
            service.add_people(
                seed_data_e2e.alice, housewarming, list(seed_data_e2e.persons.values())
            )
            page.set_viewport_size({"width": width, "height": 900})
            login(page, live_server.url)
            page.goto(f"{live_server.url}/", wait_until="networkidle")
            page.add_style_tag(content=HIDE_DEBUG_TOOLBAR)
            return page.locator(
                ".dashboard-expected-events .birthday-card", has_text="Housewarming"
            )

        return open_card

    @pytest.mark.parametrize("width", [1280, 390])
    def test_pager_stays_in_place_when_page_two_has_fewer_rows(self, open_card, width):
        card = open_card(width)

        geometries = _geometry_of_each_page(card)

        assert len(geometries) == 2
        _assert_pager_stays_in_place(geometries)

    @pytest.mark.parametrize("width", [1280, 390])
    def test_pager_stays_in_place_when_a_long_name_wraps_on_page_two(self, open_card, width):
        card = open_card(width, long_name_on_page=2)
        long_name = " ".join(LONG_NAME)

        card.get_by_role("button", name="Next recipients").click()
        expect(_missing_names(card)).to_have_text([long_name, "Mom Seed"])
        name_box = card.get_by_text(long_name, exact=True).bounding_box()
        button_box = card.get_by_role("link", name=f"New gift plan for {long_name}").bounding_box()
        assert name_box["height"] > button_box["height"]  # the name wraps
        card.get_by_role("button", name="Previous recipients").click()

        _assert_pager_stays_in_place(_geometry_of_each_page(card))

    def test_pager_stays_in_place_after_the_width_changes(self, page: Page, open_card):
        # Page 1 is the tallest: three frames, one of them with the long name
        card = open_card(1280, long_name_on_page=1, long_name=MEDIUM_NAME)
        list_heights = {}

        for width in (1280, 600, 1280):
            page.set_viewport_size({"width": width, "height": 900})
            page.evaluate(SETTLE_FRAMES)
            geometries = _geometry_of_each_page(card)
            _assert_pager_stays_in_place(geometries)
            list_heights.setdefault(width, []).append(geometries[0]["listHeight"])

        # The name wraps on 2 lines in the narrow cards of a wide screen, and fits on one line in
        # the single, wider card of a tablet: the reserved height follows it
        assert abs(list_heights[1280][0] - list_heights[600][0]) > 5
        assert abs(list_heights[1280][0] - list_heights[1280][1]) < 1

    def test_reserved_height_follows_the_plans_created_from_the_card(self, page: Page, open_card):
        card = open_card(1280)
        status = card.locator(".expected-event-pager [aria-live=polite]")
        card.get_by_role("button", name="Next recipients").click()

        # Mom leaves page 2: Sister alone is left there, and the pager still does not move
        _create_plan_from_dashboard(page, card, "Mom Seed", "Wool hat")
        expect(status).to_have_text("2 / 2")
        card.get_by_role("button", name="Previous recipients").click()
        _assert_pager_stays_in_place(_geometry_of_each_page(card))

        # Sister leaves too: one page, no pager, and the list is no taller than its rows
        card.get_by_role("button", name="Next recipients").click()
        _create_plan_from_dashboard(page, card, "Sister Seed", "Book")
        expect(card.locator(".expected-event-pager")).to_be_hidden()
        geometry = card.evaluate(CARD_GEOMETRY)
        assert abs(geometry["listHeight"] - geometry["rowsHeight"]) < 1.5, geometry
