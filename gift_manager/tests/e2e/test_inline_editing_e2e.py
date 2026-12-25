"""Inline editing saves to the row the user edited and never runs markup typed in a name."""

import re

import pytest
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import GiftFactory

pytestmark = [pytest.mark.frontend, pytest.mark.django_db(transaction=True)]

ROWS = "#gift-grid:not([aria-busy='true']) .gridjs-tbody .gridjs-tr"


@pytest.fixture
def alice_page(page: Page, client, live_server, seed_data_e2e, settings):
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


def _share_gifts(user, *names, level=PermissionLevel.OWNER):
    for name in names:
        create_or_update_permission(user, GiftFactory(name=name), permission_level=level)


def _open_gift_list(page: Page, live_server):
    page.goto(f"{live_server.url}/en/gifts/")
    expect(page.locator(f"{ROWS} td.inline-editable").first).to_be_visible()


def _open_advanced_tools(page: Page):
    page.locator("#gift-grid-advanced-tools").evaluate("details => { details.open = true; }")


def _rename_first_row(page: Page, new_name: str) -> str:
    """Rename the first visible gift inline; return the name it had."""
    cell = page.locator(ROWS).first.locator("td").nth(1)
    expect(cell).to_have_class(re.compile(r"\binline-editable\b"))
    old_name = cell.inner_text().strip()
    cell.dblclick()
    cell.locator("input").fill(new_name)
    with page.expect_response(re.compile(r"/inline-update/")) as response:
        page.keyboard.press("Enter")
    assert response.value.ok
    return old_name


def _assert_only_renamed(names_before: dict, old_name: str, new_name: str):
    changes = {
        (names_before[pk], name)
        for pk, name in Gift.objects.values_list("pk", "name")
        if names_before[pk] != name
    }
    assert changes == {(old_name, new_name)}


@pytest.mark.parametrize("tools_first", [True, False], ids=["tools-first", "tools-last"])
@pytest.mark.parametrize("reorder", ["next page", "reverse sort"])
def test_inline_edit_saves_to_the_edited_row(
    alice_page: Page, live_server, seed_data_e2e, reorder, tools_first
):
    """The rows shown are not in the order of the page data once sorted or paged."""
    page = alice_page
    _share_gifts(seed_data_e2e.alice, *(f"Zz gift {number:02d}" for number in range(40)))
    names_before = dict(Gift.objects.values_list("pk", "name"))
    _open_gift_list(page, live_server)
    if tools_first:
        _open_advanced_tools(page)

    first_name = page.locator(ROWS).first.locator("td").nth(1)
    before = first_name.inner_text()
    if reorder == "next page":
        page.locator("#gift-grid .gridjs-pages button").last.click()
    else:
        page.locator("#gift-grid th").nth(1).click()
    expect(first_name).not_to_have_text(before)
    if not tools_first:
        _open_advanced_tools(page)

    old_name = _rename_first_row(page, "Renamed inline")

    _assert_only_renamed(names_before, old_name, "Renamed inline")


def test_markup_in_a_shared_name_does_not_run_when_edited(
    alice_page: Page, live_server, seed_data_e2e
):
    page = alice_page
    payload = "0 <img src=x onerror='window.__injected = true'>"
    _share_gifts(seed_data_e2e.alice, payload, level=PermissionLevel.EDITOR)
    _open_gift_list(page, live_server)

    assert _rename_first_row(page, f"{payload}!") == payload

    cell = page.locator(ROWS).first.locator("td").nth(1)
    expect(cell).to_have_text(f"{payload}!")
    assert page.evaluate("window.__injected") is None


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (
            None,
            (
                "La valeur du champ ne peut pas être vide ni ne contenir que des caractères "
                "non valides."
            ),
        ),
        ("error page", "Une erreur s'est produite. Veuillez réessayer."),
        ("network", "Une erreur s'est produite. Veuillez réessayer."),
    ],
    ids=["server message", "error page", "network"],
)
def test_rejected_inline_edit_is_explained_in_french(
    alice_page: Page, live_server, seed_data_e2e, failure, message
):
    page = alice_page
    _share_gifts(seed_data_e2e.alice, "Chess set")
    page.goto(f"{live_server.url}/fr/gifts/")
    cell = page.locator(ROWS).first.locator("td").nth(1)
    expect(cell).to_have_class(re.compile(r"\binline-editable\b"))
    old_name = cell.inner_text().strip()
    if failure == "network":
        page.route(re.compile(r"/inline-update/"), lambda route: route.abort())
    elif failure:
        page.route(
            re.compile(r"/inline-update/"),
            lambda route: route.fulfill(status=500, content_type="text/html", body="<h1>No</h1>"),
        )

    cell.dblclick()
    # The server refuses an empty name
    cell.locator("input").fill("" if failure is None else "Go board")
    page.keyboard.press("Enter")

    expect(page.locator("#toastContainer .toast-body")).to_have_text(message)
    expect(cell).to_have_text(old_name)
    expect(cell).to_have_attribute("title", "Double-cliquez pour modifier")
