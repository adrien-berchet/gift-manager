"""The desktop navbar must stay on one line between the hamburger menu and wide screens."""

import re

import pytest
from playwright.sync_api import expect

from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import GiftFactory

pytestmark = [pytest.mark.frontend, pytest.mark.django_db(transaction=True)]

# 992px is where the hamburger menu gives way to the full bar. The other widths sit on both
# sides of the points where the bar gets more compact, plus common laptop sizes.
DESKTOP_WIDTHS = [992, 1024, 1099, 1100, 1199, 1249, 1250, 1366, 1440, 1536]
WIDE_WIDTH = 1920

MEASURE_JS = """() => {
    const nav = document.querySelector('#navigation');
    const boxes = [
        nav.querySelector('.navbar-brand'),
        ...nav.querySelectorAll('.navbar-nav > .nav-item > *'),
    ].map(element => element.getBoundingClientRect()).filter(box => box.width > 0);
    return {
        height: nav.offsetHeight,
        tallest: Math.max(...boxes.map(box => box.height)),
        overlaps: boxes.slice(1).filter((box, i) => box.left < boxes[i].right - 0.5).length,
        rightGap: document.documentElement.clientWidth - Math.max(...boxes.map(b => b.right)),
    };
}"""


@pytest.fixture
def session_cookie(client, live_server, seed_data_e2e, settings):
    """Sign in as a superuser, who has the most navbar entries."""
    user = seed_data_e2e.alice
    user.is_superuser = True
    user.is_staff = True
    user.save(update_fields=["is_superuser", "is_staff"])
    client.force_login(user)
    return {
        "name": settings.SESSION_COOKIE_NAME,
        "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
        "url": live_server.url,
    }


@pytest.fixture
def navbar_page(page, session_cookie):
    page.context.add_cookies([session_cookie])
    return page


@pytest.fixture
def no_js_page(browser, browser_context_args, session_cookie):
    context = browser.new_context(**browser_context_args, java_script_enabled=False)
    context.add_cookies([session_cookie])
    yield context.new_page()
    context.close()


@pytest.mark.parametrize("language", ["en", "fr"])
def test_navbar_stays_on_one_line_at_every_desktop_width(navbar_page, live_server, language):
    page = navbar_page
    page.set_viewport_size({"width": WIDE_WIDTH, "height": 800})
    page.goto(f"{live_server.url}/{language}/profile/")
    page.evaluate("document.fonts.ready")
    # The links animate every property, so a resize would be measured halfway through
    page.add_style_tag(content="*, *::before, *::after { transition: none !important; }")
    wide = page.evaluate(MEASURE_JS)

    problems = []
    for width in DESKTOP_WIDTHS:
        page.set_viewport_size({"width": width, "height": 800})
        current = page.evaluate(MEASURE_JS)
        if (
            current["height"] > wide["height"]
            or current["tallest"] > wide["tallest"]
            or current["overlaps"]
            or current["rightGap"] < wide["rightGap"] - 1
        ):
            problems.append((width, current))
    assert not problems, f"wide layout: {wide}, broken widths: {problems}"


def contrast_ratio(first, second):
    """Return the WCAG contrast ratio of two opaque ``rgb()`` colors."""

    def luminance(color):
        channels = [int(value) / 255 for value in re.findall(r"\d+", color)[:3]]
        red, green, blue = (
            c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels
        )
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    darker, lighter = sorted([luminance(first), luminance(second)])
    return (lighter + 0.05) / (darker + 0.05)


def open_account_menu(page):
    page.locator("#navbarAccountDropdown").click()
    menu = page.locator("#navbarAccountDropdown + .dropdown-menu")
    expect(menu).to_be_visible()
    return menu


@pytest.mark.parametrize(
    ("toggle", "count"),
    [("#navbarMoreDropdown", 8), ("main .dropdown-toggle-split", 4)],
    ids=["more", "new-item"],
)
def test_menu_texts_start_at_the_same_position(navbar_page, live_server, toggle, count):
    """Icons have different widths, which must not shift the texts that follow them."""
    page = navbar_page
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server.url}/en/")
    page.evaluate("document.fonts.ready")
    page.locator(toggle).click()
    menu = page.locator(f"{toggle} + .dropdown-menu")
    expect(menu).to_be_visible()

    starts = menu.locator(".dropdown-item").evaluate_all(
        """items => items.map(item => {
            const text = document.createRange();
            text.selectNodeContents(item.querySelector('i').nextSibling);
            return text.getBoundingClientRect().left - item.getBoundingClientRect().left;
        })"""
    )

    assert len(starts) == count
    assert max(starts) - min(starts) < 0.5, starts


