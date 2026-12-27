"""Browser tests for the Undo of gift-plan card quick actions, in a toast or the prompt."""

from datetime import timedelta

import pytest
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.statuses import RelationStatus
from gift_manager.tests.e2e.test_relation_reaction import make_plan
from gift_manager.tests.e2e.test_relation_reaction import open_page
from gift_manager.tests.e2e.test_relation_reaction import pick_stars


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
class TestQuickActionUndo:
    def mark_given(self, page: Page, live_server, seed_data_e2e, gift_name: str):
        """Mark a new plan given from its card, and wait until its reaction prompt has opened."""
        relation = make_plan(seed_data_e2e, gift_name=gift_name, status="planned", due_in_days=1)
        open_page(page, live_server, "/")
        page.locator(
            ".dashboard-action-group--upcoming .gift-plan-card", has_text=gift_name
        ).locator("[data-action='quick-given']").click()
        expect(
            page.locator("#editPanel.show:not(.showing) #relation-reaction-form")
        ).to_be_visible()
        return relation

    def test_undo_in_the_prompt_restores_status_and_closes_it(
        self, page: Page, live_server, seed_data_e2e
    ):
        relation = self.mark_given(page, live_server, seed_data_e2e, "Undo Gift")
        panel = page.locator("#editPanel")
        notice = panel.locator("#editPanelUndo")
        expect(notice).to_contain_text("marked as given")
        expect(notice.get_by_role("status")).to_be_visible()
        # Offered once: not in a toast too, which the open panel puts out of the keyboard's reach
        expect(page.locator(".toast", has_text="marked as given")).to_have_count(0)
        # An unsaved rating does not hold the undo back
        pick_stars(page, 4)

        notice.get_by_role("button", name="Undo").click()

        expect(panel).not_to_be_visible()
        expect(page.locator(".toast", has_text="Change undone")).to_be_visible()
        expect(page.locator(".toast", has_text="marked as given")).to_have_count(0)
        expect(
            page.locator(".dashboard-action-group--upcoming .gift-plan-card", has_text="Undo Gift")
        ).to_be_visible()
        relation.refresh_from_db()
        assert relation.status == RelationStatus.PLANNED

    @pytest.mark.parametrize("key", ["Space", "Enter"])
    def test_stray_key_after_given_keeps_the_plan_given(
        self, page: Page, live_server, seed_data_e2e, key
    ):
        """The prompt opens with the keyboard on its close button, never on Undo."""
        relation = self.mark_given(page, live_server, seed_data_e2e, "Stray Gift")
        panel = page.locator("#editPanel")
        expect(panel.locator(".btn-close")).to_be_focused()

        page.keyboard.press(key)

        expect(panel).not_to_be_visible()
        # The Undo moves to a toast, which works too
        undo_button = page.locator(".toast", has_text="marked as given").get_by_role(
            "button", name="Undo"
        )
        expect(undo_button).to_be_visible()
        relation.refresh_from_db()
        assert relation.status == RelationStatus.GIVEN

        undo_button.click()
        expect(page.locator(".toast", has_text="Change undone")).to_be_visible()
        relation.refresh_from_db()
        assert relation.status == RelationStatus.PLANNED

    def test_undo_is_reachable_with_the_keyboard_in_the_prompt(
        self, page: Page, live_server, seed_data_e2e
    ):
        relation = self.mark_given(page, live_server, seed_data_e2e, "Tab Gift")
        panel = page.locator("#editPanel")
        expect(panel.locator(".btn-close")).to_be_focused()

        page.keyboard.press("Tab")
        expect(panel.get_by_role("button", name="Undo")).to_be_focused()
        page.keyboard.press("Enter")

        expect(panel).not_to_be_visible()
        relation.refresh_from_db()
        assert relation.status == RelationStatus.PLANNED

    def test_saved_reaction_ends_the_undo_offer(self, page: Page, live_server, seed_data_e2e):
        relation = self.mark_given(page, live_server, seed_data_e2e, "Rated Gift")
        pick_stars(page, 4)
        page.locator("#editPanel button[type='submit']", has_text="Save").last.click()

        expect(page.locator("#editPanel")).not_to_be_visible()
        expect(page.locator(".toast", has_text="Reaction saved")).to_be_visible()
        expect(page.locator(".toast", has_text="marked as given")).to_have_count(0)
        relation.refresh_from_db()
        assert relation.reaction_rating == 4

        # The panel does not offer it again for another form
        page.locator("[data-action='edit']:visible, [data-action='create']:visible").first.click()
        expect(page.locator("#editPanel form")).to_be_visible()
        expect(page.locator("#editPanelUndo")).to_be_hidden()

    def test_undo_can_be_tried_again_after_a_network_failure(
        self, page: Page, live_server, seed_data_e2e
    ):
        relation = self.mark_given(page, live_server, seed_data_e2e, "Offline Gift")
        undo_button = page.locator("#editPanelUndo").get_by_role("button", name="Undo")
        page.route("**/quick-action/undo/", lambda route: route.abort(), times=1)

        undo_button.click()
        expect(page.locator(".toast .text-danger")).to_be_visible()
        expect(undo_button).to_be_enabled()
        undo_button.click()

        expect(page.locator("#editPanel")).not_to_be_visible()
        relation.refresh_from_db()
        assert relation.status == RelationStatus.PLANNED

    def test_refused_undo_is_no_longer_offered(self, page: Page, live_server, seed_data_e2e):
        relation = self.mark_given(page, live_server, seed_data_e2e, "Refused Gift")
        relation.refresh_from_db()
        relation.status = RelationStatus.ABANDONED
        relation.save(update_fields=["status"])

        page.locator("#editPanelUndo").get_by_role("button", name="Undo").click()

        expect(page.locator(".toast", has_text="changed since")).to_be_visible()
        expect(page.locator("#editPanelUndo")).to_be_hidden()
        expect(page.locator("#editPanel #relation-reaction-form")).to_be_visible()

    def test_undo_reports_a_plan_changed_meanwhile(self, page: Page, live_server, seed_data_e2e):
        relation = make_plan(seed_data_e2e, gift_name="Stale Gift", status="planned", due_in_days=1)
        open_page(page, live_server, "/")
        card = page.locator(
            ".dashboard-action-group--upcoming .gift-plan-card", has_text="Stale Gift"
        )
        card.locator("[data-action='quick-purchased']").click()
        toast = page.locator(".toast", has_text="marked as purchased")
        expect(toast).to_be_visible()

        relation.refresh_from_db()
        relation.status = RelationStatus.GIVEN
        relation.save(update_fields=["status"])
        toast.get_by_role("button", name="Undo").click()

        expect(page.locator(".toast", has_text="changed since")).to_be_visible()
        relation.refresh_from_db()
        assert relation.status == RelationStatus.GIVEN

    def test_undo_while_reaction_prompt_is_loading_closes_it(
        self, page: Page, live_server, seed_data_e2e
    ):
        relation = make_plan(seed_data_e2e, gift_name="Slow Gift", status="planned", due_in_days=1)
        open_page(page, live_server, "/")
        held_routes = []

        def hold_request(route):
            held_routes.append(route)

        page.route(f"**/relations/{relation.relation_id}/reaction/", hold_request)
        card = page.locator(
            ".dashboard-action-group--upcoming .gift-plan-card", has_text="Slow Gift"
        )
        card.locator("[data-action='quick-given']").click()
        undo_button = page.locator("#editPanelUndo").get_by_role("button", name="Undo")
        expect(undo_button).to_be_visible()
        for _ in range(50):
            if held_routes:
                break
            page.wait_for_timeout(100)
        assert held_routes, "the reaction form request was not intercepted"

        undo_button.click()
        expect(page.locator(".toast", has_text="Change undone")).to_be_visible()
        # The form arrives after the undo: the panel must not stay open on a reverted plan
        held_routes[0].continue_()

        expect(page.locator("#editPanel")).not_to_be_visible()
        relation.refresh_from_db()
        assert relation.status == RelationStatus.PLANNED

    def test_undo_button_is_disabled_after_first_click(
        self, page: Page, live_server, seed_data_e2e
    ):
        make_plan(seed_data_e2e, gift_name="Twice Gift", status="planned", due_in_days=1)
        open_page(page, live_server, "/")
        card = page.locator(
            ".dashboard-action-group--upcoming .gift-plan-card", has_text="Twice Gift"
        )
        card.locator("[data-action='quick-purchased']").click()
        toast = page.locator(".toast", has_text="marked as purchased")
        undo_button = toast.get_by_role("button", name="Undo")

        undo_button.dblclick()

        expect(page.locator(".toast", has_text="Change undone")).to_be_visible()
        expect(page.locator(".toast", has_text="changed since")).to_have_count(0)

    def test_a_gift_to_confirm_is_marked_given_and_its_day_corrected(
        self, page: Page, live_server, seed_data_e2e
    ):
        relation = make_plan(
            seed_data_e2e, gift_name="Ready Gift", status="purchased", due_in_days=-3
        )
        given_on = relation.gift_date + timedelta(days=1)
        open_page(page, live_server, "/")
        card = page.locator(
            ".dashboard-action-group--to_confirm .gift-plan-card", has_text="Ready Gift"
        )
        expect(card).to_contain_text("Given?")

        card.locator("[data-action='quick-given']").click()
        panel = page.locator("#editPanel.show:not(.showing)")
        given_day = panel.locator("input[name='gift_date']")
        expect(given_day).to_have_value(relation.gift_date.isoformat())
        given_day.evaluate(
            "(input, day) => input._flatpickr.setDate(day, true)", given_on.isoformat()
        )
        panel.get_by_role("button", name="Save", exact=True).click()

        expect(page.locator("#editPanel")).not_to_be_visible()
        relation.refresh_from_db()
        assert (relation.status, relation.given_on) == (RelationStatus.GIVEN, given_on)
