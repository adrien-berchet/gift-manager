"""Regression coverage for clipped cards and controls on narrow phone screens."""

import re

import pytest
from playwright.sync_api import expect

from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.e2e.test_theme_contrast_e2e import _wait_for_transitions

pytestmark = [pytest.mark.frontend, pytest.mark.mobile, pytest.mark.django_db(transaction=True)]


@pytest.fixture
def phone_page(page, client, live_server, seed_data_e2e, settings):
    client.force_login(seed_data_e2e.alice)
    page.context.add_cookies(
        [
            {
                "name": settings.SESSION_COOKIE_NAME,
                "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
                "url": live_server.url,
            }
        ]
    )
    return page


def wait_for_list_idle(page):
    """Wait until the list grid has settled after loading.

    The grid is aria-busy while its page size update measures the cards and re-renders the
    rows, hiding them meanwhile, and until its initial sort has re-rendered the rows: a click
    on a row action then lands on nothing.
    """
    expect(page.locator(".gridjs-tbody .gridjs-tr").first).to_be_attached()
    expect(page.locator('[aria-busy="true"]:has(.gridjs-tbody)')).to_have_count(0)


def assert_cards_fit(page):
    """Check the cards themselves: hidden overflow can mask a broken document width."""
    cards = page.locator('[data-view="card"] .gridjs-tbody .gridjs-tr')
    expect(cards.first).to_be_visible()
    assert cards.evaluate_all("""cards => cards.every(card => {
        const bounds = card.getBoundingClientRect();
        return bounds.left >= 0 && bounds.right <= innerWidth &&
            [...card.querySelectorAll('.gridjs-td')].every(cell =>
                cell.scrollWidth <= cell.clientWidth + 1);
    })""")


@pytest.mark.parametrize("width", [320, 375, 390])
def test_phone_cards_fit_with_long_content(phone_page, live_server, seed_data_e2e, width):
    person = next(iter(seed_data_e2e.persons.values()))
    person.first_name = "Alexandria" * 8
    person.save(update_fields=["first_name"])
    page = phone_page
    page.set_viewport_size({"width": width, "height": 812})

    for route in ["persons", "gifts", "events"]:
        page.goto(f"{live_server.url}/en/{route}/")
        assert_cards_fit(page)
        expect(page.locator(".gridjs-tbody .gridjs-td[data-label]").first).to_be_visible()


def test_phone_form_controls_fit_and_remain_readable(phone_page, live_server):
    page = phone_page
    page.set_viewport_size({"width": 320, "height": 568})
    page.goto(f"{live_server.url}/en/persons/")
    page.locator('[data-action="create"]:visible').first.click()
    panel = page.locator("#editPanel")
    expect(panel.locator("form")).to_be_visible()
    expect(panel).to_have_css("transform", "none")
    controls = panel.locator(
        ".form-control:visible, .form-select:visible, "
        ".form-input-text:visible, .form-date-input:visible, .form-textarea:visible"
    )
    assert controls.count() > 0
    assert controls.evaluate_all("""controls => controls.every(control => {
        const bounds = control.getBoundingClientRect();
        return parseFloat(getComputedStyle(control).fontSize) >= 16 &&
            bounds.height >= 44 && bounds.left >= 0 && bounds.right <= innerWidth;
    })""")
    save = panel.locator('button[type="submit"]')
    save.scroll_into_view_if_needed()
    expect(save).to_be_in_viewport()
    page.set_viewport_size({"width": 568, "height": 320})
    save.scroll_into_view_if_needed()
    expect(save).to_be_in_viewport()
    panel.locator('.btn-close[data-bs-dismiss="offcanvas"]').click()
    expect(panel).not_to_be_visible()


