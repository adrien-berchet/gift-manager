"""Browser checks for the 2026-11-13 UX review fixes (A4, A5, A6)."""

import pytest
from django.urls import reverse
from django.utils.translation import override
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.e2e.test_new_gift_plan_e2e import name_new
from gift_manager.tests.e2e.test_phone_layout import wait_for_list_idle
from gift_manager.tests.e2e.test_received_gift_e2e import login_as
from gift_manager.tests.e2e.test_received_gift_e2e import open_page
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import RelationFactory


@pytest.mark.frontend
@pytest.mark.e2e
def test_filter_panel_is_translated_and_hides_the_selection_column(
    page: Page, live_server, seed_data_e2e
):
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}/fr/gifts/")
    page.locator(".advanced-list-tools-summary").first.click()
    panel = page.locator(".advanced-list-tools-body").first
    expect(panel.locator(".sort-option").first).to_be_visible()
    expect(panel.locator(".column-filter").first).to_be_visible()

    text = panel.inner_text().lower()  # labels are upper-cased by CSS
    for english in ("filters", "clear", "all ", "filter ", "checkbox"):
        assert english not in text, english
    assert "filtres" in text
    assert "effacer" in text
    assert "affichage" in text
    placeholders = panel.locator("input.column-filter[type=text]").evaluate_all(
        "inputs => inputs.map(input => input.placeholder)"
    )
    options = panel.locator("select.column-filter option[value='']").all_inner_texts()
    assert placeholders or options
    assert set(placeholders) <= {"Filtrer…"}
    assert set(options) <= {"Tous"}


@pytest.mark.frontend
@pytest.mark.e2e
def test_advanced_list_filters_by_gift_and_by_status_name(page: Page, live_server, seed_data_e2e):
    for status in (RelationStatus.IDEA, RelationStatus.PLANNED, RelationStatus.GIVEN):
        create_or_update_permission(
            seed_data_e2e.alice,
            RelationFactory(gift=GiftFactory(name=f"Gift {status.name}"), status=status),
            permission_level=PermissionLevel.OWNER,
        )
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}/fr/relations/advanced/"
    open_page(page, url)
    rows = page.locator("#relation-grid tbody .gridjs-tr")
    status_filter = page.locator("select.column-filter[data-filter-type=option]")

    # The open panel pushes the grid down: a page sized after that has fewer rows than the list
    wait_for_list_idle(page)
    page.locator(".advanced-list-tools-summary").first.click()
    with override("fr"):
        labels = [str(status.label) for status in RelationStatus]
    expect(status_filter.locator("option")).to_have_text(["Tous", *labels])
    gift_filter = page.locator('.column-filter[data-column-index="1"]')
    gift_filter.fill("gift idea")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Gift IDEA")
    gift_filter.fill("")
    expect(rows.filter(has_text="Gift GIVEN")).to_be_visible()
    status_filter.select_option(label="À préparer")
    expect(rows.filter(has_text="Gift PLANNED")).to_be_visible()
    expect(rows.filter(has_text="Gift IDEA")).to_have_count(0)
    expect(rows.filter(has_text="Gift GIVEN")).to_have_count(0)

    # The filter is saved: the control says so when the page opens again
    open_page(page, url)
    page.locator(".advanced-list-tools-summary").first.click()
    expect(status_filter).to_have_value(str(RelationStatus.PLANNED.value))
    expect(rows.filter(has_text="Gift IDEA")).to_have_count(0)

    # A saved filter that the control cannot show does not apply
    page.evaluate(
        """() => localStorage.setItem("filter-state-relation-grid", JSON.stringify({
            search: "", columnFilters: [[5, { numberMin: 99 }]], timestamp: Date.now(),
        }))"""
    )
    open_page(page, url)
    page.locator(".advanced-list-tools-summary").first.click()
    expect(status_filter).to_have_value("")
    expect(rows.filter(has_text="Gift IDEA")).to_be_visible()


@pytest.mark.frontend
@pytest.mark.e2e
def test_global_search_keeps_the_keys_typed_right_after_opening(
    page: Page, live_server, seed_data_e2e
):
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:home')}")

    # No pause: the keys are typed while the modal is still fading in
    page.keyboard.press("Control+k")
    page.keyboard.type("nov")

    search_input = page.locator("#globalSearchInput")
    expect(search_input).to_be_focused()
    expect(search_input).to_have_value("nov")
    expect(page.locator("#searchModal")).to_contain_text("Novel")


