"""End-to-end browser test for received gifts recording and viewing flow."""

import re
from datetime import date
from datetime import timedelta

import pytest
from django.urls import reverse
from playwright.sync_api import Locator
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.models import ReceivedGift
from gift_manager.models import Relation
from gift_manager.models import Wish
from gift_manager.services import PermissionService
from gift_manager.statuses import RelationStatus


def login_as(page: Page, base_url: str, username: str) -> None:
    """Log in as a seed user (testuser uses testpass123; others <username>_password)."""
    password = "testpass123" if username == "testuser" else f"{username}_password"
    page.context.clear_cookies()
    page.goto(f"{base_url}/accounts/login/", wait_until="domcontentloaded")
    page.fill('input[name="login"]', username)
    page.fill('input[name="password"]', password)
    page.click('button[type="submit"]')
    page.wait_for_url(lambda url: "/accounts/login/" not in url, timeout=30_000)


def choose_giver(panel: Locator, name: str) -> None:
    """Type a name in the giver selector and pick its only match."""
    # A list opened while the panel slides in closes when the panel takes the focus
    expect(panel).to_have_css("transform", "none")
    panel.get_by_role("combobox", name="Givers").fill(name)
    panel.locator(".type-filter-list").get_by_role("option", name=name, exact=True).click()


def open_page(page: Page, url: str):
    """Open a page and wait for HTMX initialization."""
    response = page.goto(url, wait_until="domcontentloaded")
    page.wait_for_function("typeof window.htmx?.process === 'function'", timeout=30_000)
    return response


@pytest.mark.frontend
@pytest.mark.e2e
def test_received_gift_record_and_view_journey(page: Page, live_server, seed_data_e2e):
    alice = seed_data_e2e.alice
    login_as(page, live_server.url, "alice")

    # 1. Navigate to received gifts list
    list_url = f"{live_server.url}{reverse('gift_manager:received_gift_list')}"
    open_page(page, list_url)

    # Verify header and initial empty state
    expect(page.locator("h1")).to_contain_text("Received Gifts")
    expect(page.get_by_text("No received gifts found")).to_be_visible()

    # 2. Click record button to open offcanvas
    page.locator('[data-action="create"]:visible').first.click()

    panel = page.locator("#editPanel")
    expect(panel).to_be_visible()
    expect(panel.locator("form")).to_be_visible()

    # 3. Fill in form
    panel.locator('input[name="title"]').fill("Noise Cancelling Headphones")
    panel.locator("label", has_text="Someone else").click()
    panel.locator('input[name="giver_label"]').fill("Aunt Marie")
    panel.locator("label", has_text="Other occasion").click()
    panel.locator('input[name="occasion_text"]').fill("30th Birthday")
    panel.locator('textarea[name="description"]').fill(
        "Over-ear wireless headphones with great sound."
    )

    # Select rating 5
    panel.locator("label.rating-input-star[for$='reaction_rating_5']").click()
    panel.locator('textarea[name="reaction_note"]').fill("Incredible sound quality!")

    # There is no thank-you to send unless the user asks for it
    thank_you = panel.get_by_label("Thank-you to send")
    expect(thank_you).not_to_be_checked()
    thank_you.check()

    # Submit form and wait for panel to close
    with page.expect_response(
        lambda r: "/profile/received-gifts/add/" in r.url and r.status in (200, 204)
    ):
        panel.locator('button[type="submit"].btn-primary').click()

    expect(panel).not_to_be_visible()

    # 4. Verify item rendered on timeline
    item = page.locator(".received-gift-item")
    expect(item).to_be_visible()
    expect(item).to_contain_text("Noise Cancelling Headphones")
    expect(item).to_contain_text("Aunt Marie")
    expect(item).to_contain_text("30th Birthday")
    expect(item).to_contain_text("Over-ear wireless headphones")

    # 5. Mark the thank-you as sent
    thank_you_btn = item.locator('button[title*="thank-you as sent"]')
    expect(thank_you_btn).to_be_visible()

    with page.expect_response(lambda r: "/thanked/" in r.url and r.status in (200, 204)):
        thank_you_btn.click()

    # Once sent, the card has nothing more to say about it
    expect(item.locator("form button")).to_have_count(0)
    expect(item).to_be_visible()

    # Verify database state
    gift = ReceivedGift.objects.get(recipient_user=alice)
    assert gift.title == "Noise Cancelling Headphones"
    assert gift.giver_label == "Aunt Marie"
    assert gift.reaction_rating == 5
    assert gift.thank_you_sent is True


FILTER_FORM = "#received-gifts-container > .card form"
FILTER_BUTTONS = f"{FILTER_FORM} .btn-group[role='group'] .btn"


def filter_button_boxes(page: Page) -> list[dict]:
    """Bounding boxes of the thank-you status filter buttons, left to right."""
    return page.eval_on_selector_all(
        FILTER_BUTTONS,
        """buttons => buttons.map(b => {
            const r = b.getBoundingClientRect();
            return {x: r.x, width: r.width};
        })""",
    )


def rounded_box(locator) -> dict:
    """Bounding box rounded to the pixel (hover transforms leave sub-pixel noise)."""
    return {key: round(value) for key, value in locator.bounding_box().items()}


def hold_list_requests(page: Page, query: str) -> list:
    """Intercept list refreshes whose URL contains ``query`` and keep them pending."""
    held_routes = []

    def hold_request(route):
        held_routes.append(route)

    page.route(lambda url: "/profile/received-gifts/" in url and query in url, hold_request)
    return held_routes


