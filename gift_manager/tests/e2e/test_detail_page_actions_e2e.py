"""Browser checks: Edit and Delete on the detail pages use the panel and the dialog."""

import re
import time

import pytest
from django.urls import reverse
from django.utils import translation
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import Gift
from gift_manager.models import GiftTag
from gift_manager.models import PermissionLevel
from gift_manager.models import PersonGroup
from gift_manager.models import ReceivedGift
from gift_manager.permissions import create_or_update_permission
from gift_manager.services import PermissionService
from gift_manager.statuses import RelationStatus
from gift_manager.tests.e2e.test_received_gift_e2e import login_as
from gift_manager.tests.e2e.test_received_gift_e2e import open_page
from gift_manager.tests.e2e.test_relation_reaction import make_plan
from gift_manager.tests.e2e.test_relation_reaction import pick_stars
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import ReceivedGiftFactory
from gift_manager.views.sharing import object_share_url

pytestmark = [pytest.mark.frontend, pytest.mark.e2e]


def _own(user, obj):
    create_or_update_permission(user, obj, permission_level=PermissionLevel.OWNER)
    return obj


@pytest.fixture
def gift(seed_data_e2e):
    return _own(seed_data_e2e.alice, GiftFactory(name="Chess set"))


def _open(page, live_server, name, pk):
    login_as(page, live_server.url, "alice")
    url = f"{live_server.url}{reverse(f'gift_manager:{name}', kwargs={'pk': pk})}"
    open_page(page, url)
    return url


def click_menu_action(page, name):
    """Click an entry of the "…" menu of a detail page."""
    page.locator("#detail-page-more-actions").click()
    page.locator("#detail-page-actions .dropdown-menu").get_by_role("link", name=name).click()


def _rename(page, new_name):
    click_menu_action(page, re.compile("^Edit"))
    form = page.locator("#editPanel form")
    form.locator('[name="name"]').fill(new_name)
    form.locator('button[type="submit"].btn-primary').click()


def test_editing_from_a_gift_page_stays_on_the_page(page: Page, live_server, gift):
    url = _open(page, live_server, "gift_detail", gift.gift_id)
    _rename(page, "Travel chess set")

    expect(page.locator(".detail-page-shell h1")).to_contain_text("Travel chess set")
    expect(page.locator("#editPanel")).to_be_hidden()
    expect(page.locator("#detail-page-actions .btn")).to_have_count(2)
    assert page.url == url


@pytest.mark.parametrize("kind", ["group", "tag"])
def test_editing_a_group_or_a_tag_updates_its_page(page: Page, live_server, seed_data_e2e, kind):
    if kind == "group":
        obj = _own(seed_data_e2e.alice, PersonGroupFactory(name="Book club"))
        url = _open(page, live_server, "person_group_detail", obj.group_id)
    else:
        obj = _own(seed_data_e2e.alice, GiftTagFactory(name="Games", is_public=False))
        url = _open(page, live_server, "gift_tag_detail", obj.tag_id)
    page.evaluate("window.notReloaded = true")
    _rename(page, "Renamed")

    expect(page.locator(".detail-page-shell h1")).to_contain_text("Renamed")
    expect(page.locator("#editPanel")).to_be_hidden()
    assert page.url == url
    assert page.evaluate("window.notReloaded")
    model = PersonGroup if kind == "group" else GiftTag
    assert model.objects.get(pk=obj.pk).name == "Renamed"


def test_deleting_from_a_gift_page_confirms_then_opens_the_list(page: Page, live_server, gift):
    url = _open(page, live_server, "gift_detail", gift.gift_id)
    dialog = page.locator("#confirmModal")

    click_menu_action(page, "Delete gift")
    expect(dialog).to_contain_text("Chess set")
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()
    assert page.url == url
    assert Gift.objects.filter(pk=gift.pk).exists()

    click_menu_action(page, "Delete gift")
    dialog.locator("#confirmAction").click()
    page.wait_for_url(f"**{reverse('gift_manager:gifts')}")
    expect(page.get_by_text("successfully deleted").first).to_be_visible()
    assert not Gift.objects.filter(pk=gift.pk).exists()