def test_phone_navigation_fits_short_viewport(phone_page, live_server):
    page = phone_page
    page.set_viewport_size({"width": 320, "height": 568})
    page.goto(f"{live_server.url}/en/")
    # Skip links must stay offscreen until keyboard focus, including on phones.
    assert page.locator(".skip-link").first.evaluate(
        "link => link.getBoundingClientRect().bottom <= 0"
    )
    page.locator(".navbar-toggler").click()
    menu = page.locator(".navbar-collapse.show")
    expect(menu).to_be_visible()
    assert menu.evaluate("element => element.getBoundingClientRect().bottom <= innerHeight")
    logout = menu.locator('a[href$="/logout/"]:visible')
    logout.scroll_into_view_if_needed()
    expect(logout).to_be_in_viewport()
    page.locator("#navbarMoreDropdown").click()
    expect(menu.locator(".dropdown-menu.show")).to_be_visible()
    menu.locator('a.dropdown-item[href$="/events/"]').click()
    expect(page).to_have_url(f"{live_server.url}/en/events/")


@pytest.mark.parametrize("language", ["en", "fr"])
def test_phone_edit_actions_stay_visible_while_fields_scroll(phone_page, live_server, language):
    page = phone_page
    page.set_viewport_size({"width": 320, "height": 568})
    page.goto(f"{live_server.url}/{language}/persons/")
    wait_for_list_idle(page)
    page.locator('[data-action="edit"]:visible').first.click()
    panel = page.locator("#editPanel")
    expect(panel.locator("form")).to_be_visible()
    expect(panel).to_have_css("transform", "none")
    fields = panel.locator(".form-fields")
    actions = panel.locator(".panel-form-actions")
    cancel = actions.locator('[data-bs-dismiss="offcanvas"]')
    save = actions.locator('button[type="submit"].btn-primary')
    delete = actions.locator('[data-action="delete"]')

    for viewport in [{"width": 320, "height": 568}, {"width": 568, "height": 320}]:
        page.set_viewport_size(viewport)
        for scroll_position in [0, 100_000]:
            fields.evaluate("(element, top) => element.scrollTop = top", scroll_position)
            for button in [delete, cancel, save]:
                expect(button).to_be_in_viewport(ratio=1)
            bounds = actions.bounding_box()
            assert abs(bounds["y"] + bounds["height"] - viewport["height"]) <= 1
            assert abs(cancel.bounding_box()["y"] - save.bounding_box()["y"]) <= 2
            assert fields.bounding_box()["y"] + fields.bounding_box()["height"] <= bounds["y"] + 1
        assert fields.evaluate("element => element.scrollTop > 0")

    # A soft keyboard can shrink the visual viewport without resizing the layout viewport.
    page.set_viewport_size({"width": 320, "height": 568})
    page.evaluate("""() => {
        Object.defineProperty(visualViewport, 'height', {configurable: true, value: 320});
        Object.defineProperty(visualViewport, 'offsetTop', {configurable: true, value: 20});
        visualViewport.dispatchEvent(new Event('resize'));
    }""")
    assert panel.bounding_box()["height"] == pytest.approx(320, abs=1)
    assert actions.bounding_box()["y"] + actions.bounding_box()["height"] <= 341
    for button in [delete, cancel, save]:
        expect(button).to_be_in_viewport(ratio=1)
    page.evaluate("""() => {
        delete visualViewport.height;
        delete visualViewport.offsetTop;
        visualViewport.dispatchEvent(new Event('resize'));
    }""")
    cancel.click()
    expect(panel).not_to_be_visible()


def test_phone_edit_save_cancel_and_delete_confirmation(phone_page, live_server, seed_data_e2e):
    page = phone_page
    # Alice may be the only owner of a gift shared with Bob: as friends, she can hand it over,
    # so the form keeps a delete-like action that opens the confirmation
    seed_data_e2e.alice.profile.friends.add(seed_data_e2e.bob.profile)
    page.set_viewport_size({"width": 375, "height": 667})
    page.goto(f"{live_server.url}/en/gifts/")
    wait_for_list_idle(page)
    page.locator('[data-action="edit"]:visible').first.click()
    panel = page.locator("#editPanel")
    name = panel.locator('[name="name"]')
    expect(name).to_be_visible()
    edit_url = panel.locator("form").get_attribute("action")
    name.fill("Saved on a phone")
    panel.locator('.panel-form-actions button[type="submit"].btn-primary').click()
    expect(panel).not_to_be_visible()
    edit = page.locator(f'a[data-action="edit"][href="{edit_url}"]:visible')
    edit.click()
    expect(name).to_have_value("Saved on a phone")
    name.fill("Discarded phone edit")
    panel.locator('.panel-form-actions [data-bs-dismiss="offcanvas"]').click()
    page.locator("#discard-changes-btn").click()
    expect(panel).not_to_be_visible()
    edit.click()
    expect(name).to_have_value("Saved on a phone")
    panel.locator('.panel-form-actions [data-action="delete"]').click()
    confirmation = page.locator("#confirmModal")
    expect(confirmation).to_be_visible()
    confirmation.locator('.modal-footer [data-bs-dismiss="modal"]').click()
    expect(confirmation).not_to_be_visible()
    expect(panel).to_be_visible()
    expect(name).to_have_value("Saved on a phone")
    panel.locator('.panel-form-actions [data-bs-dismiss="offcanvas"]').click()
    expect(panel).not_to_be_visible()