def wait_for_held(page: Page, held_routes: list) -> None:
    for _ in range(50):
        if held_routes:
            return
        page.wait_for_timeout(100)
    msg = "the filter request was not intercepted"
    raise AssertionError(msg)


def assert_filter_bar_stable_while_loading(page: Page, boxes_before: list[dict]) -> None:
    """While a filter request runs, no button changes size and the results dim."""
    filter_bar = page.locator(FILTER_FORM)
    expect(filter_bar.locator(".spinner-border, .loading-spinner, .btn.loading")).to_have_count(0)
    assert filter_button_boxes(page) == boxes_before
    # Client-side validation must not mark the filters valid (its icon widens a select)
    expect(filter_bar.locator(".is-valid, .is-invalid")).to_have_count(0)
    expect(page.locator(FILTER_BUTTONS).first).to_have_text("All")
    # Slow requests get feedback on the results instead of on the buttons
    page.wait_for_function(
        """() => {
            const results = document.querySelector('#received-gifts-results');
            return results && parseFloat(getComputedStyle(results).opacity) < 1;
        }""",
        timeout=5_000,
    )


def assert_filter_bar_settled(page: Page, boxes_before: list[dict]) -> None:
    """After the swap, buttons keep their labels and never flash "Saved"."""
    filter_bar = page.locator(FILTER_FORM)
    expect(filter_bar).not_to_contain_text("Saved")
    expect(filter_bar.locator(".spinner-border, .btn.loading")).to_have_count(0)
    expect(page.locator(FILTER_BUTTONS).first).to_have_text("All")
    expect(page.locator("#received-gifts-results")).to_have_css("opacity", "1")
    page.wait_for_timeout(500)
    expect(filter_bar).not_to_contain_text("Saved")
    assert [round(b["width"]) for b in filter_button_boxes(page)] == [
        round(b["width"]) for b in boxes_before
    ]


@pytest.mark.frontend
@pytest.mark.e2e
def test_received_gift_filters_do_not_shift_status_buttons(page: Page, live_server, seed_data_e2e):
    """Changing a filter must not swap a status button for a wider spinner."""
    alice = seed_data_e2e.alice
    ReceivedGift.objects.create(
        recipient_user=alice,
        title="Old Scarf",
        giver_label="Aunt Marie",
        received_on=date(2024, 5, 1),
        thank_you_sent=True,
    )
    ReceivedGift.objects.create(
        recipient_user=alice,
        title="New Lamp",
        giver_label="Uncle Paul",
        received_on=date(2025, 5, 1),
    )
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:received_gift_list')}")
    boxes_before = filter_button_boxes(page)
    assert len(boxes_before) == 2

    # 1. Year select: submits the form without a submitter
    held_routes = hold_list_requests(page, "year=2024")
    page.select_option("select[name='year']", "2024")
    wait_for_held(page, held_routes)
    assert_filter_bar_stable_while_loading(page, boxes_before)
    with page.expect_response(lambda r: "year=2024" in r.url):
        held_routes[0].continue_()
    expect(page.locator(".received-gifts-timeline")).to_contain_text("Old Scarf")
    expect(page.locator(".received-gifts-timeline")).not_to_contain_text("New Lamp")
    assert_filter_bar_settled(page, boxes_before)

    # 2. Status button: the clicked button must not grow either
    boxes_before = filter_button_boxes(page)
    held_routes = hold_list_requests(page, "thank_you=pending")
    page.locator(FILTER_BUTTONS).nth(1).click()
    wait_for_held(page, held_routes)
    assert_filter_bar_stable_while_loading(page, boxes_before)
    with page.expect_response(lambda r: "thank_you=pending" in r.url):
        held_routes[0].continue_()
    expect(page.get_by_text("No received gifts found")).to_be_visible()


@pytest.mark.frontend
@pytest.mark.e2e
def test_received_gift_card_toggle_does_not_dim_results(page: Page, live_server, seed_data_e2e):
    """A card action refreshes the list in the background: the cards must not dim."""
    ReceivedGift.objects.create(
        recipient_user=seed_data_e2e.alice,
        title="Warm Socks",
        giver_label="Aunt Marie",
        received_on=date(2025, 5, 1),
    )
    login_as(page, live_server.url, "alice")
    list_url = f"{live_server.url}{reverse('gift_manager:received_gift_list')}"
    open_page(page, list_url)
    held_routes = []

    def hold_request(route):
        held_routes.append(route)

    card = page.locator(".received-gift-item")
    toggle = card.locator("form.gift-plan-quick-action-form button")
    # Hover lifts are transforms, not layout shifts, and the toggle loses its own when it is
    # disabled while saving, whenever the browser next updates the hover state: without them,
    # the boxes below only move when the layout does
    page.add_style_tag(
        content=".received-gift-item, .received-gift-item * "
        "{ transform: none !important; transition: none !important; }"
    )
    toggle_box = rounded_box(toggle)
    held_toggles = []

    def hold_toggle(route):
        held_toggles.append(route)

    page.route("**/thanked/", hold_toggle)
    page.route(lambda url: url.split("?")[0] == list_url, hold_request)
    toggle.click()
    wait_for_held(page, held_toggles)

    # While saving, the toggle keeps its label and size (no "Submitting..." spinner)
    assert card.locator(".spinner-border, .btn.loading, .fa-pulse").count() == 0
    assert toggle.inner_text().strip() == "Thank-you pending"
    assert rounded_box(toggle) == toggle_box

    held_toggles[0].continue_()
    wait_for_held(page, held_routes)
    assert card.locator(".spinner-border, .btn.loading, .fa-pulse").count() == 0
    assert rounded_box(toggle) == toggle_box

    # Longer than the filter dimming delay: a background refresh must not trigger it
    page.wait_for_timeout(500)
    expect(page.locator("#received-gifts-results")).to_have_css("opacity", "1")

    with page.expect_response(lambda r: r.url.split("?")[0] == list_url):
        held_routes[0].continue_()
    expect(toggle).to_have_count(0)
    # The button that leaves the card is the feedback: no toast in the corner
    page.wait_for_timeout(500)
    expect(page.locator(".toast", has_text="Thank-you marked")).to_have_count(0)
    expect(page.locator("#received-gifts-results")).to_have_css("opacity", "1")


