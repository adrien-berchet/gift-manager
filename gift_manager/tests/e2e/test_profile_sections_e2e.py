"""Browser tests for the profile menu: next to a section on a computer, alone on a phone."""

import pytest
from django.urls import reverse
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import Profile
from gift_manager.models import ReceivedGift
from gift_manager.models import User
from gift_manager.tests.e2e.test_plan_coordination import login_as
from gift_manager.tests.e2e.test_plan_coordination import open_page
from gift_manager.tests.suggestions.conftest import FakeAIClient

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.frontend,
    pytest.mark.e2e,
]


def test_a_computer_shows_the_menu_next_to_the_section(page: Page, live_server, seed_data_e2e):
    page.set_viewport_size({"width": 1280, "height": 800})
    login_as(page, live_server.url, "alice")
    open_page(page, live_server.url + reverse("gift_manager:profile_detail"))
    menu = page.get_by_role("navigation", name="Profile sections")

    expect(page.locator("#profile-preferences-form")).to_be_visible()
    menu.get_by_role("link", name="Reminders").click()

    expect(page.locator("#reminder-preferences-form")).to_be_visible()
    expect(menu).to_be_visible()


@pytest.mark.mobile
def test_a_phone_shows_the_menu_then_one_section(page: Page, live_server, seed_data_e2e):
    page.set_viewport_size({"width": 390, "height": 844})
    login_as(page, live_server.url, "alice")
    open_page(page, live_server.url + reverse("gift_manager:profile_detail"))
    menu = page.get_by_role("navigation", name="Profile sections")

    expect(page.locator("#profile-preferences-form")).to_be_hidden()
    menu.get_by_role("link", name="My tastes").click()

    expect(page.locator("#profile-preferences-form")).to_be_visible()
    expect(menu).to_be_hidden()
    page.locator("main").get_by_role("link", name="My profile").click()

    expect(menu).to_be_visible()


@pytest.mark.mobile
def test_the_list_display_choices_stay_in_their_card_on_a_narrow_phone(
    page: Page, live_server, seed_data_e2e
):
    page.set_viewport_size({"width": 320, "height": 640})
    login_as(page, live_server.url, "alice")
    open_page(page, live_server.url + reverse("gift_manager:profile_preferences"))

    overflow = page.locator(".view-preference-grid").evaluate(
        "el => el.scrollWidth - el.clientWidth"
    )

    assert overflow <= 0


def test_saving_an_old_page_keeps_and_shows_the_newer_changes(
    page: Page, live_server, seed_data_e2e
):
    login_as(page, live_server.url, "alice")
    open_page(page, live_server.url + reverse("gift_manager:profile_tastes"))
    sizes = page.locator("[name=preferences_notes]")
    save_button = page.locator("#profile-preferences-form button[type=submit]")
    alice = Profile.objects.filter(user__username="alice")
    for text in ("Shoe size 38", "Shoe size 39"):
        sizes.fill(text)
        with page.expect_response("**/profile/update-preferences/"):
            save_button.click()
        expect(save_button).to_be_enabled()
    assert alice.get().preferences_notes == "Shoe size 39"

    alice.update(avoid_notes="Peanut allergy")
    for text in ("Shoe size 40", "Shoe size 41"):
        sizes.fill(text)
        with page.expect_response("**/profile/update-preferences/"):
            save_button.click()
        expect(page.locator("[name=avoid_notes]")).to_have_value("Peanut allergy")
        expect(save_button).to_be_enabled()
    saved = alice.get()
    assert (saved.preferences_notes, saved.avoid_notes) == ("Shoe size 41", "Peanut allergy")

    alice.update(preferences_notes="Shoe size 36")
    sizes.fill("Shoe size 42")
    save_button.click()
    expect(page.locator(".toast", has_text="“Sizes” has also changed")).to_be_visible()
    expect(sizes).to_have_value("Shoe size 42")
    assert alice.get().preferences_notes == "Shoe size 36"


@pytest.mark.mobile
@pytest.mark.parametrize("width", [1280, 360], ids=["computer", "phone"])
def test_a_draft_of_tastes_is_written_then_shared(
    page: Page, live_server, seed_data_e2e, monkeypatch, width
):
    alice = User.objects.get(username="alice")
    ReceivedGift.objects.create(recipient_user=alice, title="Blacksad", reaction_rating=5)
    line = {"field": "likes_notes", "text": "Comics", "replaces": "", "gifts": [1]}
    ai_client = FakeAIClient(canned_responses=[{"lines": [line]}])
    monkeypatch.setattr("gift_manager.views.profile.get_ai_client", lambda: ai_client)
    page.set_viewport_size({"width": width, "height": 800})
    login_as(page, live_server.url, "alice")
    open_page(page, live_server.url + reverse("gift_manager:profile_tastes"))
    draft = page.locator("#tastes-draft")
    avoid = page.locator("[name=avoid_notes]")
    avoid.fill("Peanuts")

    draft.get_by_role("button", name="Write a draft").click()
    expect(draft.get_by_role("heading", name="Your draft")).to_be_focused()

    # Nothing is ticked, because the line comes from one giver: the draft and its edits stay
    text = draft.get_by_role("textbox", name="What I like")
    text.fill("Comics by Guarnido")
    share_button = draft.get_by_role("button", name="Share the ticked lines")
    share_button.click()
    expect(page.locator(".toast", has_text="Tick at least one line")).to_be_visible()
    expect(text).to_have_value("Comics by Guarnido")

    # An edit made after a save from this page is not a change made elsewhere
    with page.expect_response("**/profile/update-preferences/"):
        page.get_by_role("button", name="Save Preferences").click()
    avoid.fill("Peanuts and nuts")
    draft.get_by_role("checkbox").check()
    share_button.click()

    expect(draft.get_by_role("status")).to_contain_text("1 line shared.")
    expect(draft.get_by_role("status")).to_be_focused()
    expect(page.locator("[name=likes_notes]")).to_have_value("Comics by Guarnido")
    expect(avoid).to_have_value("Peanuts and nuts")
    profile = Profile.objects.get(user=alice)
    assert (profile.likes_notes, profile.avoid_notes) == (
        "Comics by Guarnido",
        "Peanuts and nuts",
    )
    assert profile.tastes_draft is None