@pytest.mark.frontend
@pytest.mark.e2e
def test_global_search_shows_recent_items_to_their_user_only(
    page: Page, live_server, seed_data_e2e
):
    home_url = f"{live_server.url}{reverse('gift_manager:home')}"
    recent = page.locator("#searchModal .search-result-item", has_text="Novel")
    login_as(page, live_server.url, "alice")
    open_page(page, home_url)
    page.keyboard.press("Control+k")
    page.locator("#globalSearchInput").fill("novel")
    recent.first.click()
    page.wait_for_url(lambda url: url != home_url)

    open_page(page, home_url)
    page.keyboard.press("Control+k")
    expect(recent).to_have_count(1)

    # Another account on the same browser
    login_as(page, live_server.url, "bob")
    open_page(page, home_url)
    page.keyboard.press("Control+k")
    expect(page.locator("#globalSearchInput")).to_be_focused()
    expect(recent).to_have_count(0)


@pytest.mark.frontend
@pytest.mark.e2e
def test_global_search_refreshes_its_recent_items(page: Page, live_server, seed_data_e2e):
    alice = seed_data_e2e.alice
    plan = RelationFactory(
        gift=GiftFactory(name="Quokka lamp"), comment="In the attic", shared_with=[alice]
    )
    home_url = f"{live_server.url}{reverse('gift_manager:home')}"
    recent = page.locator("#searchModal .search-result-item", has_text="Quokka lamp")
    login_as(page, live_server.url, "alice")
    open_page(page, home_url)
    page.keyboard.press("Control+k")
    page.locator("#globalSearchInput").fill("quokka")
    recent.click()
    page.wait_for_url(f"**{plan.get_absolute_url()}")

    plan.comment = "In the cellar"
    plan.save()
    plan.gift.name = "Quokka lamp, large"
    plan.gift.save()
    open_page(page, home_url)
    page.keyboard.press("Control+k")
    expect(recent.locator(".search-result-comment")).to_have_text("In the cellar")
    expect(recent.locator(".search-result-title")).to_have_text("Quokka lamp, large")
    saved = page.evaluate("JSON.stringify(localStorage)")
    assert "Quokka lamp, large" in saved
    # The comment stays on the server: a shared device must not keep it
    assert "cellar" not in saved

    plan.shared_with.remove(alice)
    open_page(page, home_url)
    page.keyboard.press("Control+k")
    expect(page.locator("#globalSearchInput")).to_be_focused()
    expect(recent).to_have_count(0)


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.parametrize("key", ["ArrowDown", "Tab"])
def test_refreshing_the_recent_items_keeps_the_keyboard_position(
    page: Page, live_server, seed_data_e2e, key
):
    gift = GiftFactory(name="Quokka lamp", shared_with=[seed_data_e2e.alice])
    home_url = f"{live_server.url}{reverse('gift_manager:home')}"
    recent = page.locator("#searchModal .search-result-item", has_text="Quokka lamp")
    login_as(page, live_server.url, "alice")
    open_page(page, home_url)
    page.keyboard.press("Control+k")
    page.locator("#globalSearchInput").fill("quokka")
    recent.click()
    page.wait_for_url(f"**{gift.get_absolute_url()}")

    held = []

    def hold(route):
        held.append(route)

    page.route("**/search/recent/**", hold)
    open_page(page, home_url)
    with page.expect_request("**/search/recent/**"):
        page.keyboard.press("Control+k")
    expect(page.locator("#globalSearchInput")).to_be_focused()
    page.keyboard.press(key)
    with page.expect_response("**/search/recent/**"):
        held[0].continue_()
    page.wait_for_timeout(300)

    page.keyboard.press("Enter")
    page.wait_for_url(f"**{gift.get_absolute_url()}")


@pytest.mark.frontend
@pytest.mark.e2e
def test_global_search_without_result_offers_to_create_it(page: Page, live_server, seed_data_e2e):
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:home')}")
    page.keyboard.press("Control+k")
    page.locator("#globalSearchInput").fill("Telescope")

    page.locator("#searchModal [data-action='create']", has_text="Create gift").click()

    expect(page.locator("#searchModal")).to_be_hidden()
    expect(page.locator("#editPanel [name='name']")).to_have_value("Telescope")