@pytest.mark.frontend
@pytest.mark.e2e
def test_received_gift_panel_switches_giver_and_occasion_modes(
    page: Page, live_server, seed_data_e2e
):
    """Radios swap the giver selector / occasion event for free text; only one side is saved."""
    alice = seed_data_e2e.alice
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:received_gift_list')}")
    page.locator('[data-action="create"]:visible').first.click()
    panel = page.locator("#editPanel")
    expect(panel.locator("form")).to_be_visible()

    # Givers: people and groups are in one selector, shown by default
    picker = panel.get_by_role("combobox", name="Givers")
    giver_name = panel.locator('input[name="giver_label"]')
    expect(picker).to_be_visible()
    expect(giver_name).to_be_hidden()

    # "Someone else" replaces the selector with the free-text name, and back
    panel.locator("label", has_text="Someone else").click()
    expect(giver_name).to_be_visible()
    expect(picker).to_be_hidden()
    giver_name.fill("Neighbour")
    panel.locator("label", has_text="People or groups").click()
    expect(picker).to_be_visible()
    expect(giver_name).to_be_hidden()

    # Occasion: a known event by default, or a free-text occasion
    event_select = panel.locator('select[name="event"]')
    occasion = panel.locator('input[name="occasion_text"]')
    expect(event_select).to_be_visible()
    expect(occasion).to_be_hidden()
    panel.locator("label", has_text="Other occasion").click()
    expect(occasion).to_be_visible()
    expect(event_select).to_be_hidden()
    occasion.fill("Housewarming")
    panel.locator("label[for='id_occasion_mode_0']").click()
    expect(event_select).to_be_visible()

    # Gift: a new gift (title and link) by default, or a fulfilled wish
    title = panel.locator('input[name="title"]')
    link = panel.locator('input[name="url"]')
    wish = panel.locator('select[name="wish"]')
    expect(title).to_be_visible()
    expect(link).to_be_visible()
    expect(wish).to_be_hidden()
    panel.locator("label.btn", has_text="Fulfilled wish").click()
    expect(wish).to_be_visible()
    expect(title).to_be_hidden()
    expect(link).to_be_hidden()
    panel.locator("label.btn", has_text="New gift").click()
    expect(title).to_be_visible()

    panel.locator('input[name="title"]').fill("Photo Album")
    choose_giver(panel, "Mom Seed")
    choose_giver(panel, "Family")
    event_value = event_select.locator("option").nth(1).get_attribute("value")
    event_select.select_option(event_value)
    with page.expect_response(
        lambda r: "/profile/received-gifts/add/" in r.url and r.status in (200, 204)
    ):
        panel.locator('button[type="submit"].btn-primary').click()
    expect(panel).not_to_be_visible()

    # Only the chosen side of each choice is saved
    gift = ReceivedGift.objects.get(recipient_user=alice, title="Photo Album")
    assert [str(p) for p in gift.giver_persons.all()] == ["Mom Seed"]
    assert [g.name for g in gift.giver_groups.all()] == ["Family"]
    assert gift.giver_label == ""
    assert str(gift.event_id) == event_value
    assert gift.occasion_text == gift.event.name[:100]

    card = page.locator(".received-gift-item", has_text="Photo Album")
    expect(card).to_contain_text("Mom Seed")
    expect(card).to_contain_text("Family")


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.parametrize(
    ("url_name", "labels"),
    [
        ("received_gift_create", ["Thank-you to send"]),
        ("event_create", ["No date yet", "One-time", "Repeating"]),
        ("secret_santa_create", ["Nobody draws the person who drew them"]),
    ],
)
def test_choices_are_level_with_their_text_on_a_phone(
    page: Page, live_server, seed_data_e2e, url_name, labels
):
    page.set_viewport_size({"width": 390, "height": 800})
    login_as(page, live_server.url, "alice")
    open_page(page, live_server.url + reverse(f"gift_manager:{url_name}"))

    for label in labels:
        choice = page.get_by_label(label).bounding_box()
        # A long label wraps: the choice goes with its first line
        text = page.locator("label", has_text=label).evaluate(
            """label => {
                const range = document.createRange();
                range.selectNode(label.lastChild);
                const {x, y, height} = range.getClientRects()[0];
                return {x, y, height};
            }"""
        )
        assert choice["width"] == choice["height"], label
        assert choice["x"] + choice["width"] <= text["x"], label
        assert choice["y"] + choice["height"] / 2 == pytest.approx(
            text["y"] + text["height"] / 2, abs=2
        ), label


