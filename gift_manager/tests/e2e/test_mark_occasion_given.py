"""Browser tests for the card that marks the gifts of a past occasion as given together."""

from datetime import timedelta

import pytest
from django.utils import timezone
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.e2e.test_relation_reaction import make_plan
from gift_manager.tests.e2e.test_relation_reaction import open_page
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import RelationFactory


@pytest.fixture
def party_plans(seed_data_e2e):
    """Create more gifts to confirm than a page of their card shows, and one due soon."""
    alice = seed_data_e2e.alice
    # The oldest gift to confirm comes first: a phone shows one card per page
    day = timezone.localdate() - timedelta(days=1000)
    party = EventFactory(
        name="Party", schedule_type="one_time", recurrence=None, date=day, shared_with=[alice]
    )
    plans = []
    for index in range(7):
        plan = RelationFactory(
            person=seed_data_e2e.persons["dad"],
            gift=GiftFactory(name=f"Party Gift {index}"),
            event=party,
            gift_date=day,
            status=RelationStatus.PURCHASED,
        )
        create_or_update_permission(alice, plan, permission_level=PermissionLevel.EDITOR)
        plans.append(plan)
    make_plan(seed_data_e2e, gift_name="Soon Gift", status="planned", due_in_days=1)
    return plans


def statuses(plans) -> list[RelationStatus]:
    for plan in plans:
        plan.refresh_from_db()
    return [plan.status for plan in plans]


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.parametrize("width", [1366, 390], ids=["desktop", "mobile"])
def test_the_ticked_gifts_of_every_page_are_marked_and_undone_together(
    page: Page, live_server, party_plans, width
):
    page.set_viewport_size({"width": width, "height": 900})
    open_page(page, live_server, "/")
    occasion = page.get_by_role("form", name="Party")
    soon = page.locator(".dashboard-action-group--upcoming .gift-plan-card:visible").first
    assert occasion.bounding_box()["height"] == soon.bounding_box()["height"]
    rows = occasion.get_by_role("listitem")
    assert 0 < rows.count() < len(party_plans)

    # A gift of a later page is left out
    last_row = rows.filter(has_text="Party Gift 6")
    while not last_row.is_visible():
        occasion.get_by_role("button", name="Next page").click()
    last_row.get_by_role("checkbox").uncheck()
    submit = occasion.get_by_role("button", name="Mark 6 gifts as given")
    expect(submit).to_be_visible()

    # Another action refreshes the page: the gift must stay unticked
    occasion.evaluate("form => { form.dataset.beforeRefresh = 'true'; }")
    page.evaluate("document.dispatchEvent(new CustomEvent('list:update'))")
    expect(page.locator("[data-before-refresh]")).to_have_count(0)
    expect(submit).to_be_visible()

    submit.click()
    toast = page.locator(".toast", has_text="Party: 6 gifts marked as given.")
    expect(toast).to_be_visible()
    # The gift that is left has its own card again
    expect(occasion).to_have_count(0)
    expect(page.locator("#editPanel")).not_to_be_visible()
    assert statuses(party_plans) == [RelationStatus.GIVEN] * 6 + [RelationStatus.PURCHASED]

    toast.get_by_role("button", name="Undo").click()
    expect(page.locator(".toast", has_text="Change undone")).to_be_visible()
    expect(occasion).to_be_visible()
    assert statuses(party_plans) == [RelationStatus.PURCHASED] * 7


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
def test_nothing_can_be_marked_without_a_ticked_gift(page: Page, live_server, party_plans):
    open_page(page, live_server, "/")
    occasion = page.get_by_role("form", name="Party")

    occasion.locator("input[name='relation']").evaluate_all(
        "inputs => inputs.forEach(i => i.click())"
    )

    expect(occasion.locator("[type='submit']")).to_be_disabled()
