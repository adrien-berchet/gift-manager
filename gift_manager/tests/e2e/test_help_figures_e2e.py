"""Browser checks of the Help screenshots: theme, downloads and stable anchors."""

import pytest
from playwright.sync_api import Page
from playwright.sync_api import expect

pytestmark = [pytest.mark.frontend, pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

CORE_PAGE = "/en/help/how-it-works/"
SCROLL_THROUGH_JS = """async () => {
    for (let y = 0; y <= document.documentElement.scrollHeight; y += 300) {
        window.scrollTo(0, y);
        await new Promise(resolve => setTimeout(resolve, 50));
    }
}"""
IMAGES_ABOVE_STATUSES_LOADED_JS = """() => {
    const top = document.getElementById('statuses').getBoundingClientRect().top;
    const images = [...document.querySelectorAll('.help-figure__img--light')]
        .filter(image => image.getBoundingClientRect().top < top);
    return images.length > 0 && images.every(image => image.complete && image.naturalWidth > 0);
}"""


def _open_in_theme(page: Page, live_server, theme: str, path: str = CORE_PAGE) -> list[str]:
    requested: list[str] = []
    page.on("request", lambda request: requested.append(request.url))
    page.add_init_script(f"localStorage.setItem('theme', '{theme}')")
    page.goto(f"{live_server.url}{path}")
    return requested


@pytest.mark.parametrize(("theme", "other"), [("light", "dark"), ("dark", "light")])
def test_only_the_active_theme_images_are_shown_and_downloaded(page, live_server, theme, other):
    requested = _open_in_theme(page, live_server, theme)

    page.evaluate(SCROLL_THROUGH_JS)
    page.wait_for_load_state("networkidle")

    assert any(f"/images/help/en/{theme}/" in url for url in requested)
    assert not any(f"/images/help/en/{other}/" in url for url in requested)
    expect(page.locator(f".help-figure__img--{theme}").first).to_be_visible()
    expect(page.locator(f".help-figure__img--{other}").first).to_be_hidden()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_figures_are_framed_apart_from_the_page(page, live_server, theme):
    """Screenshots share the page background, so their frame must stand out from it."""
    _open_in_theme(page, live_server, theme)

    frame = page.evaluate("""() => {
        const style = getComputedStyle(document.querySelector('.help-figure'));
        return {
            background: style.backgroundColor,
            border: style.borderTopWidth,
            page: getComputedStyle(document.body).backgroundColor,
        };
    }""")

    assert frame["background"] not in (frame["page"], "rgba(0, 0, 0, 0)")
    assert frame["border"] != "0px"


def test_switching_theme_swaps_the_images(page, live_server):
    _open_in_theme(page, live_server, "light")

    page.locator("#theme-toggle").click()

    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    expect(page.locator(".help-figure__img--dark").first).to_be_visible()
    expect(page.locator(".help-figure__img--light").first).to_be_hidden()


def test_section_anchor_stays_in_place_while_images_load(page, live_server):
    """Images reserve their size, so a link to a section lands on it even before they load."""
    state = {"released": False, "held": []}

    def hold_help_images(route):
        if state["released"]:
            route.continue_()
        else:
            state["held"].append(route)

    page.add_init_script("localStorage.setItem('theme', 'light')")
    page.route("**/images/help/**", hold_help_images)
    page.goto(f"{live_server.url}{CORE_PAGE}#statuses", wait_until="domcontentloaded")
    # A late web font reflows the text and moves the section: measure once fonts are settled
    page.evaluate("() => document.fonts.ready.then(() => undefined)")
    before = page.evaluate("() => document.getElementById('statuses').offsetTop")

    page.evaluate("() => window.scrollTo(0, 0)")
    for _ in range(50):
        if state["held"]:
            break
        page.wait_for_timeout(100)
    assert state["held"], "no Help image above the section was requested"
    state["released"] = True
    for route in state["held"]:
        route.continue_()
    page.wait_for_function(IMAGES_ABOVE_STATUSES_LOADED_JS)

    after = page.evaluate("() => document.getElementById('statuses').offsetTop")
    assert abs(after - before) < 2
