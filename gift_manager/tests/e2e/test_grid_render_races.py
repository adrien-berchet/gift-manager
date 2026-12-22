"""Regression coverage for Grid.js re-renders that race with the list updates.

Grid.js may process the data a second time shortly after a forced render has already
finished, and that late processing can fail on slow devices and leave the grid on its error
message. The initial sort also re-renders the rows shortly after the page loaded.
"""

import pytest
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.e2e.base_test import BaseE2ETest
from gift_manager.tests.factories import GiftFactory

pytestmark = [pytest.mark.frontend, pytest.mark.django_db(transaction=True)]

# After the next data update (updateConfig({data}) then forceRender) has rendered, make the
# pipeline processing fail, as the late Grid.js processing does on slow devices. It fails until
# the next forced render: another processing by Grid.js itself, right after a single failure,
# would replace the error before it is drawn, and hide a page that does not render again.
INJECT_LATE_GRID_FAILURE = """(() => {
    const RENDERED = 3;
    const state = window.__gridLateFailure = { armed: false, injected: 0 };
    let gridjs;
    let patched = false;
    Object.defineProperty(window, 'gridjs', {
        configurable: true,
        set(value) { gridjs = value; },
        get() {
            if (patched || !gridjs || !gridjs.Grid) return gridjs;
            patched = true;
            const render = gridjs.Grid.prototype.render;
            gridjs.Grid.prototype.render = function (...args) {
                const grid = this;
                let dataUpdated = false;
                let failAfterRender = false;
                let stopFailing = () => {};
                const updateConfig = grid.updateConfig;
                grid.updateConfig = function (config) {
                    if (state.armed && config && 'data' in config) dataUpdated = true;
                    return updateConfig.call(this, config);
                };
                const forceRender = grid.forceRender;
                grid.forceRender = function () {
                    stopFailing();
                    if (dataUpdated) {
                        dataUpdated = false;
                        state.armed = false;
                        failAfterRender = true;
                    }
                    return forceRender.call(this);
                };
                const result = render.apply(this, args);
                grid.config.store.subscribe((current, previous) => {
                    if (!failAfterRender || current.status !== RENDERED) return;
                    if (previous && previous.status === RENDERED) return;
                    failAfterRender = false;
                    state.grid = grid;
                    const pipeline = grid.config.pipeline;
                    const process = pipeline.process;
                    stopFailing = () => { pipeline.process = process; };
                    pipeline.process = function () {
                        state.injected += 1;
                        return Promise.reject(new Error('Injected late Grid.js failure'));
                    };
                    setTimeout(() => pipeline.emit('updated'), 0);
                });
                return result;
            };
            return gridjs;
        },
    });
})()"""


# Record, once armed (right before the update), whether the Grid.js error message showed and was
# ever visible, and how many rows the grid had each time it stopped being busy
WATCH_GRID_UPDATE = """() => {
    const grid = document.querySelector('.list-container');
    const watch = window.__gridWatch = {
        armed: false, errors: 0, visibleErrors: 0, idleRowCounts: [],
    };
    let busy = grid.getAttribute('aria-busy') === 'true';
    new MutationObserver(() => {
        const nowBusy = grid.getAttribute('aria-busy') === 'true';
        const ended = busy && !nowBusy;
        busy = nowBusy;
        if (!watch.armed) return;
        grid.querySelectorAll('.gridjs-message.gridjs-error').forEach(message => {
            watch.errors += 1;
            if (getComputedStyle(message).visibility !== 'hidden') watch.visibleErrors += 1;
        });
        if (ended) {
            watch.idleRowCounts.push(
                grid.querySelectorAll('tbody tr.gridjs-tr:not(:has(.gridjs-message))').length
            );
        }
    }).observe(grid, { subtree: true, childList: true, attributes: true });
}"""


