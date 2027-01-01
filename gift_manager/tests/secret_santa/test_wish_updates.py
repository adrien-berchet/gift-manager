"""Tests of the email telling a Santa that their recipient changed their wishes or note."""

import random
from datetime import timedelta

import pytest
from django.core import mail
from django.core.cache import cache
from django.core.mail import EmailMultiAlternatives
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse
from django.utils import timezone

from gift_manager import wishlist
from gift_manager.secret_santa import emails
from gift_manager.secret_santa import participation
from gift_manager.secret_santa import service
from gift_manager.secret_santa.models import Exchange
from gift_manager.secret_santa.models import ExchangeParticipant
from gift_manager.tests.factories import ExchangeFactory
from gift_manager.tests.factories import ExchangeParticipantFactory
from gift_manager.tests.factories import UserFactory
from gift_manager.tests.factories import WishFactory

pytestmark = pytest.mark.django_db


def build(path):
    return f"https://gifts.example.com{path}"


def send():
    """Run the daily sending and return the emails it sent."""
    before = len(mail.outbox)
    emails.send_wish_updates(build)
    return mail.outbox[before:]


def next_day():
    """Make what was sent today look like it was sent yesterday."""
    ExchangeParticipant.objects.filter(santa_told_on__isnull=False).update(
        santa_told_on=timezone.localdate() - timedelta(days=1)
    )


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.SITE_BASE_URL = "https://gifts.example.com"
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def exchange():
    exchange = ExchangeFactory(name="Family", budget=30, currency="EUR")
    for name in ("Anna", "Bruno", "Chloe", "David"):
        ExchangeParticipantFactory(exchange=exchange, name=name)
    service.run_draw(exchange, rng=random.Random(1))  # noqa: S311 - reproducible test
    return exchange


@pytest.fixture
def anna(exchange):
    return ExchangeParticipant.objects.select_related("exchange").get(
        exchange=exchange, name="Anna"
    )


@pytest.fixture
def santa(anna):
    return ExchangeParticipant.objects.get(gives_to=anna)


def test_changes_of_the_day_make_one_email_to_the_santa_only(anna, santa):
    participation.add_exchange_wish(anna, title="Blue scarf")
    participation.add_exchange_wish(anna, title="Green tea")
    participation.save_note(anna, "No wool")

    (message,) = send()

    assert message.to == [santa.email]
    assert f"/secret-santa/p/{santa.token}/" in message.body
    content = message.subject + message.body + message.alternatives[0][0]
    # Whoever reads this email must not learn who was drawn, nor what they want
    for secret in ("Anna", "Blue scarf", "Green tea", "No wool"):
        assert secret not in content
    assert send() == []


def test_a_second_change_of_the_day_waits_for_the_next_day(anna, santa):
    participation.save_note(anna, "No wool")
    assert len(send()) == 1

    participation.save_note(anna, "No wool, no silk")
    assert send() == []

    next_day()
    assert [message.to for message in send()] == [[santa.email]]


def test_removing_a_wish_is_a_change(anna):
    wish = participation.add_exchange_wish(anna, title="Blue scarf")
    send()
    next_day()

    participation.delete_exchange_wish(anna, wish.wish_id)

    assert len(send()) == 1


def test_sharing_other_wishes_of_the_account_is_a_change(anna):
    account = UserFactory()
    wish = WishFactory(wisher=account)
    participation.attach_account(anna, account)
    assert send() == []

    participation.save_shared_wishes(anna, account, [wish.wish_id])
    assert len(send()) == 1

    next_day()
    participation.save_shared_wishes(anna, account, [wish.wish_id])
    assert send() == []

    participation.detach_account(anna, account)
    assert len(send()) == 1


@pytest.fixture
def shared_wish(anna):
    account = UserFactory()
    wish = WishFactory(wisher=account, title="Scarf", url="https://shop.example/scarf")
    participation.attach_account(anna, account)
    participation.save_shared_wishes(anna, account, [wish.wish_id])
    send()
    next_day()
    return wish


@pytest.mark.parametrize(
    ("action", "title"),
    [("wish_edit", "Blue scarf"), ("wish_archive_toggle", ""), ("wish_delete", "")],
)
def test_changing_a_shared_wish_in_the_wishlist_is_a_change(client, shared_wish, action, title):
    client.force_login(shared_wish.wisher)
    data = {
        "title": title,
        "url": shared_wish.url,
        "price_hint": shared_wish.price_hint,
        "priority": shared_wish.priority,
        "notes": shared_wish.notes,
    }

    client.post(reverse(f"gift_manager:{action}", args=[shared_wish.wish_id]), data)

    assert len(send()) == 1


