"""Browser tests for the link and price of gifts and gift plans."""

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import ReceivedGiftFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import WishFactory


def login(page: Page, base_url: str):
    """Log in as Alice, waiting for the redirect rather than for an idle network."""
    page.goto(f"{base_url}/accounts/login/", wait_until="domcontentloaded")
    page.fill('input[name="login"]', "alice")
    page.fill('input[name="password"]', "alice_password")
    page.click('button[type="submit"]')
    page.wait_for_url(lambda url: "/accounts/login/" not in url, timeout=30_000)


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
class TestGiftDetailsWorkflow:
    def test_plan_card_shows_link_and_price(self, page: Page, live_server, seed_data_e2e):
        relation = RelationFactory(
            person=seed_data_e2e.persons["dad"],
            gift=GiftFactory(
                name="Priced Gift",
                shared_with=[seed_data_e2e.alice],
                price=Decimal(42),
                url="https://shop.example/gift",
            ),
            event=seed_data_e2e.events["christmas"],
            status=RelationStatus.PLANNED,
            gift_date=timezone.localdate() + timedelta(days=1),
            comment="",
        )
        create_or_update_permission(
            seed_data_e2e.alice, relation, permission_level=PermissionLevel.OWNER
        )
        login(page, live_server.url)
        page.goto(f"{live_server.url}/", wait_until="domcontentloaded")

        card = page.locator(".gift-plan-card", has_text="Priced Gift").first
        expect(card.locator(".link-price-display__price")).to_contain_text("42")
        link = card.locator(".link-price-display__link")
        expect(link).to_have_attribute("href", "https://shop.example/gift")
        expect(link).to_have_attribute("rel", "noopener noreferrer nofollow")

    def test_gift_form_section_is_collapsed_and_saves_values(
        self, page: Page, live_server, seed_data_e2e
    ):
        login(page, live_server.url)
        page.goto(f"{live_server.url}/gifts/create/", wait_until="domcontentloaded")

        section = page.locator("details", has_text="Link and price")
        expect(section).not_to_have_attribute("open", "")
        expect(page.locator("input[name='url']")).not_to_be_visible()

        section.locator("summary").click()
        page.fill("input[name='name']", "Form Gift")
        page.fill("input[name='url']", "https://shop.example/form")
        page.fill("input[name='price']", "19.90")
        page.locator("form button[type='submit']:visible").first.click()
        # /gifts/create/ redirects to /en/gifts/create/: match both, or this passes before saving
        expect(page).not_to_have_url(re.compile(r"/gifts/create/$"))

        gift = Gift.objects.get(name="Form Gift")
        assert gift.url == "https://shop.example/form"
        assert gift.price == Decimal("19.90")

    def test_delayed_auto_focus_keeps_the_field_the_user_is_typing_in(
        self, page: Page, live_server, seed_data_e2e
    ):
        login(page, live_server.url)
        # Freeze timers so the form's delayed first-field focus fires only when told to
        page.clock.install()
        page.goto(f"{live_server.url}/gifts/create/", wait_until="domcontentloaded")

        page.locator("details", has_text="Link and price").locator("summary").click()
        price = page.locator("input[name='price']")
        price.focus()
        page.clock.run_for(1000)

        expect(price).to_be_focused()
        page.keyboard.type("19.90")
        expect(price).to_have_value("19.90")
        expect(page.locator("input[name='name']")).to_have_value("")

    @pytest.mark.parametrize("surface", ["page", "panel"])
    def test_new_plan_button_adds_a_plan_to_the_gift(
        self, page: Page, live_server, seed_data_e2e, surface
    ):
        gift = GiftFactory(name="Unplanned Gift")
        create_or_update_permission(
            seed_data_e2e.alice, gift, permission_level=PermissionLevel.OWNER
        )
        sister = seed_data_e2e.persons["sister"]
        login(page, live_server.url)
        if surface == "page":
            url = reverse("gift_manager:gift_detail", kwargs={"pk": gift.gift_id})
            page.goto(f"{live_server.url}{url}", wait_until="domcontentloaded")
            details = page.locator(".detail-page-shell")
        else:
            url = reverse("gift_manager:gifts")
            page.goto(f"{live_server.url}{url}", wait_until="domcontentloaded")
            row = page.locator(".gridjs-tr", has_text="Unplanned Gift")
            row.locator('[data-action="detail"]').first.click()
            details = page.locator("#detailContent")
        expect(details.get_by_text("No gift plans yet.")).to_be_visible()

        # The last one is in the section: the page has one in its header too
        details.get_by_role("link", name="New gift plan").last.click()
        form = page.locator("#editPanel form.relation-form")
        form.locator('[name="recipient"]').select_option(f"person:{sister.person_id}")
        form.get_by_role("button", name="Save").click()

        # The details show the new plan without a reload
        expect(details.locator(".relation-item")).to_contain_text(str(sister))
        expect(details.get_by_text("No gift plans yet.")).to_have_count(0)
        assert Relation.objects.get(gift=gift).person == sister