def test_deleting_from_the_edit_panel_of_a_page_also_leaves_it(page: Page, live_server, gift):
    _open(page, live_server, "gift_detail", gift.gift_id)
    click_menu_action(page, "Edit gift")
    page.locator('#editPanel [data-action="delete"]').click()
    page.locator("#confirmModal #confirmAction").click()

    page.wait_for_url(f"**{reverse('gift_manager:gifts')}")
    assert not Gift.objects.filter(pk=gift.pk).exists()


def test_solid_and_outlined_buttons_have_the_same_height(page: Page, live_server, seed_data_e2e):
    group = _own(seed_data_e2e.alice, PersonGroupFactory(name="Book club"))
    _open(page, live_server, "person_group_detail", group.group_id)
    solid = page.get_by_role("link", name="Add persons").bounding_box()
    outlined = page.get_by_role("link", name="New person").bounding_box()
    assert solid["height"] == outlined["height"]


def test_bulk_toolbar_is_in_the_language_of_the_page(page: Page, live_server, gift):
    login_as(page, live_server.url, "alice")
    with translation.override("fr"):
        open_page(page, f"{live_server.url}{reverse('gift_manager:gifts')}")
    toggle = page.locator("#toggle-selection-gift-grid")
    page.locator(".advanced-list-tools > summary").click()
    toggle.click()
    expect(toggle).to_have_text("Annuler")
    page.locator("#gift-grid .bulk-select-item").first.check()

    toolbar = page.locator(".bulk-actions-toolbar")
    expect(toolbar).to_contain_text("élément(s) sélectionné(s)")
    expect(toolbar.locator('[data-action="bulk-delete"]')).to_have_text("Supprimer la sélection")
    expect(toolbar.locator('[data-action="bulk-share"]')).to_have_text("Partager la sélection")
    toggle.click()
    expect(toggle).to_have_text("Sélectionner")


@pytest.mark.parametrize(
    ("kind", "refresh_delay"),
    [("gift", 0), ("gift", 1), ("group", 0), ("group", 1), ("tag", 0), ("tag", 1)],
)
def test_saving_from_a_detail_page_gives_the_focus_back_to_the_menu(
    page: Page, live_server, seed_data_e2e, kind, refresh_delay
):
    """The refresh replaces the buttons, before or after the panel has given the focus back."""
    factory, name = {
        "gift": (GiftFactory, "gift_detail"),
        "group": (PersonGroupFactory, "person_group_detail"),
        "tag": (GiftTagFactory, "gift_tag_detail"),
    }[kind]
    obj = _own(seed_data_e2e.alice, factory(name="Before"))
    _open(page, live_server, name, getattr(obj, f"{name.split('_')[-2]}_id"))

    def refresh_later(route):
        time.sleep(refresh_delay)
        route.continue_()

    page.route(re.compile("surface=page"), refresh_later)
    menu = page.locator("#detail-page-more-actions")
    menu.press("Enter")
    edit = page.locator("#detail-page-actions .dropdown-menu").get_by_role(
        "link", name=re.compile("^Edit")
    )
    edit.focus()
    page.evaluate("document.querySelector('#detail-page-actions').dataset.old = '1'")
    page.keyboard.press("Enter")
    form = page.locator("#editPanel form")
    form.locator('[name="name"]').fill("After")
    form.locator('button[type="submit"].btn-primary').click()

    # The buttons are the new ones, and the panel has finished closing
    expect(page.locator("#detail-page-actions[data-old]")).to_have_count(0)
    expect(page.locator("#editPanel")).to_be_hidden()
    expect(menu).to_be_focused()
    page.wait_for_timeout(300)
    expect(menu).to_be_focused()


def _expect_share_form(page, obj):
    """Expect the side panel to show the form that shares ``obj``."""
    form = page.locator("#editPanel #share-object-form")
    expect(form).to_be_visible()
    expect(form).to_have_attribute("action", object_share_url(obj))


