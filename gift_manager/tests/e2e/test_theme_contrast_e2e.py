"""Text contrast of the screens fixed after the 2026-11-13 UX review (A1, A2, A7, A8)."""

import re

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.secret_santa import service as secret_santa_service
from gift_manager.services import PermissionService
from gift_manager.tests.e2e.base_test import BaseE2ETest
from gift_manager.tests.e2e.test_qa_second_pass_e2e import _contrast
from gift_manager.tests.e2e.test_received_gift_e2e import login_as
from gift_manager.tests.e2e.test_received_gift_e2e import open_page
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory

MIN_CONTRAST = 4.5
MIN_ICON_CONTRAST = 3

# Colour and background of every visible element matching the selector. The backgrounds of its
# ancestors are painted on a pixel, from the page to the element, as some are translucent.
COLORS_JS = """(selector) => {
    const pixel = document.createElement('canvas').getContext('2d');
    return [...document.querySelectorAll(selector)]
        .filter(el => el.getClientRects().length && el.textContent.trim())
        .map(el => {
            const layers = [];
            for (let node = el; node; node = node.parentElement) {
                layers.unshift(getComputedStyle(node).backgroundColor);
            }
            for (const layer of layers) {
                pixel.fillStyle = layer;
                pixel.fillRect(0, 0, 1, 1);
            }
            const [r, g, b] = pixel.getImageData(0, 0, 1, 1).data;
            return [
                el.textContent.trim().slice(0, 30), getComputedStyle(el).color, `rgb(${r}, ${g}, ${b})`,
            ];
        });
}"""


# Wait until the colour transitions of the visible elements matching the selector and of their
# ancestors, which give the background, have finished. Getting the animations applies the pending
# style changes first, so the transitions a theme switch or a hover just started are included.
# Only rendered elements: Firefox never runs the transitions of hidden ones (closed modals...).
TRANSITIONS_DONE_JS = """(selector) => {
    const nodes = new Set();
    for (const el of document.querySelectorAll(selector)) {
        if (!el.getClientRects().length) continue;
        for (let node = el; node; node = node.parentElement) nodes.add(node);
    }
    const transitions = [...nodes].flatMap(node => node.getAnimations())
        .filter(animation => animation instanceof CSSTransition);
    const done = Promise.all(transitions.map(animation => animation.finished.catch(() => null)));
    const timeout = new Promise((resolve, reject) => setTimeout(() => reject(new Error(
        'Transitions still running: ' + transitions
            .filter(animation => animation.playState === 'running')
            .map(animation => animation.transitionProperty).join(', ')
    )), 5000));
    return Promise.race([done, timeout]);
}"""


def _wait_for_transitions(page: Page, selector: str) -> None:
    """Wait for the colours to settle: a fixed delay is too short on a busy CI."""
    page.evaluate(TRANSITIONS_DONE_JS, selector)


def _wait_for_grid(page: Page) -> None:
    """Wait for the final rows: the grid renders them again for its page size and initial sort."""
    expect(page.locator(".gridjs-tbody .gridjs-tr").first).to_be_attached()
    expect(page.locator('[aria-busy="true"]:has(.gridjs-tbody)')).to_have_count(0)


def _assert_readable(page: Page, url: str, selectors: list[str], *, hover: bool = False) -> None:
    for theme in ("light", "dark"):
        open_page(page, url)
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        for selector in selectors:
            page.wait_for_selector(selector, state="visible")
            if hover:
                page.locator(selector).first.hover()
            _wait_for_transitions(page, selector)
            cells = page.evaluate(COLORS_JS, selector)
            assert cells, (theme, selector)
            unreadable = [
                (text, fg, bg, round(_contrast(fg, bg), 2))
                for text, fg, bg in cells
                if _contrast(fg, bg) < MIN_CONTRAST
            ]
            assert not unreadable, (theme, selector, unreadable)


@pytest.mark.frontend
@pytest.mark.e2e
def test_shared_with_permission_label_is_readable(page: Page, live_server, seed_data_e2e):
    mom = seed_data_e2e.persons["mom"]
    PermissionService.create_or_update_permission(
        seed_data_e2e.bob, mom, permission_level=PermissionLevel.VIEWER
    )
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:person_detail', args=[mom.person_id])}"
    _assert_readable(page, url, [".badge.bg-outline-secondary"])


