"""Browser checks for the multiple-choice fields with a filter."""

import pytest
from django.urls import reverse
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.tests.e2e.test_received_gift_e2e import login_as
from gift_manager.tests.e2e.test_received_gift_e2e import open_page


@pytest.mark.frontend
@pytest.mark.e2e
def test_filter_select_all_and_clear_all(page: Page, live_server, seed_data_e2e):
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:person_group_create')}")
    field = page.locator(".searchable-select-wrapper").filter(
        has=page.locator("select[name='parent_groups']")
    )
    select = field.locator("select")
    family_ids = {str(seed_data_e2e.groups[name].pk) for name in ("family", "close_family")}

    def selected_values():
        return set(
            select.evaluate("select => Array.from(select.selectedOptions, option => option.value)")
        )

    # Select all takes only the choices that the filter shows
    field.locator(".searchable-select-search").fill("family")
    field.locator(".select-all-btn").click()
    assert selected_values() == family_ids

    # Changing the filter does not lose the selection
    field.locator(".searchable-select-search").fill("")
    expect(select.locator("option", has_text="Friends")).to_have_css("display", "block")
    assert selected_values() == family_ids

    field.locator(".clear-all-btn").click()
    assert selected_values() == set()