def test_phone_confirm_modal_keeps_its_size_without_a_keyboard(
    phone_page, live_server, seed_data_e2e
):
    """Focus alone must not count as a soft keyboard: the modal moved its buttons under the tap.

    The hand-over confirmation focuses its new-owner select once it opens. A select opens a
    picker, not a keyboard, and nothing shrank the screen, yet the modal was capped to half the
    screen height shortly after it opened.
    """
    page = phone_page
    seed_data_e2e.alice.profile.friends.add(seed_data_e2e.bob.profile)
    page.set_viewport_size({"width": 375, "height": 667})
    page.goto(f"{live_server.url}/en/gifts/")
    wait_for_list_idle(page)
    page.locator('[data-action="edit"]:visible').first.click()
    panel = page.locator("#editPanel")
    expect(panel.locator('[name="name"]')).to_be_visible()
    page.evaluate("""() => {
        window.__confirmShown = new Promise(resolve => document.addEventListener(
            'shown.bs.modal', e => { if (e.target.id === 'confirmModal') resolve(); }));
    }""")
    panel.locator('.panel-form-actions [data-action="delete"]').click()
    confirmation = page.locator("#confirmModal")
    expect(confirmation).to_be_visible()
    expect(confirmation.locator("select")).to_be_focused()
    # The dialog may still slide by a fraction of a pixel when Bootstrap reports it shown
    page.evaluate("window.__confirmShown")
    cancel = confirmation.locator('.modal-footer [data-bs-dismiss="modal"]')
    box = cancel.bounding_box()
    # Past the 100ms focus and 300ms keyboard delays of mobile-responsive.js
    page.evaluate("() => new Promise(resolve => setTimeout(resolve, 600))")

    expect(confirmation.locator(".modal-dialog")).not_to_have_class(
        re.compile(r"\bkeyboard-visible\b")
    )
    assert not page.evaluate("document.body.classList.contains('keyboard-visible')")
    assert cancel.bounding_box() == pytest.approx(box, abs=2)


def test_phone_shrunk_screen_marks_the_soft_keyboard(phone_page, live_server):
    """A soft keyboard shrinks the visual viewport: that is what marks it as visible."""
    page = phone_page
    page.set_viewport_size({"width": 375, "height": 667})
    page.goto(f"{live_server.url}/en/gifts/")
    wait_for_list_idle(page)
    is_marked = "document.body.classList.contains('keyboard-visible')"

    page.evaluate("""() => {
        Object.defineProperty(visualViewport, 'height', {configurable: true, value: 360});
        visualViewport.dispatchEvent(new Event('resize'));
    }""")
    assert page.evaluate(is_marked)

    page.evaluate("""() => {
        delete visualViewport.height;
        visualViewport.dispatchEvent(new Event('resize'));
    }""")
    assert not page.evaluate(is_marked)