@pytest.mark.frontend
@pytest.mark.e2e
def test_group_gift_tip_is_readable(page: Page, live_server, seed_data_e2e):
    plan = (
        Relation.objects.accessible_by(seed_data_e2e.alice)
        .filter(price__isnull=True, gift__price__isnull=True)
        .first()
    )
    assert plan is not None
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:relation_detail', args=[plan.relation_id])}"
    _assert_readable(page, url, [".text-warning-emphasis"])


@pytest.mark.frontend
@pytest.mark.e2e
def test_share_page_section_titles_are_readable(page: Page, live_server, seed_data_e2e):
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:share_objects')}"
    _assert_readable(page, url, ["#shareAccordion .card-header .fw-semibold", ".card-header h5"])


@pytest.mark.frontend
@pytest.mark.e2e
def test_gift_plan_workspace_badges_are_readable(page: Page, live_server, seed_data_e2e):
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:relations')}"
    _assert_readable(
        page,
        url,
        [
            ".count-chip[aria-current]",
            ".count-chip:not([aria-current])",
            ".gift-plan-status-badge",
            ".gift-plan-due-badge",
        ],
    )


@pytest.mark.frontend
@pytest.mark.e2e
def test_bottom_navigation_links_are_readable(page: Page, live_server, seed_data_e2e):
    page.set_viewport_size({"width": 390, "height": 812})
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:gifts')}"
    _assert_readable(page, url, ["#bottom-nav a.active", "#bottom-nav a:not(.active)"])


@pytest.mark.frontend
@pytest.mark.e2e
def test_grid_filter_panel_buttons_are_readable(page: Page, live_server, seed_data_e2e):
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:gifts')}"
    for theme in ("light", "dark"):
        open_page(page, url)
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        page.locator(".advanced-list-tools-summary").first.click()
        _wait_for_grid(page)
        for selector in ("[id^=toggle-selection-]", ".gridjs-td .badge"):
            page.wait_for_selector(selector, state="visible")
            _wait_for_transitions(page, selector)
            cells = page.evaluate(COLORS_JS, selector)
            assert cells, (theme, selector)
            unreadable = [cell for cell in cells if _contrast(cell[1], cell[2]) < MIN_CONTRAST]
            assert not unreadable, (theme, selector, unreadable)


@pytest.mark.frontend
@pytest.mark.e2e
def test_delete_entry_of_a_row_menu_is_red_and_readable(page: Page, live_server, seed_data_e2e):
    login_as(page, live_server.url, "alice")
    # Delete is only enabled for a gift that is not shared
    row = page.locator(".gridjs-tbody .gridjs-tr", has_text=seed_data_e2e.gifts["scarf"].name)
    entry = '.grid-action-menu-list.show [data-action="delete"]'
    for theme in ("light", "dark"):
        open_page(page, f"{live_server.url}{reverse('gift_manager:gifts')}")
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        _wait_for_grid(page)
        row.locator(".grid-action-menu-toggle").click()
        for hover in (False, True):
            if hover:
                page.locator(entry).hover()
            _wait_for_transitions(page, entry)
            [(_, fg, bg)] = page.evaluate(COLORS_JS, entry)
            red, _, blue = map(int, re.findall(r"\d+", fg))
            assert red > blue, (theme, hover, fg)
            assert _contrast(fg, bg) >= MIN_CONTRAST, (theme, hover, fg, bg)


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.parametrize(
    ("page_name", "toggle"),
    [("gifts", ".grid-action-menu-toggle"), ("home", ".dropdown-toggle-split")],
)
def test_menu_entries_are_not_link_blue_in_the_dark_theme(
    page: Page, live_server, seed_data_e2e, page_name, toggle
):
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse(f'gift_manager:{page_name}')}")
    page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
    if page_name == "gifts":
        _wait_for_grid(page)
    page.locator(toggle).first.click()
    entry = ".dropdown-menu.show li:first-child > a"
    for hover in (False, True):
        if hover:
            page.locator(entry).hover()
        _wait_for_transitions(page, entry)
        [(_, fg, _)] = page.evaluate(COLORS_JS, entry)
        channels = [int(value) for value in re.findall(r"\d+", fg)]
        # Nearly grey, like the text of the menus
        assert max(channels) - min(channels) < 10, (hover, fg)


