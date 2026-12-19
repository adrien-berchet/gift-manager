"""Fictional, translated sample account shown in the Help screenshots.

Each Help language gets its own account (distinct usernames, private tags and events), so both
datasets live side by side in one test database. Whatever a figure shows is fixed, not random
(dates come from the frozen clock of the capture, tokens and tag ids are set here), so the
images only change when the UI does.
"""

from __future__ import annotations

import base64
import hashlib
import random
import uuid
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from allauth.account.models import EmailAddress
from django.utils import timezone

from gift_manager import plan_coordination
from gift_manager.email_encoding import encode_email
from gift_manager.expected_recipients import service as expected_recipients
from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import Profile
from gift_manager.models import Relation
from gift_manager.models import RelationStatus
from gift_manager.permissions import create_or_update_permission
from gift_manager.secret_santa import service as secret_santa
from gift_manager.secret_santa.models import ExchangeParticipant
from gift_manager.secret_santa.models import ExchangeWish
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import ReceivedGiftFactory
from gift_manager.tests.factories import UserFactory
from gift_manager.tests.factories import WishFactory

if TYPE_CHECKING:
    from django.contrib.auth.models import User

PASSWORD = "help-screenshots-1"

# Canonical statuses with the names the app shows in each language
STATUS_NAMES = {
    "Idea": "Idée",
    "Planned": "Planifié",
    "Purchased": "Acheté",
    "Given": "Offert",
    "Abandoned": "Abandonné",
}

SAMPLE_TEXT: dict[str, dict[str, str]] = {
    "en": {
        "username": "alex.martin",
        "first_name": "Alex",
        "last_name": "Martin",
        "friend_username": "sam.taylor",
        "friend_first_name": "Sam",
        "friend_last_name": "Taylor",
        "group": "Family",
        "recipient": "Emma",
        "recipient_family": "Martin",
        "sibling": "Noah",
        "grandma": "Grandma Rose",
        "tag_creative": "Creative hobbies",
        "tag_kids": "Kids",
        "gift_planned": "Lego Botanical set",
        "gift_suggested": "Watercolour paint set",
        "gift_suggested_comment": "Travel set with 24 colours and a water brush.",
        "gift_shared": "Cooking class for two",
        "event": "Christmas",
        "wish_1": "Hiking backpack",
        "wish_2": "Board game: Ticket to Ride",
        "exchange": "Family Secret Santa",
        "participant_1": "Alex",
        "participant_2": "Julia",
        "participant_3": "Tom",
        "participant_4": "Nina",
        "exchange_wish": "A cosy wool scarf",
        "note_for_santa": "I love dark chocolate and anything green.",
        "received_gift": "Scented candle",
        "received_giver": "Aunt Lucy",
        "received_occasion": "Birthday",
    },
    "fr": {
        "username": "camille.durand",
        "first_name": "Camille",
        "last_name": "Durand",
        "friend_username": "julie.moreau",
        "friend_first_name": "Julie",
        "friend_last_name": "Moreau",
        "group": "Famille",
        "recipient": "Léa",
        "recipient_family": "Durand",
        "sibling": "Hugo",
        "grandma": "Mamie Rose",
        "tag_creative": "Loisirs créatifs",
        "tag_kids": "Enfants",
        "gift_planned": "Coffret Lego Botanique",
        "gift_suggested": "Boîte d'aquarelle",
        "gift_suggested_comment": "Boîte de voyage avec 24 couleurs et un pinceau à réservoir.",
        "gift_shared": "Cours de cuisine pour deux",
        "event": "Noël",
        "wish_1": "Sac de randonnée",
        "wish_2": "Jeu de société : Les Aventuriers du Rail",
        "exchange": "Père Noël secret en famille",
        "participant_1": "Camille",
        "participant_2": "Juliette",
        "participant_3": "Thomas",
        "participant_4": "Nina",
        "exchange_wish": "Une écharpe en laine douillette",
        "note_for_santa": "J'adore le chocolat noir et tout ce qui est vert.",
        "received_gift": "Bougie parfumée",
        "received_giver": "Tante Lucie",
        "received_occasion": "Anniversaire",
    },
}


@dataclass(frozen=True)
class HelpSampleData:
    """The objects of one language's sample account that the captures navigate to."""

    lang: str
    user: User
    friend: User
    recipient: Person
    gift_planned_id: str
    plan: Relation
    shared_plan: Relation
    event: Event
    participant: ExchangeParticipant


def ensure_statuses() -> dict[str, RelationStatus]:
    """Return the canonical statuses, named in English and French."""
    statuses = {}
    for english, french in STATUS_NAMES.items():
        status = (
            RelationStatus.objects.filter(status_en=english).first()
            or RelationStatus.objects.filter(status=english).first()
            or RelationStatus(status=english)
        )
        status.status = english
        status.status_en = english
        status.status_fr = french
        status.save()
        statuses[english] = status
    return statuses