@pytest.mark.parametrize("width", [992, WIDE_WIDTH])
def test_navbar_controls_keep_their_names_when_compact(navbar_page, live_server, width):
    """Entries reduced to an icon must still be announced by screen readers."""
    page = navbar_page
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{live_server.url}/en/")
    navbar = page.locator("#navigation")

    for name in ("Dashboard", "Gift Plans", "Recipients", "Gifts"):
        expect(navbar.get_by_role("link", name=name, exact=True)).to_be_visible()
    expect(navbar.get_by_role("button", name="Search")).to_be_visible()
    expect(navbar.get_by_role("button", name="Profile", exact=True)).to_be_visible()
    expect(navbar.get_by_role("link", name="Gift Manager")).to_be_visible()


@pytest.mark.parametrize("language", ["en", "fr"])
def test_account_menu_fits_and_lists_every_entry(navbar_page, live_server, language):
    page = navbar_page
    page.set_viewport_size({"width": 992, "height": 700})
    page.goto(f"{live_server.url}/{language}/")
    menu = open_account_menu(page)

    for path in (f"/{language}/profile/", f"/{language}/help/", "/admin_redirect/", "/logout/"):
        expect(menu.locator(f'a[href$="{path}"]')).to_be_visible()
    box = menu.bounding_box()
    assert box["x"] >= 0
    assert box["x"] + box["width"] <= page.evaluate("document.documentElement.clientWidth")
    assert box["y"] + box["height"] <= 700


def test_account_menu_switches_theme_and_stays_open(navbar_page, live_server):
    page = navbar_page
    page.emulate_media(color_scheme="light")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server.url}/en/")
    menu = open_account_menu(page)

    menu.get_by_role("button", name="Dark mode").click()

    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    expect(menu).to_be_visible()

    # The entry now offers the other theme, also after loading a page in dark mode
    expect(menu.get_by_role("button", name="Light mode")).to_be_visible()
    page.reload()
    menu = open_account_menu(page)
    menu.get_by_role("button", name="Light mode").click()
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    expect(menu.get_by_role("button", name="Dark mode")).to_be_visible()


def test_phone_theme_button_names_the_theme_it_switches_to(navbar_page, live_server):
    page = navbar_page
    page.emulate_media(color_scheme="light")
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server.url}/fr/")
    page.locator(".navbar-toggler").click()
    button = page.locator("#theme-toggle")
    expect(button).to_have_accessible_name("Mode sombre")

    button.click()

    expect(button).to_have_accessible_name("Mode clair")
    expect(button).to_have_attribute("title", "Mode clair")


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_menu_entry_highlight_is_for_the_pointer_and_the_keyboard(navbar_page, live_server, theme):
    """A clicked entry must not look hovered once the pointer has left it."""
    page = navbar_page
    other_theme = "dark" if theme == "light" else "light"
    page.emulate_media(color_scheme=other_theme)
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server.url}/en/")
    menu = open_account_menu(page)
    entry = menu.locator("[data-theme-toggle]")

    entry.click()
    expect(page.locator("html")).to_have_attribute("data-theme", theme)
    page.mouse.move(5, 700)
    expect(entry).to_be_focused()
    expect(entry).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    expect(entry).to_have_css("outline-style", "none")

    page.keyboard.press("ArrowDown")
    language = menu.get_by_role("button", name="Language")
    expect(language).to_be_focused()
    expect(language).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
    expect(language).to_have_css("outline-style", "solid")


def arrow_down_to(page, target):
    """Move through the open menu with the arrow keys, as keyboard users do."""
    for _ in range(20):
        page.keyboard.press("ArrowDown")
        if target.evaluate("element => element === document.activeElement"):
            return
    pytest.fail("The arrow keys never reached the menu entry")


def test_account_menu_switches_language_with_the_keyboard(navbar_page, live_server):
    page = navbar_page
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server.url}/en/profile/")
    menu = open_account_menu(page)
    toggle = menu.get_by_role("button", name="Language")
    french = menu.get_by_role("button", name="Français", exact=True)
    expect(toggle).to_contain_text("English")
    expect(french).to_be_hidden()

    arrow_down_to(page, toggle)
    page.keyboard.press("Enter")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(french).to_be_visible()
    expect(menu.locator('button[value="en"]')).to_have_attribute("aria-current", "true")
    arrow_down_to(page, french)
    page.keyboard.press("Enter")

    expect(page).to_have_url(f"{live_server.url}/fr/profile/")


