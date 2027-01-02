"""End-to-end browser test of a public gift list, from its creation to a confirmed reservation."""

import os
import re
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.urls import reverse
from playwright.sync_api import Browser
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.public_lists.models import PublicListItem
from gift_manager.public_lists.models import PublicListReservation
from gift_manager.tests.e2e.test_secret_santa_e2e import login_as
from gift_manager.tests.e2e.test_secret_santa_e2e import open_page
from gift_manager.tests.factories import PublicListReservationFactory
from gift_manager.tests.factories import WishFactory

# Set to a directory to keep screenshots of the pages for a visual check
SCREENSHOT_DIR = os.environ.get("PUBLIC_LISTS_SCREENSHOTS")


def check_layout(page: Page, name: str) -> None:
    """Check that nothing overflows sideways, and keep a screenshot if asked."""
    if SCREENSHOT_DIR:
        page.screenshot(path=str(Path(SCREENSHOT_DIR) / f"{name}.png"), full_page=True)
    assert page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )


def add_gift(page: Page, title: str, *, contributions: bool = False, **fields: str) -> None:
    page.get_by_role("link", name="Add a gift").first.click()
    page.fill('input[name="title"]', title)
    for name, value in fields.items():
        page.fill(f'[name="{name}"]', value)
    page.get_by_label("Guests can contribute an amount").set_checked(contributions)
    check_layout(page, "gift-form")
    page.get_by_role("button", name="Add to the list").click()
    expect(page.get_by_role("heading", name=title)).to_be_visible()


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
def test_create_share_reserve_and_confirm(
    browser: Browser, browser_context_args, live_server, seed_data_e2e
):
    organizer_context = browser.new_context(**browser_context_args)
    phone_context = browser.new_context(
        **{**browser_context_args, "viewport": {"width": 360, "height": 780}}
    )
    try:
        # The organizer creates a list with two gifts, then opens it
        page = organizer_context.new_page()
        login_as(page, live_server.url, "alice")
        open_page(page, f"{live_server.url}{reverse('gift_manager:home')}")
        page.locator("#navbarMoreDropdown").click()
        page.get_by_role("link", name="Public lists").click()
        page.get_by_role("link", name="New list").first.click()
        page.fill('input[name="title"]', "Baby Zoe")
        page.fill('textarea[name="welcome_text"]', "Thank you for thinking of us!")
        page.fill('textarea[name="delivery_address"]', "1 Main Street")
        check_layout(page, "list-form")
        page.get_by_role("button", name="Create").click()
        add_gift(page, "Bodysuits", quantity="5", description="Any brand, any colour")
        add_gift(page, "Pram", url="https://shop.example/pram", price="450")
        page.get_by_role("button", name="Open the list").click()
        shared_url = page.get_by_label("Link of the list").input_value()

        # A guest without an account reserves two bodysuits on their phone
        guest = phone_context.new_page()
        guest.goto(shared_url, wait_until="domcontentloaded")
        check_layout(guest, "shared-list")
        guest.get_by_role("link", name=re.compile("I take care of it.*Bodysuits")).click()
        guest.get_by_role("button", name="Increase the quantity").click()
        expect(guest.locator('input[name="quantity"]')).to_have_value("2")
        guest.fill('input[name="name"]', "Grandma Jeanne")
        guest.fill('input[name="email"]', "jeanne@example.com")
        guest.fill('textarea[name="message"]', "So happy for you!")
        check_layout(guest, "reserve")
        guest.get_by_role("button", name="Reserve").click()
        expect(guest.get_by_text("One last step")).to_be_visible()
        expect(guest.get_by_text("3 left out of 5")).to_be_visible()
        check_layout(guest, "check-email")

        # The link of the email opens their page, where they confirm
        [link] = re.findall(r"http\S+/public-lists/g/\S+", mail.outbox[0].body)
        guest.goto(link, wait_until="domcontentloaded")
        check_layout(guest, "confirm")
        guest.get_by_role("button", name="Yes, I confirm").click()
        expect(guest.get_by_text("1 Main Street")).to_be_visible()

        # The field is as high as the buttons around it, and stops at the quantity of the gift
        quantity = guest.locator('input[name="quantity"]')
        change = guest.get_by_role("button", name="Change", exact=True)
        bought = guest.get_by_role("button", name="I bought it")
        phone = guest.viewport_size
        for size in ({"width": 1280, "height": 800}, phone):
            guest.set_viewport_size(size)
            heights = {
                round(element.bounding_box()["height"]) for element in (quantity, change, bought)
            }
            assert len(heights) == 1, (size, heights)
        for _ in range(5):
            guest.get_by_role("button", name="Increase the quantity").click()
        expect(quantity).to_have_value("5")
        guest.get_by_role("button", name="Decrease the quantity").click()
        change.click()
        expect(guest.get_by_text("You offer 4")).to_be_visible()

        # The second gift needs no email any more
        guest.get_by_role("link", name="Back to the list").click()
        guest.get_by_role("link", name=re.compile("I take care of it.*Pram")).click()
        expect(guest.get_by_text("You reserve as Grandma Jeanne.")).to_be_visible()
        guest.get_by_role("button", name="Reserve").click()
        guest.get_by_role("button", name="I bought it").last.click()
        expect(guest.get_by_text("You bought it. Thank you!")).to_be_visible()
        check_layout(guest, "guest-page")
        assert len(mail.outbox) == 1

        # The organizer follows what is reserved
        page.reload(wait_until="domcontentloaded")
        expect(page.get_by_text("4 reserved out of 5")).to_be_visible()
        expect(page.get_by_text("Grandma Jeanne", exact=True)).to_have_count(2)
        check_layout(page, "organizer")
        page.set_viewport_size({"width": 360, "height": 780})
        check_layout(page, "organizer-phone")

        # Removing a gift asks first, then tells its guest
        page.get_by_role("button", name="Remove").last.click()
        page.get_by_role("dialog").get_by_role("button", name="Remove the gift").click()
        expect(page.get_by_text("Removed from the list", exact=True)).to_be_visible()
        assert len(mail.outbox) == 2
    finally:
        organizer_context.close()
        phone_context.close()


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
def test_contribute_by_bank_transfer(
    browser: Browser, browser_context_args, live_server, seed_data_e2e
):
    organizer_context = browser.new_context(**browser_context_args)
    phone_context = browser.new_context(
        **{
            **browser_context_args,
            "viewport": {"width": 360, "height": 780},
            "permissions": ["clipboard-read", "clipboard-write"],
        }
    )
    try:
        page = organizer_context.new_page()
        login_as(page, live_server.url, "alice")
        open_page(page, f"{live_server.url}{reverse('gift_manager:public_list_create')}")
        page.fill('input[name="title"]', "Baby Zoe")
        page.fill('input[name="iban"]', "GB82 WEST 1234 5698 7654 32")
        page.fill('input[name="account_holder"]', "Alice Martin")
        page.fill('input[name="payment_url"]', "https://pay.example.com/alice")
        check_layout(page, "contribution-list-form")
        page.get_by_role("button", name="Create").click()
        add_gift(page, "Pram", price="450", contributions=True)
        add_gift(page, "Honeymoon", contributions=True)
        page.get_by_role("button", name="Open the list").click()
        shared_url = page.get_by_label("Link of the list").input_value()

        # A guest promises an amount and confirms from the email
        guest = phone_context.new_page()
        guest.goto(shared_url, wait_until="domcontentloaded")
        check_layout(guest, "contribution-shared-list")
        guest.get_by_role("link", name=re.compile("Contribute.*Pram")).click()
        guest.fill('input[name="amount"]', "50")
        guest.fill('input[name="name"]', "Grandma Jeanne")
        guest.fill('input[name="email"]', "jeanne@example.com")
        check_layout(guest, "contribute")
        guest.get_by_role("button", name="Contribute").click()
        expect(guest.get_by_text("One last step")).to_be_visible()
        [link] = re.findall(r"http\S+/public-lists/g/\S+", mail.outbox[0].body)
        guest.goto(link, wait_until="domcontentloaded")
        guest.get_by_role("button", name="Yes, I confirm").click()

        # The page shows the groups of the IBAN, and copies it without the spaces
        iban = guest.get_by_text("GB82 WEST 1234 5698 7654 32")
        expect(iban).to_be_visible()
        guest.wait_for_load_state()
        guest.get_by_role("button", name="Copy").first.click()
        expect(guest.get_by_role("button", name="Copied")).to_be_visible()
        assert guest.evaluate("navigator.clipboard.readText()") == "GB82WEST12345698765432"
        check_layout(guest, "contribution-guest-page")
        reference = PublicListReservation.objects.get().reference
        expect(guest.get_by_text(reference, exact=True)).to_be_visible()
        guest.get_by_role("button", name="I sent the money").click()
        expect(guest.get_by_text("You sent the money. Thank you!")).to_be_visible()
        expect(iban).to_have_count(0)

        # The organizer finds the reference and says that the money arrived
        page.reload(wait_until="domcontentloaded")
        expect(page.get_by_text(reference)).to_be_visible()
        page.get_by_role("button", name="Cancel the contribution").click()
        page.get_by_role("dialog").get_by_role("button", name="Cancel", exact=True).click()
        expect(page.get_by_role("dialog")).to_have_count(0)
        check_layout(page, "contribution-organizer")
        page.set_viewport_size({"width": 360, "height": 780})
        check_layout(page, "contribution-organizer-phone")
        page.get_by_role("button", name="I received it").click()
        expect(page.get_by_text("€50.00 promised, of which €50.00 received")).to_be_visible()
        guest.reload(wait_until="domcontentloaded")
        expect(guest.get_by_text("The organizer received it. Thank you!")).to_be_visible()
    finally:
        organizer_context.close()
        phone_context.close()


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
def test_two_organizers_fill_a_list_and_receive_a_gift(
    browser: Browser, browser_context_args, live_server, seed_data_e2e
):
    alice, bob = (User.objects.get(username=name) for name in ("alice", "bob"))
    alice.profile.friends.add(bob.profile)
    WishFactory(wisher=bob, title="Baby sling", notes="Organic cotton", url="https://shop.example")
    alice_context = browser.new_context(**browser_context_args)
    bob_context = browser.new_context(
        **{**browser_context_args, "viewport": {"width": 360, "height": 780}}
    )
    try:
        # Alice creates a list that Bob manages too
        page = alice_context.new_page()
        login_as(page, live_server.url, "alice")
        open_page(page, f"{live_server.url}{reverse('gift_manager:public_list_create')}")
        page.fill('input[name="title"]', "Baby Zoe")
        page.select_option('select[name="co_organizer"]', value=str(bob.pk))
        check_layout(page, "shared-list-form")
        page.get_by_role("button", name="Create").click()
        page.get_by_role("button", name="Open the list").click()
        check_layout(page, "two-organizers")

        # Bob copies one of his wishes to it, on his phone
        phone = bob_context.new_page()
        login_as(phone, live_server.url, "bob")
        open_page(phone, f"{live_server.url}{reverse('gift_manager:wishlist_list')}")
        check_layout(phone, "wishlist")
        card = phone.locator(".wish-card").filter(has_text="Baby sling")
        card.get_by_role("link", name="Copy to a public list").click()
        expect(phone.locator('input[name="title"]')).to_have_value("Baby sling")
        check_layout(phone, "copied-wish")
        phone.get_by_role("button", name="Add to the list").click()
        expect(phone.get_by_role("heading", name="Baby sling")).to_be_visible()

        # Once the gift arrived, Bob finds it in his received gifts and thanks for it
        PublicListReservationFactory(
            item=PublicListItem.objects.get(), guest__name="Grandma Jeanne", message="Welcome!"
        )
        phone.reload(wait_until="domcontentloaded")
        phone.get_by_role("button", name="I received it").click()
        expect(phone.get_by_text("received, thank-you to send")).to_be_visible()
        check_layout(phone, "received-phone")
        open_page(phone, f"{live_server.url}{reverse('gift_manager:received_gift_list')}")
        gift = phone.locator(".received-gift-item").filter(has_text="Grandma Jeanne")
        check_layout(phone, "received-gifts")
        gift.get_by_role("button", name="Thank-you pending").click()
        expect(gift.get_by_role("button", name="Thank-you pending")).to_have_count(0)

        # Alice sees it on the list
        page.reload(wait_until="domcontentloaded")
        expect(page.get_by_text("received, thank-you sent")).to_be_visible()
        expect(page.get_by_role("button", name="Not received yet")).to_have_count(0)
        check_layout(page, "thanked")
    finally:
        alice_context.close()
        bob_context.close()


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
def test_guest_with_an_account_plans_what_they_offer(
    browser: Browser, browser_context_args, live_server, seed_data_e2e
):
    reservation = PublicListReservationFactory(item__title="Bodysuits")
    context = browser.new_context(
        **{**browser_context_args, "viewport": {"width": 360, "height": 780}}
    )
    try:
        page = context.new_page()
        login_as(page, live_server.url, "alice")
        guest_page = reverse("gift_manager:public_list_guest", args=[reservation.guest.token])
        page.goto(f"{live_server.url}{guest_page}", wait_until="domcontentloaded")
        check_layout(page, "guest-with-account")
        page.get_by_role("link", name="Add to my gift plans").click()
        expect(page.get_by_role("combobox", name="Which gift?")).to_have_value("Bodysuits")
        check_layout(page, "filled-plan")
    finally:
        context.close()