CONTRAST_JS = """
() => {
  const parse = (value) => value.match(/[\\d.]+/g).slice(0, 3).map(Number);
  const channel = (c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  const luminance = ([r, g, b]) => 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
  const addon = document.querySelector('.input-group-text');
  const input = document.querySelector("input[name='price']");
  const addonStyle = getComputedStyle(addon);
  const inputStyle = getComputedStyle(input);
  const [hi, lo] = [luminance(parse(addonStyle.color)), luminance(parse(addonStyle.backgroundColor))]
    .sort((a, b) => b - a);
  return {
    addonHeight: addon.getBoundingClientRect().height,
    inputHeight: input.getBoundingClientRect().height,
    contrast: (hi + 0.05) / (lo + 0.05),
    addonBackground: addonStyle.backgroundColor,
    inputBackground: inputStyle.backgroundColor,
  };
}
"""


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
class TestCurrencyAddonAppearance:
    @pytest.mark.parametrize("theme", ["light", "dark"])
    def test_currency_addon_matches_the_price_input(
        self, page: Page, live_server, seed_data_e2e, theme
    ):
        login(page, live_server.url)
        page.goto(f"{live_server.url}/gifts/create/", wait_until="domcontentloaded")
        page.locator("details", has_text="Link and price").locator("summary").click()
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        expect(page.locator(".input-group-text")).to_be_visible()

        metrics = page.evaluate(CONTRAST_JS)

        assert abs(metrics["addonHeight"] - metrics["inputHeight"]) < 0.5, metrics
        assert metrics["contrast"] >= 4.5, metrics
        if theme == "dark":
            assert metrics["addonBackground"] != "rgb(233, 236, 239)", metrics


CARD_LAYOUT_JS = """
(title) => {
  const card = [...document.querySelectorAll('.gift-plan-card')]
    .find((el) => el.textContent.includes(title));
  const squashed = [...card.children]
    .filter((child) => child.getBoundingClientRect().height > 0)
    .filter((child) => child.scrollHeight > child.clientHeight + 1)
    .map((child) => child.className);
  const note = card.querySelector('.gift-plan-note');
  return {
    clipped: card.scrollHeight > card.clientHeight + 1,
    squashed,
    noteHeight: note ? note.getBoundingClientRect().height : 0,
    noteVisible: note ? note.getBoundingClientRect().bottom <= card.getBoundingClientRect().bottom : false,
  };
}
"""


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
class TestDashboardCardWithDetails:
    @pytest.mark.parametrize("width", [1280, 390], ids=["desktop", "phone"])
    def test_card_with_link_price_tags_and_comment_is_not_squashed(
        self, page: Page, live_server, seed_data_e2e, width
    ):
        page.set_viewport_size({"width": width, "height": 900})
        alice = seed_data_e2e.alice
        tags = [GiftTagFactory(name=f"Tag {i}", shared_with=[alice]) for i in range(2)]
        relation = RelationFactory(
            person=seed_data_e2e.persons["dad"],
            gift=GiftFactory(
                name="Detailed Novel",
                shared_with=[alice],
                price=Decimal(15),
                url="https://www.linkedin.com/in/someone",
                tags=tags,
            ),
            event=seed_data_e2e.events["christmas"],
            status=RelationStatus.PLANNED,
            gift_date=timezone.localdate() + timedelta(days=1),
            comment="A comment that should stay readable on the card",
        )
        create_or_update_permission(alice, relation, permission_level=PermissionLevel.OWNER)
        login(page, live_server.url)
        page.goto(f"{live_server.url}/", wait_until="domcontentloaded")
        card = page.locator(".gift-plan-card", has_text="Detailed Novel").first
        expect(card).to_be_visible()

        layout = page.evaluate(CARD_LAYOUT_JS, "Detailed Novel")

        assert layout["clipped"] is False, layout
        assert layout["squashed"] == [], layout
        assert layout["noteHeight"] > 0 and layout["noteVisible"], layout


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
@pytest.mark.parametrize(("prefix", "expected"), [("", "€1,234.50"), ("/fr", "1 234,50 €")])
def test_gifts_list_and_gift_detail_show_the_same_price(
    page: Page, live_server, seed_data_e2e, prefix, expected
):
    gift = GiftFactory(
        name="Same Price Gift", shared_with=[seed_data_e2e.alice], price=Decimal("1234.50")
    )
    login(page, live_server.url)

    page.goto(f"{live_server.url}{prefix}/gifts/", wait_until="domcontentloaded")
    row = page.locator(".gridjs-tr", has_text="Same Price Gift")
    expect(row.locator("td[data-column-id='price']")).to_have_text(expected)

    page.goto(f"{live_server.url}{prefix}/gifts/{gift.gift_id}/", wait_until="domcontentloaded")
    expect(page.locator(".link-price-display__price")).to_contain_text(expected)


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
def test_global_search_lists_received_gifts_and_wishes(page: Page, live_server, seed_data_e2e):
    alice = seed_data_e2e.alice
    received = ReceivedGiftFactory(
        recipient_user=alice, title="Quokka Lamp", description="", giver_label="Aunt Marie"
    )
    WishFactory(wisher=alice, title="Quokka Poster", notes="")
    login(page, live_server.url)
    page.goto(f"{live_server.url}/", wait_until="domcontentloaded")

    page.keyboard.press("Control+k")
    page.locator("#globalSearchInput").fill("quokka")

    results = page.locator("#searchResults")
    expect(results.locator(".search-category")).to_have_text(["Received Gifts", "Wishlist"])
    expect(results.locator(".search-result-item")).to_have_count(2)
    results.locator(".search-result-item", has_text="Quokka Lamp").click()
    page.wait_for_url(f"**/profile/received-gifts/{received.received_gift_id}/")
