"""Tests for the recipient-first gift plan card: relative due label, title and subtitle."""

import re
from datetime import date
from datetime import timedelta
from decimal import Decimal

import pytest
from django.template.loader import render_to_string
from django.test import RequestFactory
from django.utils import translation

from gift_manager.gift_plan_actions import gift_plan_urgency_key
from gift_manager.gift_plan_cards import build_gift_plan_card
from gift_manager.gift_plan_cards import gift_plan_due_relative_label
from gift_manager.gift_plan_cards import gift_plan_gift_date_display
from gift_manager.models import PermissionLevel
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import GroupRelationFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

TODAY = date(2026, 12, 18)


def _label(days: int, language: str = "en", today: date = TODAY) -> str:
    with translation.override(language):
        return gift_plan_due_relative_label(today + timedelta(days=days), today)


class TestDueRelativeLabel:
    @pytest.mark.parametrize(
        ("days", "expected"),
        [
            (0, "Today"),
            (1, "Tomorrow"),
            (-1, "1 day late"),
            (2, "in 2 days"),
            (-3, "3 days late"),
            (13, "in 13 days"),
            (-13, "13 days late"),
            (14, "in 2 weeks"),
            (-14, "2 weeks late"),
            (20, "in 2 weeks"),
            (21, "in 3 weeks"),
            (58, "in 8 weeks"),
            (62, "in 8 weeks"),
            (-62, "8 weeks late"),
            (63, "in 2 months"),
            (-63, "2 months late"),
            (-100, "3 months late"),
            (400, "in 13 months"),
        ],
    )
    def test_english(self, days, expected):
        assert _label(days) == expected

    @pytest.mark.parametrize(
        ("days", "expected"),
        [
            (0, "Aujourd'hui"),
            (1, "Demain"),
            (-1, "1 jour de retard"),
            (6, "dans 6 jours"),
            (-13, "13 jours de retard"),
            (14, "dans 2 semaines"),
            (-62, "8 semaines de retard"),
            (63, "dans 2 mois"),
            (-63, "2 mois de retard"),
        ],
    )
    def test_french(self, days, expected):
        assert _label(days, "fr") == expected

    def test_months_are_calendar_months_rounded_down(self):
        # Jan. 15 to Apr. 14 is 89 days but not quite three calendar months
        today = date(2027, 1, 15)
        assert gift_plan_due_relative_label(date(2027, 4, 14), today) == "in 2 months"
        assert gift_plan_due_relative_label(today, date(2027, 4, 14)) == "2 months late"
        # A month ending on a shorter month's last day counts as a full month
        assert gift_plan_due_relative_label(date(2027, 4, 30), date(2027, 1, 31)) == "in 3 months"


class TestGiftDateDisplay:
    def test_hides_the_current_year(self):
        assert gift_plan_gift_date_display(date(2026, 12, 24), TODAY) == "Dec. 24"

    def test_shows_another_year(self):
        assert gift_plan_gift_date_display(date(2027, 2, 14), TODAY) == "Feb. 14, 2027"

    def test_french(self):
        with translation.override("fr"):
            assert gift_plan_gift_date_display(date(2026, 12, 24), TODAY) == "24 déc."
            assert gift_plan_gift_date_display(date(2027, 2, 14), TODAY) == "14 fév. 2027"


@pytest.fixture
def user():
    return UserFactory()


def _render(user, relation, *, language="en"):
    request = RequestFactory().get("/")
    request.user = user
    with translation.override(language):
        card = build_gift_plan_card(
            relation,
            urgency_key="due_soon",
            permission=PermissionLevel.OWNER,
            hides_price=False,
            today=TODAY,
        )
        return render_to_string(
            "gift_manager/includes/gift_plan_card.html", {"card": card, "request": request}
        )


def _due_badge_text(html):
    match = re.search(r'<span class="gift-plan-due-text">(.*?)</span>\s*</span>', html, re.DOTALL)
    assert match, html
    return re.sub(r"<[^>]+>", "", match.group(1))


