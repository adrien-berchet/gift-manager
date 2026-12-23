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
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.e2e.test_received_gift_e2e import login_as
from gift_manager.tests.e2e.test_received_gift_e2e import open_page
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonGroupFactory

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


def _rename(page, new_name):
    page.locator("#detail-page-actions").get_by_role("link", name=re.compile("^Edit")).click()
    form = page.locator("#editPanel form")
    form.locator('[name="name"]').fill(new_name)
    form.locator('button[type="submit"].btn-primary').click()


def test_editing_from_a_gift_page_stays_on_the_page(page: Page, live_server, gift):
    url = _open(page, live_server, "gift_detail", gift.gift_id)
    _rename(page, "Travel chess set")

    expect(page.locator(".detail-page-shell h4")).to_contain_text("Travel chess set")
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
    _rename(page, "Renamed")

    expect(page.locator("main p", has_text="Name:").first).to_contain_text("Renamed")
    expect(page.locator("#editPanel")).to_be_hidden()
    assert page.url == url
    model = PersonGroup if kind == "group" else GiftTag
    assert model.objects.get(pk=obj.pk).name == "Renamed"


def test_deleting_from_a_gift_page_confirms_then_opens_the_list(page: Page, live_server, gift):
    url = _open(page, live_server, "gift_detail", gift.gift_id)
    delete = page.locator("#detail-page-actions").get_by_role("link", name="Delete gift")
    dialog = page.locator("#confirmModal")

    delete.click()
    expect(dialog).to_contain_text("Chess set")
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()
    assert page.url == url
    assert Gift.objects.filter(pk=gift.pk).exists()

    delete.click()
    dialog.locator("#confirmAction").click()
    page.wait_for_url(f"**{reverse('gift_manager:gifts')}")
    expect(page.get_by_text("successfully deleted").first).to_be_visible()
    assert not Gift.objects.filter(pk=gift.pk).exists()


def test_deleting_from_the_edit_panel_of_a_page_also_leaves_it(page: Page, live_server, gift):
    _open(page, live_server, "gift_detail", gift.gift_id)
    page.locator("#detail-page-actions").get_by_role("link", name="Edit gift").click()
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
    # The pages of a group and of a tag reload instead of refreshing in place
    [("gift", 0), ("gift", 1), ("group", 0), ("tag", 0)],
)
def test_saving_from_a_detail_page_gives_the_focus_back_to_edit(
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
    edit = page.locator("#detail-page-actions").get_by_role("link", name=re.compile("^Edit"))
    edit.focus()
    page.evaluate("document.querySelector('#detail-page-actions').dataset.old = '1'")
    page.keyboard.press("Enter")
    form = page.locator("#editPanel form")
    form.locator('[name="name"]').fill("After")
    form.locator('button[type="submit"].btn-primary').click()

    # The buttons are the new ones, and the panel has finished closing
    expect(page.locator("#detail-page-actions[data-old]")).to_have_count(0)
    expect(page.locator("#editPanel")).to_be_hidden()
    expect(edit).to_be_focused()
    page.wait_for_timeout(300)
    expect(edit).to_be_focused()