def test_share_a_gift_from_its_page(page: Page, live_server, seed_data_e2e, gift):
    alice, bob = seed_data_e2e.alice, seed_data_e2e.bob
    alice.profile.friends.add(bob.profile)
    _open(page, live_server, "gift_detail", gift.gift_id)
    click_menu_action(page, "Share")
    _expect_share_form(page, gift)

    panel = page.locator("#editPanel")
    panel.get_by_label("bob").check()
    panel.get_by_label("Can edit").check()
    panel.get_by_role("button", name="Share").click()

    expect(page.locator(".toast").filter(has_text="Shared with bob.")).to_be_visible()
    expect(panel).to_be_hidden()
    assert PermissionService.get_permission(gift, bob) == PermissionLevel.EDITOR


@pytest.mark.parametrize(
    ("factory", "id_field", "list_name"),
    [
        (GiftFactory, "gift_id", "gifts"),
        (EventFactory, "event_id", "events"),
        (PersonFactory, "person_id", "persons"),
        (PersonGroupFactory, "group_id", "person_groups"),
        (None, "relation_id", "relation_advanced_list"),
    ],
)
def test_share_of_a_list_row_opens_the_form_of_its_object(
    page: Page, live_server, seed_data_e2e, factory, id_field, list_name
):
    if factory is None:
        obj = make_plan(seed_data_e2e, gift_name="Row gift", status="planned")
    else:
        obj = _own(seed_data_e2e.alice, factory())
    object_id = str(getattr(obj, id_field))
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse(f'gift_manager:{list_name}')}")
    row = page.locator(".gridjs-tr", has=page.locator(f'[data-entity-id="{object_id}"]'))
    row.locator(".grid-action-menu-toggle").click()
    row.locator('[data-action="share"]').click()
    _expect_share_form(page, obj)


def test_plan_given_from_its_page_updates_it_and_asks_for_a_reaction(
    page: Page, live_server, seed_data_e2e
):
    plan = make_plan(seed_data_e2e, gift_name="Page gift", status="planned", due_in_days=1)
    _open(page, live_server, "relation_detail", plan.relation_id)
    page.evaluate("window.notReloaded = true")
    page.locator('[data-action="quick-given"]').click()

    panel = page.locator("#editPanel")
    expect(panel.locator("#relation-reaction-form")).to_be_visible()
    expect(page.locator(".detail-page-shell .gift-plan-status-badge")).to_have_text("Given")
    expect(page.locator('[data-action="quick-given"]')).to_have_count(0)

    panel.locator("#editPanelUndo").get_by_role("button", name="Undo").click()
    expect(page.locator('[data-action="quick-given"]')).to_be_visible()
    plan.refresh_from_db()
    assert plan.status == RelationStatus.PLANNED
    assert page.evaluate("window.notReloaded")


@pytest.fixture
def plan_panel(page: Page, live_server, seed_data_e2e):
    """The side panel of a plan due soon, opened from the page of its gift."""
    plan = make_plan(seed_data_e2e, gift_name="Panel gift", status="planned", due_in_days=1)
    _open(page, live_server, "gift_detail", plan.gift.gift_id)
    page.locator('.relation-item [data-action="detail"]').click()
    return plan, page.locator("#detailPanel")


def test_share_from_the_side_panel_replaces_it_until_the_form_closes(page: Page, plan_panel):
    plan, details = plan_panel
    details.locator('[data-action="share"]').click()
    _expect_share_form(page, plan)
    expect(details).to_be_hidden()

    page.locator("#editPanel").get_by_role("button", name="Cancel").click()
    expect(details).to_be_visible()


def test_plan_given_from_its_panel_asks_for_a_reaction_then_shows_it(
    page: Page, plan_panel, seed_data_e2e
):
    plan, details = plan_panel
    details.locator('[data-action="quick-given"]').click()

    # The form is not hidden below the details, which come back up to date after it
    form = page.locator("#editPanel #relation-reaction-form")
    expect(form).to_be_visible()
    expect(details).to_be_hidden()
    pick_stars(page, 4)
    form.locator('button[type="submit"].btn-primary').click()

    expect(details.locator(".gift-plan-status-badge")).to_have_text("Given")
    expect(page.locator("#editPanel")).to_be_hidden()
    plan.refresh_from_db()
    assert plan.status == RelationStatus.GIVEN
    assert plan.reaction_rating == 4