# The page is loaded in one orientation, then the phone is turned to the other one. A large phone
# is not even as narrow as a phone layout in landscape.
@pytest.mark.parametrize("portrait", [(375, 667), (390, 844)])
@pytest.mark.parametrize("loaded_in", ["portrait", "landscape"])
def test_phone_rotation_is_not_a_soft_keyboard(phone_page, live_server, portrait, loaded_in):
    """The height without a keyboard changes with the orientation: it must be measured again."""
    page = phone_page
    width, height = portrait
    sizes = [{"width": width, "height": height}, {"width": height, "height": width}]
    if loaded_in == "landscape":
        sizes.reverse()
    is_marked = "document.body.classList.contains('keyboard-visible')"
    page.set_viewport_size(sizes[0])
    page.goto(f"{live_server.url}/en/gifts/")
    wait_for_list_idle(page)

    page.set_viewport_size(sizes[1])
    # Past the 100ms after which mobile-responsive.js handles a resize
    page.wait_for_timeout(300)
    assert not page.evaluate(is_marked)

    # A real keyboard is still detected in portrait, and its end too
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_timeout(300)
    page.set_viewport_size({"width": width, "height": height - 300})
    page.wait_for_function(is_marked)
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_function(f"!{is_marked}")


@pytest.mark.parametrize("width", [375, 1280])
@pytest.mark.parametrize("action", ["create", "edit"])
def test_edit_panel_opens_without_automatic_field_scroll(phone_page, live_server, width, action):
    page = phone_page
    page.set_viewport_size({"width": width, "height": 667})
    page.add_init_script("""(() => {
        window.panelScrollCalls = [];
        const original = Element.prototype.scrollIntoView;
        Element.prototype.scrollIntoView = function(options) {
            if (this.closest('#editPanel')) window.panelScrollCalls.push(options);
            return original.call(this, options);
        };
    })()""")
    page.goto(f"{live_server.url}/en/relations/")
    page.locator(f'[data-action="{action}"]:visible').first.click()
    panel = page.locator("#editPanel")
    expect(panel.locator("form")).to_be_visible()
    expect(panel).to_have_css("transform", "none")
    # Observe past the former 300ms autofocus + 300ms keyboard + 100ms scroll timers.
    page.evaluate("() => new Promise(resolve => setTimeout(resolve, 1200))")
    assert page.evaluate("window.panelScrollCalls") == []
    assert panel.locator(".form-fields").evaluate("element => element.scrollTop") == 0
    expect(panel.locator(".btn-close")).to_be_focused()

    page.keyboard.press("Tab")
    # Not the native select under a type-to-filter field, which the keyboard skips
    first_field = (
        panel.locator(".form-fields")
        .locator('input:not([type="hidden"]), select:not([tabindex="-1"]), textarea')
        .first
    )
    expect(first_field).to_be_focused()


def test_edit_panel_validation_errors_still_receive_focus(phone_page, live_server):
    page = phone_page
    page.set_viewport_size({"width": 375, "height": 667})
    page.goto(f"{live_server.url}/en/gifts/")
    wait_for_list_idle(page)
    page.locator('[data-action="edit"]:visible').first.click()
    panel = page.locator("#editPanel")
    expect(panel.locator("form")).to_be_visible()
    # Let the invalid value reach Django rather than stop at client-side validation.
    name = panel.locator('[name="name"]')
    name.evaluate("field => field.removeAttribute('required')")
    name.fill("")
    panel.locator('.panel-form-actions button[type="submit"].btn-primary').click()
    errors = panel.locator(".form-error-summary")
    expect(errors).to_be_visible()
    expect(errors).to_be_in_viewport()
    page.evaluate("() => new Promise(resolve => setTimeout(resolve, 1200))")
    expect(errors).to_be_focused()


def test_phone_panel_and_delete_dialog_have_touch_sized_controls(
    phone_page, live_server, seed_data_e2e
):
    # A second owner makes every gift deletable: the last owner cannot be removed
    for gift in Gift.objects.all():
        PermissionService.create_or_update_permission(
            seed_data_e2e.bob, gift, permission_level=PermissionLevel.OWNER
        )
    page = phone_page
    page.set_viewport_size({"width": 375, "height": 667})
    page.goto(f"{live_server.url}/en/gifts/")
    wait_for_list_idle(page)
    page.locator('[data-action="edit"]:visible').first.click()
    panel = page.locator("#editPanel")
    expect(panel.locator("form")).to_be_visible()
    assert_touch_sized(panel)

    panel.locator(".btn-close").click()
    expect(panel).to_be_hidden()

    toggle = page.locator(".grid-action-menu-toggle:visible").first
    toggle.evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")
    toggle.click()
    page.locator('.grid-action-menu [data-action="delete"]:visible').click()
    confirmation = page.locator("#confirmModal")
    expect(confirmation.locator(".modal-footer button").first).to_be_visible()
    assert_touch_sized(confirmation)


