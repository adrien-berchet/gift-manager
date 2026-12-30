"""Browser checks for the recipient-first gift plan card (idea 0041)."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.e2e.test_gift_details_e2e import login
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory

FULL_GIFT = "Merino wool scarf"
LONG_GIFT = "An extraordinarily long gift name that can never fit on a single card line"
LONG_RECIPIENT_FIRST = "Maximiliana-Christina"
LONG_RECIPIENT_LAST = "Von Habsburg-Lothringen de Bourbon-Parme"
GROUP_GIFT = "Board game for the family"

# For each row under the topline: the center of the icon itself (not of its slot, which could hide
# a misplaced glyph), and the left edge of the text after the slot
ROW_GEOMETRY_JS = """
(card) => {
  const rows = [
    ['title', card.querySelector('.gift-plan-card-title')],
    ['subtitle', card.querySelector('.gift-plan-card-subtitle')],
    ['event', card.querySelector('.gift-plan-card-meta .gift-plan-card-row')],
    ['tags', card.querySelector('.gift-plan-card-tags')],
    ['price', card.querySelector('.gift-plan-card-link-price')],
    ['note', card.querySelector('.gift-plan-card-note')],
  ];
  return rows.map(([name, row]) => {
    if (!row) return { name, missing: true };
    const slot = row.querySelector(':scope > .gift-plan-card-icon');
    const icon = slot.querySelector(':scope > :is(i, .recipient-type-marker)');
    const iconBox = icon.getBoundingClientRect();
    const rowBox = row.getBoundingClientRect();
    let textLeft;
    if (name === 'note') {
      textLeft = row.getBoundingClientRect().left + parseFloat(getComputedStyle(row).paddingLeft);
    } else {
      textLeft = slot.nextElementSibling.getBoundingClientRect().left;
    }
    return {
      name,
      iconCenter: iconBox.left + iconBox.width / 2,
      // Single-line rows center their icon vertically on the row
      verticalOffset: name === 'note' || name === 'title' || name === 'subtitle'
        ? 0
        : (iconBox.top + iconBox.height / 2) - (rowBox.top + rowBox.height / 2),
      textLeft,
    };
  });
}
"""

TEXT_METRICS_JS = """
(card) => {
  const metrics = (el) => {
    const styles = getComputedStyle(el);
    const box = el.getBoundingClientRect();
    return {
      text: el.textContent.trim(),
      title: el.getAttribute('title'),
      color: styles.color,
      fontSize: parseFloat(styles.fontSize),
      fontWeight: parseInt(styles.fontWeight, 10),
      truncated: el.scrollWidth > el.clientWidth + 1,
      textOverflow: styles.textOverflow,
      bottom: box.bottom,
    };
  };
  const meta = card.querySelector('.gift-plan-card-meta-row');
  return {
    recipient: metrics(card.querySelector('.gift-plan-card-title > .gift-plan-card-text')),
    gift: metrics(card.querySelector('.gift-plan-card-subtitle > .gift-plan-card-text')),
    metaFontSize: parseFloat(getComputedStyle(meta).fontSize),
    actionsTop: card.querySelector('.gift-plan-card-main-actions .btn').getBoundingClientRect().top,
    cardHeight: card.getBoundingClientRect().height,
    clipped: card.scrollHeight > card.clientHeight + 1,
  };
}
"""


def create_cards(seed_data_e2e, *kinds: str):
    """Create a plan with every row ("full"), one with long names ("long") and a group plan.

    The other plans are deleted, so these ones all show on the first page of their section.
    """
    alice = seed_data_e2e.alice
    today = timezone.localdate()
    tags = [GiftTagFactory(name=f"Tag {index}", shared_with=[alice]) for index in range(2)]
    long_person = PersonFactory(
        first_name=LONG_RECIPIENT_FIRST, family_name=LONG_RECIPIENT_LAST, shared_with=[alice]
    )
    factories = {
        "full": lambda: RelationFactory(
            person=seed_data_e2e.persons["dad"],
            gift=GiftFactory(
                name=FULL_GIFT,
                shared_with=[alice],
                price=Decimal(45),
                url="https://shop.example/scarf",
                tags=tags,
            ),
            gift_date=today - timedelta(days=5),
            comment="Hand-knitted, grey",
        ),
        "long": lambda: RelationFactory(
            person=long_person,
            gift=GiftFactory(name=LONG_GIFT, shared_with=[alice]),
            gift_date=today - timedelta(days=4),
            comment="",
        ),
        "group": lambda: RelationFactory(
            person=None,
            group=seed_data_e2e.groups["family"],
            gift=GiftFactory(name=GROUP_GIFT, shared_with=[alice]),
            gift_date=today - timedelta(days=3),
            comment="",
        ),
    }
    plans = [factories[kind]() for kind in kinds]
    for relation in plans:
        relation.event = seed_data_e2e.events["christmas"]
        relation.status = RelationStatus.PLANNED
        relation.save()
        create_or_update_permission(alice, relation, permission_level=PermissionLevel.OWNER)
    Relation.objects.exclude(pk__in=[relation.pk for relation in plans]).delete()
    return plans


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
class TestRecipientFirstCards:
    @pytest.mark.parametrize("path_name", ["gift_manager:home", "gift_manager:relations"])
    @pytest.mark.parametrize("width", [1280, 390], ids=["desktop", "phone"])
    def test_icons_share_one_column_and_texts_one_edge(
        self, page: Page, live_server, seed_data_e2e, path_name, width
    ):
        create_cards(seed_data_e2e, "full")
        page.set_viewport_size({"width": width, "height": 900})
        login(page, live_server.url)
        page.goto(f"{live_server.url}{reverse(path_name)}", wait_until="domcontentloaded")

        card = page.locator(".gift-plan-card", has_text=FULL_GIFT).first
        expect(card).to_be_visible()
        rows = card.evaluate(ROW_GEOMETRY_JS)

        assert not [row["name"] for row in rows if row.get("missing")], rows
        centers = [row["iconCenter"] for row in rows]
        text_edges = [row["textLeft"] for row in rows]
        assert max(centers) - min(centers) <= 1, rows
        assert max(text_edges) - min(text_edges) <= 1, rows
        assert all(abs(row["verticalOffset"]) <= 1 for row in rows), rows

    @pytest.mark.parametrize("theme", ["light", "dark"])
    def test_recipient_title_then_gift_subtitle(
        self, page: Page, live_server, seed_data_e2e, theme
    ):
        full_plan, group_plan = create_cards(seed_data_e2e, "full", "group")
        page.set_viewport_size({"width": 1280, "height": 900})
        login(page, live_server.url)
        page.goto(f"{live_server.url}{reverse('gift_manager:home')}", wait_until="domcontentloaded")
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")

        card = page.get_by_role("article", name=f"Dad Seed {FULL_GIFT}")
        expect(card).to_have_count(1)
        expect(card.locator(".gift-plan-card-title .recipient-type-marker--person")).to_be_visible()
        expect(card.locator(".gift-plan-card-title > a")).to_have_attribute(
            "href", full_plan.recipient_url
        )
        metrics = card.evaluate(TEXT_METRICS_JS)
        assert metrics["recipient"]["text"] == "Dad Seed"
        assert metrics["gift"]["text"] == FULL_GIFT
        # The gift reads as text, more prominent than the meta rows
        assert metrics["gift"]["color"] == metrics["recipient"]["color"]
        assert metrics["gift"]["fontSize"] > metrics["metaFontSize"]
        assert metrics["gift"]["fontWeight"] >= 600

        group_card = page.get_by_role("article", name=f"Family {GROUP_GIFT}")
        expect(group_card).to_have_count(1)
        expect(
            group_card.locator(".gift-plan-card-title .recipient-type-marker--group")
        ).to_be_visible()
        expect(group_card.locator(".gift-plan-card-title > a")).to_have_attribute(
            "href", group_plan.recipient_url
        )

        # The gift name still opens the plan details
        card.locator(".gift-plan-card-subtitle a").click()
        expect(page.locator(".modal.show")).to_be_visible()
        expect(page.locator(".modal.show")).to_contain_text(FULL_GIFT)

    @pytest.mark.parametrize("width", [1280, 390], ids=["desktop", "phone"])
    def test_long_names_are_cut_with_a_tooltip(self, page: Page, live_server, seed_data_e2e, width):
        create_cards(seed_data_e2e, "full", "long")
        page.set_viewport_size({"width": width, "height": 900})
        login(page, live_server.url)
        # The workspace shows two rows per page on phones too
        page.goto(
            f"{live_server.url}{reverse('gift_manager:relations')}", wait_until="domcontentloaded"
        )

        long_card = page.locator(".gift-plan-card", has_text=LONG_GIFT).first
        full_card = page.locator(".gift-plan-card", has_text=FULL_GIFT).first
        expect(long_card).to_be_visible()
        metrics = long_card.evaluate(TEXT_METRICS_JS)
        full_metrics = full_card.evaluate(TEXT_METRICS_JS)

        recipient = f"{LONG_RECIPIENT_FIRST} {LONG_RECIPIENT_LAST}"
        assert metrics["recipient"]["title"] == recipient
        assert metrics["gift"]["title"] == LONG_GIFT
        for name in ("recipient", "gift"):
            assert metrics[name]["truncated"], metrics
            assert metrics[name]["textOverflow"] == "ellipsis", metrics
        assert metrics["gift"]["bottom"] <= metrics["actionsTop"], metrics
        assert metrics["clipped"] is False, metrics
        assert abs(metrics["cardHeight"] - full_metrics["cardHeight"]) <= 1

    def test_card_names_are_unique(self, page: Page, live_server, seed_data_e2e):
        create_cards(seed_data_e2e, "full", "long", "group")
        login(page, live_server.url)
        for path_name in ("gift_manager:home", "gift_manager:relations"):
            page.goto(f"{live_server.url}{reverse(path_name)}", wait_until="domcontentloaded")
            result = page.evaluate(
                """() => {
                    const ids = [...document.querySelectorAll('.gift-plan-card[aria-labelledby]')]
                        .flatMap((card) => card.getAttribute('aria-labelledby').split(' '));
                    return {
                        count: ids.length,
                        missing: ids.filter((id) => document.querySelectorAll(`#${id}`).length !== 1),
                    };
                }"""
            )
            assert result["count"] > 0
            assert result["missing"] == [], result