@pytest.mark.frontend
@pytest.mark.e2e
def test_received_gift_givers_are_added_and_removed(page: Page, live_server, seed_data_e2e):
    """The giver selector takes several choices, by keyboard too, and each can be removed."""
    alice = seed_data_e2e.alice
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:received_gift_create')}")
    form = page.locator("#main-form")
    givers = form.get_by_role("combobox", name="Givers")
    chosen = form.get_by_role("group", name="Givers").get_by_role("button")
    options = page.locator(".type-filter-list [role='option']")

    givers.click()
    expect(page.locator(".type-filter-heading")).to_have_text(["People", "Groups"])
    page.keyboard.type("mom")
    expect(options).to_have_text(["Mom Seed"])
    page.keyboard.press("Enter")
    expect(chosen).to_have_text(["Mom Seed"])

    # The next giver can be typed at once, and those already chosen are not offered again
    expect(givers).to_be_focused()
    expect(givers).to_have_value("")
    page.keyboard.type("mom")
    expect(options).to_have_count(0)
    empty = page.locator(".type-filter-empty")
    expect(empty).to_have_text("Already chosen")
    givers.fill("nobody")
    expect(empty).to_have_text("No one with this name")
    givers.fill("family")
    page.get_by_role("option", name="Family", exact=True).click()
    expect(chosen).to_have_text(["Mom Seed", "Family"])

    # A choice is removed by one click, also while the list is open
    # (at the bottom of the window, the list opens above the field and leaves the choices uncovered)
    page.set_viewport_size({"width": 1280, "height": 700})
    form.locator(".type-filter-choices").evaluate(
        "choices => choices.scrollIntoView({ block: 'end', behavior: 'instant' })"
    )
    givers.fill("s")
    expect(options.first).to_be_visible()
    # A plain mouse click: Locator.click() would retry on a button replaced meanwhile
    button = form.get_by_role("button", name="Remove Mom Seed").bounding_box()
    page.mouse.click(button["x"] + button["width"] / 2, button["y"] + button["height"] / 2)
    expect(chosen).to_have_text(["Family"])
    expect(givers).to_be_focused()
    givers.fill("mom")
    expect(options).to_have_text(["Mom Seed"])
    page.keyboard.press("Escape")

    # With everyone chosen, the list has nothing left to offer
    form.locator("select[name='givers']").evaluate(
        """select => {
            Array.from(select.options).forEach(option => { option.selected = true; });
            select.dispatchEvent(new Event("change", { bubbles: true }));
        }"""
    )
    givers.click()
    expect(empty).to_have_text("Already chosen")
    page.keyboard.press("Escape")
    while chosen.count() > 1:
        chosen.filter(has_not_text=re.compile(r"^Family$")).first.click()
    expect(chosen).to_have_text(["Family"])

    # The choices come back with the errors of the form (no title), then in the saved gift
    form.get_by_role("button", name="Save").click()
    expect(form.locator(".form-error-summary")).to_be_visible()
    expect(chosen).to_have_text(["Family"])
    form.locator("input[name='title']").fill("Photo Album")
    form.get_by_role("button", name="Save").click()
    page.wait_for_url(lambda url: "/add/" not in url)

    gift = ReceivedGift.objects.get(recipient_user=alice)
    assert list(gift.giver_persons.all()) == []
    assert [group.name for group in gift.giver_groups.all()] == ["Family"]

    open_page(
        page,
        live_server.url + reverse("gift_manager:received_gift_edit", args=[gift.received_gift_id]),
    )
    expect(chosen).to_have_text(["Family"])


@pytest.mark.frontend
@pytest.mark.e2e
def test_received_gift_giver_section_stays_put(page: Page, live_server, seed_data_e2e):
    """Switching between the known givers and a free-text name does not move anything."""
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:received_gift_list')}")
    page.locator('[data-action="create"]:visible').first.click()
    panel = page.locator("#editPanel")
    picker = panel.get_by_role("combobox", name="Givers")
    expect(picker).to_be_visible()
    section = panel.locator(".card", has=page.locator("select[name='givers']"))
    options = section.locator(".guided-choice-options")
    giver_name = panel.locator('input[name="giver_label"]')
    # Measure once the panel has finished sliding in
    expect(panel).to_have_class(re.compile(r"\bshow\b"))
    expect(panel).not_to_have_class(re.compile(r"\bshowing\b"))
    section_box = rounded_box(section)
    options_box = rounded_box(options)
    picker_box = rounded_box(picker)

    # Switching to free text swaps the content in place: same section box, nothing shifted
    panel.locator("label", has_text="Someone else").click()
    expect(giver_name).to_be_visible()
    page.wait_for_timeout(400)
    assert rounded_box(section) == section_box
    assert rounded_box(options) == options_box
    assert {axis: rounded_box(giver_name)[axis] for axis in "xy"} == {
        axis: picker_box[axis] for axis in "xy"
    }

    panel.locator("label", has_text="People or groups").click()
    expect(picker).to_be_visible()
    page.wait_for_timeout(400)
    assert rounded_box(section) == section_box
    assert rounded_box(picker) == picker_box


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.parametrize("mark_received", [True, False], ids=["marked", "kept-open"])
def test_received_gift_records_a_fulfilled_wish(
    page: Page, live_server, seed_data_e2e, mark_received
):
    """Choosing "Fulfilled wish" takes the title and link from the wish, in place.

    The wish is marked as received unless the (ticked by default) checkbox is unticked.
    """
    alice = seed_data_e2e.alice
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:received_gift_list')}")
    page.locator('[data-action="create"]:visible').first.click()
    panel = page.locator("#editPanel")
    wish_select = panel.locator('select[name="wish"]')
    section = panel.locator(".card", has=page.locator('select[name="wish"]'))
    expect(panel.locator('input[name="title"]')).to_be_visible()
    expect(panel).not_to_have_class(re.compile(r"\bshowing\b"))
    section_box = rounded_box(section)

    panel.locator('input[name="title"]').fill("Typed title, ignored")
    panel.locator("label.btn", has_text="Fulfilled wish").click()
    expect(wish_select).to_be_visible()
    # The content is swapped in place: the section keeps its size and position
    assert rounded_box(section) == section_box

    wish_value = wish_select.locator("option").nth(1).get_attribute("value")
    wish_select.select_option(wish_value)
    mark_checkbox = panel.get_by_label("Mark the wish as received")
    expect(mark_checkbox).to_be_checked()
    if not mark_received:
        mark_checkbox.uncheck()
        # The tick is the feedback: no unsaved-change border shifting the checkbox
        page.wait_for_timeout(400)
        expect(section.locator(".form-check.field-group-unsaved")).to_have_count(0)
    choose_giver(panel, "Mom Seed")
    with page.expect_response(
        lambda r: "/profile/received-gifts/add/" in r.url and r.status in (200, 204)
    ):
        panel.locator('button[type="submit"].btn-primary').click()
    expect(panel).not_to_be_visible()

    gift = ReceivedGift.objects.select_related("wish").get(recipient_user=alice)
    assert str(gift.wish_id) == wish_value
    assert gift.title == gift.wish.title
    assert gift.url == gift.wish.url
    assert gift.fulfills_wish is mark_received
    assert gift.wish.is_fulfilled is mark_received
    expect(page.locator(".received-gift-item", has_text=gift.wish.title)).to_be_visible()