def assert_touch_sized(container):
    """Every visible button and field of the container is at least 36px high."""
    controls = container.locator(
        "button:visible, select:visible, textarea:visible, "
        "input:visible:not([type='checkbox']):not([type='radio'])"
    )
    heights = controls.evaluate_all(
        "elements => elements.map("
        "el => [el.outerHTML.slice(0, 80), el.getBoundingClientRect().height])"
    )
    assert heights
    assert [item for item in heights if item[1] < 36] == []


def test_bottom_nav_on_phone(phone_page, live_server):
    page = phone_page
    page.set_viewport_size({"width": 390, "height": 812})
    page.goto(f"{live_server.url}/en/gifts/")

    bar = page.locator("#bottom-nav")
    expect(bar).to_be_visible()
    expect(bar.locator("a.bottom-nav-item")).to_have_count(4)
    expect(bar.locator("a.active")).to_have_text("Gifts")
    expect(bar.locator("a.active")).to_have_attribute("aria-current", "page")

    for target in bar.locator("a, button").all():
        box = target.bounding_box()
        assert box["width"] >= 44 and box["height"] >= 44

    # Content must not be hidden behind the bar
    bar_height = bar.bounding_box()["height"]
    assert page.evaluate("parseFloat(getComputedStyle(document.body).paddingBottom)") >= bar_height

    page.locator("#bottom-nav-create").click()
    sheet = page.locator("#quickCreateSheet")
    expect(sheet).to_be_visible()
    expect(sheet.locator("a[data-action='create']")).to_have_count(4)
    # All four actions are visible without scrolling inside the sheet
    body = sheet.locator(".offcanvas-body")
    metrics = body.evaluate("""el => [el.scrollHeight, el.clientHeight,
        getComputedStyle(el.parentElement).height, getComputedStyle(el.parentElement).maxHeight]""")
    assert metrics[0] <= metrics[1] + 1, metrics
    for link in sheet.locator("a[data-action='create']").all():
        expect(link).to_be_in_viewport(ratio=1)
    sheet.get_by_role("link", name="New gift", exact=True).click()
    expect(page.locator("#editPanel")).to_be_visible()


def test_bottom_nav_hidden_on_desktop(phone_page, live_server):
    page = phone_page
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server.url}/en/gifts/")
    expect(page.locator("#bottom-nav")).to_be_hidden()
    expect(page.get_by_role("link", name="Gift Plans").first).to_be_visible()


OVERFLOW_OFFENDERS_JS = """() => [...document.querySelectorAll('body *')]
    .filter(el => el.getBoundingClientRect().right > innerWidth + 1 &&
        !el.closest('.offcanvas, .modal, .toast-container') && el.offsetParent !== null)
    .slice(0, 8)
    .map(el => {
        const box = el.getBoundingClientRect();
        return `${el.tagName}.${el.className} w=${Math.round(box.width)} r=${Math.round(box.right)}`;
    })"""


@pytest.mark.parametrize("language", ["en", "fr"])
@pytest.mark.parametrize("width", [320, 340, 357])
def test_recipients_page_has_no_horizontal_scroll(phone_page, live_server, width, language):
    page = phone_page
    page.set_viewport_size({"width": width, "height": 812})
    page.goto(f"{live_server.url}/{language}/recipients/")
    expect(page.locator("#bottom-nav")).to_be_visible()

    scroll_width = page.evaluate("document.documentElement.scrollWidth")
    assert scroll_width <= width, (scroll_width, page.evaluate(OVERFLOW_OFFENDERS_JS))