def test_account_menu_fits_with_many_languages(navbar_page, live_server, settings):
    codes = ["en", "fr", "de", "es", "it", "nl", "pt", "pl", "sv", "da", "fi", "cs"]
    settings.LANGUAGES = [(code, code) for code in codes]
    page = navbar_page
    page.set_viewport_size({"width": 992, "height": 600})
    page.goto(f"{live_server.url}/en/")
    menu = open_account_menu(page)
    menu.get_by_role("button", name="Language").click()
    expect(menu.locator(".account-menu-languages:not(.collapsing)")).to_be_visible()

    expect(menu.locator('button[name="language"]')).to_have_count(len(codes))
    box = menu.bounding_box()
    assert box["y"] + box["height"] <= 600
    last = menu.locator(f'button[value="{codes[-1]}"]')
    last.scroll_into_view_if_needed()
    expect(last).to_be_in_viewport()


def test_account_menu_is_replaced_by_the_phone_menu(navbar_page, live_server):
    """Below 992px the hamburger menu keeps its own buttons instead of the account menu."""
    page = navbar_page
    page.set_viewport_size({"width": 991, "height": 800})
    page.goto(f"{live_server.url}/en/")
    page.locator(".navbar-toggler").click()
    menu = page.locator(".navbar-collapse.show")

    expect(menu.locator("#navbarAccountDropdown")).to_be_hidden()
    expect(menu.locator("#theme-toggle")).to_be_visible()
    expect(menu.locator("#language-select")).to_be_visible()
    expect(menu.locator('a[href$="/logout/"]:visible')).to_have_count(1)


def test_phone_menu_closes_on_a_click_outside(navbar_page, live_server):
    page = navbar_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server.url}/en/")
    menu = page.locator("#navbarSupportedContent")
    open_menu = page.locator("#navbarSupportedContent.show")
    toggle = page.locator(".navbar-toggler:visible")

    toggle.click()
    expect(open_menu).to_be_visible()
    menu.locator("#theme-toggle").click()
    menu.click(position={"x": 3, "y": 3})  # its padding
    expect(open_menu).to_be_visible()

    box = menu.bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] + 20)
    expect(menu).to_be_hidden()
    expect(toggle).to_have_attribute("aria-expanded", "false")

    toggle.click()
    expect(open_menu).to_be_visible()
    toggle.click()
    expect(menu).to_be_hidden()


def test_open_phone_menu_does_not_collapse_in_the_desktop_bar(navbar_page, live_server):
    """Turning a tablet with the menu open shows the whole bar, which is no longer a menu."""
    page = navbar_page
    page.set_viewport_size({"width": 768, "height": 1024})
    page.goto(f"{live_server.url}/en/")
    page.locator(".navbar-toggler:visible").click()
    expect(page.locator("#navbarSupportedContent.show")).to_be_visible()

    page.set_viewport_size({"width": 1024, "height": 768})
    page.mouse.click(5, 700)

    # Read at once: the class is only there during the animation
    assert "collapsing" not in page.locator("#navbarSupportedContent").get_attribute("class")


@pytest.mark.parametrize(
    ("path", "toggle"),
    [("profile", "#navbarAccountDropdown"), ("events", "#navbarMoreDropdown")],
)
def test_active_menu_keeps_its_arrow(navbar_page, live_server, path, toggle):
    """The line under the current section must not replace the arrow of the menu."""
    page = navbar_page
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server.url}/en/{path}/")
    expect(page.locator(toggle)).to_have_class(re.compile(r"\bactive\b"))

    arrow, line = page.locator(toggle).evaluate("""toggle => {
        const arrow = getComputedStyle(toggle, '::after');
        const line = getComputedStyle(toggle, '::before');
        return [[arrow.position, arrow.borderTopStyle], [line.width, line.height]];
    }""")
    assert arrow == ["static", "solid"]
    assert line == ["24px", "3px"]


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize(
    ("path", "toggle"),
    [("help", "#navbarAccountDropdown"), ("events", "#navbarMoreDropdown")],
)
def test_current_page_looks_the_same_in_menus_and_in_the_bar(
    navbar_page, live_server, path, toggle, theme
):
    page = navbar_page
    page.emulate_media(color_scheme=theme)
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server.url}/en/{path}/")
    page.locator(toggle).click()
    entry = page.locator(f"{toggle} + .dropdown-menu .dropdown-item.active")
    expect(entry).to_have_count(1)
    page.mouse.move(5, 700)

    colors = page.locator(toggle).evaluate("""toggle => {
        const style = getComputedStyle(toggle);
        return [style.backgroundColor, style.color];
    }""")
    expect(entry).to_have_css("background-color", colors[0])
    expect(entry).to_have_css("color", colors[1])
    assert contrast_ratio(*colors) >= 4.5


