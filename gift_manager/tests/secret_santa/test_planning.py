"""Tests of the Secret Santa "Plan a gift" shortcut."""

import random
from urllib.parse import parse_qs
from urllib.parse import urlparse

import pytest
from django.test import Client
from django.urls import reverse

from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.secret_santa import planning
from gift_manager.secret_santa import service
from gift_manager.secret_santa.models import ExchangeParticipant
from gift_manager.tests.factories import ExchangeFactory
from gift_manager.tests.factories import ExchangeParticipantFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def santa_user():
    return UserFactory()


@pytest.fixture
def exchange(santa_user):
    exchange = ExchangeFactory()
    ExchangeParticipantFactory(exchange=exchange, name="Santa", linked_account=santa_user)
    for name in ("Chloe Martin", "Bob", "Dora"):
        ExchangeParticipantFactory(exchange=exchange, name=name)
    service.run_draw(exchange, rng=random.Random(1))  # noqa: S311 - reproducible test
    return exchange


@pytest.fixture
def santa(exchange):
    return ExchangeParticipant.objects.select_related("exchange").get(
        exchange=exchange, name="Santa"
    )


@pytest.fixture
def recipient(santa):
    return ExchangeParticipant.objects.get(pk=santa.gives_to_id)


def share(person, user, level):
    create_or_update_permission(user, person, permission_level=level)


def chosen(santa, user):
    return planning.plan_prefill(santa, user).get("recipient")


@pytest.mark.parametrize("level", [PermissionLevel.VIEWER, PermissionLevel.EDITOR])
def test_imported_person_shared_with_the_santa_is_used(santa, recipient, santa_user, level):
    person = PersonFactory()
    share(person, santa_user, level)
    ExchangeParticipant.objects.filter(pk=recipient.pk).update(source_person=person)

    prefill = planning.plan_prefill(santa, santa_user)

    assert prefill["recipient"] == f"person:{person.person_id}"
    assert "new_person-first_name" not in prefill


def test_persons_the_santa_cannot_see_are_not_used(santa, recipient, santa_user):
    account = UserFactory()
    PersonFactory(account=account)
    ExchangeParticipant.objects.filter(pk=recipient.pk).update(
        source_person=PersonFactory(), linked_account=account
    )

    assert chosen(santa, santa_user) is None


def test_persons_without_account_do_not_match_a_recipient_without_account(santa, santa_user):
    PersonFactory(owner=santa_user)

    assert chosen(santa, santa_user) is None


def test_person_of_the_santa_comes_before_a_shared_one(santa, recipient, santa_user):
    account = UserFactory()
    imported = PersonFactory(account=account)
    share(imported, santa_user, PermissionLevel.VIEWER)
    ExchangeParticipant.objects.filter(pk=recipient.pk).update(
        source_person=imported, linked_account=account
    )
    assert chosen(santa, santa_user) == f"person:{imported.person_id}"

    mine = PersonFactory(account=account, owner=santa_user)

    assert chosen(santa, santa_user) == f"person:{mine.person_id}"


def test_new_person_names(santa, recipient, santa_user):
    def names():
        prefill = planning.plan_prefill(santa, santa_user)
        return prefill["new_person-first_name"], prefill.get("new_person-family_name")

    ExchangeParticipant.objects.filter(pk=recipient.pk).update(name="Chloe Anne Martin")
    assert names() == ("Chloe", "Anne Martin")
    ExchangeParticipant.objects.filter(pk=recipient.pk).update(name="Zed")
    assert names() == ("Zed", None)


def test_plan_gift_view_opens_a_new_gift_plan(santa, santa_user):
    client = Client()
    client.force_login(santa_user)

    response = client.get(
        reverse("gift_manager:secret_santa_plan_gift", args=[santa.participant_id])
    )

    assert response.status_code == 302
    target = urlparse(response["Location"])
    assert target.path == reverse("gift_manager:relation_create")
    assert "new_person-first_name" in parse_qs(target.query)


def test_new_plan_starts_with_the_date_and_budget_of_the_exchange(santa, exchange, santa_user):
    exchange.name = "Family 2026"
    exchange.budget = 30
    exchange.currency = "EUR"
    exchange.save()
    client = Client()
    client.force_login(santa_user)

    response = client.get(
        reverse("gift_manager:secret_santa_plan_gift", args=[santa.participant_id]), follow=True
    )

    form = response.context["form"]
    assert form["gift_date"].value() == exchange.exchange_date.isoformat()
    assert form["comment"].value() == 'Secret Santa "Family 2026"\nBudget: €30.00'
    # The budget is not the price of the gift
    assert not form["price"].value()


def test_plan_gift_view_scoping(santa, exchange, santa_user):
    target = reverse("gift_manager:secret_santa_plan_gift", args=[santa.participant_id])
    other = Client()
    other.force_login(UserFactory())
    assert other.get(target).status_code == 404

    mine = Client()
    mine.force_login(santa_user)
    ExchangeParticipant.objects.filter(pk=santa.pk).update(declined=True)
    assert mine.get(target).status_code == 404

    ExchangeParticipant.objects.filter(pk=santa.pk).update(declined=False)
    exchange.status = exchange.Status.DRAFT
    exchange.save()
    assert mine.get(target).status_code == 404

    assert Client().get(target).status_code == 302  # login