@pytest.mark.parametrize("action", ["wish_edit", "wish_delete"])
def test_changing_an_archived_wish_is_not_news(client, shared_wish, action):
    shared_wish.is_archived = True
    shared_wish.save()
    client.force_login(shared_wish.wisher)

    client.post(
        reverse(f"gift_manager:{action}", args=[shared_wish.wish_id]),
        {"title": "Blue scarf", "priority": shared_wish.priority},
    )

    assert send() == []


def test_saving_a_shared_wish_without_a_change_is_not_news(client, shared_wish):
    client.force_login(shared_wish.wisher)
    data = {
        name: getattr(shared_wish, name)
        for name in ("title", "url", "price_hint", "priority", "notes")
    }

    client.post(reverse("gift_manager:wish_edit", args=[shared_wish.wish_id]), data)

    assert send() == []


def test_a_claim_by_a_friend_is_not_told(shared_wish):
    friend = UserFactory()
    friend.profile.friends.add(shared_wish.wisher.profile)

    wishlist.claim_wish(shared_wish, friend)

    assert send() == []


def test_an_archived_wish_does_not_make_the_selection_change(anna, shared_wish):
    shared_wish.is_archived = True
    shared_wish.save()

    participation.save_shared_wishes(anna, shared_wish.wisher, [])

    assert send() == []


def test_a_former_santa_is_not_told_after_a_redraw_during_the_run(anna, santa, monkeypatch):
    participation.save_note(anna, "No wool")
    claim = emails._claim_update

    def redrawn_meanwhile(loaded_santa, today):
        ExchangeParticipant.objects.filter(pk=santa.pk).update(gives_to=None)
        return claim(loaded_santa, today)

    monkeypatch.setattr(emails, "_claim_update", redrawn_meanwhile)

    assert send() == []


def test_saving_the_same_note_is_not_a_change(anna):
    participation.save_note(anna, "No wool")
    send()
    next_day()

    participation.save_note(anna, " No wool ")

    assert send() == []


def test_changes_made_before_the_draw_are_not_news():
    exchange = ExchangeFactory()
    people = [ExchangeParticipantFactory(exchange=exchange) for _ in range(3)]
    participation.save_note(people[0], "No wool")
    service.run_draw(exchange)

    assert send() == []


def test_a_new_santa_is_not_told_about_earlier_changes(anna, exchange, santa):
    # Two people who draw each other could not be repaired
    Exchange.objects.filter(pk=exchange.pk).update(no_mutual_draw=True)
    participation.save_note(anna, "No wool")
    service.run_draw(exchange)
    assert send() == []

    participation.save_note(anna, "No silk")
    santa = ExchangeParticipant.objects.select_related("exchange").get(gives_to=anna)
    service.remove_and_repair(santa)
    assert send() == []


@pytest.mark.parametrize("change", [{"emails_stopped": True}, {"email_address": None}])
def test_santa_without_emails_gets_nothing(anna, santa, change):
    ExchangeParticipant.objects.filter(pk=santa.pk).update(**change)
    participation.save_note(anna, "No wool")

    assert send() == []


@pytest.mark.parametrize(
    "change",
    [
        {"status": Exchange.Status.CLOSED},
        {"exchange_date": timezone.localdate() - timedelta(days=1)},
    ],
)
def test_nothing_is_sent_once_the_exchange_is_over(anna, exchange, change):
    participation.save_note(anna, "No wool")
    Exchange.objects.filter(pk=exchange.pk).update(**change)

    assert send() == []


def test_organizer_cannot_see_that_a_santa_was_told(anna, santa):
    participation.save_note(anna, "No wool")
    send()

    santa.refresh_from_db()
    assert santa.last_emailed_at is None


def test_failed_or_refused_email_is_sent_by_the_next_run(anna, monkeypatch, settings):
    participation.save_note(anna, "No wool")

    def fail(self, *args, **kwargs):
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(EmailMultiAlternatives, "send", fail)
        with pytest.raises(CommandError, match="1 email"):
            call_command("send_gift_digest")

    limit = settings.SECRET_SANTA_EMAIL_LIMIT
    settings.SECRET_SANTA_EMAIL_LIMIT = 0
    assert send() == []

    settings.SECRET_SANTA_EMAIL_LIMIT = limit
    assert len(send()) == 1


def test_daily_command_sends_the_updates(anna, capsys):
    participation.save_note(anna, "No wool")

    call_command("send_gift_digest", dry_run=True)
    assert "Would send 1 Secret Santa wish update" in capsys.readouterr().out
    call_command("send_gift_digest", user=UserFactory().username)
    assert mail.outbox == []

    call_command("send_gift_digest")
    assert "Sent 1 Secret Santa wish update" in capsys.readouterr().out
    assert len(mail.outbox) == 1