class TestGridRecoversFromLateRenderFailure(BaseE2ETest):
    """A list update must not leave the grid on the Grid.js error message."""

    def open_persons_list(self, page: Page, live_server, test_user) -> int:
        return self.open_list(page, live_server, test_user, "persons")

    def open_list(self, page: Page, live_server, test_user, entity_type: str) -> int:
        page.add_init_script(INJECT_LATE_GRID_FAILURE)
        self.login_as_user(page, live_server, test_user)
        self.navigate_to_entity_list(page, live_server, entity_type)
        expect(page.locator('[aria-busy="true"]:has(.gridjs-tbody)')).to_have_count(0)
        page.evaluate(WATCH_GRID_UPDATE)
        return self.get_list_item_count(page)

    def assert_grid_recovered(self, page: Page, expected_count: int) -> None:
        # The rows are right until the late failure lands: once it happened, the grid has been
        # loading again and only gets back to rendered if it recovered from the error
        page.wait_for_function("window.__gridLateFailure.injected > 0")
        page.wait_for_function(
            "window.__gridLateFailure.grid.config.store.getState().status === 3",
            timeout=self.ajax_timeout,
        )
        expect(page.locator(".list-container .gridjs-message")).to_have_count(0)
        self.wait_for_list_item_count(page, expected_count)
        # The grid stays busy, and its error message hidden, until the render it retried
        # succeeded: it never reports idle on the error message or on the previous rows
        expect(page.locator('[aria-busy="true"]:has(.gridjs-tbody)')).to_have_count(0)
        watch = page.evaluate("window.__gridWatch")
        assert watch["errors"] > 0, "the late failure never showed the error message"
        assert watch["visibleErrors"] == 0
        assert watch["idleRowCounts"], "the grid was never busy during the update"
        assert set(watch["idleRowCounts"]) == {expected_count}

    def test_list_refresh_after_create(self, page: Page, live_server, test_user, sample_persons):
        initial_count = self.open_persons_list(page, live_server, test_user)

        self.get_create_button(page).click()
        self.wait_for_panel(page)
        panel = page.locator("#editPanel")
        panel.locator("[name='first_name']").fill("Late")
        panel.locator("[name='family_name']").fill("Failure")
        page.evaluate("window.__gridLateFailure.armed = window.__gridWatch.armed = true")
        self.submit_panel_form(page)
        self.wait_for_panel_close(page)

        self.assert_grid_recovered(page, initial_count + 1)
        expect(self.get_list_items(page).filter(has_text="Late")).to_have_count(1)

    def test_row_removal_after_delete(self, page: Page, live_server, test_user, sample_persons):
        initial_count = self.open_persons_list(page, live_server, test_user)

        row = self.get_list_items(page).filter(has_text="Johnson").first
        self.click_row_action(row, "delete")
        self.wait_for_modal(page)
        page.evaluate("window.__gridLateFailure.armed = window.__gridWatch.armed = true")
        self.confirm_modal_action(page)

        self.assert_grid_recovered(page, initial_count - 1)
        expect(self.get_list_items(page).filter(has_text="Johnson")).to_have_count(0)

    def test_saved_search_applied_by_the_advanced_tools(self, page: Page, live_server, test_user):
        for name in ("Saved search target", "Other gift"):
            gift = GiftFactory(name=name)
            create_or_update_permission(test_user, gift, permission_level=PermissionLevel.OWNER)
        # A search saved by a previous visit: the advanced tools apply it when they activate
        page.add_init_script("""localStorage.setItem('filter-state-gift-grid', JSON.stringify({
            search: 'saved search target', columnFilters: [], timestamp: Date.now(),
        }))""")
        assert self.open_list(page, live_server, test_user, "gifts") == 2

        page.evaluate("window.__gridLateFailure.armed = window.__gridWatch.armed = true")
        page.locator("details.advanced-list-tools").first.evaluate("el => { el.open = true; }")

        self.assert_grid_recovered(page, 1)
        expect(self.get_list_items(page).first).to_contain_text("Saved search target")

    def test_search_typed_in_the_list(self, page: Page, live_server, test_user):
        for name in ("Typed search target", "Other gift"):
            gift = GiftFactory(name=name)
            create_or_update_permission(test_user, gift, permission_level=PermissionLevel.OWNER)
        assert self.open_list(page, live_server, test_user, "gifts") == 2

        page.locator("details.advanced-list-tools").first.evaluate("el => { el.open = true; }")
        search = page.locator("#gift-grid-search")
        expect(search).to_be_visible()
        page.evaluate("window.__gridLateFailure.armed = window.__gridWatch.armed = true")
        search.fill("typed search")

        self.assert_grid_recovered(page, 1)
        expect(self.get_list_items(page).first).to_contain_text("Typed search target")