@pytest.mark.frontend
@pytest.mark.e2e
def test_global_search_does_not_trust_its_results(page: Page, live_server, seed_data_e2e):
    hostile = {
        "type": "gift",
        "title": "<img src=x>",
        "comment": "<img src=x> (novel <img src=x>",
        "url": "javascript:alert(1)",
        "icon": 'fa-gift"><img src=x>',
    }
    page.route("**/search/**", lambda route: route.fulfill(json={"results": [hostile]}))
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:home')}")
    page.keyboard.press("Control+k")
    page.locator("#globalSearchInput").fill("(novel")

    result = page.locator("#searchModal .search-result-item", has_text="<img src=x>")
    expect(result).to_have_attribute("href", "#")
    expect(result.locator("img")).to_have_count(0)
    comment = result.locator(".search-result-comment")
    expect(comment).to_contain_text("<img src=x> (novel <img src=x>")
    expect(comment.locator("strong")).to_have_text("(novel")


@pytest.mark.frontend
@pytest.mark.e2e
def test_global_search_ignores_the_answer_to_an_older_search(
    page: Page, live_server, seed_data_e2e
):
    held = []

    def hold(route):
        held.append(route)

    page.route("**/search/**q=novel", hold)
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:home')}")
    page.keyboard.press("Control+k")
    results = page.locator("#searchModal .search-result-item")
    with page.expect_request("**/search/**q=novel"):
        page.locator("#globalSearchInput").fill("novel")
    page.locator("#globalSearchInput").fill("scarf")
    expect(results.filter(has_text="Scarf").first).to_be_visible()

    held[0].continue_()
    page.wait_for_timeout(500)

    expect(results.filter(has_text="Scarf").first).to_be_visible()
    expect(results.filter(has_text="Novel")).to_have_count(0)


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.parametrize("width", [1280, 1401, 1679, 1920])
def test_small_grids_do_not_scroll_sideways(page: Page, live_server, seed_data_e2e, width):
    page.set_viewport_size({"width": width, "height": 900})
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:relation_statuses')}")
    page.wait_for_selector(".gridjs-wrapper .gridjs-tr")
    overflow = page.locator(".gridjs-wrapper").first.evaluate(
        "wrapper => wrapper.scrollWidth - wrapper.clientWidth"
    )
    assert overflow <= 0


@pytest.mark.frontend
@pytest.mark.e2e
def test_viewer_removes_their_access_from_a_grid_row(page: Page, live_server, seed_data_e2e):
    from gift_manager.models import PermissionLevel
    from gift_manager.services import PermissionService

    mom = seed_data_e2e.persons["mom"]
    bob = seed_data_e2e.bob
    PermissionService.create_or_update_permission(bob, mom, permission_level=PermissionLevel.VIEWER)

    login_as(page, live_server.url, "bob")
    open_page(page, f"{live_server.url}{reverse('gift_manager:persons')}")
    row = page.locator("#person-grid .gridjs-tr", has_text=mom.first_name).first
    expect(row).to_be_visible()
    # A viewer cannot edit, but can leave: the row menu holds a single "Remove my access"
    expect(row.locator(".grid-action--locked")).to_be_visible()
    row.locator(".grid-action-menu-toggle").click()
    menu_item = page.locator(".grid-action-menu-list.show .dropdown-item")
    expect(menu_item).to_have_count(1)
    expect(menu_item).to_have_text("Remove my access")
    menu_item.click()

    dialog = page.locator(".modal.show")
    expect(dialog).to_contain_text("Remove my access")
    confirm = dialog.locator("#confirmAction")
    expect(confirm).to_have_text("Remove my access")
    confirm.click()

    expect(page.locator("#person-grid .gridjs-tr", has_text=mom.first_name)).to_have_count(0)
    assert PermissionService.get_permission(mom, bob) == PermissionLevel.NONE
    mom.refresh_from_db()
    assert PermissionService.get_permission(mom, seed_data_e2e.alice) == PermissionLevel.OWNER


@pytest.mark.frontend
@pytest.mark.e2e
def test_new_gift_plan_creates_the_gift_it_names(page: Page, live_server, seed_data_e2e):
    from gift_manager.models import Gift
    from gift_manager.models import Relation

    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:relations')}")
    page.get_by_role("link", name="New gift plan").click()

    panel = page.locator(".offcanvas.show")
    expect(panel.locator("#id_gift_filter")).to_be_visible()
    sister = seed_data_e2e.persons["sister"]
    panel.locator('[name="recipient"]').select_option(f"person:{sister.person_id}")
    name_new(panel, "gift", "Kite")
    panel.get_by_role("button", name="Save").click()

    # The workspace shows the new plan without a reload
    expect(page.locator(".gift-plan-card", has_text="Kite")).to_be_visible()
    gift = Gift.objects.get(name="Kite")
    plan = Relation.objects.get(gift=gift)
    assert plan.person == sister
    assert gift in Gift.objects.accessible_by(seed_data_e2e.alice)