def test_quick_create_sheet_spans_wide_phones(phone_page, live_server):
    page = phone_page
    page.set_viewport_size({"width": 430, "height": 932})
    page.goto(f"{live_server.url}/en/gifts/")
    page.locator("#bottom-nav-create").click()
    sheet = page.locator("#quickCreateSheet")
    expect(sheet).to_be_visible()
    expect(sheet).not_to_have_class(re.compile(r"showing"))
    # The page keeps a scrollbar gutter, so compare with the bar rather than the viewport
    assert sheet.bounding_box()["width"] == pytest.approx(
        page.locator("#bottom-nav").bounding_box()["width"], abs=1
    )


def test_bottom_nav_active_tab_is_distinct_in_dark_mode(phone_page, live_server):
    page = phone_page
    page.set_viewport_size({"width": 390, "height": 812})
    page.goto(f"{live_server.url}/en/gifts/")
    page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")

    def color(link):
        _wait_for_transitions(page, "#bottom-nav a")
        return link.evaluate("el => getComputedStyle(el).color")

    active = page.locator("#bottom-nav a.active")
    active_color = color(active)
    active.hover()
    assert color(active) == active_color
    for link in page.locator("#bottom-nav a:not(.active)").all():
        link_color = color(link)
        assert link_color != active_color
        # A tapped link stays hovered on touch screens: it must not look like the active one
        link.hover()
        assert color(link) == link_color


@pytest.mark.parametrize("language", ["en", "fr"])
@pytest.mark.parametrize("width", [320, 411])
def test_detail_and_profile_pages_have_no_horizontal_overflow_on_phones(
    phone_page, live_server, seed_data_e2e, width, language
):
    page = phone_page
    page.set_viewport_size({"width": width, "height": 748})

    person = next(iter(seed_data_e2e.persons.values()))
    group = next(iter(seed_data_e2e.groups.values()))
    gift = next(iter(seed_data_e2e.gifts.values()))
    relation = seed_data_e2e.relations[0]
    event = next(iter(seed_data_e2e.events.values()))

    routes = [
        f"/{language}/persons/{person.person_id}/",
        f"/{language}/person_groups/{group.group_id}/",
        f"/{language}/gifts/{gift.gift_id}/",
        f"/{language}/relations/{relation.relation_id}/",
        f"/{language}/events/{event.event_id}/",
        f"/{language}/profile/",
        f"/{language}/relations/guided/",
    ]

    for route in routes:
        page.goto(f"{live_server.url}{route}")
        expect(page.locator("#bottom-nav")).to_be_visible()

        scroll_width = page.evaluate("document.documentElement.scrollWidth")
        assert scroll_width <= width, (route, scroll_width, page.evaluate(OVERFLOW_OFFENDERS_JS))

        # Top navbar toggler and bottom nav must remain completely inside the viewport
        for selector in [".navbar-toggler", "#bottom-nav"]:
            box = page.locator(selector).bounding_box()
            assert box is not None, (route, selector)
            assert box["x"] >= -1 and box["x"] + box["width"] <= width + 1, (route, selector, box)

        # Action buttons on detail pages must wrap and stay within the viewport
        action_buttons = page.locator(".action-buttons .btn:visible")
        if action_buttons.count() > 0:
            assert action_buttons.evaluate_all(
                """(buttons, maxW) => buttons.every(btn => {
                    const rect = btn.getBoundingClientRect();
                    return rect.left >= 0 && rect.right <= maxW + 1;
                })""",
                width,
            ), (route, "action-buttons overflow")

        # Person Group Detail tabs must all be visible within the viewport without clipping
        group_tabs = page.locator("#groupTab .nav-link:visible")
        if group_tabs.count() > 0:
            assert group_tabs.evaluate_all(
                """(tabs, maxW) => tabs.every(tab => {
                    const rect = tab.getBoundingClientRect();
                    return rect.left >= 0 && rect.right <= maxW + 1 &&
                        tab.scrollWidth <= tab.clientWidth + 1;
                })""",
                width,
            ), (route, "groupTab overflow")

        # Guided relation stepper items must wrap cleanly within the viewport
        guided_steps = page.locator(".guided-steps .guided-step:visible")
        if guided_steps.count() > 0:
            assert guided_steps.evaluate_all(
                """(steps, maxW) => steps.every(step => {
                    const rect = step.getBoundingClientRect();
                    return rect.left >= 0 && rect.right <= maxW + 1;
                })""",
                width,
            ), (route, "guided-steps overflow")