def test_plan_purchased_from_its_panel_can_be_undone(page: Page, plan_panel):
    _plan, details = plan_panel
    details.locator('[data-action="quick-purchased"]').click()
    expect(details.locator(".gift-plan-status-badge")).to_have_text("To give")

    page.locator(".toast", has_text="purchased").get_by_role("button", name="Undo").click()
    expect(details.locator(".gift-plan-status-badge")).to_have_text("To prepare")
    expect(details).to_be_visible()


def test_thank_you_status_changes_from_the_received_gift_panel(
    page: Page, live_server, seed_data_e2e
):
    gift = ReceivedGiftFactory(recipient_user=seed_data_e2e.alice, title="Warm socks")
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:received_gift_list')}")
    card = page.locator(".received-gift-item", has_text="Warm socks")
    card.get_by_role("link", name="Details").click()
    details = page.locator("#detailPanel")
    details.get_by_role("button", name="Thank-you pending").click()

    expect(details.get_by_text("Thank-you status")).to_have_count(0)
    expect(details).to_contain_text("Warm socks")
    expect(card.locator("form button")).to_have_count(0)
    assert ReceivedGift.objects.get(pk=gift.pk).thank_you_sent

    # After a wrong click, the form brings the reminder back
    details.get_by_role("button", name="Edit").click()
    form = page.locator("#editPanel")
    form.get_by_label("Thank-you to send").check()
    form.locator('button[type="submit"].btn-primary').click()
    expect(card.locator("form button")).to_contain_text("Thank-you pending")


def test_new_gift_from_a_tag_page_is_listed_on_it(page: Page, live_server, seed_data_e2e):
    tag = _own(seed_data_e2e.alice, GiftTagFactory(name="Games", is_public=False))
    url = _open(page, live_server, "gift_tag_detail", tag.tag_id)
    page.locator("#detail-page-actions").get_by_role("link", name="New gift with this tag").click()
    page.locator('#editPanel [name="name"]').fill("Chess set")
    page.locator("#editPanel").get_by_role("button", name="Save and create gift plan").click()

    # The page is refreshed behind the second form, which stays open
    expect(page.locator("#gifts-grid tbody")).to_contain_text("Chess set")
    expect(page.locator("#editPanel form.relation-form")).to_be_visible()
    page.locator("#editPanel .btn-close").click()
    expect(page.locator("#editPanel")).to_be_hidden()
    assert page.url == url


@pytest.mark.parametrize("surface", ["page", "panel"])
@pytest.mark.parametrize("kind", ["gift", "person", "group", "event", "plan", "tag", "received"])
def test_actions_fit_a_phone_in_french(page: Page, live_server, seed_data_e2e, kind, surface):
    alice = seed_data_e2e.alice
    if kind == "plan":
        obj = make_plan(seed_data_e2e, gift_name="Phone gift", status="planned", due_in_days=1)
    elif kind == "received":
        obj = ReceivedGiftFactory(recipient_user=alice)
    else:
        factories = {
            "gift": GiftFactory,
            "person": PersonFactory,
            "group": PersonGroupFactory,
            "event": EventFactory,
            "tag": GiftTagFactory,
        }
        obj = _own(alice, factories[kind]())
    page.set_viewport_size({"width": 375, "height": 800})
    login_as(page, live_server.url, "alice")
    with translation.override("fr"):
        detail_url = obj.get_absolute_url()
    if surface == "page":
        open_page(page, f"{live_server.url}{detail_url}")
        actions = page.locator("#detail-page-actions .btn, .detail-page-shell form .btn")
    else:
        with translation.override("fr"):
            open_page(page, f"{live_server.url}{reverse('gift_manager:home')}")
        page.evaluate(
            """url => {
                const button = document.createElement('button');
                button.dataset.action = 'detail';
                button.dataset.detailUrl = url;
                document.querySelector('main').append(button);
                button.click();
            }""",
            detail_url,
        )
        actions = page.locator("#detailContent .detail-actions .btn, #detailContent form .btn")
    expect(actions.first).to_be_visible()

    edges = actions.evaluate_all(
        "els => els.map(el => [el.getBoundingClientRect().left, el.getBoundingClientRect().right])"
    )
    assert min(left for left, _right in edges) >= 0
    assert max(right for _left, right in edges) <= 375
