"""Browser regressions for changes made from the group tree and the explorers.

The forms open in the side panel, and the tree or the explorer content is refreshed in
place instead of reloading the whole page.
"""

import re
import time

import pytest
from django.urls import reverse
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.e2e.base_test import BaseE2ETest
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory

RELOAD_MARKER = "window.__pageNotReloaded"


def _own(user, *entities):
    for entity in entities:
        create_or_update_permission(user, entity, permission_level=PermissionLevel.OWNER)


class InPlaceRefreshTest(BaseE2ETest):
    def _open(self, page: Page, live_server, user, path: str) -> None:
        self.login_as_user(page, live_server, user)
        page.goto(f"{live_server.url}{path}")
        page.wait_for_load_state("networkidle")
        # Survives only if the page is not reloaded
        page.evaluate(f"{RELOAD_MARKER} = true")

    def _delay_refresh(self, page: Page, seconds: int) -> None:
        def refresh_later(route):
            if route.request.headers.get("hx-request") and route.request.resource_type == "xhr":
                time.sleep(seconds)
            route.continue_()

        page.route(re.compile("/person_groups/"), refresh_later)

    def _assert_focus_returns(self, page: Page, button, replaced) -> None:
        """Check the focus once the button is a new one and the panels are closed."""
        replaced.wait_for_element_state("hidden")
        expect(page.locator(".offcanvas.show, .modal.show")).to_have_count(0)
        expect(button).to_be_focused()
        page.wait_for_timeout(300)
        expect(button).to_be_focused()

    def _assert_not_reloaded(self, page: Page) -> None:
        assert page.evaluate(RELOAD_MARKER) is True

    def _create(self, page: Page, link_name: str, name: str) -> None:
        page.locator("#main-content").get_by_role("link", name=link_name).first.click()
        form = page.locator(".offcanvas.show form")
        form.locator('[name="name"]').fill(name)
        form.locator('button[type="submit"].btn-primary').click()
        expect(page.locator(".offcanvas.show")).to_have_count(0)