def _person_plan(**kwargs):
    kwargs.setdefault("person", PersonFactory(first_name="Claire", family_name="Dubois"))
    kwargs.setdefault("gift", GiftFactory(name="Merino wool scarf"))
    kwargs.setdefault("status", RelationStatus.PLANNED)
    kwargs.setdefault("comment", "")
    return RelationFactory(**kwargs)


@pytest.mark.django_db
class TestCardDueBadge:
    def test_late_plan(self, user):
        html = _render(user, _person_plan(gift_date=TODAY - timedelta(days=3)))
        assert _due_badge_text(html) == "3 days late · Dec. 15"

    def test_plan_due_today(self, user):
        html = _render(user, _person_plan(gift_date=TODAY))
        assert _due_badge_text(html) == "Today · Dec. 18"

    def test_plan_due_next_year(self, user):
        html = _render(user, _person_plan(gift_date=TODAY + timedelta(days=58)))
        assert _due_badge_text(html) == "in 8 weeks · Feb. 14, 2027"

    def test_french(self, user):
        html = _render(user, _person_plan(gift_date=TODAY + timedelta(days=6)), language="fr")
        assert _due_badge_text(html) == "dans 6 jours · 24 déc."

    def test_abandoned_plan_shows_only_the_date(self, user):
        relation = _person_plan(
            gift_date=TODAY - timedelta(days=3), status=RelationStatus.ABANDONED
        )
        assert _due_badge_text(_render(user, relation)) == "Dec. 15"

    def test_given_plan_has_no_due_badge(self, user):
        relation = _person_plan(gift_date=TODAY - timedelta(days=3), status=RelationStatus.GIVEN)
        html = _render(user, relation)
        assert "gift-plan-due-badge" not in html
        assert "gift-plan-due-relative" not in html

    def test_plan_without_date(self, user):
        html = _render(user, _person_plan(gift_date=None, event=None))
        assert "gift-plan-due-badge--no_date" in html
        assert "No date" in html
        assert "gift-plan-due-text" not in html


