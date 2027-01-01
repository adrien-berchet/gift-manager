"""The news of a user: what the people around them did on the plans they share."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from gift_manager import plan_coordination
from gift_manager.digest_sending import send_digests
from gift_manager.models import PermissionLevel
from gift_manager.models import Profile
from gift_manager.models import Relation
from gift_manager.models import RelationComment
from gift_manager.models import RelationPermission
from gift_manager.news import build_news
from gift_manager.reminders import build_digest
from gift_manager.services import PermissionService
from gift_manager.sharing_service import SharingService
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import InvitationFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import ReceivedGiftFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def julie():
    return UserFactory(username="julie")


@pytest.fixture
def thomas(julie):
    user = UserFactory(username="thomas")
    user.profile.friends.add(julie.profile)
    return user


@pytest.fixture
def plan(julie):
    """Return a plan of Julie for someone who has no account."""
    person = PersonFactory(first_name="Paul", family_name="Martin", owner=julie)
    gift = GiftFactory(name="Telescope")
    relation = RelationFactory(gift=gift, person=person, event=None, status=RelationStatus.PLANNED)
    for obj in (gift, person, relation):
        PermissionService.create_or_update_permission(
            julie, obj, permission_level=PermissionLevel.OWNER
        )
    return relation


def _texts(user):
    return [item.text for item in build_news(user)]


def test_a_shared_plan_is_news_for_the_friend_only(julie, thomas, plan):
    SharingService.grant(julie, plan, thomas, PermissionLevel.VIEWER)

    assert _texts(thomas) == ["julie shared a gift plan with you: “Telescope” for Paul Martin."]
    assert _texts(julie) == []


def test_what_happened_before_a_plan_was_shared_is_not_news(julie, thomas, plan):
    paul = UserFactory(username="paul")
    SharingService.grant(julie, plan, paul, PermissionLevel.VIEWER)
    plan_coordination.claim(plan, paul)
    plan_coordination.add_comment(plan, paul, "I take it")

    SharingService.grant(julie, plan, thomas, PermissionLevel.VIEWER)
    assert len(_texts(thomas)) == 1

    plan_coordination.add_comment(plan, paul, "Bought")
    assert _texts(thomas)[0] == "paul commented on “Telescope” for Paul Martin."


def test_a_change_of_access_is_not_a_new_sharing(julie, thomas, plan):
    SharingService.grant(julie, plan, thomas, PermissionLevel.VIEWER)
    shared_at = timezone.now() - timedelta(days=60)
    access = RelationPermission.objects.filter(relation=plan, user=thomas)
    access.update(shared_at=shared_at)

    SharingService.grant(julie, plan, thomas, PermissionLevel.EDITOR)

    assert access.get().shared_at == shared_at
    assert _texts(thomas) == []


def test_claims_and_comments_are_news_for_the_others(julie, thomas, plan):
    SharingService.grant(julie, plan, thomas, PermissionLevel.VIEWER)
    plan_coordination.claim(plan, thomas)
    plan_coordination.add_comment(plan, thomas, "Found it")

    assert _texts(julie) == [
        "thomas commented on “Telescope” for Paul Martin.",
        "thomas is taking care of “Telescope” for Paul Martin.",
    ]

    plan_coordination.add_comment(plan, thomas, "And bought it")
    plan_coordination.release(plan, thomas)

    assert _texts(julie) == [
        "2 new comments on “Telescope” for Paul Martin, the last one from thomas."
    ]


def test_a_shared_reaction_is_news_for_the_giver(julie, thomas, plan):
    ReceivedGiftFactory(
        recipient_user=thomas, source_relation=plan, reaction_shared_at=timezone.now()
    )

    assert _texts(julie) == ["thomas shared their reaction to “Telescope”."]


def test_an_accepted_invitation_is_news_for_its_sender(julie):
    InvitationFactory(
        sender=julie,
        person=PersonFactory(first_name="Paul", family_name="Martin"),
        accepted=True,
        accepted_at=timezone.now(),
    )

    assert _texts(julie) == ["Paul Martin accepted your invitation."]


def test_nothing_is_told_about_a_surprise_to_its_recipient(julie, thomas, plan):
    Relation.objects.filter(pk=plan.pk).update(
        person=PersonFactory(account=thomas, owner=julie), is_surprise=True
    )
    plan.refresh_from_db()
    SharingService.grant(julie, plan, thomas, PermissionLevel.VIEWER)
    plan_coordination.add_comment(plan, julie, "Do not tell Thomas")

    assert _texts(thomas) == []


def test_the_home_page_shows_the_news_until_they_are_marked_as_read(client, julie, thomas, plan):
    SharingService.grant(julie, plan, thomas, PermissionLevel.VIEWER)
    client.force_login(thomas)
    page = client.get(reverse("gift_manager:home"))
    assert "julie shared a gift plan with you" in page.content.decode()
    assert 'class="birthday-card-when">Today<' in page.content.decode()
    plan_coordination.add_comment(plan, julie, "Written after the page was loaded")

    response = client.post(
        reverse("gift_manager:news_seen"), {"until": page.context["news"][0].at.isoformat()}
    )

    assert response.url == reverse("gift_manager:home")
    assert _texts(User.objects.get(pk=thomas.pk)) == [
        "julie commented on “Telescope” for Paul Martin."
    ]


@pytest.mark.parametrize("until", ["", "yesterday", "2026-01-01T00:00:00"])
def test_a_malformed_time_marks_nothing_as_read(client, julie, until):
    client.force_login(julie)

    assert client.post(reverse("gift_manager:news_seen"), {"until": until}).status_code == 400

    assert Profile.objects.get(user=julie).news_seen_at is None


@pytest.mark.parametrize("year", ["0001", "9999"])
def test_an_extreme_time_does_not_break_the_home_page(client, julie, year):
    client.force_login(julie)

    client.post(reverse("gift_manager:news_seen"), {"until": f"{year}-01-01T00:00:00+00:00"})

    assert client.get(reverse("gift_manager:home")).status_code == 200
    assert Profile.objects.get(user=julie).news_seen_at <= timezone.now()


def _comment_days_ago(plan, author, days):
    comment = plan_coordination.add_comment(plan, author, f"{days} days ago")
    RelationComment.objects.filter(pk=comment.pk).update(
        created_at=timezone.now() - timedelta(days=days)
    )


def test_a_digest_has_the_news_since_the_previous_one(julie, thomas, plan):
    SharingService.grant(julie, plan, thomas, PermissionLevel.VIEWER)
    today = timezone.localdate()
    Profile.objects.filter(user=julie).update(last_digest_sent_on=today - timedelta(days=2))
    julie.profile.refresh_from_db()
    for days in (4, 1, 0):
        _comment_days_ago(plan, thomas, days)

    news = build_digest(julie, today).news

    # Today's comment is for the next email
    assert [item.text for item in news] == ["thomas commented on “Telescope” for Paul Martin."]


def test_news_are_sent_with_the_next_reminder_and_never_alone(settings, julie, thomas, plan):
    settings.SITE_BASE_URL = "https://gifts.example.com"
    SharingService.grant(julie, plan, thomas, PermissionLevel.VIEWER)
    _comment_days_ago(plan, thomas, 1)
    Profile.objects.filter(user=julie).update(digest_frequency=Profile.DIGEST_DAILY)

    send_digests()
    assert mail.outbox == []

    Relation.objects.filter(pk=plan.pk).update(gift_date=timezone.localdate())
    send_digests()

    (message,) = mail.outbox
    assert message.subject == "Gift Manager: 1 item needs your attention"
    for body in (message.body, message.alternatives[0].content):
        assert "thomas commented on “Telescope” for Paul Martin." in body
        assert f"https://gifts.example.com{plan.get_absolute_url()}" in body
