"""Dashboard layout end-to-end tests."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import override
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import RelationFactory


def login(page: Page, base_url: str):
    """Log in as Alice for live dashboard checks."""
    page.goto(f"{base_url}/accounts/login/")
    page.fill('input[name="login"]', "alice")
    page.fill('input[name="password"]', "alice_password")
    page.click('button[type="submit"]')
    # networkidle alone can return on the idle login page, before the redirect after login starts
    page.wait_for_url(lambda url: "/accounts/login/" not in url, timeout=10_000)
    page.wait_for_load_state("networkidle", timeout=10_000)
    assert "/accounts/login/" not in page.url, f"Still on login page: {page.url}"


def create_dashboard_action_plans(
    seed_data_e2e,
    *,
    prefix: str,
    count: int,
    due_soon: bool,
    overdue: bool = False,
    first_comment: str = "",
):
    """Create deterministic dashboard action cards for layout checks."""
    today = timezone.localdate()
    for index in range(count):
        gift_date = None
        if overdue:
            gift_date = today - timedelta(days=(index % 7) + 1)
        elif due_soon:
            gift_date = today + timedelta(days=(index % 7) + 1)

        RelationFactory(
            person=seed_data_e2e.persons["dad"],
            gift=GiftFactory(name=f"{prefix} {index}"),
            event=None,
            status=RelationStatus.PLANNED,
            gift_date=gift_date,
            comment=first_comment if index == 0 else "",
            shared_with=[seed_data_e2e.alice],
        )


def get_grid_column_count(grid) -> int:
    """Return the rendered CSS grid column count for a locator."""
    return grid.evaluate(
        """grid => getComputedStyle(grid).gridTemplateColumns
            .split(' ')
            .filter((column) => column && column !== 'none')
            .length"""
    )


def assert_main_content_focus_is_quiet(page: Page):
    """Assert the skip-link focus target does not draw a page-sized focus ring."""
    page.mouse.click(8, 8)
    focus_styles = page.locator("#main-content").evaluate(
        """main => {
            main.focus();
            const styles = getComputedStyle(main);
            return {
                outlineStyle: styles.outlineStyle,
                outlineWidth: styles.outlineWidth,
                boxShadow: styles.boxShadow,
            };
        }"""
    )
    assert focus_styles["outlineStyle"] == "none"
    assert focus_styles["outlineWidth"] == "0px"
    assert focus_styles["boxShadow"] == "none"


def assert_skip_link_focus_target_is_visible(page: Page):
    """Assert keyboard skip-link navigation still exposes the main focus target."""
    skip_link = page.locator(".skip-link[href='#main-content']")
    main = page.locator("#main-content")

    page.keyboard.press("Tab")
    expect(skip_link).to_be_focused()
    page.keyboard.press("Enter")
    expect(main).to_be_focused()

    focus_styles = main.evaluate(
        """main => {
            const styles = getComputedStyle(main);
            return {
                outlineStyle: styles.outlineStyle,
                outlineWidth: styles.outlineWidth,
                boxShadow: styles.boxShadow,
            };
        }"""
    )
    assert focus_styles["outlineStyle"] != "none"
    assert focus_styles["outlineWidth"] != "0px"
    assert focus_styles["boxShadow"] != "none"


def get_paginated_layout_metrics(page: Page, group_key: str) -> dict:
    """Return rendered pagination metrics for a dashboard action group."""
    group = page.locator(f".dashboard-action-group--{group_key}").first
    list_grid = group.locator(".gift-plan-card-grid--paginated").first

    expect(group).to_be_visible()
    expect(list_grid).to_be_visible()

    return list_grid.evaluate(
        """list => {
            const group = list.closest('[data-dashboard-action-paginated]');
            const cards = Array.from(list.querySelectorAll('.gift-plan-card'));
            const visibleCards = cards.filter((card) => !card.hidden);
            const pagination = group.querySelector('[data-dashboard-pagination]');
            const styles = getComputedStyle(list);
            const groupRect = group.getBoundingClientRect();
            const listRect = list.getBoundingClientRect();
            const paginationRect = pagination?.getBoundingClientRect();
            const positions = visibleCards.map((card) => {
                const rect = card.getBoundingClientRect();
                return { x: rect.x, y: rect.y };
            });
            const visibleHeights = visibleCards.map((card) =>
                card.getBoundingClientRect().height
            );
            const visibleWidths = visibleCards.map((card) =>
                card.getBoundingClientRect().width
            );
            const noteMetrics = visibleCards.map((card) => {
                const note = card.querySelector('.gift-plan-note');
                if (!note) return null;
                return {
                    clientHeight: note.clientHeight,
                    scrollHeight: note.scrollHeight,
                    lineHeight: Number.parseFloat(getComputedStyle(note).lineHeight),
                    text: note.textContent.trim(),
                };
            }).filter(Boolean);
            const titleMetrics = visibleCards.map((card) => {
                const title = card.querySelector('.gift-plan-card-title > .gift-plan-card-text');
                if (!title) return null;
                const titleStyles = getComputedStyle(title);
                return {
                    clientHeight: title.clientHeight,
                    scrollWidth: title.scrollWidth,
                    clientWidth: title.clientWidth,
                    lineHeight: Number.parseFloat(titleStyles.lineHeight),
                    textOverflow: titleStyles.textOverflow,
                    whiteSpace: titleStyles.whiteSpace,
                };
            }).filter(Boolean);
            const giftMetrics = visibleCards.map((card) => {
                const gift = card.querySelector('.gift-plan-card-subtitle > .gift-plan-card-text');
                if (!gift) return null;
                const giftStyles = getComputedStyle(gift);
                return {
                    scrollWidth: gift.scrollWidth,
                    clientWidth: gift.clientWidth,
                    textOverflow: giftStyles.textOverflow,
                    whiteSpace: giftStyles.whiteSpace,
                };
            }).filter(Boolean);

            return {
                cardCount: cards.length,
                visibleCount: visibleCards.length,
                hiddenCount: cards.length - visibleCards.length,
                rowsPerPage: Number.parseInt(group.dataset.dashboardRowsPerPage || '2', 10),
                columnCount: styles.gridTemplateColumns
                    .split(' ')
                    .filter((column) => column && column !== 'none').length,
                gridAutoRows: styles.gridAutoRows,
                overflowY: styles.overflowY,
                scrollHeight: list.scrollHeight,
                clientHeight: list.clientHeight,
                listWidth: listRect.width,
                groupHeight: groupRect.height,
                paginationOffsetTop: paginationRect ? paginationRect.top - groupRect.top : null,
                pageSize: Number.parseInt(group.dataset.dashboardPageSize || '0', 10),
                paginationHidden: pagination?.hidden,
                pageStatus: group.querySelector('[data-dashboard-page-status]')?.textContent.trim(),
                previousDisabled: group.querySelector('[data-dashboard-page="previous"]')?.disabled,
                nextDisabled: group.querySelector('[data-dashboard-page="next"]')?.disabled,
                visibleTitles: visibleCards.map((card) =>
                    card.querySelector('.gift-plan-card-subtitle')?.textContent.trim()
                ),
                positions,
                visibleHeights,
                visibleWidths,
                noteMetrics,
                titleMetrics,
                giftMetrics,
            };
        }"""
    )


def assert_paginated_action_layout(page: Page, group_key: str):
    """Assert a dashboard action group uses its configured row pagination."""
    pagination = page.locator(f".dashboard-action-group--{group_key} [data-dashboard-pagination]")
    expect(pagination).to_be_visible()

    metrics = get_paginated_layout_metrics(page, group_key)
    expected_rows = metrics["rowsPerPage"]
    assert metrics["columnCount"] >= 2
    assert metrics["cardCount"] > metrics["columnCount"] * expected_rows
    assert metrics["visibleCount"] == metrics["columnCount"] * expected_rows
    assert metrics["hiddenCount"] > 0
    assert metrics["overflowY"] != "auto"
    assert metrics["scrollHeight"] <= metrics["clientHeight"] + 1
    assert metrics["previousDisabled"] is True
    assert metrics["nextDisabled"] is False
    assert metrics["pageStatus"].startswith("1 / ")
    assert metrics["gridAutoRows"] not in ("auto", "none", "0px")
    assert max(metrics["visibleHeights"]) - min(metrics["visibleHeights"]) <= 1
    assert max(metrics["visibleWidths"]) - min(metrics["visibleWidths"]) <= 1
    assert all(
        note["clientHeight"] <= (note["lineHeight"] * 2) + 1 for note in metrics["noteMetrics"]
    )
    assert all(
        title["clientHeight"] <= title["lineHeight"] + 1 for title in metrics["titleMetrics"]
    )
    assert all(title["textOverflow"] == "ellipsis" for title in metrics["titleMetrics"])
    assert all(title["whiteSpace"] == "nowrap" for title in metrics["titleMetrics"])
    assert metrics["giftMetrics"]
    assert all(gift["textOverflow"] == "ellipsis" for gift in metrics["giftMetrics"])
    assert all(gift["whiteSpace"] == "nowrap" for gift in metrics["giftMetrics"])
    baseline_client_height = metrics["clientHeight"]
    baseline_group_height = metrics["groupHeight"]
    baseline_pagination_offset_top = metrics["paginationOffsetTop"]

    positions = metrics["positions"]
    assert positions[1]["x"] > positions[0]["x"]
    assert abs(positions[1]["y"] - positions[0]["y"]) <= 2
    if expected_rows > 1:
        assert positions[metrics["columnCount"]]["y"] > positions[0]["y"]
    else:
        assert len(positions) == metrics["columnCount"]
        assert all(abs(position["y"] - positions[0]["y"]) <= 2 for position in positions)

    first_page_title = metrics["visibleTitles"][0]
    page.locator(f".dashboard-action-group--{group_key} [data-dashboard-page='next']").click()

    next_metrics = get_paginated_layout_metrics(page, group_key)
    assert next_metrics["visibleTitles"][0] != first_page_title
    assert next_metrics["previousDisabled"] is False
    assert next_metrics["pageStatus"].startswith("2 / ")
    assert next_metrics["scrollHeight"] <= next_metrics["clientHeight"] + 1
    assert next_metrics["gridAutoRows"] == metrics["gridAutoRows"]
    assert abs(next_metrics["clientHeight"] - baseline_client_height) <= 1
    assert abs(next_metrics["groupHeight"] - baseline_group_height) <= 1
    assert abs(next_metrics["paginationOffsetTop"] - baseline_pagination_offset_top) <= 1
    assert max(next_metrics["visibleHeights"]) - min(next_metrics["visibleHeights"]) <= 1
    assert max(next_metrics["visibleWidths"]) - min(next_metrics["visibleWidths"]) <= 1

    page.locator(f".dashboard-action-group--{group_key} [data-dashboard-page='previous']").click()
    previous_metrics = get_paginated_layout_metrics(page, group_key)
    assert previous_metrics["visibleTitles"][0] == first_page_title
    assert previous_metrics["gridAutoRows"] == metrics["gridAutoRows"]
    assert abs(previous_metrics["clientHeight"] - baseline_client_height) <= 1
    assert abs(previous_metrics["groupHeight"] - baseline_group_height) <= 1
    assert abs(previous_metrics["paginationOffsetTop"] - baseline_pagination_offset_top) <= 1

    last_metrics = previous_metrics
    before_last_metrics = previous_metrics
    for _ in range(10):
        if last_metrics["nextDisabled"]:
            break
        before_last_metrics = last_metrics
        page.locator(f".dashboard-action-group--{group_key} [data-dashboard-page='next']").click()
        last_metrics = get_paginated_layout_metrics(page, group_key)

    assert last_metrics["nextDisabled"] is True
    assert last_metrics["visibleCount"] == 1
    assert last_metrics["gridAutoRows"] == metrics["gridAutoRows"]
    assert abs(last_metrics["clientHeight"] - baseline_client_height) <= 1
    assert abs(last_metrics["groupHeight"] - baseline_group_height) <= 1
    assert abs(last_metrics["paginationOffsetTop"] - baseline_pagination_offset_top) <= 1
    if expected_rows > 1:
        assert max(last_metrics["visibleHeights"]) < last_metrics["clientHeight"] - 1
    else:
        assert max(last_metrics["visibleHeights"]) <= last_metrics["clientHeight"] + 1
    assert abs(last_metrics["visibleWidths"][0] - before_last_metrics["visibleWidths"][0]) <= 1
    assert last_metrics["visibleWidths"][0] < last_metrics["listWidth"] * 0.5

    page.locator(f".dashboard-action-group--{group_key} [data-dashboard-page='previous']").click()
    stable_metrics = get_paginated_layout_metrics(page, group_key)
    assert stable_metrics["gridAutoRows"] == metrics["gridAutoRows"]
    assert abs(stable_metrics["paginationOffsetTop"] - baseline_pagination_offset_top) <= 1


@pytest.mark.django_db
@pytest.mark.frontend
@pytest.mark.e2e
class TestDashboardLayout:
    """Browser checks for dashboard-specific responsive layout."""

    def test_main_content_focus_styles_preserve_skip_link(self, page: Page, live_server):
        """Main focus target should be quiet for pointer focus and visible for skip links."""
        page.goto(f"{live_server.url}/", wait_until="domcontentloaded")
        assert_main_content_focus_is_quiet(page)

        page.goto(f"{live_server.url}/", wait_until="domcontentloaded")
        assert_skip_link_focus_target_is_visible(page)

    @pytest.mark.django_db(transaction=True)
    def test_paginated_action_groups_wrap_and_page(self, page: Page, live_server, seed_data_e2e):
        """Dashboard attention groups should share compact cards and pagination."""
        page.set_viewport_size({"width": 1280, "height": 900})
        tall_card_comment = (
            "This deliberately long note should be clipped inside the dashboard "
            "gift-plan card instead of expanding the row. "
            "ExtremelyLongUnbrokenCommentSegmentForDashboardCardClippingVerification"
        )

        create_dashboard_action_plans(
            seed_data_e2e,
            prefix="Overdue dashboard gift",
            count=16,
            due_soon=False,
            overdue=True,
            first_comment=tall_card_comment,
        )
        create_dashboard_action_plans(
            seed_data_e2e,
            prefix="Due soon dashboard gift",
            count=16,
            due_soon=True,
            first_comment=tall_card_comment,
        )
        create_dashboard_action_plans(
            seed_data_e2e,
            prefix="Needs details dashboard gift",
            count=16,
            due_soon=False,
            first_comment=tall_card_comment,
        )

        login(page, live_server.url)
        page.goto(f"{live_server.url}/", wait_until="domcontentloaded")
        assert_main_content_focus_is_quiet(page)

        initial_overdue_metrics = get_paginated_layout_metrics(page, "overdue")
        initial_upcoming_metrics = get_paginated_layout_metrics(page, "upcoming")
        initial_incomplete_metrics = get_paginated_layout_metrics(page, "incomplete")
        assert initial_overdue_metrics["pageSize"] > 0
        assert initial_upcoming_metrics["pageSize"] > 0
        assert initial_incomplete_metrics["pageSize"] > 0

        overdue_additions = (1 - initial_overdue_metrics["cardCount"]) % initial_overdue_metrics[
            "pageSize"
        ]
        upcoming_additions = (1 - initial_upcoming_metrics["cardCount"]) % initial_upcoming_metrics[
            "pageSize"
        ]
        incomplete_additions = (
            1 - initial_incomplete_metrics["cardCount"]
        ) % initial_incomplete_metrics["pageSize"]

        if overdue_additions:
            create_dashboard_action_plans(
                seed_data_e2e,
                prefix="Overdue short final page gift",
                count=overdue_additions,
                due_soon=False,
                overdue=True,
            )

        if upcoming_additions:
            create_dashboard_action_plans(
                seed_data_e2e,
                prefix="Due soon short final page gift",
                count=upcoming_additions,
                due_soon=True,
            )

        if incomplete_additions:
            create_dashboard_action_plans(
                seed_data_e2e,
                prefix="Needs details short final page gift",
                count=incomplete_additions,
                due_soon=False,
            )

        if overdue_additions or upcoming_additions or incomplete_additions:
            page.reload(wait_until="domcontentloaded")

        action_grid = page.locator(".action-group-grid").first
        overdue_group = page.locator(".dashboard-action-group--overdue").first
        upcoming_group = page.locator(".dashboard-action-group--upcoming").first
        incomplete_group = page.locator(".dashboard-action-group--incomplete").first

        expect(action_grid).to_be_visible()
        expect(overdue_group).to_be_visible()
        expect(upcoming_group).to_be_visible()
        expect(incomplete_group).to_be_visible()

        grid_box = action_grid.bounding_box()
        overdue_box = overdue_group.bounding_box()
        group_box = upcoming_group.bounding_box()
        incomplete_box = incomplete_group.bounding_box()
        assert grid_box is not None
        assert overdue_box is not None
        assert group_box is not None
        assert incomplete_box is not None
        assert overdue_box["width"] >= (grid_box["width"] / 2) - 16
        assert group_box["width"] >= (grid_box["width"] / 2) - 16
        assert incomplete_box["width"] >= (grid_box["width"] / 2) - 16
        assert overdue_box["width"] < grid_box["width"] - 2
        assert group_box["width"] < grid_box["width"] - 2
        assert incomplete_box["width"] < grid_box["width"] - 2

        assert_paginated_action_layout(page, "overdue")
        assert_paginated_action_layout(page, "upcoming")
        assert_paginated_action_layout(page, "incomplete")

        dashboard_columns = get_paginated_layout_metrics(page, "incomplete")["columnCount"]

        page.goto(f"{live_server.url}/relations/", wait_until="domcontentloaded")
        workspace_grid = page.locator(
            ".gift-plan-urgency-section--needs_details .gift-plan-card-grid"
        ).first
        expect(workspace_grid).to_be_visible()
        assert get_grid_column_count(workspace_grid) >= dashboard_columns

        for viewport_width in (700, 390):
            page.set_viewport_size({"width": viewport_width, "height": 900})

            page.goto(f"{live_server.url}/", wait_until="domcontentloaded")
            dashboard_grid = page.locator(
                ".dashboard-action-group--incomplete .gift-plan-card-grid--paginated"
            ).first
            expect(dashboard_grid).to_be_visible()
            dashboard_columns = get_grid_column_count(dashboard_grid)

            page.goto(f"{live_server.url}/relations/", wait_until="domcontentloaded")
            workspace_grid = page.locator(
                ".gift-plan-urgency-section--needs_details .gift-plan-card-grid"
            ).first
            expect(workspace_grid).to_be_visible()
            workspace_columns = get_grid_column_count(workspace_grid)

            assert dashboard_columns == 1
            assert workspace_columns == 1

    @pytest.mark.django_db(transaction=True)
    @pytest.mark.parametrize("viewport_width", [1280, 390], ids=["desktop", "mobile"])
    @pytest.mark.parametrize(
        ("group_key", "ready_group_key", "due_in_days"),
        # The oldest overdue plan comes first: a phone shows one card per page
        [("overdue", "to_confirm", -1000), ("upcoming", "upcoming", 1)],
        ids=["overdue", "due_soon"],
    )
    def test_status_actions_update_in_place(
        self,
        page: Page,
        live_server,
        seed_data_e2e,
        viewport_width,
        group_key,
        ready_group_key,
        due_in_days,
    ):
        """Status actions should refresh the dashboard without losing its live content."""
        page.set_viewport_size({"width": viewport_width, "height": 900})
        relation = RelationFactory(
            person=seed_data_e2e.persons["dad"],
            gift=GiftFactory(name="Dashboard Inline Purchase"),
            event=seed_data_e2e.events["christmas"],
            status=RelationStatus.PLANNED,
            gift_date=timezone.localdate() + timedelta(days=due_in_days),
            comment="Ready to purchase",
        )
        create_or_update_permission(
            seed_data_e2e.alice,
            relation,
            permission_level=PermissionLevel.OWNER,
        )
        login(page, live_server.url)
        page.goto(f"{live_server.url}/", wait_until="networkidle")
        page.wait_for_function("typeof window.htmx?.process === 'function'")
        page.wait_for_function("!!window.LoadingStates?.manager")
        page.evaluate("window.__dashboardDocument = document")
        dashboard_url = page.url
        dashboard = page.locator("#dashboard-live")
        group = dashboard.locator(f".dashboard-action-group--{group_key}")
        card = group.locator(".gift-plan-card", has_text="Dashboard Inline Purchase")

        card.evaluate("card => card.scrollIntoView({block: 'center', behavior: 'instant'})")
        card.locator("[data-action='quick-purchased']").click()

        # A gift that is ready is no longer late: it waits for a confirmation
        group = dashboard.locator(f".dashboard-action-group--{ready_group_key}")
        card = group.locator(".gift-plan-card", has_text="Dashboard Inline Purchase")
        expect(card.locator(".gift-plan-status-badge")).to_have_text("To give")
        expect(card.locator("[data-action='quick-purchased']")).to_have_count(0)
        expect(dashboard.locator(".loading-skeleton")).to_have_count(0)
        assert page.url == dashboard_url
        assert page.evaluate("window.__dashboardDocument === document")
        relation.refresh_from_db()
        assert relation.status == RelationStatus.PURCHASED

        # The refreshed card must still support another action through real HTMX.
        card.evaluate("card => card.scrollIntoView({block: 'center', behavior: 'instant'})")
        card.locator("[data-action='quick-given']").click()

        expect(card).to_have_count(0)
        expect(dashboard.locator(".loading-skeleton")).to_have_count(0)
        assert page.url == dashboard_url
        assert page.evaluate("window.__dashboardDocument === document")
        relation.refresh_from_db()
        assert relation.status == RelationStatus.GIVEN

    @pytest.mark.django_db(transaction=True)
    def test_dashboard_and_workspace_use_the_same_card_width(
        self, page: Page, live_server, seed_data_e2e
    ):
        """Card width should stay consistent across the two gift-plan surfaces."""
        relation = RelationFactory(
            person=seed_data_e2e.persons["dad"],
            gift=GiftFactory(name="Consistent card width gift"),
            event=seed_data_e2e.events["christmas"],
            status=RelationStatus.PLANNED,
            gift_date=timezone.localdate() + timedelta(days=1),
            comment="Ready to purchase",
        )
        create_or_update_permission(
            seed_data_e2e.alice, relation, permission_level=PermissionLevel.OWNER
        )
        login(page, live_server.url)
        widths = {}
        viewport_widths = (1440, 1280, 1200, 1024, 800, 390, 320)
        for page_name in ("home", "relations"):
            page.goto(
                f"{live_server.url}{reverse(f'gift_manager:{page_name}')}", wait_until="networkidle"
            )
            card = page.locator(".gift-plan-card", has_text="Consistent card width gift")
            for viewport_width in viewport_widths:
                page.set_viewport_size({"width": viewport_width, "height": 900})
                expect(card).to_be_visible()
                widths[page_name, viewport_width] = card.evaluate(
                    "card => card.getBoundingClientRect().width"
                )

        for viewport_width in viewport_widths:
            assert abs(widths["home", viewport_width] - widths["relations", viewport_width]) <= 1, (
                widths
            )

    @pytest.mark.django_db(transaction=True)
    @pytest.mark.parametrize("page_name", ["home", "relations"])
    @pytest.mark.parametrize("language", ["en", "fr"])
    def test_card_status_and_utility_actions_share_one_row(
        self, page: Page, live_server, seed_data_e2e, page_name, language
    ):
        """Keep labeled status actions and accessible utility icons on one unclipped row.

        On phones, the icons are in a column so that all the buttons are finger-sized.
        """
        relation = RelationFactory(
            person=seed_data_e2e.persons["dad"],
            gift=GiftFactory(name="Single row action gift"),
            event=seed_data_e2e.events["christmas"],
            status=RelationStatus.PLANNED,
            gift_date=timezone.localdate() + timedelta(days=1),
            comment="Ready to purchase",
        )
        create_or_update_permission(
            seed_data_e2e.alice, relation, permission_level=PermissionLevel.OWNER
        )
        login(page, live_server.url)
        with override(language):
            url = reverse(f"gift_manager:{page_name}")
            detail_label = gettext("Details")
            edit_label = gettext("Edit")
        page.goto(f"{live_server.url}{url}", wait_until="networkidle")
        card = page.locator(".gift-plan-card", has_text="Single row action gift")

        for width in (390, 320):
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_function(
                """() => {
                    const card = [...document.querySelectorAll('.gift-plan-card')].find(
                        el => el.textContent.includes('Single row action gift')
                    );
                    const cardRect = card.getBoundingClientRect();
                    const rects = group => [...card.querySelectorAll(`${group} .btn`)].map(
                        button => button.getBoundingClientRect()
                    );
                    const labels = rects('.gift-plan-card-main-actions');
                    const icons = rects('.gift-plan-card-icon-actions');
                    return labels.length === 2 && icons.length === 3
                        && labels.every(rect => rect.top === labels[0].top)
                        && icons.every(rect => rect.left === icons[0].left
                            && rect.bottom <= labels[0].top)
                        && [...labels, ...icons].every(rect =>
                            rect.width >= 44 && rect.height >= 44
                            && rect.left >= cardRect.left && rect.right <= cardRect.right
                            && rect.bottom <= cardRect.bottom)
                        && [...card.querySelectorAll('.btn')].every(
                            button => button.scrollWidth <= button.clientWidth + 1
                        );
                }""",
                timeout=5000,
            )

        for width in (1280, 1024):
            page.set_viewport_size({"width": width, "height": 900})
            expect(card).to_be_visible()
            actions = card.locator(".gift-plan-card-actions")
            expect(actions.locator(".btn")).to_have_count(5)
            expect(actions.get_by_role("link", name=detail_label, exact=True)).to_be_visible()
            expect(actions.get_by_role("link", name=edit_label, exact=True)).to_be_visible()
            page.wait_for_function(
                """() => {
                    const card = [...document.querySelectorAll('.gift-plan-card')].find(
                        el => el.textContent.includes('Single row action gift')
                    );
                    const row = card.querySelector('.gift-plan-card-actions');
                    const rowRect = row.getBoundingClientRect();
                    const cardRect = card.getBoundingClientRect();
                    const buttons = [...row.querySelectorAll('.btn')];
                    const firstRect = buttons[0].getBoundingClientRect();
                    return row.scrollWidth <= row.clientWidth + 1 && buttons.every(button => {
                        const rect = button.getBoundingClientRect();
                        return Math.abs(rect.top - firstRect.top) <= 1
                            && rect.width >= 24 && rect.height >= 24
                            && rect.left >= rowRect.left - 1 && rect.right <= rowRect.right + 1
                            && rect.top >= rowRect.top - 1 && rect.bottom <= rowRect.bottom + 1
                            && rect.bottom <= cardRect.bottom - 1
                            && button.scrollWidth <= button.clientWidth + 1;
                    });
                }""",
                timeout=5000,
            )

    @pytest.mark.django_db(transaction=True)
    def test_dashboard_refreshes_after_list_update_for_new_gift_plan(
        self, page: Page, live_server, seed_data_e2e
    ):
        """A new dashboard-relevant gift plan should appear without a reload."""
        login(page, live_server.url)
        page.goto(f"{live_server.url}/", wait_until="domcontentloaded")

        dashboard_live = page.locator("#dashboard-live")
        expect(dashboard_live).to_be_visible()
        expect(dashboard_live).not_to_contain_text("Dashboard Refresh Kite")

        RelationFactory(
            person=seed_data_e2e.persons["dad"],
            gift=GiftFactory(name="Dashboard Refresh Kite"),
            event=None,
            status=RelationStatus.PLANNED,
            gift_date=None,
            comment="Created after the dashboard loaded",
            shared_with=[seed_data_e2e.alice],
        )

        refreshed = page.evaluate(
            """() => new Promise((resolve) => {
                window.htmx = {
                    trigger(container, eventName) {
                        if (eventName !== 'refresh') return;

                        const url = new URL(
                            container.getAttribute('hx-get') || window.location.href,
                            window.location.href
                        );
                        const selector = container.getAttribute('hx-select');

                        fetch(url.toString(), {
                            credentials: 'same-origin',
                            headers: { 'HX-Request': 'true' }
                        })
                            .then((response) => response.text())
                            .then((html) => {
                                const parsed = new DOMParser().parseFromString(html, 'text/html');
                                const replacement = parsed.querySelector(selector);
                                if (replacement) {
                                    container.replaceWith(replacement);
                                    window.GiftManagerDashboardPagination?.init(replacement);
                                    document.dispatchEvent(
                                        new CustomEvent('dashboard-live:refreshed')
                                    );
                                }
                            })
                            .catch(() => resolve(false));
                    }
                };

                const timeout = setTimeout(() => resolve(false), 5000);
                document.addEventListener('dashboard-live:refreshed', () => {
                    clearTimeout(timeout);
                    resolve(true);
                }, { once: true });
                document.dispatchEvent(new CustomEvent('list:update'));
            })"""
        )

        assert refreshed is True
        expect(page.locator("#dashboard-live")).to_contain_text("Dashboard Refresh Kite")

    @pytest.mark.django_db(transaction=True)
    @pytest.mark.parametrize("second_update", ["while_loading", "while_swapping"])
    def test_latest_list_update_wins_over_a_stale_refresh(
        self, page: Page, live_server, seed_data_e2e, second_update
    ):
        """A refresh requested while another loads or swaps must not be lost to the stale one."""
        relation = RelationFactory(
            person=seed_data_e2e.persons["dad"],
            gift=GiftFactory(name="Dashboard Race Kite"),
            event=seed_data_e2e.events["christmas"],
            status=RelationStatus.PLANNED,
            gift_date=timezone.localdate() + timedelta(days=1),
            shared_with=[seed_data_e2e.alice],
        )
        login(page, live_server.url)
        page.goto(f"{live_server.url}/", wait_until="networkidle")
        page.wait_for_function("typeof window.htmx?.process === 'function'")
        card = page.locator("#dashboard-live .gift-plan-card", has_text="Dashboard Race Kite")
        expect(card).to_be_visible()
        page.evaluate(
            """() => {
                window.__announcements = [];
                const manager = window.accessibilityManager;
                const announce = manager.announceToScreenReader.bind(manager);
                manager.announceToScreenReader = (message) => {
                    window.__announcements.push(message);
                    announce(message);
                };
            }"""
        )

        # Hold the first refresh response back: it renders the plan before its status change.
        held = []

        def hold_first_refresh(route):
            if held or route.request.headers.get("hx-request") != "true":
                route.continue_()
                return
            held.append((route, route.fetch()))

        page.route(f"{live_server.url}/en/", hold_first_refresh)
        page.evaluate("document.dispatchEvent(new CustomEvent('list:update'))")
        for _ in range(100):  # the route callback runs while Playwright waits
            if held:
                break
            page.wait_for_timeout(50)
        assert len(held) == 1

        relation.status = RelationStatus.GIVEN
        relation.save(update_fields=["status"])
        if second_update == "while_loading":
            page.evaluate("document.dispatchEvent(new CustomEvent('list:update'))")
        else:
            page.evaluate(
                """() => document.addEventListener('htmx:afterSwap', (event) => {
                    if (event.detail.target.id !== 'dashboard-live') return;
                    document.dispatchEvent(new CustomEvent('list:update'));
                }, { once: true })"""
            )
        stale_route, stale_response = held[0]
        stale_route.fulfill(response=stale_response)

        expect(card).to_have_count(0)
        page.wait_for_timeout(300)  # the stale response must not bring the card back
        expect(card).to_have_count(0)
        assert "An error occurred. Please try again." not in page.evaluate("window.__announcements")
        page.unroute_all(behavior="ignoreErrors")

    @pytest.mark.django_db(transaction=True)
    def test_incomplete_action_cards_use_gift_plan_card_layout(
        self, page: Page, live_server, client, seed_data_e2e
    ):
        """Incomplete gift plans should render with gift-plan card internals."""
        page.set_viewport_size({"width": 1280, "height": 900})
        create_dashboard_action_plans(
            seed_data_e2e,
            prefix="Compact layout gift",
            count=2,
            due_soon=False,
        )

        client.force_login(seed_data_e2e.alice)
        response = client.get(reverse("gift_manager:home"))
        assert response.status_code == 200
        content = response.content.decode()
        assert "dashboard-action-group--incomplete" in content
        assert "dashboard-action-list gift-plan-card-grid" in content
        assert "dashboard-action-list--responsive" not in content
        assert "dashboard-action-item" not in content
        assert "gift-plan-card gift-plan-card--needs_details" in content
        login(page, live_server.url)
        page.goto(f"{live_server.url}/", wait_until="domcontentloaded")

        list_grid = page.locator(".dashboard-action-group--incomplete .dashboard-action-list").first
        cards = list_grid.locator(".gift-plan-card--needs_details")
        card = cards.first
        topline = card.locator(".gift-plan-card-topline")
        title = card.locator(".gift-plan-card-title")
        subtitle = card.locator(".gift-plan-card-subtitle")
        meta_rows = card.locator(".gift-plan-card-meta-row")
        detail_action = card.locator(".gift-plan-card-actions [data-action='detail']")

        expect(list_grid).to_be_visible()
        expect(card).to_be_visible()
        expect(topline).to_be_visible()
        expect(title).to_be_visible()
        expect(subtitle).to_be_visible()
        expect(meta_rows.first).to_be_visible()
        expect(detail_action).to_be_visible()
        assert cards.count() >= 2

        desktop_columns = get_grid_column_count(list_grid)
        assert desktop_columns >= 2

        card_layout = card.evaluate(
            """el => ({
                display: getComputedStyle(el).display,
                direction: getComputedStyle(el).flexDirection,
            })"""
        )
        assert card_layout == {"display": "flex", "direction": "column"}
        assert meta_rows.count() >= 1

        first_card_box = cards.nth(0).bounding_box()
        second_card_box = cards.nth(1).bounding_box()
        topline_box = topline.bounding_box()
        title_box = title.bounding_box()
        subtitle_box = subtitle.bounding_box()
        meta_box = meta_rows.first.bounding_box()
        detail_box = detail_action.bounding_box()
        assert first_card_box is not None
        assert second_card_box is not None
        assert topline_box is not None
        assert title_box is not None
        assert subtitle_box is not None
        assert meta_box is not None
        assert detail_box is not None
        assert second_card_box["x"] > first_card_box["x"]
        assert abs(second_card_box["y"] - first_card_box["y"]) <= 2
        assert topline_box["y"] <= title_box["y"]
        # Recipient title, then gift subtitle, then the meta rows
        assert title_box["y"] < subtitle_box["y"]
        assert subtitle_box["y"] < meta_box["y"]
        assert meta_box["y"] <= detail_box["y"]

        page.set_viewport_size({"width": 700, "height": 900})
        page.wait_for_timeout(180)
        assert get_grid_column_count(list_grid) == 1

        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(180)

        mobile_metrics = get_paginated_layout_metrics(page, "incomplete")
        mobile_columns = get_grid_column_count(list_grid)
        assert mobile_columns == 1
        assert mobile_metrics["visibleCount"] == 1
        assert mobile_metrics["hiddenCount"] > 0

        mobile_first_card_box = cards.nth(0).bounding_box()
        mobile_second_card_box = cards.nth(1).bounding_box()
        mobile_title_box = title.bounding_box()
        mobile_detail_box = detail_action.bounding_box()
        assert mobile_first_card_box is not None
        assert mobile_second_card_box is None
        assert mobile_title_box is not None
        assert mobile_detail_box is not None
        assert mobile_detail_box["x"] >= mobile_title_box["x"] + mobile_title_box["width"]


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_shortcuts_lead_to_the_sections_and_stay_visible(page: Page, live_server, seed_data_e2e):
    create_dashboard_action_plans(
        seed_data_e2e, prefix="Late", count=2, due_soon=False, overdue=True
    )
    create_dashboard_action_plans(seed_data_e2e, prefix="Undated", count=4, due_soon=False)
    page.set_viewport_size({"width": 390, "height": 700})
    login(page, live_server.url)
    page.goto(f"{live_server.url}{reverse('gift_manager:home')}", wait_until="networkidle")
    shortcuts = page.locator(".dashboard-shortcuts")

    shortcuts.get_by_role("link", name="Needs details").click()

    heading = page.locator("#dashboard-action-group-incomplete")
    expect(heading).to_be_in_viewport(ratio=1)
    # Nothing covers the shortcuts nor the title they lead to
    for target in (shortcuts.locator("a").first, heading):
        page.wait_for_function(
            """element => {
                const box = element.getBoundingClientRect();
                return [box.top + 1, box.bottom - 1].every(y => element.contains(
                    document.elementFromPoint(box.left + 20, y)));
            }""",
            arg=target.element_handle(),
        )

    page.set_viewport_size({"width": 1280, "height": 900})
    expect(shortcuts).to_be_hidden()


@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_other_things_are_created_from_the_menu_of_the_main_button(
    page: Page, live_server, seed_data_e2e
):
    page.set_viewport_size({"width": 1280, "height": 900})
    login(page, live_server.url)
    page.goto(f"{live_server.url}{reverse('gift_manager:home')}", wait_until="networkidle")

    page.get_by_role("button", name="Create something else").click()
    page.locator("#main-content").get_by_role("link", name="New person").click()

    expect(page.locator("#editPanel [name='first_name']")).to_be_visible()
