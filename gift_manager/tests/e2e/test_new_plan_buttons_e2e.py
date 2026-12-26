"""Browser checks: create or duplicate a gift plan from the side panels."""

import pytest
from django.urls import reverse
from django.utils import translation
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.e2e.test_received_gift_e2e import login_as
from gift_manager.tests.e2e.test_received_gift_e2e import open_page
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory

pytestmark = [pytest.mark.frontend, pytest.mark.e2e]


@pytest.fixture
def empty_group(seed_data_e2e):
    """A group of Alice's without any gift plan."""
    group = PersonGroupFactory(name="Book club")
    create_or_update_permission(seed_data_e2e.alice, group, permission_level=PermissionLevel.OWNER)
    return group


def test_group_panel_creates_a_plan_for_the_group(
    page: Page, live_server, seed_data_e2e, empty_group
):
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:person_groups')}")
    # The page also holds the tree view's button, hidden while the list is shown
    page.locator(f'[data-action="detail"][href*="{empty_group.group_id}"]:visible').click()
    details = page.locator("#detailContent")
    expect(details.get_by_text("No gift plans in progress for this group.")).to_be_visible()

    details.get_by_role("link", name="New gift plan").click()
    form = page.locator("#editPanel form.relation-form")
    form.locator('[name="new_gift_name"]').fill("Reading lamp")
    form.get_by_role("button", name="Save").click()

    # The panel shows the new plan without a reload
    expect(details.locator(".relation-item")).to_contain_text("Reading lamp")
    assert Relation.objects.get(gift__name="Reading lamp").group == empty_group


def test_viewer_of_a_group_plans_a_gift_for_it_from_the_list(
    page: Page, live_server, seed_data_e2e, empty_group
):
    create_or_update_permission(
        seed_data_e2e.bob, empty_group, permission_level=PermissionLevel.VIEWER
    )
    login_as(page, live_server.url, "bob")
    open_page(page, f"{live_server.url}{reverse('gift_manager:person_groups')}")
    row = page.locator(".gridjs-tr", has=page.locator(f'[data-entity-id="{empty_group.group_id}"]'))
    row.get_by_role("link", name="Give").click()
    form = page.locator("#editPanel form.relation-form")
    form.locator('[name="new_gift_name"]').fill("Board game")
    form.get_by_role("button", name="Save").click()

    expect(page.locator("#editPanel")).to_be_hidden()
    assert Relation.objects.get(gift__name="Board game").group == empty_group


@pytest.fixture
def plan(seed_data_e2e):
    """A plan of Alice's for her sister, with a gift she owns."""
    gift = GiftFactory(name="Chess set")
    relation = RelationFactory(
        person=seed_data_e2e.persons["sister"],
        gift=gift,
        event=None,
        status=seed_data_e2e.statuses["planned"],
    )
    for obj in (gift, relation):
        create_or_update_permission(
            seed_data_e2e.alice, obj, permission_level=PermissionLevel.OWNER
        )
    return relation


def open_plan_panel(page: Page, live_server, plan: Relation, language: str = "en"):
    """Open the plan's side panel from its gift's page and return the panel's content."""
    login_as(page, live_server.url, "alice")
    with translation.override(language):
        gift_url = reverse("gift_manager:gift_detail", kwargs={"pk": plan.gift.gift_id})
    open_page(page, f"{live_server.url}{gift_url}")
    page.locator('.relation-item [data-action="detail"]').click()
    return page.locator("#detailContent")


def test_plan_panel_opens_a_prefilled_copy(page: Page, live_server, plan):
    gift, sister = plan.gift, plan.person
    open_plan_panel(page, live_server, plan).get_by_role("link", name="Duplicate").click()

    form = page.locator("#editPanel form.relation-form")
    expect(form.locator('[name="recipient"]')).to_have_value(f"person:{sister.person_id}")
    expect(form.locator('[name="gift"]')).to_have_value(str(gift.pk))
    form.get_by_role("button", name="Save").click()
    expect(page.locator("#editPanel")).to_be_hidden()
    assert Relation.objects.filter(gift=gift, person=sister).count() == 2


def test_plan_panel_actions_fit_a_phone_in_french(page: Page, live_server, plan):
    page.set_viewport_size({"width": 375, "height": 800})
    details = open_plan_panel(page, live_server, plan, language="fr")

    actions = details.locator(".detail-actions .btn")
    expect(actions).to_have_count(5)
    right_edges = actions.evaluate_all("els => els.map(el => el.getBoundingClientRect().right)")
    assert max(right_edges) <= 375