@pytest.mark.django_db
class TestCardTitleAndSubtitle:
    def test_person_plan_shows_the_recipient_then_the_gift(self, user):
        relation = _person_plan()
        html = _render(user, relation)
        title = re.search(r'<h4 class="gift-plan-card-title[^"]*">(.*?)</h4>', html, re.DOTALL)
        subtitle = re.search(r'<p class="gift-plan-card-subtitle[^"]*">(.*?)</p>', html, re.DOTALL)
        assert title and subtitle
        assert html.index(title.group(0)) < html.index(subtitle.group(0))
        assert "recipient-type-marker--person" in title.group(1)
        assert "Claire Dubois" in title.group(1)
        assert f'href="{relation.recipient_url}"' in title.group(1)
        assert 'title="Claire Dubois"' in title.group(1)
        assert "Merino wool scarf" in subtitle.group(1)
        assert 'data-action="detail"' in subtitle.group(1)
        assert 'title="Merino wool scarf"' in subtitle.group(1)
        assert "fa-gift field-icon--gift" in subtitle.group(1)

    def test_group_plan_shows_the_group_as_title(self, user):
        relation = GroupRelationFactory(
            group=PersonGroupFactory(name="The Martins"),
            gift=GiftFactory(name="Board game"),
            comment="",
        )
        html = _render(user, relation)
        title = re.search(r'<h4 class="gift-plan-card-title[^"]*">(.*?)</h4>', html, re.DOTALL)
        assert "recipient-type-marker--group" in title.group(1)
        assert "The Martins" in title.group(1)
        assert "recipient-type-marker--person" not in html

    def test_recipient_is_not_repeated_in_the_meta_rows(self, user):
        html = _render(user, _person_plan())
        assert html.count("Claire Dubois<") == 1
        assert html.count("recipient-type-marker ") == 1

    def test_card_is_named_by_its_recipient_and_gift(self, user):
        relation = _person_plan()
        html = _render(user, relation)
        prefix = f"gift-plan-card-{relation.relation_id}"
        assert f'aria-labelledby="{prefix}-recipient {prefix}-gift"' in html
        assert re.search(rf'id="{prefix}-recipient"[^>]*>Claire Dubois<', html)
        assert re.search(rf'id="{prefix}-gift"[^>]*>Merino wool scarf<', html, re.DOTALL)

    def test_no_note_row_without_a_comment(self, user):
        html = _render(user, _person_plan(comment=""))
        assert "gift-plan-note" not in html
        assert "No notes yet." not in html

    def test_note_row_with_a_comment(self, user):
        html = _render(user, _person_plan(comment="Grey, size M"))
        assert 'class="gift-plan-note gift-plan-card-note"' in html
        assert "Grey, size M" in html

    def test_tag_chips_share_one_tag_icon(self, user):
        tags = [GiftTagFactory(name=name, shared_with=[user]) for name in ("Books", "Kids")]
        html = _render(user, _person_plan(gift=GiftFactory(name="Tagged", tags=tags)))
        assert "Books" in html and "Kids" in html
        assert html.count("fa-tag field-icon--tags") == 1

    @pytest.mark.parametrize(
        ("price", "url", "slot_icon"),
        [
            (Decimal(45), "https://shop.example/x", "fa-coins"),
            (Decimal(45), "", "fa-coins"),
            (None, "https://shop.example/x", "fa-up-right-from-square"),
        ],
    )
    def test_price_or_link_icon_takes_the_slot(self, user, price, url, slot_icon):
        relation = _person_plan(gift=GiftFactory(name="Priced", price=price, url=url))
        html = _render(user, relation)
        row = re.search(
            r'<div class="gift-plan-card-row gift-plan-card-link-price">\s*'
            r'<span class="gift-plan-card-icon">\s*<i class="fas ([\w-]+)',
            html,
        )
        assert row and row.group(1) == slot_icon
        # The link keeps its own icon only when the price holds the slot
        assert html.count("fa-up-right-from-square") == (1 if url else 0)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("days", "idea", "planned", "idea_label"),
    [
        (-1, "ideas", "overdue", ""),
        (0, "due_soon", "due_soon", "today"),
        (7, "due_soon", "due_soon", "in 7 days"),
        (8, "ideas", "later", "in 8 days"),
    ],
)
def test_an_idea_is_urgent_in_its_last_days_only(user, days, idea, planned, idea_label):
    """An idea is no commitment: it is never late."""
    plan = _person_plan(gift_date=TODAY + timedelta(days=days), status=RelationStatus.IDEA)

    assert gift_plan_urgency_key(plan, today=TODAY) == idea
    card = build_gift_plan_card(
        plan, urgency_key=idea, permission=PermissionLevel.OWNER, hides_price=False, today=TODAY
    )
    assert card["due_relative_label"].lower() == idea_label
    assert card["gift_date_display"]

    plan.status = RelationStatus.PLANNED
    assert gift_plan_urgency_key(plan, today=TODAY) == planned


@pytest.mark.django_db
def test_a_gift_that_was_ready_is_to_confirm_once_its_day_is_past(user):
    plan = _person_plan(gift_date=TODAY - timedelta(days=1), status=RelationStatus.PURCHASED)

    assert gift_plan_urgency_key(plan, today=TODAY) == "to_confirm"
    assert gift_plan_urgency_key(plan, today=plan.gift_date) == "due_soon"
    card = build_gift_plan_card(
        plan,
        urgency_key="to_confirm",
        permission=PermissionLevel.OWNER,
        hides_price=False,
        today=TODAY,
    )
    assert card["due_relative_label"] == "Given?"
    assert [action["name"] for action in card["quick_actions"]] == ["given"]
    assert plan.status == RelationStatus.PURCHASED
