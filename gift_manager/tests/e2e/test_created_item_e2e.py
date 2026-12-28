"""Browser tests of the sign that a page gives after an item was created."""

import re

import pytest
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.tests.e2e.test_dashboard_layout import login
from gift_manager.tests.e2e.test_new_gift_plan_e2e import name_new

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.frontend,
    pytest.mark.e2e,
]

HIGHLIGHTED = re.compile(r"\bjust-created\b")


def create(page: Page, live_server, path: str, kind: str, fields: dict[str, str]) -> None:
    """Create an item with the panel form that a page offers."""
    login(page, live_server.url)
    page.goto(f"{live_server.url}{path}", wait_until="networkidle")
    # Dispatched, because the home page offers some of these links in a closed menu
    page.locator(f"main a[data-action='create'][href*='/{kind}/create/']").first.dispatch_event(
        "click"
    )
    panel = page.locator("#editPanel")
    for name, value in fields.items():
        panel.locator(f"[name='{name}']").fill(value)
    panel.get_by_role("button", name="Save changes").click()
    expect(panel).to_be_hidden()


def test_a_new_item_on_screen_is_highlighted_for_a_moment(page: Page, live_server, seed_data_e2e):
    create(page, live_server, "/events/", "events", {"name": "Housewarming"})

    row = page.locator("#event-grid .gridjs-tbody tr", has_text="Housewarming")
    expect(row).to_have_class(HIGHLIGHTED)
    expect(row).not_to_have_class(HIGHLIGHTED)
    expect(page.locator(".toast")).to_have_count(0)


def test_a_message_opens_a_new_item_that_the_page_does_not_show(
    page: Page, live_server, seed_data_e2e
):
    create(page, live_server, "/", "gifts", {"name": "Cast iron teapot"})

    toast = page.locator(".toast", has_text="Gift created: Cast iron teapot")
    toast.get_by_role("button", name="View").click()

    expect(page.locator("#detailPanel")).to_contain_text("Cast iron teapot")
    expect(toast).to_be_hidden()
    expect(page).to_have_url(f"{live_server.url}/en/")


def test_a_new_group_is_not_mistaken_for_its_members(page: Page, live_server, seed_data_e2e):
    mom = seed_data_e2e.persons["mom"]
    login(page, live_server.url)
    page.goto(f"{live_server.url}/recipients/", wait_until="networkidle")
    page.get_by_role("link", name="New group").click()
    panel = page.locator("#editPanel")
    panel.locator("[name='name']").fill("Zumba")
    panel.locator("[name='persons']").select_option(str(mom.pk))
    panel.get_by_role("button", name="Save changes").click()

    expect(page.locator(".recipient-row.just-created")).to_have_attribute(
        "data-recipient-type", "group"
    )


def test_a_new_plan_is_found_in_the_details_of_its_group(page: Page, live_server, seed_data_e2e):
    group = next(iter(seed_data_e2e.groups.values()))
    login(page, live_server.url)
    page.goto(f"{live_server.url}/recipients/", wait_until="networkidle")
    page.evaluate("url => GiftManager.openDetailView(url)", group.get_absolute_url())
    page.locator("#detailPanel").get_by_role("link", name="New gift plan").click()
    panel = page.locator("#editPanel")
    name_new(panel, "gift", "Picnic basket")
    panel.get_by_role("button", name="Save changes").click()

    expect(page.locator("#detailPanel .just-created")).to_contain_text("Picnic basket")


def test_a_new_member_is_found_on_the_page_of_its_group(page: Page, live_server, seed_data_e2e):
    group = next(iter(seed_data_e2e.groups.values()))
    login(page, live_server.url)
    page.goto(f"{live_server.url}{group.get_absolute_url()}", wait_until="networkidle")
    page.locator("a[data-group-detail-create][href*='/persons/create/']").click()
    panel = page.locator("#editPanel")
    panel.locator("[name='first_name']").fill("Zoe")
    panel.get_by_role("button", name="Save changes").click()

    expect(page.locator("#persons-grid tr.just-created")).to_contain_text("Zoe")


@pytest.mark.parametrize(
    ("path", "kind"), [("/gift-tags/", "gift-tag"), ("/person_groups/explore/", "person_groups")]
)
def test_a_new_item_is_found_in_its_explorer(
    page: Page, live_server, seed_data_e2e, path: str, kind: str
):
    create(page, live_server, path, kind, {"name": "Aaa"})

    expect(page.locator(".explorer-nav-link.just-created")).to_contain_text("Aaa")
    expect(page.locator(".toast")).to_have_count(0)


def test_a_new_gift_is_found_on_the_page_of_its_tag(page: Page, live_server, seed_data_e2e):
    tag = next(iter(seed_data_e2e.tags.values()))
    create(page, live_server, tag.get_absolute_url(), "gifts", {"name": "Aaa"})

    expect(page.locator("tr.just-created")).to_contain_text("Aaa")


def test_no_message_appears_over_another_form(page: Page, live_server, seed_data_e2e):
    # The list is refreshed slowly, so that the other form opens before the page has settled.
    # Delayed in the page: a Playwright route that sleeps would hold up the test itself.
    page.add_init_script("""
        const originalFetch = window.fetch;
        window.fetch = async (url, ...options) => {
            if (String(url).includes("_t=")) await new Promise((done) => setTimeout(done, 1500));
            return originalFetch(url, ...options);
        };
    """)
    create(page, live_server, "/events/", "events", {"name": "Housewarming"})
    page.wait_for_timeout(200)  # app-shell.js clears the backdrop left by the closed panel
    page.locator("main a[data-action='create']").first.dispatch_event("click")
    expect(page.locator("#editPanel [name='name']")).to_be_visible()

    page.wait_for_timeout(6000)  # past the longest wait for the page to settle
    # Not expect(), which would wait until a wrong message has closed by itself
    assert page.locator(".toast").count() == 0


def test_the_message_closes_when_another_form_opens(page: Page, live_server, seed_data_e2e):
    create(page, live_server, "/", "gifts", {"name": "Cast iron teapot"})
    toast = page.locator(".toast", has_text="Cast iron teapot")
    expect(toast).to_be_visible()

    page.locator("main a[data-action='create']").first.dispatch_event("click")

    # Sooner than it closes by itself
    expect(toast).to_be_hidden(timeout=2000)


@pytest.mark.mobile
def test_a_long_message_keeps_its_button_on_a_phone(page: Page, live_server, seed_data_e2e):
    page.set_viewport_size({"width": 390, "height": 844})
    name = "Hand-painted porcelain tea set for six people"
    create(page, live_server, "/", "gifts", {"name": name})

    toast = page.locator(".toast", has_text=name)
    for button in (toast.get_by_role("button", name="View"), toast.locator(".btn-close")):
        expect(button).to_be_in_viewport(ratio=1)
