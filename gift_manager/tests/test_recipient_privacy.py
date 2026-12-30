"""The recipient of a visible plan sees neither its price nor the notes written about them."""

from datetime import date
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse

from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.plan_repeat import duplicate_plan_url
from gift_manager.services import PermissionService
from gift_manager.suggestions.history import build_recipient_history
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

PRICE = "87.65"
NOTES = "Never offer wool"


def _grant(obj, user, level, attr=None):
    PermissionService.create_or_update_permission(
        user, obj, permission_level=level, object_attr=attr
    )


def _share_all(plan, user, level):
    for obj in (plan.gift, plan.event, plan.person or plan.group):
        _grant(obj, user, level)
    _grant(plan, user, level, "relation")


@pytest.fixture(params=["person", "group"])
def plan(request):
    """A plan that is no surprise, whose price is the one of its gift."""
    person = PersonFactory(account=UserFactory(), notes=NOTES)
    recipient = {"person": person}
    if request.param == "group":
        group = PersonGroupFactory()
        person.groups.add(group)
        recipient = {"person": None, "group": group}
    plan = RelationFactory(
        gift=GiftFactory(price=Decimal(PRICE), url="https://example.com/kite"),
        event=EventFactory(),
        gift_date=date.today() + timedelta(days=3),
        **recipient,
    )
    plan.recipient_user = person.account
    return plan


def _pages(plan) -> dict[str, str]:
    return {
        "plans": reverse("gift_manager:relations"),
        "home": reverse("gift_manager:home"),
        "plan": reverse("gift_manager:relation_detail", kwargs={"pk": plan.relation_id}),
        "plan edit": reverse("gift_manager:relation_edit", kwargs={"pk": plan.relation_id}),
        "copy": duplicate_plan_url(plan),
        "gifts": reverse("gift_manager:gifts"),
        "gift": reverse("gift_manager:gift_detail", kwargs={"pk": plan.gift.gift_id}),
        "gift edit": reverse("gift_manager:gift_edit", kwargs={"pk": plan.gift.gift_id}),
        "gift delete": reverse("gift_manager:gift_delete", kwargs={"pk": plan.gift.gift_id}),
        "event": reverse("gift_manager:event_detail", kwargs={"pk": plan.event.event_id}),
    }


def _pages_with_the_price(client, plan, user) -> set[str]:
    client.force_login(user)
    pages = set()
    for name, url in _pages(plan).items():
        response = client.get(url)
        assert response.status_code == 200, name
        if PRICE in response.content.decode():
            pages.add(name)
    return pages


@pytest.mark.parametrize("own_price", [None, Decimal(PRICE)], ids=["gift price", "plan price"])
def test_the_recipient_sees_the_price_nowhere(client, plan, own_price):
    plan.price = own_price
    plan.save()
    friend = UserFactory()
    _share_all(plan, plan.recipient_user, PermissionLevel.EDITOR)
    _share_all(plan, friend, PermissionLevel.EDITOR)

    assert _pages_with_the_price(client, plan, plan.recipient_user) == set()
    # The control: the same access shows the price to anyone else
    assert _pages_with_the_price(client, plan, friend) >= {
        "plans",
        "plan",
        "plan edit",
        "copy",
        "gifts",
        "gift",
        "gift edit",
        "event",
    }


def test_the_owner_of_a_plan_for_themselves_sees_its_price(client, plan):
    _share_all(plan, plan.recipient_user, PermissionLevel.OWNER)

    assert {"plans", "plan", "gift", "event"} <= _pages_with_the_price(
        client, plan, plan.recipient_user
    )


def test_the_owner_of_a_gift_planned_for_them_sees_the_price_of_the_gift(client, plan):
    _share_all(plan, plan.recipient_user, PermissionLevel.EDITOR)
    _grant(plan.gift, plan.recipient_user, PermissionLevel.OWNER)
    assert {"plan", "gift"} <= _pages_with_the_price(client, plan, plan.recipient_user)

    Relation.objects.filter(pk=plan.pk).update(price=Decimal("12.34"))

    detail = client.get(_pages(plan)["plan"]).content.decode()
    assert "12.34" not in detail


def test_the_suggestions_do_not_read_the_hidden_price(plan):
    friend = UserFactory()
    recipient = plan.person or plan.group
    for user in (plan.recipient_user, friend):
        _share_all(plan, user, PermissionLevel.VIEWER)

    def prices(user) -> list[float | None]:
        return [item.price for item in build_recipient_history(user, recipient).items]

    assert prices(plan.recipient_user) == [None]
    assert prices(friend) == [float(PRICE)]


def test_a_hidden_surprise_is_not_given_away_by_a_missing_price(plan):
    _share_all(plan, plan.recipient_user, PermissionLevel.VIEWER)
    assert plan.gift in Gift.objects.price_hidden_from(plan.recipient_user)

    Relation.objects.filter(pk=plan.pk).update(is_surprise=True)

    assert plan.gift not in Gift.objects.price_hidden_from(plan.recipient_user)


def test_another_plan_does_not_show_the_hidden_price_of_the_gift(client, plan):
    user = plan.recipient_user
    _share_all(plan, user, PermissionLevel.VIEWER)
    own_plan = RelationFactory(gift=plan.gift, event=None)
    _grant(own_plan, user, PermissionLevel.OWNER, "relation")
    client.force_login(user)

    response = client.get(
        reverse("gift_manager:relation_detail", kwargs={"pk": own_plan.relation_id})
    )

    assert PRICE not in response.content.decode()


def test_a_recipient_who_edits_the_plan_keeps_its_price(client, plan):
    plan.price = Decimal("12.34")
    plan.save()
    _share_all(plan, plan.recipient_user, PermissionLevel.EDITOR)
    client.force_login(plan.recipient_user)

    client.post(
        reverse("gift_manager:relation_edit", kwargs={"pk": plan.relation_id}),
        {
            "recipient": plan.recipient_key,
            "gift": plan.gift_id,
            "status": plan.status,
            "comment": "Blue, please",
        },
    )

    plan.refresh_from_db()
    assert plan.comment == "Blue, please"
    assert plan.price == Decimal("12.34")


@pytest.mark.parametrize("page", ["person_detail", "person_edit"])
def test_notes_are_hidden_from_the_person_they_describe(client, page):
    recipient = UserFactory()
    friend = UserFactory()
    person = PersonFactory(account=recipient, notes=NOTES)
    url = reverse(f"gift_manager:{page}", kwargs={"pk": person.person_id})

    def shows_notes(user) -> bool:
        client.force_login(user)
        return NOTES in client.get(url).content.decode()

    for user in (recipient, friend):
        _grant(person, user, PermissionLevel.EDITOR)
    assert not shows_notes(recipient)
    assert shows_notes(friend)

    _grant(person, recipient, PermissionLevel.OWNER)
    assert shows_notes(recipient)