@pytest.mark.frontend
@pytest.mark.e2e
def test_wishlist_shows_and_undoes_received_wishes(page: Page, live_server, seed_data_e2e):
    """Receiving a wish moves it to "Received wishes"; the wish panel can stop counting it."""
    alice = seed_data_e2e.alice
    wish = Wish.objects.create(wisher=alice, title="Espresso Machine")
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:wishlist_list')}")
    card = page.locator(f"#wish-{wish.wish_id}")
    received_section = page.locator(".received-wishes-section")
    expect(received_section).to_have_count(0)

    # 1. Record it from the card: the panel starts on "Fulfilled wish"
    card.get_by_role("link", name="Mark as received").click()
    panel = page.locator("#editPanel")
    expect(panel.locator('select[name="wish"]')).to_be_visible()
    choose_giver(panel, "Mom Seed")
    with page.expect_response(
        lambda r: "/profile/received-gifts/add/" in r.url and r.status in (200, 204)
    ):
        panel.locator('button[type="submit"].btn-primary').click()
    expect(panel).not_to_be_visible()

    # 2. It moved to the "Received wishes" section, with a badge
    expect(received_section.locator("summary")).to_contain_text("Received wishes (1)")
    expect(page.locator(".active-wishes-list").get_by_text("Espresso Machine")).to_have_count(0)
    received_section.locator("summary").click()
    expect(card.locator(".wish-received-badge")).to_contain_text("Received on")

    # 3. The wish panel lists the gift; stop counting it: the wish goes back to the open list
    card.locator(".gift-plan-card-title a").click()
    expect(panel).to_be_visible()
    block = panel.locator(".wish-received")
    expect(block).to_contain_text("Mom Seed")
    with page.expect_response(lambda r: "toggle-fulfills-wish" in r.url):
        block.get_by_role("button", name="Don't count as received").click()
    expect(block.get_by_role("button", name="Count as received")).to_be_visible()
    expect(panel).to_be_visible()

    expect(received_section).to_have_count(0)
    active_card = page.locator(".active-wishes-list").locator(f"#wish-{wish.wish_id}")
    expect(active_card.locator(".wish-last-received")).to_contain_text("Last received on")
    wish.refresh_from_db()
    assert wish.is_fulfilled is False


@pytest.mark.frontend
@pytest.mark.e2e
def test_received_gift_delete_from_detail_modal(page: Page, live_server, seed_data_e2e):
    """Deleting from #detailPanel opens #confirmModal and removes the item cleanly."""
    alice = seed_data_e2e.alice
    gift = ReceivedGift.objects.create(
        recipient_user=alice,
        title="Ceramic Bowl",
        giver_label="Aunt Marie",
        received_on=date(2026, 3, 12),
    )

    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:received_gift_list')}")

    item = page.locator(".received-gift-item", has_text="Ceramic Bowl")
    expect(item).to_be_visible()
    item.get_by_role("link", name="Details").click()

    detail_panel = page.locator("#detailPanel")
    expect(detail_panel).to_be_visible()
    expect(detail_panel).to_contain_text("Ceramic Bowl")

    detail_panel.locator('[data-action="delete"]').click()

    confirm_modal = page.locator("#confirmModal")
    expect(confirm_modal).to_be_visible()
    expect(confirm_modal).to_contain_text("Ceramic Bowl")
    expect(confirm_modal.locator("#deleteForm")).to_be_attached()

    with page.expect_response(
        lambda r: (
            f"/profile/received-gifts/{gift.received_gift_id}/delete/" in r.url and r.status == 200
        )
    ):
        confirm_modal.get_by_role("button", name="Delete", exact=True).click()

    expect(confirm_modal).not_to_be_visible()
    expect(page.locator(".received-gift-item", has_text="Ceramic Bowl")).to_have_count(0)
    assert not ReceivedGift.objects.filter(pk=gift.pk).exists()