@pytest.mark.frontend
@pytest.mark.e2e
def test_selected_list_display_is_readable(page: Page, live_server, seed_data_e2e):
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:profile_preferences')}"
    _assert_readable(page, url, [".view-option input:checked + .view-option-content"])


@pytest.mark.frontend
@pytest.mark.e2e
def test_explorer_counts_are_readable(page: Page, live_server, seed_data_e2e):
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:person_group_explorer')}"
    _assert_readable(page, url, [".explorer-count-pill"])
    # Only the parents of a group have the secondary colour
    child = seed_data_e2e.groups["close_family"]
    url = live_server.url + reverse(
        "gift_manager:person_group_explorer_with_group", args=[child.group_id]
    )
    _assert_readable(page, url, [".explorer-count-pill--secondary"])


@pytest.mark.frontend
@pytest.mark.e2e
def test_explorer_gift_tags_are_readable(page: Page, live_server, seed_data_e2e):
    tag = seed_data_e2e.tags["electronics"]
    login_as(page, live_server.url, "alice")
    url = live_server.url + reverse("gift_manager:gift_tag_explorer_with_tag", args=[tag.tag_id])
    _assert_readable(page, url, [".explorer-chip"])


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.parametrize(
    ("page_name", "selector"),
    [
        ("gifts", ".navbar-nav .nav-link:not(.active)"),
        ("gifts", ".navbar-nav .search-trigger"),
        ("person_group_detail", "#groupTab .nav-link:not(.active)"),
        ("received_gift_create", ".btn-check:not(:checked) + .btn-outline-primary"),
    ],
)
def test_hovered_controls_are_readable(page: Page, live_server, seed_data_e2e, page_name, selector):
    args = [seed_data_e2e.groups["family"].group_id] if page_name == "person_group_detail" else None
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse(f'gift_manager:{page_name}', args=args)}"
    _assert_readable(page, url, [selector], hover=True)


@pytest.mark.frontend
@pytest.mark.e2e
def test_hovered_dashboard_buttons_are_readable(page: Page, live_server, seed_data_e2e):
    secret_santa_service.create_exchange(
        seed_data_e2e.alice, name="Office", exchange_date=timezone.localdate()
    )
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:home')}"
    _assert_readable(page, url, [".secret-santa-card .quick-action-btn"], hover=True)


# Own colours of an element and its first opaque background, after a hover if asked
OWN_COLORS_JS = """(el) => {
    let node = el, bg = 'rgba(0, 0, 0, 0)';
    while (node && bg === 'rgba(0, 0, 0, 0)') {
        bg = getComputedStyle(node).backgroundColor; node = node.parentElement;
    }
    const style = getComputedStyle(el);
    return [style.color, bg, style.borderTopStyle];
}"""