@pytest.mark.parametrize("language", ["en", "fr"])
def test_desktop_menus_open_without_javascript(no_js_page, live_server, language):
    page = no_js_page
    navbar = page.locator("#navigation")
    more = navbar.get_by_role("checkbox", name={"en": "More", "fr": "Plus"}[language])
    account = navbar.get_by_role("checkbox", name={"en": "Profile", "fr": "Profil"}[language])
    links = {
        more: (
            "events",
            "gift-tags",
            "relation_statuses",
            "received-gifts",
            "secret-santa",
            "share",
        ),
        account: ("profile", "help", "admin_redirect", "logout"),
    }
    for width in (992, 1100, 1250):
        page.set_viewport_size({"width": width, "height": 800})
        page.goto(f"{live_server.url}/{language}/")
        for toggle, paths in links.items():
            menu = navbar.locator(".dropdown-menu:visible")
            expect(menu).to_have_count(0)
            toggle.locator("..").click()
            for path in paths:
                expect(menu.locator(f'a[href$="/{path}/"]')).to_be_visible()
            box = menu.bounding_box()
            assert box["x"] >= 0
            assert box["x"] + box["width"] <= width
            expect(menu.locator('button[type="button"]:visible')).to_have_count(0)  # need a script
            toggle.press("Space")  # the keyboard closes it too
        assert navbar.bounding_box()["height"] < 75, f"the bar wraps at {width}px"

    more.locator("..").click()
    navbar.locator('a[href$="/events/"]').click()
    expect(page).to_have_url(f"{live_server.url}/{language}/events/")


def test_language_changes_without_javascript(no_js_page, live_server):
    page = no_js_page
    html = page.locator("html")
    navbar = page.locator("#navigation")

    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server.url}/en/help/")
    navbar.get_by_role("checkbox", name="Profile").locator("..").click()
    navbar.get_by_role("button", name="Français").click()
    expect(html).to_have_attribute("lang", "fr")

    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server.url}/fr/help/")
    navbar.locator(".navbar-toggler:visible").click()
    selector = navbar.locator("#language-select")
    assert selector.bounding_box()["width"] >= 120  # the name of the language is not cut
    selector.select_option("en")
    navbar.get_by_role("button", name="OK").click()
    expect(html).to_have_attribute("lang", "en")

    page.context.clear_cookies()  # signed out, the selector is in the desktop bar
    page.set_viewport_size({"width": 992, "height": 800})
    page.goto(f"{live_server.url}/en/")
    navbar.locator("#language-select").select_option("fr")
    navbar.get_by_role("button", name="OK").click()
    expect(html).to_have_attribute("lang", "fr")
    assert navbar.bounding_box()["height"] < 75


@pytest.mark.parametrize("width", [390, 800, 1280])
def test_top_bar_does_not_cover_the_page_without_javascript(no_js_page, live_server, width):
    """No script measures the bar to leave room for it, and it still follows the scroll."""
    page = no_js_page
    page.set_viewport_size({"width": width, "height": 500})
    navbar = page.locator("#navigation")
    page.goto(f"{live_server.url}/en/gifts/")
    bar = navbar.bounding_box()
    assert bar["y"] == 0
    assert page.locator("#main-content").bounding_box()["y"] >= bar["height"]

    page.goto(f"{live_server.url}/en/")
    page.locator("#main-content > :last-child").scroll_into_view_if_needed()
    assert page.locator("#main-content").bounding_box()["y"] < 0
    assert navbar.bounding_box()["y"] == 0


def test_phone_menu_opens_without_javascript(no_js_page, live_server):
    page = no_js_page
    page.set_viewport_size({"width": 390, "height": 844})
    menu = page.locator("#navbarSupportedContent")
    toggle = page.locator(".navbar-toggler:visible")
    page.goto(f"{live_server.url}/en/")
    expect(toggle).to_have_count(1)
    expect(menu).to_be_hidden()

    toggle.click()
    for path in ("help", "profile", "logout"):
        expect(menu.locator(f'a[href$="/{path}/"]:visible')).to_have_count(1)
    toggle.click()
    expect(menu).to_be_hidden()

    page.get_by_role("checkbox", name="Menu").press("Space")  # the keyboard opens it too
    expect(menu.get_by_role("checkbox", name="More")).to_have_count(0)  # its entries already show
    menu.locator('a[href$="/events/"]').click()
    expect(page).to_have_url(f"{live_server.url}/en/events/")
    expect(menu).to_be_hidden()


