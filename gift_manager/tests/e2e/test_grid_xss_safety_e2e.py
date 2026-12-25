"""Browser check that grids show hostile values as text."""

import pytest
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.tests.e2e.test_received_gift_e2e import login_as
from gift_manager.tests.e2e.test_received_gift_e2e import open_page


@pytest.mark.frontend
@pytest.mark.e2e
def test_grid_shows_a_hostile_name_as_text(page: Page, live_server, seed_data_e2e):
    payload = '<img src=x onerror="window.xssExecuted = true">'
    person = seed_data_e2e.persons["mom"]
    person.first_name = payload
    person.save()
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}/en/persons/")

    grid = page.locator("#person-grid .gridjs-tbody")
    expect(grid).to_contain_text(payload)
    expect(grid.locator("img")).to_have_count(0)
    assert page.evaluate("window.xssExecuted") is None