@pytest.mark.frontend
@pytest.mark.e2e
def test_outlined_buttons_are_outlined_and_readable(page: Page, live_server, seed_data_e2e):
    """QA 2026-11-15: yellow, green and dark outlined buttons had no border (and the
    yellow one faint text); the dark red hover had white text on pale red.

    The green variant is used once, on a page that is slow to set up (expired invitation), so
    it is added to this page with the classes that page uses.
    """
    exchange = secret_santa_service.create_exchange(
        seed_data_e2e.alice, name="Office", exchange_date=timezone.localdate()
    )
    for name in ("Ann", "Ben", "Cid"):
        secret_santa_service.add_participant(exchange, name=name)
    secret_santa_service.run_draw(exchange)
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:secret_santa_detail', args=[exchange.exchange_id])}"
    redraw = "button.btn-outline-warning[data-bs-target='#redrawModal']"
    remove = ".secret-santa-remove > summary"
    close = ".secret-santa-close-button"
    success = "#outline-probe"
    for theme in ("light", "dark"):
        open_page(page, url)
        page.evaluate(
            """() => document.querySelector('.secret-santa-close-button').insertAdjacentHTML(
                'afterend',
                '<a href="#" id="outline-probe" class="btn btn-outline-success">Sign Up</a>')"""
        )
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        for selector in (redraw, remove, close, success):
            _wait_for_transitions(page, selector)
            fg, bg, border = page.locator(selector).first.evaluate(OWN_COLORS_JS)
            assert border == "solid", (theme, selector)
            assert _contrast(fg, bg) >= MIN_CONTRAST, (theme, selector, fg, bg)
            page.locator(selector).first.hover()
            _wait_for_transitions(page, selector)
            fg, bg, _ = page.locator(selector).first.evaluate(OWN_COLORS_JS)
            assert _contrast(fg, bg) >= MIN_CONTRAST, (theme, selector, "hover", fg, bg)
            page.mouse.move(0, 0)


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.parametrize("selector", [".invalid-feedback", ".form-label .text-danger"])
def test_errors_and_required_marks_of_fields_are_readable(page: Page, live_server, db, selector):
    open_page(page, f"{live_server.url}{reverse('account_signup')}")
    page.get_by_role("button", name="Create my account").click()
    for theme in ("light", "dark"):
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        page.wait_for_selector(selector, state="visible")
        _wait_for_transitions(page, selector)
        cells = page.evaluate(COLORS_JS, selector)
        assert cells, theme
        unreadable = [cell for cell in cells if _contrast(cell[1], cell[2]) < MIN_CONTRAST]
        assert not unreadable, (theme, unreadable)


class TestBulkDeleteDialog(BaseE2ETest):
    @pytest.mark.parametrize("text", [".bulk-delete-progress small", ".result-item"])
    def test_progress_and_results_are_readable(self, page: Page, live_server, seed_data_e2e, text):
        login_as(page, live_server.url, "alice")
        open_page(page, f"{live_server.url}{reverse('gift_manager:gifts')}")
        _wait_for_grid(page)
        self.select_bulk_items(page, [0])
        self.get_bulk_toolbar(page).locator("[data-action='bulk-delete']").click()
        selector = f"#{self.wait_for_bulk_delete_modal(page)} {text}"
        # Shown without deleting anything, as the dialog closes itself shortly after the results
        page.evaluate(
            """() => document
                .querySelectorAll('.bulk-delete-progress, .bulk-delete-results, .result-item')
                .forEach(el => { el.style.display = 'block'; })"""
        )
        for theme in ("light", "dark"):
            page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
            page.wait_for_selector(selector, state="visible")
            _wait_for_transitions(page, selector)
            cells = page.evaluate(COLORS_JS, selector)
            assert cells, theme
            unreadable = [cell for cell in cells if _contrast(cell[1], cell[2]) < MIN_CONTRAST]
            assert not unreadable, (theme, unreadable)


@pytest.mark.frontend
@pytest.mark.e2e
def test_bottom_navigation_create_icon_is_visible(page: Page, live_server, seed_data_e2e):
    page.set_viewport_size({"width": 390, "height": 812})
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:gifts')}")
    icon = "#bottom-nav-create i"
    for theme in ("light", "dark"):
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        _wait_for_transitions(page, icon)
        fg, bg, _ = page.locator(icon).evaluate(OWN_COLORS_JS)
        assert _contrast(fg, bg) >= MIN_ICON_CONTRAST, (theme, fg, bg)


@pytest.mark.frontend
@pytest.mark.e2e
def test_unlink_in_the_friends_list_is_readable(page: Page, live_server, seed_data_e2e):
    alice, bob = seed_data_e2e.alice, seed_data_e2e.bob
    alice.profile.friends.add(bob.profile)
    PermissionService.create_or_update_permission(
        alice, PersonFactory(account=bob), permission_level=PermissionLevel.OWNER
    )
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:profile_friends')}"
    _assert_readable(page, url, ["main .btn-link"])