@pytest.mark.frontend
@pytest.mark.e2e
def test_relation_reveal_via_offcanvas_and_subsequent_delete_modal(
    page: Page, live_server, seed_data_e2e
):
    """Revealing runs in #editPanel and leaves #confirmModal delete intact afterward."""
    alice = seed_data_e2e.alice
    bob = seed_data_e2e.bob
    alice.profile.friends.add(bob.profile)
    best_friend = seed_data_e2e.persons["best_friend"]
    best_friend.account = bob
    best_friend.save(update_fields=["account"])

    relation = Relation.objects.create(
        gift=seed_data_e2e.gifts["novel"],
        person=best_friend,
        status=RelationStatus.GIVEN,
    )
    PermissionService.create_or_update_permission(
        alice, relation, permission_level=PermissionLevel.OWNER
    )

    login_as(page, live_server.url, "alice")
    open_page(
        page,
        f"{live_server.url}{reverse('gift_manager:relation_detail', args=[relation.relation_id])}",
    )

    page.locator('a[data-action="edit"]', has_text="Reveal to recipient").click()
    edit_panel = page.locator("#editPanel")
    expect(edit_panel).to_be_visible()
    expect(edit_panel.locator("#relation-reveal-form")).to_be_visible()
    expect(page.locator("#confirmModal")).not_to_be_visible()

    edit_panel.locator("details summary").click()
    edit_panel.locator('input[name="title"]').fill("French Press Reveal")
    with page.expect_response(
        lambda r: f"/relations/{relation.relation_id}/reveal/" in r.url and r.status == 200
    ):
        edit_panel.locator('#relation-reveal-form button[type="submit"]').click()

    expect(edit_panel).not_to_be_visible()
    expect(page.locator(".detail-page-shell")).to_contain_text("Revealed to recipient")

    revealed = ReceivedGift.objects.get(recipient_user=bob, title="French Press Reveal")
    assert revealed.source_relation_id == relation.pk

    # Standard delete modal still works on the list page after a reveal offcanvas interaction
    open_page(page, f"{live_server.url}{reverse('gift_manager:relation_advanced_list')}")
    page.locator(f'a[data-detail-url*="{relation.relation_id}"]').first.click()
    detail_panel = page.locator("#detailPanel")
    expect(detail_panel).to_be_visible()
    detail_panel.locator('[data-action="delete"]').click()
    confirm_modal = page.locator("#confirmModal")
    expect(confirm_modal).to_be_visible()
    expect(confirm_modal.locator("#deleteForm")).to_be_attached()

    with page.expect_response(
        lambda r: f"/relations/{relation.relation_id}/delete/" in r.url and r.status == 200
    ):
        confirm_modal.get_by_role("button", name="Delete", exact=True).click()

    expect(confirm_modal).not_to_be_visible()
    assert not Relation.objects.filter(pk=relation.pk).exists()


@pytest.mark.frontend
@pytest.mark.e2e
def test_received_gift_filters_preserve_thank_you_and_fit_320px(
    page: Page, live_server, seed_data_e2e
):
    """Changing year keeps thank_you radio checked, occasion filters work, and 320px fits."""
    alice = seed_data_e2e.alice
    ReceivedGift.objects.create(
        recipient_user=alice,
        title="Jazz Vinyl",
        giver_label="Aunt Marie",
        received_on=date(2025, 11, 10),
        occasion_text="Birthday",
        thank_you_sent=False,
    )
    ReceivedGift.objects.create(
        recipient_user=alice,
        title="Tea Set",
        giver_label="Aunt Marie",
        received_on=date(2024, 12, 25),
        occasion_text="Christmas",
        thank_you_sent=False,
    )
    ReceivedGift.objects.create(
        recipient_user=alice,
        title="Bookmark",
        giver_label="Aunt Marie",
        received_on=date(2025, 5, 1),
        occasion_text="Birthday",
        thank_you_sent=True,
    )

    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:received_gift_list')}")

    # Select "Awaiting thank-you" radio thank-you filter
    with page.expect_response(lambda r: "thank_you=pending" in r.url and r.status == 200):
        page.locator(FILTER_BUTTONS).nth(1).click()
    expect(page.locator("#filter-thank-you-pending")).to_be_checked()
    expect(page.locator(".received-gift-item", has_text="Jazz Vinyl")).to_be_visible()
    expect(page.locator(".received-gift-item", has_text="Tea Set")).to_be_visible()
    expect(page.locator(".received-gift-item", has_text="Bookmark")).to_have_count(0)

    # Select year 2025: thank_you=pending must remain active
    with page.expect_response(
        lambda r: "year=2025" in r.url and "thank_you=pending" in r.url and r.status == 200
    ):
        page.locator(f'{FILTER_FORM} select[name="year"]').select_option("2025")
    expect(page.locator("#filter-thank-you-pending")).to_be_checked()
    expect(page.locator(".received-gift-item", has_text="Jazz Vinyl")).to_be_visible()
    expect(page.locator(".received-gift-item", has_text="Tea Set")).to_have_count(0)
    expect(page.locator(".received-gift-item", has_text="Bookmark")).to_have_count(0)

    # Check 320px mobile layout has no horizontal overflow and occasion input works
    page.set_viewport_size({"width": 320, "height": 568})
    has_overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
    assert has_overflow is False

    occasion_input = page.locator(f'{FILTER_FORM} input[name="occasion"]')
    occasion_input.fill("NoMatchOccasion")
    with page.expect_response(lambda r: "occasion=NoMatchOccasion" in r.url and r.status == 200):
        occasion_input.press("Enter")
    expect(page.get_by_text("No received gifts found.")).to_be_visible()


