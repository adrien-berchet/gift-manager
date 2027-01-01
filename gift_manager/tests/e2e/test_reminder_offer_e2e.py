"""End-to-end journey for the offer of the reminder emails."""

import re

import pytest
from playwright.sync_api import expect

from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.models import Profile
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.e2e.base_test import BaseE2ETest


class TestReminderOffer(BaseE2ETest):
    """The offer follows the save of a first birthday and leaves once answered."""

    @pytest.mark.parametrize("width", [1280, 390], ids=["desktop", "phone"])
    def test_offer_is_accepted_after_a_first_birthday(self, page, live_server, test_user, width):
        page.set_viewport_size({"width": width, "height": 844})
        self.login_as_user(page, live_server, test_user)
        page.goto(f"{live_server.url}/en/")
        offer = page.get_by_role("group", name="Get reminders by email?")
        expect(offer).to_have_count(0)

        page.locator("#getting-started a[href$='/persons/create/']").first.click()
        panel = page.locator("#editPanel")
        panel.locator("[name=first_name]").fill("Julie")
        panel.locator("[name=birthday_day]").select_option("20")
        panel.locator("[name=birthday_month]").select_option("1")
        panel.locator("button[type=submit]").click()
        expect(offer).to_be_visible()

        # The user can go elsewhere without answering
        navigation = page.locator(".navbar-toggler, #navbarAccountDropdown, .bottom-nav-item")
        for control in navigation.filter(visible=True).all():
            control.click(trial=True)

        # Another save must not take the focus away from the answer
        no_button = offer.get_by_role("button", name="No thanks")
        no_button.focus()
        page.evaluate("document.dispatchEvent(new CustomEvent('list:update'))")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(300)
        expect(no_button).to_be_focused()

        # It must not cover a form opened before answering
        page.locator("#getting-started a[href$='/gifts/create/']").first.click()
        expect(panel).to_have_class(re.compile(r"\bshow\b"))
        expect(offer).to_be_hidden()
        panel.locator("[data-bs-dismiss=offcanvas]").first.click()
        expect(offer).to_be_visible()
        # The closed panel gives the focus back a little later, which must not happen after the answer
        expect(page.locator("#getting-started a[href$='/gifts/create/']").first).to_be_focused()

        offer.get_by_role("button", name="Yes, turn on").click()
        confirmation = page.locator("#reminder-offer .toast")
        expect(confirmation).to_contain_text("Reminders are on, every Monday.")
        expect(confirmation.get_by_role("link", name="Adjust")).to_be_focused()
        test_user.profile.refresh_from_db()
        assert test_user.profile.digest_frequency == Profile.DIGEST_WEEKLY

        # Nor must its confirmation
        page.locator("#getting-started a[href$='/gifts/create/']").first.click()
        expect(panel).to_have_class(re.compile(r"\bshow\b"))
        expect(confirmation).to_be_hidden()
        panel.locator("[data-bs-dismiss=offcanvas]").first.click()

        confirmation.get_by_role("link", name="Adjust").click()
        expect(page.locator("#reminder-preferences-form [name=digest_frequency]")).to_have_value(
            "weekly"
        )
        expect(offer).to_have_count(0)

    @pytest.mark.parametrize("width", [1280, 390], ids=["desktop", "phone"])
    def test_end_of_the_page_stays_usable(self, page, live_server, test_user, width):
        Profile.objects.filter(user=test_user).update(reminder_offer_open=True)
        for number in range(30):
            gift = Gift.objects.create(name=f"Gift {number}")
            create_or_update_permission(test_user, gift, permission_level=PermissionLevel.OWNER)
        page.set_viewport_size({"width": width, "height": 844})
        self.login_as_user(page, live_server, test_user)
        offer = page.get_by_role("group", name="Get reminders by email?")

        page.goto(f"{live_server.url}/en/gifts/")
        expect(offer).to_be_in_viewport(ratio=1)
        page.locator(".gridjs-pages button").last.click(trial=True)

        page.goto(f"{live_server.url}/en/persons/create/")
        expect(offer).to_be_in_viewport(ratio=1)
        page.locator("#main-content button[type=submit]").last.click(trial=True)

        page.emulate_media(media="print")
        expect(offer).to_be_hidden()