def _sample_token(label: str) -> str:
    """Return a fixed secret shaped like ``secrets.token_urlsafe(32)``, for stable figures."""
    digest = hashlib.sha256(f"help-screenshots-{label}".encode()).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def _sample_uuid(label: str) -> uuid.UUID:
    """Return a fixed id: the gift list orders a gift's tags by their ids."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"https://example.com/help-screenshots/{label}")


def _own(user: User, *objects) -> None:
    for obj in objects:
        create_or_update_permission(user, obj, permission_level=PermissionLevel.OWNER)


def _make_user(username: str, first_name: str, last_name: str, lang: str) -> User:
    user = UserFactory(
        username=username,
        first_name=first_name,
        last_name=last_name,
        email=encode_email(f"{username}@example.com"),
        password=PASSWORD,
    )
    EmailAddress.objects.create(
        user=user, email=f"{username}@example.com", primary=True, verified=True
    )
    profile = user.profile
    profile.preferred_language = lang
    profile.default_view_desktop = Profile.VIEW_CARD
    profile.save()
    return user


def _build_secret_santa(user: User, text: dict[str, str]) -> ExchangeParticipant:
    """Draw an exchange and return the participant whose personal page is captured."""
    exchange = secret_santa.create_exchange(
        user,
        name=text["exchange"],
        exchange_date=timezone.localdate() + timedelta(days=20),
        budget=Decimal(30),
    )
    for index in range(1, 5):
        name = text[f"participant_{index}"]
        secret_santa.add_participant(exchange, name=name, email=f"{name.lower()}@example.com")
    secret_santa.run_draw(exchange, rng=random.Random(1))  # noqa: S311 - reproducible pairing
    participant = exchange.participants.get(name=text["participant_2"])
    drawn = participant.gives_to
    drawn.note_for_santa = text["note_for_santa"]
    drawn.save(update_fields=["note_for_santa"])
    ExchangeWish.objects.create(participant=drawn, title=text["exchange_wish"], price=Decimal(25))
    return participant


def build_help_sample_data(lang: str) -> HelpSampleData:
    """Create the sample account of ``lang`` and return what the captures need."""
    text = SAMPLE_TEXT[lang]
    statuses = ensure_statuses()
    today = timezone.localdate()

    user = _make_user(text["username"], text["first_name"], text["last_name"], lang)
    friend = _make_user(
        text["friend_username"], text["friend_first_name"], text["friend_last_name"], lang
    )
    user.profile.friends.add(friend.profile)

    group = PersonGroupFactory(name=text["group"])
    creative = GiftTagFactory(name=text["tag_creative"], tag_id=_sample_uuid(f"{lang}-creative"))
    kids = GiftTagFactory(name=text["tag_kids"], tag_id=_sample_uuid(f"{lang}-kids"))
    recipient = PersonFactory(
        first_name=text["recipient"],
        family_name=text["recipient_family"],
        email_address=None,
        birthday_day=14,
        birthday_month=5,
        groups=[group],
    )
    recipient.interests.add(creative)
    sibling = PersonFactory(
        first_name=text["sibling"],
        family_name=text["recipient_family"],
        email_address=None,
        groups=[group],
    )
    grandma = PersonFactory(
        first_name=text["grandma"], family_name=None, email_address=None, groups=[group]
    )
    gift_planned = GiftFactory(
        name=text["gift_planned"],
        comment="",
        url="https://example.com/lego-botanical",
        price=Decimal("49.99"),
        tags=[creative, kids],
    )
    gift_suggested = GiftFactory(
        name=text["gift_suggested"], comment=text["gift_suggested_comment"], tags=[creative]
    )
    gift_shared = GiftFactory(name=text["gift_shared"], comment="")
    event = EventFactory(
        name=text["event"],
        comment="",
        schedule_type=Event.ScheduleType.RECURRING,
        date=today + timedelta(days=12),
        recurrence="yearly",
    )
    plan = Relation.objects.create(
        person=recipient,
        gift=gift_planned,
        event=event,
        status=statuses["Planned"],
        comment="",
        due_date=today + timedelta(days=12),
    )
    shared_plan = Relation.objects.create(
        person=grandma,
        gift=gift_shared,
        event=event,
        status=statuses["Planned"],
        comment="",
        due_date=today + timedelta(days=12),
    )
    _own(
        user,
        group,
        creative,
        kids,
        recipient,
        sibling,
        grandma,
        gift_planned,
        gift_suggested,
        gift_shared,
        event,
        plan,
        shared_plan,
    )
    # Noah, and the family's shared gift, are still missing a gift plan for Christmas
    expected_recipients.add_people(user, event, [recipient, sibling, grandma])
    expected_recipients.add_groups(user, event, [group])
    create_or_update_permission(friend, shared_plan, permission_level=PermissionLevel.EDITOR)
    plan_coordination.claim(shared_plan, friend)

    for title, priority in ((text["wish_1"], 3), (text["wish_2"], 2)):
        WishFactory(
            wisher=user,
            title=title,
            url="https://example.com/",
            notes="",
            price_hint=Decimal(60),
            priority=priority,
        )
    profile = user.profile
    profile.wishlist_share_token = _sample_token(f"{lang}-wishlist")
    profile.calendar_token = _sample_token(f"{lang}-calendar")
    profile.save(update_fields=["wishlist_share_token", "calendar_token"])

    ReceivedGiftFactory(
        recipient_user=user,
        title=text["received_gift"],
        description="",
        url="",
        received_on=today - timedelta(days=6),
        occasion_text=text["received_occasion"],
        giver_label=text["received_giver"],
        thank_you_sent=False,
    )

    return HelpSampleData(
        lang=lang,
        user=user,
        friend=friend,
        recipient=recipient,
        gift_planned_id=str(gift_planned.gift_id),
        plan=plan,
        shared_plan=shared_plan,
        event=event,
        participant=_build_secret_santa(user, text),
    )