@pytest.mark.frontend
@pytest.mark.e2e
def test_received_gift_hidden_invalid_url_does_not_block_wish_mode(
    page: Page, live_server, seed_data_e2e
):
    """Invalid input on hidden New-gift URL field does not block submitting Fulfilled wish."""
    alice = seed_data_e2e.alice
    wish = Wish.objects.create(wisher=alice, title="Stand Mixer")

    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:received_gift_list')}")

    page.locator('[data-action="create"]:visible').first.click()
    panel = page.locator("#editPanel")
    expect(panel).to_be_visible()

    # Enter an invalid URL on the New gift side, then switch to Fulfilled wish
    panel.locator('input[name="url"]').fill("not-a-valid-url")
    panel.locator('label[for="id_gift_mode_1"]').click()
    panel.locator('select[name="wish"]').select_option(str(wish.pk))
    choose_giver(panel, "Mom Seed")

    with page.expect_response(
        lambda r: "/profile/received-gifts/add/" in r.url and r.status in (200, 204)
    ):
        panel.locator('button[type="submit"].btn-primary').click()

    expect(panel).not_to_be_visible()
    expect(page.locator(".received-gift-item", has_text="Stand Mixer")).to_be_visible()
    assert ReceivedGift.objects.filter(recipient_user=alice, wish=wish).exists()


def _setup_friend_recipient(seed_data_e2e):
    alice = seed_data_e2e.alice
    bob = seed_data_e2e.bob
    alice.profile.friends.add(bob.profile)
    best_friend = seed_data_e2e.persons["best_friend"]
    best_friend.account = bob
    best_friend.save(update_fields=["account"])
    return alice, bob, best_friend


@pytest.mark.frontend
@pytest.mark.e2e
def test_quick_action_given_chains_into_reveal(page: Page, live_server, seed_data_e2e):
    """Marking Given on a card lets the reaction prompt chain directly into Reveal."""
    alice, bob, best_friend = _setup_friend_recipient(seed_data_e2e)
    gift = Gift.objects.create(name="Pour-Over Kettle")
    relation = Relation.objects.create(
        gift=gift,
        person=best_friend,
        status=RelationStatus.PLANNED,
        gift_date=date.today() - timedelta(days=1),
    )
    PermissionService.create_or_update_permission(
        alice, gift, permission_level=PermissionLevel.OWNER
    )
    PermissionService.create_or_update_permission(
        alice, relation, permission_level=PermissionLevel.OWNER
    )

    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:relations')}")

    card = page.locator(".gift-plan-card", has_text="Pour-Over Kettle")
    card.locator('[data-action="quick-given"]').click()

    panel = page.locator("#editPanel")
    expect(panel.locator("#relation-reaction-form")).to_be_visible()
    panel.locator("label[for$='reaction_rating_5']").click()
    panel.locator('button[name="after_save"][value="reveal"]').click()

    # Swaps cleanly in place into the lightweight Reveal form with details collapsed
    reveal_form = panel.locator("#relation-reveal-form")
    expect(reveal_form).to_be_visible()
    expect(panel.locator(".offcanvas-title-text")).to_contain_text("Reveal to recipient")
    expect(reveal_form.locator("details")).not_to_have_attribute("open", "")
    expect(reveal_form.locator("#id_giver_note")).to_be_focused()

    reveal_form.locator("#id_giver_note").fill("Enjoy your morning coffee!")
    with page.expect_response(
        lambda r: f"/relations/{relation.relation_id}/reveal/" in r.url and r.status == 200
    ):
        reveal_form.locator('button[type="submit"].btn-primary').click()

    expect(panel).not_to_be_visible()
    completed_card = page.locator(".gift-plan-card", has_text="Pour-Over Kettle")
    expect(completed_card.locator(".gift-plan-revealed-badge")).to_contain_text("Revealed")
    expect(completed_card.locator("a", has_text="Reveal")).to_have_count(0)

    revealed = ReceivedGift.objects.get(recipient_user=bob, title="Pour-Over Kettle")
    assert revealed.giver_note == "Enjoy your morning coffee!"
    relation.refresh_from_db()
    assert relation.reaction_rating == 5
    assert relation.revealed_at is not None


@pytest.mark.frontend
@pytest.mark.e2e
def test_undo_quick_action_closes_chained_reveal_panel(page: Page, live_server, seed_data_e2e):
    """Undoing a Given quick action closes the panel even after chaining into Reveal."""
    alice, _bob, best_friend = _setup_friend_recipient(seed_data_e2e)
    gift = Gift.objects.create(name="Undo Chain Gift")
    relation = Relation.objects.create(
        gift=gift,
        person=best_friend,
        status=RelationStatus.PLANNED,
        gift_date=date.today() - timedelta(days=1),
    )
    PermissionService.create_or_update_permission(
        alice, gift, permission_level=PermissionLevel.OWNER
    )
    PermissionService.create_or_update_permission(
        alice, relation, permission_level=PermissionLevel.OWNER
    )

    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:relations')}")

    card = page.locator(".gift-plan-card", has_text="Undo Chain Gift")
    card.locator('[data-action="quick-given"]').click()

    panel = page.locator("#editPanel")
    expect(panel.locator("#relation-reaction-form")).to_be_visible()
    panel.locator('button[name="after_save"][value="reveal"]').click()
    expect(panel.locator("#relation-reveal-form")).to_be_visible()

    with page.expect_response(
        lambda r: reverse("gift_manager:relation_quick_action_undo") in r.url and r.status == 200
    ):
        panel.get_by_role("button", name="Undo").click()

    expect(panel).not_to_be_visible()
    relation.refresh_from_db()
    assert relation.status == RelationStatus.PLANNED
    assert relation.revealed_at is None