@pytest.mark.frontend
@pytest.mark.e2e
def test_birthday_plan_label_is_readable(page: Page, live_server, seed_data_e2e):
    mom = seed_data_e2e.persons["mom"]
    today = timezone.localdate()
    mom.birthday_day, mom.birthday_month = today.day, today.month
    mom.save()
    plan = RelationFactory(person=mom, event=Event.objects.get_birthday_event())
    PermissionService.create_or_update_permission(
        seed_data_e2e.alice, plan, permission_level=PermissionLevel.OWNER
    )
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:home')}"
    _assert_readable(page, url, [".birthday-list .badge"])


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.parametrize("selector", ["main .form-select", "main .form-switch .form-check-input"])
def test_list_arrows_and_switch_knobs_are_visible_in_the_dark_theme(
    page: Page, live_server, seed_data_e2e, selector
):
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:profile_preferences')}")
    page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
    _wait_for_transitions(page, selector)
    image, background = page.locator(selector).first.evaluate(
        "el => [getComputedStyle(el).backgroundImage, getComputedStyle(el).backgroundColor]"
    )
    # Bootstrap draws both as an SVG image in the address of the background
    [drawn] = re.findall(r"(?:stroke|fill)='%23([0-9a-f]{6})'", image)
    color = f"rgb{tuple(bytes.fromhex(drawn))}"
    assert _contrast(color, background) >= MIN_ICON_CONTRAST, (color, background)


@pytest.mark.frontend
@pytest.mark.e2e
def test_switches_are_visible_on_and_off_in_the_dark_theme(page: Page, live_server, seed_data_e2e):
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:profile_preferences')}")
    page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
    selector = "main .form-switch .form-check-input"
    switch = page.locator(selector)
    colors = "el => [getComputedStyle(el).borderTopColor, getComputedStyle(el).backgroundColor]"
    _wait_for_transitions(page, selector)
    outline, _ = switch.evaluate(colors)
    card = page.locator("main .form-switch").evaluate(OWN_COLORS_JS)[1]
    assert _contrast(outline, card) >= MIN_ICON_CONTRAST, (outline, card)

    switch.check()
    _wait_for_transitions(page, selector)
    _, background = switch.evaluate(colors)
    assert _contrast("rgb(255, 255, 255)", background) >= MIN_ICON_CONTRAST, background


@pytest.mark.frontend
@pytest.mark.e2e
def test_lists_of_the_side_panel_have_an_arrow(page: Page, live_server, seed_data_e2e):
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:events')}")
    page.evaluate("""() => document.querySelector('.offcanvas-body').insertAdjacentHTML(
        'beforeend', '<select class="form-select" id="arrow-probe"></select>')""")
    arrow = "el => getComputedStyle(el).backgroundImage"
    assert "svg" in page.locator("#arrow-probe").evaluate(arrow)


@pytest.mark.frontend
@pytest.mark.e2e
def test_inner_boxes_have_the_colours_of_the_dark_theme(page: Page, live_server, seed_data_e2e):
    plan = Relation.objects.accessible_by(seed_data_e2e.alice).filter(event__isnull=False).first()
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{plan.get_absolute_url()}")
    page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
    boxes = (".event-info", ".gift-info", ".group-gift-box")
    for selector in boxes:
        _wait_for_transitions(page, selector)
    colors = """el => {
        const style = getComputedStyle(el);
        return [style.backgroundColor, style.borderTopColor];
    }"""
    page_background = page.locator("body").evaluate(colors)[0]
    for selector in boxes:
        background, border = page.locator(selector).first.evaluate(colors)
        assert background == page_background, selector
        # A thin line, not the bright one that Bootstrap draws on white pages
        assert _contrast(border, background) < MIN_CONTRAST, (selector, border)


@pytest.mark.frontend
@pytest.mark.e2e
def test_cancel_is_readable_and_quieter_than_the_main_action(
    page: Page, live_server, seed_data_e2e
):
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse('gift_manager:person_create')}"
    cancel, save = "main form .btn-secondary", "main form .btn-primary"
    _assert_readable(page, url, [cancel])
    _assert_readable(page, url, [cancel], hover=True)
    for theme in ("light", "dark"):
        open_page(page, url)
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        for selector in (cancel, save):
            _wait_for_transitions(page, selector)
        quiet, strong = (
            _contrast(background, page.locator("main").evaluate(OWN_COLORS_JS)[1])
            for _, background, _ in (
                page.locator(selector).first.evaluate(OWN_COLORS_JS) for selector in (cancel, save)
            )
        )
        assert quiet < strong, theme