class TestGroupTree(InPlaceRefreshTest):
    @pytest.fixture
    def groups(self, test_user):
        family = PersonGroupFactory(name="Family")
        cousins = PersonGroupFactory(name="Cousins")
        cousins.parent_groups.add(family)
        friends = PersonGroupFactory(name="Friends")
        _own(test_user, family, cousins, friends)
        return {"family": family, "cousins": cousins, "friends": friends}

    def _open_tree(self, page: Page, live_server, user, path=None) -> None:
        self._open(page, live_server, user, path or reverse("gift_manager:person_groups"))
        page.locator("#tree-view-btn").click()

    def _node(self, page: Page, name: str):
        return page.locator(f".tree-node[data-group-name='{name}']")

    @pytest.mark.parametrize("path", ["person_groups", "recipients"])
    def test_edit_updates_the_tree_and_keeps_groups_folded(
        self, page: Page, live_server, test_user, groups, path
    ):
        url = reverse(f"gift_manager:{path}")
        self._open_tree(page, live_server, test_user, f"{url}?view=groups")
        self._node(page, "Family").locator(".toggle-icon").click()
        expect(self._node(page, "Cousins")).to_be_hidden()

        self._node(page, "Friends").locator("[data-action='edit']").click()
        self.wait_for_panel(page)
        page.locator("#editPanel [name='name']").fill("Colleagues")
        self.submit_panel_form(page)

        expect(self._node(page, "Colleagues")).to_be_visible()
        expect(self._node(page, "Friends")).to_have_count(0)
        expect(self._node(page, "Cousins")).to_be_hidden()
        self._node(page, "Family").locator(".toggle-icon").click()
        expect(self._node(page, "Cousins")).to_be_visible()
        self._assert_not_reloaded(page)

    @pytest.mark.parametrize(
        "action, overlay", [("create", ".offcanvas.show form"), ("detail", ".modal.show")]
    )
    def test_action_opens_over_the_tree(
        self, page: Page, live_server, test_user, groups, action, overlay
    ):
        self._open_tree(page, live_server, test_user)
        self._node(page, "Friends").locator(f"[data-action='{action}']").click()

        expect(page.locator(overlay)).to_be_visible()
        self._assert_not_reloaded(page)

    def test_deleting_the_last_child_and_adding_one_back(
        self, page: Page, live_server, test_user, groups
    ):
        self._open_tree(page, live_server, test_user)
        self._node(page, "Cousins").locator("[data-action='delete']").click()
        self.wait_for_modal(page)
        page.locator("#confirmAction").click()

        # Without a hierarchy there is no tree, only the grid
        expect(page.locator("#tree-view-btn")).to_have_count(0)
        expect(page.locator("#person-group-grid")).to_be_visible()
        expect(page.locator("#person-group-grid")).not_to_contain_text("Cousins")

        groups["friends"].parent_groups.add(groups["family"])
        self._create(page, "New group", "Neighbours")

        expect(self._node(page, "Neighbours")).to_be_visible()
        expect(self._node(page, "Friends")).to_have_attribute("data-depth", "1")
        page.locator("#grid-view-btn").click()
        expect(page.locator("#person-group-grid")).to_contain_text("Neighbours")
        self._assert_not_reloaded(page)

    def test_cancelled_delete_keeps_the_group_in_the_grid(
        self, page: Page, live_server, test_user, groups
    ):
        self._open_tree(page, live_server, test_user)
        self._node(page, "Friends").locator("[data-action='delete']").click()
        self.wait_for_modal(page)
        page.locator("#confirmModal .btn-close").click()
        expect(page.locator("#confirmModal")).to_be_hidden()

        self._node(page, "Cousins").locator("[data-action='edit']").click()
        self.wait_for_panel(page)
        page.locator("#editPanel [name='name']").fill("Relatives")
        self.submit_panel_form(page)

        page.locator("#grid-view-btn").click()
        expect(page.locator("#person-group-grid")).to_contain_text("Relatives")
        expect(page.locator("#person-group-grid")).to_contain_text("Friends")
        self._assert_not_reloaded(page)

    def test_rename_in_the_grid_updates_the_tree(self, page: Page, live_server, test_user, groups):
        self._open(page, live_server, test_user, reverse("gift_manager:person_groups"))
        page.locator("#person-group-grid td", has_text="Friends").dblclick()
        name = page.locator("#person-group-grid td input[type='text']")
        name.fill("Colleagues")
        name.press("Enter")

        page.locator("#tree-view-btn").click()
        expect(self._node(page, "Colleagues")).to_be_visible()
        expect(self._node(page, "Friends")).to_have_count(0)
        self._assert_not_reloaded(page)

    def test_move_dialog_updates_the_tree(self, page: Page, live_server, test_user, groups):
        self._open_tree(page, live_server, test_user)
        for parent, depth in (("family", "1"), (None, "0")):
            self._node(page, "Friends").locator(".tree-move-btn").click()
            self.wait_for_modal(page, "groupMoveModal")
            page.locator("#group-move-parent").select_option(
                str(groups[parent].group_id) if parent else ""
            )
            page.locator("#group-move-submit").click()

            expect(page.locator("#groupMoveModal")).to_be_hidden()
            expect(self._node(page, "Friends")).to_have_attribute("data-depth", depth)
        expect(page.locator(".tree-view-container")).to_have_class(re.compile(r"\bactive\b"))
        self._assert_not_reloaded(page)

    def test_drag_and_drop_updates_the_tree(self, page: Page, live_server, test_user, groups):
        self._open_tree(page, live_server, test_user)
        page.on("dialog", lambda dialog: dialog.accept())

        for target, depth in (("Family", "1"), ("Cousins", "2")):
            self._node(page, "Friends").drag_to(self._node(page, target))
            expect(self._node(page, "Friends")).to_have_attribute("data-depth", depth)
        self._assert_not_reloaded(page)

    def test_group_that_gets_children_again_is_unfolded(
        self, page: Page, live_server, test_user, groups
    ):
        self._open_tree(page, live_server, test_user)
        self._node(page, "Family").locator(".toggle-icon").click()
        groups["cousins"].parent_groups.clear()
        self._create(page, "New group", "Neighbours")
        expect(page.locator("#tree-view-btn")).to_have_count(0)

        groups["cousins"].parent_groups.add(groups["family"])
        self._create(page, "New group", "Colleagues")
        expect(self._node(page, "Cousins")).to_be_visible()

    # The refresh replaces the buttons before or after the panel gives the focus back
    @pytest.mark.parametrize("refresh_delay", [0, 1])
    def test_saved_edit_gives_the_focus_back(
        self, page: Page, live_server, test_user, groups, refresh_delay
    ):
        self._open_tree(page, live_server, test_user)
        self._delay_refresh(page, refresh_delay)
        edit = page.locator(
            f".tree-node[data-group-id='{groups['friends'].group_id}'] [data-action='edit']"
        )
        replaced = edit.element_handle()
        edit.press("Enter")
        self.wait_for_panel(page)
        page.locator("#editPanel [name='name']").fill("Colleagues")
        self.submit_panel_form(page)

        self._assert_focus_returns(page, edit, replaced)

    @pytest.mark.parametrize("refresh_delay", [0, 1])
    def test_move_gives_the_focus_back(
        self, page: Page, live_server, test_user, groups, refresh_delay
    ):
        self._open_tree(page, live_server, test_user)
        self._delay_refresh(page, refresh_delay)
        move = self._node(page, "Friends").locator(".tree-move-btn")
        replaced = move.element_handle()
        move.press("Enter")
        self.wait_for_modal(page, "groupMoveModal")
        page.locator("#group-move-parent").select_option(str(groups["family"].group_id))
        page.locator("#group-move-submit").press("Enter")

        self._assert_focus_returns(page, move, replaced)