@pytest.mark.frontend
@pytest.mark.e2e
def test_card_history_and_edit_toast_reveal_shortcuts(page: Page, live_server, seed_data_e2e):
    """Reveal works from card button, person gift history, and Edit->Given toast action."""
    alice, bob, best_friend = _setup_friend_recipient(seed_data_e2e)
    card_gift = Gift.objects.create(name="Card Shortcut Scarf")
    card_rel = Relation.objects.create(
        gift=card_gift,
        person=best_friend,
        status=RelationStatus.GIVEN,
    )
    hist_gift = Gift.objects.create(name="History Shortcut Vinyl")
    hist_rel = Relation.objects.create(
        gift=hist_gift,
        person=best_friend,
        status=RelationStatus.GIVEN,
    )
    edit_gift = Gift.objects.create(name="Edit Toast Watch")
    edit_rel = Relation.objects.create(
        gift=edit_gift,
        person=best_friend,
        event=seed_data_e2e.events["christmas"],
        status=RelationStatus.PLANNED,
        gift_date=date.today() - timedelta(days=1),
    )
    for obj in (card_gift, card_rel, hist_gift, hist_rel, edit_gift, edit_rel):
        PermissionService.create_or_update_permission(
            alice, obj, permission_level=PermissionLevel.OWNER
        )

    login_as(page, live_server.url, "alice")

    # 1. Reveal directly from the Completed card on /relations/ and expand details to rename
    open_page(page, f"{live_server.url}{reverse('gift_manager:relations')}")
    card = page.locator(".gift-plan-card", has_text="Card Shortcut Scarf")
    card.get_by_role("link", name="Reveal").click()
    panel = page.locator("#editPanel")
    reveal_form = panel.locator("#relation-reveal-form")
    expect(reveal_form).to_be_visible()
    reveal_form.locator("details summary").click()
    expect(reveal_form.locator("details")).to_have_attribute("open", "")
    reveal_form.locator('input[name="title"]').fill("Cashmere Scarf")
    with page.expect_response(
        lambda r: f"/relations/{card_rel.relation_id}/reveal/" in r.url and r.status == 200
    ):
        reveal_form.locator('button[type="submit"].btn-primary').click()
    expect(panel).not_to_be_visible()
    expect(card.locator(".gift-plan-revealed-badge")).to_contain_text("Revealed")
    assert ReceivedGift.objects.filter(recipient_user=bob, title="Cashmere Scarf").exists()

    # 2. Edit a Planned card to Given -> click Reveal link inside the toast notification
    edit_card = page.locator(".gift-plan-card", has_text="Edit Toast Watch")
    edit_card.locator('a[data-action="edit"][aria-label="Edit"]').click()
    expect(panel.locator("form.relation-form")).to_be_visible()
    panel.locator('select[name="status"]').select_option(str(RelationStatus.GIVEN))
    with page.expect_response(
        lambda r: f"/relations/{edit_rel.relation_id}/edit/" in r.url and r.status == 200
    ):
        panel.locator('button[type="submit"].btn-primary').click()
    expect(panel).not_to_be_visible()
    toast_link = page.locator("#toastContainer [data-toast-action]", has_text="Reveal to recipient")
    expect(toast_link).to_be_visible()
    toast_link.click()
    expect(panel.locator("#relation-reveal-form")).to_be_visible()
    panel.locator('button[data-bs-dismiss="offcanvas"]').first.click()
    expect(panel).not_to_be_visible()

    # 3. Reveal directly from the recipient's Gift History on person_detail
    open_page(
        page,
        f"{live_server.url}{reverse('gift_manager:person_detail', args=[best_friend.person_id])}",
    )
    history_item = page.locator(".gift-history-item", has_text="History Shortcut Vinyl")
    expect(history_item).to_be_visible()
    history_item.get_by_role("link", name="Reveal").click()
    expect(panel.locator("#relation-reveal-form")).to_be_visible()
    with page.expect_response(
        lambda r: f"/relations/{hist_rel.relation_id}/reveal/" in r.url and r.status == 200
    ):
        panel.locator('#relation-reveal-form button[type="submit"].btn-primary').click()
    expect(panel).not_to_be_visible()
    expect(history_item).to_contain_text("Revealed")
    assert ReceivedGift.objects.filter(recipient_user=bob, title="History Shortcut Vinyl").exists()


@pytest.mark.frontend
@pytest.mark.e2e
def test_thank_you_pending_button_has_the_warning_color_in_both_themes(
    page: Page, live_server, seed_data_e2e
):
    ReceivedGift.objects.create(
        recipient_user=seed_data_e2e.alice,
        title="Unthanked Mug",
        received_on=date.today(),
        thank_you_sent=False,
    )

    login_as(page, live_server.url, "alice")

    expected_bg = {"light": "rgb(245, 158, 11)", "dark": "rgb(217, 119, 6)"}
    for theme, expected_color in expected_bg.items():
        open_page(page, f"{live_server.url}{reverse('gift_manager:received_gift_list')}")
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        page.wait_for_timeout(250)
        pending_btn = page.locator(".received-gift-item", has_text="Unthanked Mug").locator(
            ".received-gift-pending-btn"
        )
        expect(pending_btn).to_be_visible()
        expect(pending_btn).to_have_css("background-color", expected_color)
