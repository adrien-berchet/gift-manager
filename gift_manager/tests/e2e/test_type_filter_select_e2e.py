"""Browser tests for the type-to-filter selectors of the gift plan forms."""

import re

import pytest
from django.urls import reverse
from playwright.sync_api import Locator
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Relation
from gift_manager.services import PermissionService
from gift_manager.tests.e2e.test_panel_load_errors_e2e import RECORD_ANNOUNCEMENTS_JS

pytestmark = [pytest.mark.frontend, pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

PHONE = {"width": 375, "height": 700}


@pytest.fixture
def address_book(seed_data_e2e):
    """Enough people to need scrolling, among whom Alice looks for two."""
    alice = seed_data_e2e.alice

    def own(obj, attr):
        PermissionService.create_or_update_permission(
            alice, obj, permission_level=PermissionLevel.OWNER, object_attr=attr
        )
        return obj

    for index in range(25):
        own(Person.objects.create(first_name=f"Guest {index}", family_name="Extra"), "person")
    return {
        "helene": own(Person.objects.create(first_name="Hélène", family_name="Dupont"), "person"),
        "marie": own(Person.objects.create(first_name="Marie", family_name="Martin"), "person"),
        "team": own(PersonGroup.objects.create(name="Dupond team"), "group"),
        "book": own(Gift.objects.create(name="Cooking book"), "gift"),
        "party": own(Event.objects.create(name="Garden party"), "event"),
    }


@pytest.fixture
def sign_in(client, live_server, seed_data_e2e, settings):
    """Sign Alice in to a browser context without going through the login page."""

    def _sign_in(context):
        client.force_login(seed_data_e2e.alice)
        name = settings.SESSION_COOKIE_NAME
        context.add_cookies(
            [{"name": name, "value": client.cookies[name].value, "url": live_server.url}]
        )

    return _sign_in


@pytest.fixture
def desk(page: Page, live_server, address_book, sign_in):
    sign_in(page.context)
    return page


@pytest.fixture
def phone(browser, browser_name, browser_context_args, live_server, address_book, sign_in):
    args = {**browser_context_args, "viewport": PHONE, "has_touch": True}
    if browser_name != "firefox":
        args["is_mobile"] = True
    context = browser.new_context(**args)
    sign_in(context)
    yield context.new_page()
    context.close()


def go(page: Page, live_server, name: str, *args) -> Page:
    page.goto(live_server.url + reverse(f"gift_manager:{name}", args=args))
    page.wait_for_load_state("networkidle")
    return page


def open_panel(page: Page, live_server, link: str) -> Locator:
    """Open a form of the gift plan list in the side panel and wait until it has slid in."""
    go(page, live_server, "relations")
    page.wait_for_function("typeof window.htmx?.process === 'function'")
    page.locator(f"a[href$='{link}']:visible").first.click()
    panel = page.locator("#editPanel")
    expect(field(panel, "(Who is it for|Recipient)")).to_be_visible()
    expect(panel).to_have_css("transform", "none")
    return panel


def field(container, label: str) -> Locator:
    return container.get_by_role("combobox", name=re.compile(f"^{label}"))


def options(page: Page) -> Locator:
    """The entries of the open list (the native selects of the page have options too)."""
    return page.locator('.type-filter-list [role="option"]:not(.type-filter-option--create)')


def open_list(page: Page) -> Locator:
    return page.locator('.type-filter-list[role="listbox"]')


def type_text(page: Page, text: str) -> None:
    page.keyboard.type(text)


# ---- Filtering and picking -------------------------------------------------------------------


def test_new_plan_with_the_mouse(desk, live_server, address_book):
    page = desk
    panel = open_panel(page, live_server, "/relations/create/")

    field(panel, "Who is it for").click()
    expect(page.locator(".type-filter-heading")).to_have_text(["People", "Groups"])
    type_text(page, "dupon")
    expect(options(page)).to_have_text(["Hélène Dupont", "Dupond team"])
    expect(page.locator(".type-filter-heading")).to_have_text(["People", "Groups"])
    type_text(page, "t")
    expect(options(page)).to_have_text(["Hélène Dupont"])
    expect(page.locator(".type-filter-heading")).to_have_text(["People"])
    options(page).click()

    expect(field(panel, "Who is it for")).to_have_value("Hélène Dupont")
    expect(open_list(page)).to_have_count(0)
    expect(panel.locator("#id_recipient")).to_have_value(
        f"person:{address_book['helene'].person_id}"
    )

    field(panel, "Which gift").click()
    type_text(page, "BOOK")
    expect(options(page)).to_have_text(["Cooking book"])
    options(page).click()

    field(panel, "For which event").click()
    type_text(page, "party")
    options(page).click()
    panel.get_by_role("button", name="Save").click()

    expect(panel).to_be_hidden()
    plan = Relation.objects.get(gift=address_book["book"])
    assert plan.person == address_book["helene"]
    assert plan.event == address_book["party"]


def test_full_form_with_the_keyboard_alone(desk, live_server, address_book):
    page = desk
    panel = open_panel(page, live_server, "/relations/create/")
    recipient = field(panel, "Who is it for")

    recipient.focus()
    expect(recipient).to_have_attribute("aria-expanded", "false")
    type_text(page, "extra")
    expect(options(page)).to_have_count(25)
    page.keyboard.press("ControlOrMeta+a")
    type_text(page, "dupon")
    expect(recipient).to_have_attribute("aria-expanded", "true")
    first, second = options(page).all()
    expect(recipient).to_have_attribute("aria-activedescendant", first.get_attribute("id"))
    page.keyboard.press("ArrowDown")
    expect(recipient).to_have_attribute("aria-activedescendant", second.get_attribute("id"))
    expect(first).to_have_attribute("aria-selected", "false")
    expect(second).to_have_attribute("aria-selected", "true")
    # The last line offers to create what is typed, then the arrows go back to the first one
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    expect(recipient).to_have_attribute("aria-activedescendant", first.get_attribute("id"))
    page.keyboard.press("Enter")

    # Enter picked the entry and did not submit the form
    expect(recipient).to_have_value("Hélène Dupont")
    expect(recipient).to_be_focused()
    expect(panel.locator(".form-error-summary")).to_have_count(0)

    # The button that clears the choice comes first
    page.keyboard.press("Tab")
    page.keyboard.press("Tab")
    gift = field(panel, "Which gift")
    expect(gift).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(gift).to_have_attribute("aria-expanded", "true")
    type_text(page, "cook")
    page.keyboard.press("Enter")
    expect(gift).to_have_value("Cooking book")
    panel.get_by_role("button", name="Save").press("Enter")

    expect(panel).to_be_hidden()
    assert Relation.objects.get(gift=address_book["book"]).person == address_book["helene"]


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_editing_in_the_panel_with_the_mouse(desk, live_server, seed_data_e2e, theme):
    page = desk
    plan = seed_data_e2e.relations[0]
    page.add_init_script(f"localStorage.setItem('theme', '{theme}')")
    panel = open_panel(page, live_server, f"/relations/{plan.relation_id}/edit/")
    expect(field(panel, "Recipient")).to_have_value("Mom Seed")

    field(panel, "Recipient").click()
    type_text(page, "marie")
    background = page.locator(".type-filter-popup").evaluate(
        "el => getComputedStyle(el).backgroundColor"
    )
    assert (background == "rgb(255, 255, 255)") == (theme == "light")
    options(page).click()
    panel.get_by_role("button", name="Save").click()

    expect(panel).to_be_hidden()
    plan.refresh_from_db()
    assert str(plan.person) == "Marie Martin"


def test_accents_no_match_and_highlighting(desk, live_server, seed_data_e2e):
    page = desk
    go(page, live_server, "relation_edit", seed_data_e2e.relations[0].relation_id)
    page.evaluate(RECORD_ANNOUNCEMENTS_JS)
    recipient = field(page, "Recipient")

    recipient.click()
    count = options(page).count()
    type_text(page, "HELENE")
    expect(options(page).locator("mark")).to_have_text(["Hélène"])

    type_text(page, "xyz")
    expect(page.locator(".type-filter-empty")).to_be_visible()
    expect(page.locator(".type-filter-empty")).to_have_text("No match")
    page.wait_for_function("window.announcements.includes('No match')")
    expect(options(page)).to_have_count(0)
    page.keyboard.press("Enter")
    expect(recipient).to_have_attribute("aria-expanded", "true")

    recipient.fill("")
    expect(options(page)).to_have_count(count)
    expect(page.locator(".type-filter-empty")).to_be_hidden()


def test_labels_are_shown_as_text(desk, live_server, seed_data_e2e):
    gift = seed_data_e2e.gifts["novel"]
    gift.name = "<img src=x onerror=window.hacked=1>"
    gift.save()
    page = desk
    go(page, live_server, "relation_create")

    field(page, "Which gift").click()
    type_text(page, "img")

    expect(options(page)).to_have_text([gift.name])
    assert page.evaluate("window.hacked") is None


# ---- Existing value --------------------------------------------------------------------------


def test_reopening_a_choice_highlights_it_and_keeps_it(desk, live_server, seed_data_e2e):
    page = desk
    plan = seed_data_e2e.relations[0]
    go(page, live_server, "relation_edit", plan.relation_id)
    recipient = field(page, "Recipient")
    expect(recipient).to_have_value("Mom Seed")
    expect(field(page, "Gift")).to_have_value("Smartphone")

    recipient.click()
    expect(recipient).to_have_value("")
    expect(recipient).to_have_attribute("placeholder", "Mom Seed")
    selected = page.locator('.type-filter-list [aria-selected="true"]')
    expect(selected).to_have_attribute("aria-current", "true")
    expect(selected).to_have_text("Mom Seed")
    expect(selected).to_have_class(re.compile("type-filter-option--active"))
    expect(selected).to_be_in_viewport()

    type_text(page, "marie")
    page.keyboard.press("Escape")
    expect(recipient).to_have_value("Mom Seed")

    # Typing on the closed field starts a new search too, instead of editing the name
    type_text(page, "marie")
    expect(recipient).to_have_value("marie")
    expect(options(page)).to_have_text(["Marie Martin"])
    page.locator("h1").click()
    expect(recipient).to_have_value("Mom Seed")
    expect(page.locator("#id_recipient")).to_have_value(plan.recipient_key)


def test_clearing_an_optional_choice(desk, live_server, seed_data_e2e):
    page = desk
    plan = seed_data_e2e.relations[0]
    go(page, live_server, "relation_edit", plan.relation_id)
    event = field(page, "Event")
    expect(event).to_have_value("Christmas")

    # The recipient and the gift of a plan are required: only the event can be cleared
    page.get_by_role("button", name=re.compile("^Clear selection")).click()
    expect(event).to_have_value("")
    expect(event).to_be_focused()
    expect(page.get_by_role("button", name=re.compile("^Clear selection"))).to_have_count(0)
    page.get_by_role("button", name="Save").click()

    page.wait_for_url(lambda url: "/edit/" not in url)
    plan.refresh_from_db()
    assert plan.event is None


@pytest.mark.parametrize("key", ["Dead", "Unidentified"])
def test_accent_keys_and_phone_keyboards_also_start_a_new_search(
    desk, live_server, seed_data_e2e, key
):
    page = desk
    go(page, live_server, "relation_edit", seed_data_e2e.relations[0].relation_id)
    recipient = field(page, "Recipient")
    recipient.focus()
    page.keyboard.press("End")

    recipient.dispatch_event("keydown", {"key": key, "bubbles": True})
    # Text without a key press, as these keyboards insert it
    page.keyboard.insert_text("mar")

    expect(recipient).to_have_value("mar")


# ---- Integration with the forms --------------------------------------------------------------


def test_escape_closes_the_list_and_not_the_panel(desk, live_server):
    page = desk
    panel = open_panel(page, live_server, "/relations/create/")
    recipient = field(panel, "Who is it for")

    recipient.click()
    type_text(page, "mar")
    page.keyboard.press("Escape")

    expect(recipient).to_have_attribute("aria-expanded", "false")
    expect(recipient).to_be_focused()
    expect(panel).to_have_class(re.compile(r"\bshow\b"))
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()


def test_search_text_is_neither_a_change_nor_submitted(desk, live_server):
    page = desk
    panel = open_panel(page, live_server, "/relations/create/")
    recipient = field(panel, "Who is it for")

    recipient.click()
    type_text(page, "marie")
    with page.expect_request(lambda request: request.method == "POST") as posted:
        panel.get_by_role("button", name="Save").click()

    assert "marie" not in posted.value.post_data.lower()
    expect(panel.get_by_text("Select a recipient.").first).to_be_visible()

    field(panel, "Who is it for").click()
    type_text(page, "marie")
    # Longer than the debounce of unsaved-changes.js
    page.wait_for_timeout(300)
    expect(panel.locator("form")).not_to_have_class(re.compile("form-modified"))


def test_picking_refreshes_the_repeat_gift_hint_and_the_surprise_default(
    desk, live_server, seed_data_e2e
):
    page = desk
    go(page, live_server, "relation_create")

    field(page, "Which gift").click()
    type_text(page, "smart")
    page.keyboard.press("Enter")
    field(page, "Who is it for").click()
    type_text(page, "mom")
    with page.expect_response(lambda response: "surprise-default" in response.url) as surprise:
        page.keyboard.press("Enter")

    assert f"person%3A{seed_data_e2e.persons['mom'].person_id}" in surprise.value.url
    expect(page.locator("[data-repeat-gift-hint]")).to_contain_text("Smartphone")


def test_a_value_set_by_the_page_is_shown(desk, live_server, address_book):
    page = desk
    go(page, live_server, "relation_create")

    page.locator("#id_gift").select_option(str(address_book["book"].pk))

    expect(field(page, "Which gift")).to_have_value("Cooking book")


def test_errors_and_help_are_linked_to_the_field(desk, live_server):
    page = desk
    panel = open_panel(page, live_server, "/relations/create/")
    field(panel, "Who is it for").click()
    type_text(page, "marie")
    page.keyboard.press("Enter")
    panel.get_by_role("button", name="Save").click()
    summary_link = panel.locator(".form-error-summary a", has_text="Which gift")
    expect(summary_link).to_be_visible()

    gift = field(panel, "Which gift")
    expect(gift).to_have_attribute("aria-invalid", "true")
    expect(gift).to_have_accessible_description(re.compile("Choose a gift or name a new one"))
    expect(field(panel, "Who is it for")).to_have_value("Marie Martin")
    summary_link.click()
    expect(gift).to_be_focused()


@pytest.mark.parametrize(
    ("url_name", "source", "labels"),
    [
        ("person_relation_create", "mom", ["Which gift", "For which event"]),
        ("person_group_relation_create", "family", ["Which gift", "For which event"]),
        ("gift_relation_create", "novel", ["Who is it for", "For which event"]),
    ],
)
def test_forms_opened_from_a_person_a_group_or_a_gift(
    desk, live_server, seed_data_e2e, url_name, source, labels
):
    page = desk
    ids = {
        "mom": seed_data_e2e.persons["mom"].person_id,
        "family": seed_data_e2e.groups["family"].group_id,
        "novel": seed_data_e2e.gifts["novel"].gift_id,
    }
    go(page, live_server, url_name, ids[source])

    for label in labels:
        field(page, label).click()
        type_text(page, "a")
        expect(options(page).first).to_be_visible()
        page.keyboard.press("Escape")


def test_native_selectors_work_without_javascript(
    browser, browser_context_args, live_server, address_book, sign_in
):
    context = browser.new_context(**browser_context_args, java_script_enabled=False)
    sign_in(context)
    page = context.new_page()
    page.goto(live_server.url + reverse("gift_manager:relation_create"))
    page.locator("#id_recipient").select_option(label="Hélène Dupont")
    page.locator("#id_gift").select_option(label="Cooking book")
    page.get_by_role("button", name="Save").click()
    page.wait_for_url(lambda url: "/create/" not in url)
    context.close()

    assert Relation.objects.get(gift=address_book["book"]).person == address_book["helene"]


def test_adding_and_removing_a_choice_is_announced(desk, live_server, address_book):
    page = desk
    go(page, live_server, "received_gift_create")
    page.evaluate(RECORD_ANNOUNCEMENTS_JS)

    field(page, "Givers").fill("helene")
    page.keyboard.press("Enter")
    page.wait_for_function("window.announcements.includes('Hélène Dupont added')")

    page.get_by_role("button", name="Remove Hélène Dupont").click()
    page.wait_for_function("window.announcements.includes('Hélène Dupont removed')")


# ---- Phones ----------------------------------------------------------------------------------


def list_box(page: Page) -> dict:
    return page.locator(".type-filter-popup").bounding_box()


def test_phone_opens_the_keyboard_on_the_second_tap(phone, live_server, address_book):
    page = phone
    go(page, live_server, "relation_create")
    recipient = field(page, "Who is it for")

    recipient.tap()
    expect(options(page).first).to_be_visible()
    expect(recipient).to_be_focused()
    expect(recipient).to_have_attribute("inputmode", "none")
    expect(page.locator(".type-filter-backdrop")).to_be_visible()
    # The list takes the height left under the field
    box = list_box(page)
    assert PHONE["height"] - 20 <= box["y"] + box["height"] <= PHONE["height"]

    page.locator(".type-filter-icon--search").first.tap(force=True)
    expect(recipient).not_to_have_attribute("inputmode", "none")
    expect(recipient).to_be_focused()
    expect(recipient).to_have_attribute("aria-expanded", "true")

    # The on-screen keyboard shrinks the visible area
    page.set_viewport_size({"width": PHONE["width"], "height": 380})
    type_text(page, "e")
    expect(options(page).first).to_be_in_viewport()
    box = list_box(page)
    assert box["y"] >= 0
    assert box["y"] + box["height"] <= 380
    assert box["height"] >= 100

    page.keyboard.press("Backspace")
    type_text(page, "dupont")
    options(page).tap()
    expect(recipient).to_have_value("Hélène Dupont")
    expect(recipient).to_have_attribute("inputmode", "none")
    expect(page.locator(".type-filter-backdrop")).to_have_count(0)


def test_phone_tapping_the_dimmed_form_only_closes_the_list(phone, live_server):
    page = phone
    panel = open_panel(page, live_server, "/relations/create/")
    recipient = field(panel, "Who is it for")
    panel.locator("#id_recipient").select_option(label="Marie Martin")

    recipient.tap()
    expect(options(page).first).to_be_visible()
    # The close button of the panel lies under the dimmed area
    close = panel.locator(".offcanvas-header .btn-close").bounding_box()
    page.touchscreen.tap(close["x"] + close["width"] / 2, close["y"] + close["height"] / 2)

    expect(open_list(page)).to_have_count(0)
    expect(recipient).to_have_value("Marie Martin")
    expect(panel).to_have_class(re.compile(r"\bshow\b"))


def test_phone_list_stays_open_while_scrolling_it(phone, live_server):
    page = phone
    panel = open_panel(page, live_server, "/relations/create/")
    field(panel, "For which event").tap()
    expect(options(page).first).to_be_visible()
    open_list(page).evaluate("list => { list.scrollTop = 50; }")
    expect(open_list(page)).to_be_visible()

    # The icon and the text do not overlap in the panel's phone layout
    padding = field(panel, "For which event").evaluate(
        "el => parseFloat(getComputedStyle(el).paddingLeft)"
    )
    assert padding >= 40


def test_list_keeps_its_place_when_the_visible_area_changes(phone, live_server):
    page = phone
    go(page, live_server, "relation_create")
    field(page, "Who is it for").tap()
    type_text(page, "e")
    entries = open_list(page)
    expect(options(page).nth(20)).to_be_attached()
    entries.evaluate("list => { list.scrollTop = 200; }")

    # The on-screen keyboard is dismissed to see more of the list
    page.set_viewport_size({"width": PHONE["width"], "height": PHONE["height"] + 60})
    page.wait_for_timeout(300)

    assert entries.evaluate("list => list.scrollTop") == 200


def test_list_stays_under_its_field_with_reduced_motion(desk, live_server):
    page = desk
    page.emulate_media(reduced_motion="reduce")
    go(page, live_server, "relation_create")
    chooser = field(page, "Who is it for")
    chooser.click()

    for letter in "mom":
        type_text(page, letter)
        box, chooser_box = list_box(page), chooser.bounding_box()
        assert abs(box["x"] - chooser_box["x"]) < 2
        assert 0 <= box["y"] - (chooser_box["y"] + chooser_box["height"]) < 20


def test_tablet_field_stays_below_the_navbar(phone, live_server):
    page = phone
    page.set_viewport_size({"width": 1024, "height": 600})
    go(page, live_server, "relation_create")

    field(page, "Who is it for").tap()
    expect(options(page).first).to_be_visible()

    navbar = page.locator(".navbar.fixed-top").bounding_box()
    assert field(page, "Who is it for").bounding_box()["y"] >= navbar["y"] + navbar["height"]