def test_detail_page_actions_are_all_links_without_javascript(
    no_js_page, live_server, seed_data_e2e
):
    gift = GiftFactory(name="Chess set")
    create_or_update_permission(seed_data_e2e.alice, gift, permission_level=PermissionLevel.OWNER)
    page = no_js_page
    page.goto(f"{live_server.url}{gift.get_absolute_url()}")
    actions = page.locator("#detail-page-actions")
    for name in ("New gift plan", "Edit gift", "Share", "Delete gift"):
        expect(actions.get_by_role("link", name=name)).to_be_visible()
    expect(page.locator("#detail-page-more-actions")).to_be_hidden()


def test_account_menu_scrolls_in_very_short_windows(navbar_page, live_server):
    page = navbar_page
    page.set_viewport_size({"width": 1000, "height": 320})
    page.goto(f"{live_server.url}/en/")
    menu = open_account_menu(page)
    menu.get_by_role("button", name="Language").click()
    expect(menu.locator(".account-menu-languages:not(.collapsing)")).to_be_visible()

    box = menu.bounding_box()
    assert box["y"] + box["height"] <= 320
    sign_out = menu.get_by_role("link", name="Sign Out")
    sign_out.scroll_into_view_if_needed()
    expect(sign_out).to_be_in_viewport(ratio=0.95)  # WebKit rounds the scroll position


def test_navbar_targets_are_large_enough_on_touch_tablets(
    browser, browser_name, browser_context_args, live_server, session_cookie
):
    if browser_name == "firefox":
        pytest.skip("Firefox cannot emulate a touch device")
    options = {**browser_context_args, "viewport": {"width": 1024, "height": 768}}
    context = browser.new_context(**options, is_mobile=True, has_touch=True)
    context.add_cookies([session_cookie])
    page = context.new_page()
    try:
        page.goto(f"{live_server.url}/en/")
        assert page.evaluate("matchMedia('(pointer: coarse)').matches")
        search = page.locator(".search-trigger:visible").bounding_box()
        assert min(search["width"], search["height"]) >= 44
        menu = open_account_menu(page)
        menu.get_by_role("button", name="Language").click()
        expect(menu.locator(".account-menu-languages:not(.collapsing)")).to_be_visible()
        heights = menu.locator(".dropdown-item").evaluate_all(
            "items => items.map(item => item.getBoundingClientRect().height)"
        )
        assert min(heights) >= 44, heights
    finally:
        context.close()


def test_theme_keeps_following_the_system_until_the_user_chooses(navbar_page, live_server):
    page = navbar_page
    html = page.locator("html")
    page.emulate_media(color_scheme="light")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server.url}/en/")

    for theme in ("dark", "light", "dark"):
        page.emulate_media(color_scheme=theme)
        expect(html).to_have_attribute("data-theme", theme)

    open_account_menu(page).get_by_role("button", name="Light mode").click()
    expect(html).to_have_attribute("data-theme", "light")
    page.emulate_media(color_scheme="light")
    page.emulate_media(color_scheme="dark")
    page.reload()
    expect(html).to_have_attribute("data-theme", "light")


def test_new_item_shortcut_focuses_the_visible_create_button(navbar_page, live_server):
    """Hidden matches come first in the page: the search shortcuts and the account menu."""
    page = navbar_page
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server.url}/en/gifts/")
    expect(page.locator(".gridjs-tbody .gridjs-tr").first).to_be_visible()

    page.keyboard.press("n")

    focused = page.locator("main a:focus, main button:focus")
    expect(focused).to_have_count(1)
    expect(focused).to_contain_text("New gift")


def test_phone_bar_opens_the_search_without_the_menu(navbar_page, live_server):
    page = navbar_page
    page.set_viewport_size({"width": 320, "height": 568})
    page.goto(f"{live_server.url}/en/")
    search = page.locator("#navigation").get_by_role("button", name="Search")
    toggle = page.locator(".navbar-toggler:visible")
    expect(search).to_have_count(1)
    search_box, toggle_box = search.bounding_box(), toggle.bounding_box()
    assert min(search_box["width"], search_box["height"]) >= 44
    # On the same line as the menu button, even on the narrowest phones
    assert search_box["y"] < toggle_box["y"] + toggle_box["height"]
    assert toggle_box["y"] < search_box["y"] + search_box["height"]

    search.click()
    expect(page.get_by_role("dialog").locator("input:focus")).to_be_visible()