@pytest.fixture
def alice_page(page, client, live_server, seed_data_e2e, settings):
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


# Draw the grids later than the 100ms after which the initial sort used to click its header,
# as happens on a slow device
DELAY_FIRST_GRID_RENDER = """(() => {
    let gridjs;
    let patched = false;
    Object.defineProperty(window, 'gridjs', {
        configurable: true,
        set(value) { gridjs = value; },
        get() {
            if (patched || !gridjs || !gridjs.Grid) return gridjs;
            patched = true;
            const render = gridjs.Grid.prototype.render;
            gridjs.Grid.prototype.render = function (...args) {
                setTimeout(() => render.apply(this, args), 300);
                return this;
            };
            return gridjs;
        },
    });
})()"""


def test_initial_sort_applies_after_a_slow_first_render(alice_page, live_server):
    """The initial sort must wait for the grid to be drawn, or the list stays unsorted."""
    page = alice_page
    page.add_init_script(DELAY_FIRST_GRID_RENDER)
    page.goto(f"{live_server.url}/en/gifts/")
    expect(page.locator(".gridjs-tbody .gridjs-tr").first).to_be_attached()
    expect(page.locator('[aria-busy="true"]:has(.gridjs-tbody)')).to_have_count(0)

    assert page.locator(".gridjs-th .gridjs-sort-asc, .gridjs-th .gridjs-sort-desc").count() == 1


def test_grid_stays_busy_until_initial_sort_rendered(alice_page, live_server):
    """The initial sort re-renders every row: a click meanwhile lands on a removed row."""
    page = alice_page
    page.goto(f"{live_server.url}/en/gifts/")
    expect(page.locator(".gridjs-tbody .gridjs-tr").first).to_be_attached()
    expect(page.locator('[aria-busy="true"]:has(.gridjs-tbody)')).to_have_count(0)
    # Checked right away: the grid must not report idle before its initial sort was applied
    assert page.locator(".gridjs-th .gridjs-sort-asc, .gridjs-th .gridjs-sort-desc").count() == 1

    page.evaluate("""() => {
        window.__removedRows = 0;
        const tbody = document.querySelector('.gridjs-tbody');
        new MutationObserver(mutations => {
            for (const mutation of mutations) {
                for (const node of mutation.removedNodes) {
                    if (node.nodeType === 1 && node.querySelector('[data-action="edit"]')) {
                        window.__removedRows += 1;
                    }
                }
            }
        }).observe(tbody.closest('[id]'), { childList: true, subtree: true });
    }""")
    # Longer than the 100ms sort delay plus the 100ms Grid.js processing throttle
    page.wait_for_timeout(800)

    assert page.evaluate("window.__removedRows") == 0


@pytest.mark.parametrize("update", ["refresh", "delete"])
def test_grid_is_idle_soon_after_its_rows_are_final(alice_page, live_server, update):
    """A list stayed busy, with its new rows not set up yet, until a 2s safety timeout."""
    page = alice_page
    timeouts = []
    page.on("console", lambda m: timeouts.append(m.text) if "safety timeout" in m.text else None)
    page.goto(f"{live_server.url}/en/persons/")
    expect(page.locator(".gridjs-tbody .gridjs-tr").first).to_be_attached()
    expect(page.locator('[aria-busy="true"]:has(.gridjs-tbody)')).to_have_count(0)
    page.evaluate("""() => {
        window.__refreshed = new Promise(resolve => document.addEventListener(
            'grid:refreshed',
            () => resolve(document.querySelectorAll('[aria-busy="true"] .gridjs-tbody').length)
        ));
    }""")

    if update == "refresh":
        page.evaluate("document.dispatchEvent(new CustomEvent('list:update', { detail: {} }))")
    else:
        # The button may be in the closed overflow menu of its row
        page.locator('.gridjs-tbody [data-action="delete"]').first.dispatch_event("click")
        page.locator("#confirmModal.show .modal-footer .btn-danger").click()

    assert page.evaluate("window.__refreshed") == 0
    assert timeouts == []