class TestExplorers(InPlaceRefreshTest):
    def test_tag_explorer_shows_new_tag_and_gift(self, page: Page, live_server, test_user):
        self._open(page, live_server, test_user, reverse("gift_manager:gift_tag_explorer"))

        self._create(page, "New gift", "Untagged kite")
        expect(page.locator(".explorer-item-title", has_text="Untagged kite")).to_be_visible()
        self._create(page, "New tag", "Outdoors")
        expect(page.locator(".explorer-nav-link", has_text="Outdoors")).to_be_visible()
        self._assert_not_reloaded(page)

    def test_group_explorer_shows_new_group(self, page: Page, live_server, test_user):
        self._open(page, live_server, test_user, reverse("gift_manager:person_group_explorer"))

        self._create(page, "New group", "Climbers")
        expect(page.locator(".explorer-nav-link", has_text="Climbers")).to_be_visible()
        self._assert_not_reloaded(page)

    def test_group_explorer_edits_a_member_in_the_panel(self, page: Page, live_server, test_user):
        group = PersonGroupFactory(name="Climbers")
        member = PersonFactory(first_name="Before", family_name="Member", groups=[group])
        _own(test_user, group, member)
        path = reverse("gift_manager:person_group_explorer_with_group", args=[group.group_id])
        self._open(page, live_server, test_user, path)

        edit = page.locator(".explorer-item [data-action='edit']")
        replaced = edit.element_handle()
        edit.press("Enter")
        self.wait_for_panel(page)
        page.locator("#editPanel [name='first_name']").fill("After")
        self.submit_panel_form(page)

        expect(page.locator(".explorer-item-title")).to_contain_text("After Member")
        self._assert_focus_returns(page, edit, replaced)
        self._assert_not_reloaded(page)