@pytest.mark.parametrize("language", ["en", "fr"])
@pytest.mark.parametrize("width", [320, 411])
def test_phone_gift_suggestion_actions_fit_inside_container(
    phone_page, live_server, seed_data_e2e, width, language
):
    page = phone_page
    page.set_viewport_size({"width": width, "height": 748})

    person = seed_data_e2e.persons["mom"]
    group = seed_data_e2e.groups["family"]
    seed_data_e2e.gifts["scarf"].tags.add(seed_data_e2e.tags["gadgets"])
    for route in [
        f"/{language}/persons/{person.person_id}/",
        f"/{language}/person_groups/{group.group_id}/",
    ]:
        page.goto(f"{live_server.url}{route}")

        suggestions = page.locator("[data-gift-suggestions]")
        expect(suggestions).to_be_visible(timeout=10000)
        first_item = suggestions.locator("[data-gift-suggestion]").first
        expect(first_item).to_be_visible()

        metrics = first_item.evaluate(
            """(item, maxW) => {
                const container = item.closest('.gift-suggestions-scroll-container') || item;
                const cRect = container.getBoundingClientRect();
                const accept = item.querySelector('[data-suggestion-accept]').getBoundingClientRect();
                const dismiss = item.querySelector('[data-suggestion-dismiss]').getBoundingClientRect();
                const toggle = item.querySelector('.dropdown-toggle-split').getBoundingClientRect();
                return {
                    containerLeft: cRect.left,
                    containerRight: cRect.right,
                    acceptLeft: accept.left,
                    acceptRight: accept.right,
                    dismissLeft: dismiss.left,
                    dismissRight: dismiss.right,
                    toggleRight: toggle.right,
                    fits: (
                        accept.left >= cRect.left - 1 &&
                        accept.right <= cRect.right + 1 &&
                        dismiss.left >= cRect.left - 1 &&
                        toggle.right <= cRect.right + 1 &&
                        toggle.right <= maxW + 1
                    ),
                };
            }""",
            width,
        )
        assert metrics["fits"], (route, metrics)

        # Opening the dismiss-with-reason dropdown must keep the menu within the viewport
        first_item.locator(".dropdown-toggle-split").click()
        dropdown_menu = first_item.locator(".gift-suggestion-dropdown-menu")
        expect(dropdown_menu).to_be_visible()
        menu_box = dropdown_menu.bounding_box()
        assert menu_box is not None
        assert menu_box["x"] >= 0 and menu_box["x"] + menu_box["width"] <= width + 1, (
            route,
            menu_box,
        )


def test_phone_clicking_ai_steering_pills_does_not_scroll_viewport(
    phone_page, live_server, seed_data_e2e, monkeypatch
):
    from gift_manager.tests.suggestions.conftest import FakeAIClient

    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", FakeAIClient)
    page = phone_page
    page.set_viewport_size({"width": 411, "height": 748})
    person = seed_data_e2e.persons["mom"]
    page.goto(f"{live_server.url}/en/persons/{person.person_id}/")

    ai_block = page.locator("[data-gift-suggestions-ai]")
    expect(ai_block.locator("[data-suggestion-more-ideas]")).to_be_visible(timeout=10000)

    budget_label = ai_block.locator('label[for$="_under_30"]')
    budget_label.scroll_into_view_if_needed()
    # Position the pill near the bottom of the viewport so a center-scroll would move scrollY.
    # Scroll instantly: Bootstrap's smooth scroll-behavior would otherwise still be animating
    # when scrollY is read (Firefox/WebKit), and Playwright would click a moving pill.
    page.evaluate("window.scrollBy({top: -180, behavior: 'instant'})")
    scroll_before = page.evaluate("window.scrollY")

    budget_label.click()
    # Wait past the 300ms + 100ms soft-keyboard scroll timers in mobile-responsive.js
    page.evaluate("() => new Promise(resolve => setTimeout(resolve, 550))")
    scroll_after = page.evaluate("window.scrollY")
    assert scroll_after == scroll_before
    assert not page.evaluate("document.body.classList.contains('keyboard-visible')")
