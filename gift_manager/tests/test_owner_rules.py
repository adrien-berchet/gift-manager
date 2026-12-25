"""Who counts as an owner, on each path that asks for the owners of a person or a plan.

Every owner counts, not only the first one, and deactivating an account does not remove its
ownership. Editors never count. Most tests below therefore give the deciding role to a
deactivated co-owner, then to an editor.
"""

import pytest
from allauth.account.models import EmailAddress
from django.urls import reverse
from django.utils import timezone

from gift_manager import account_links
from gift_manager import group_gifts
from gift_manager import plan_coordination
from gift_manager import received_gifts
from gift_manager import wishlist
from gift_manager.email_encoding import encode_email
from gift_manager.forms import RelationForm
from gift_manager.gift_plan_actions import relation_undo_state
from gift_manager.gift_plan_actions import restore_relation_from_undo
from gift_manager.models import PermissionLevel
from gift_manager.models import PersonGroupPermission
from gift_manager.models import Wish
from gift_manager.services import PermissionService
from gift_manager.tests.factories import GroupRelationFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import ReceivedGiftFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import RelationStatusFactory
from gift_manager.tests.factories import UserFactory
from gift_manager.tests.factories import WishFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner():
    return UserFactory(username="owner", first_name="Olive", last_name="Owner")


@pytest.fixture
def inactive_owner():
    return UserFactory(
        username="inactive", first_name="Ines", last_name="Inactive", is_active=False
    )


@pytest.fixture
def editor():
    return UserFactory(username="editor", first_name="Edgar", last_name="Editor")


@pytest.fixture
def share(owner, inactive_owner, editor):
    """Return a function sharing an object with its two owners and its editor."""

    def _share(obj):
        for user, level in (
            (owner, PermissionLevel.OWNER),
            (inactive_owner, PermissionLevel.OWNER),
            (editor, PermissionLevel.EDITOR),
        ):
            PermissionService.create_or_update_permission(user, obj, permission_level=level)
        return obj

    return _share


def test_the_owners_of_a_group_include_those_of_the_ancestors_it_inherits_from(
    share, owner, inactive_owner
):
    group, parent, grandparent, closed_parent = PersonGroupFactory.create_batch(4)
    group.parent_groups.add(parent, closed_parent)
    parent.parent_groups.add(grandparent)
    grandparent_owner = UserFactory()
    for ancestor, user, inherits in (
        (grandparent, grandparent_owner, True),
        (closed_parent, UserFactory(), False),
    ):
        PersonGroupPermission.objects.create(
            group=ancestor,
            user=user,
            permission_type=PermissionLevel.OWNER,
            inherit_permissions=inherits,
        )

    assert PermissionService.owner_user_ids(share(group)) == {
        owner.pk,
        inactive_owner.pk,
        grandparent_owner.pk,
    }


def test_person_links_follow_the_friends_and_records_of_every_owner(share, inactive_owner, editor):
    friend = UserFactory()
    EmailAddress.objects.create(user=friend, email="f@example.com", verified=True, primary=True)
    friend.profile.friends.add(editor.profile)
    person = share(PersonFactory(email_address=encode_email("f@example.com")))

    def offered():
        choices = {choice.account: choice for choice in account_links.link_choices(person, editor)}
        return friend in choices and not choices[friend].disabled

    # Being a friend of an editor is not enough
    assert not offered()
    assert account_links.link_suggestion(person, editor) is None

    friend.profile.friends.add(inactive_owner.profile)
    assert offered()
    assert account_links.link_suggestion(person, editor) == friend

    # A record of an editor is no duplicate, a record of any owner is
    PersonFactory(account=friend, owner=editor)
    assert account_links.duplicate_conflicts(person, friend) == []
    duplicate = PersonFactory(account=friend, owner=inactive_owner)
    assert account_links.duplicate_conflicts(person, friend) == [duplicate]
    assert not offered()
    duplicate.delete()

    assert account_links.link(person, friend, editor).account == friend


def _claimed_plan(share, claimer, status="Idea"):
    wish = WishFactory(claimed_by=claimer, claimed_at=timezone.now())
    return share(RelationFactory(wish=wish, status=RelationStatusFactory(status=status)))


def _abandon(plan):
    plan.status = RelationStatusFactory(status="Abandoned")
    plan.save()


@pytest.mark.parametrize(
    "end_plan",
    [_abandon, lambda plan: plan.delete(), lambda plan: wishlist.detach_plans([plan])],
    ids=["abandon", "delete", "detach"],
)
def test_ending_a_plan_releases_the_wish_claimed_by_any_of_its_owners(
    share, inactive_owner, editor, end_plan
):
    for claimer, kept in ((inactive_owner, None), (editor, editor)):
        plan = _claimed_plan(share, claimer)
        wish = plan.wish

        end_plan(plan)

        assert Wish.objects.get(pk=wish.pk).claimed_by == kept


def test_undoing_an_abandon_needs_the_wish_free_or_claimed_by_an_owner(
    share, inactive_owner, editor
):
    idea = RelationStatusFactory(status="Idea")
    for claimer, restored in ((inactive_owner, True), (editor, False)):
        plan = _claimed_plan(share, claimer, status="Abandoned")
        payload = {
            "field": "status",
            "current": relation_undo_state(plan, field="status"),
            "previous": {"status": idea.pk, "status_changed_at": None},
        }

        assert restore_relation_from_undo(plan, payload) is restored


def test_reveal_names_the_active_owners_and_links_the_contacts_of_every_owner(
    client, share, owner, inactive_owner, editor
):
    recipient = UserFactory()
    recipient.profile.friends.add(owner.profile)
    contacts = [
        PersonFactory(account=user, owner=recipient) for user in (owner, inactive_owner, editor)
    ]
    plan = share(
        RelationFactory(person__account=recipient, status=RelationStatusFactory(status="Given"))
    )
    second_owner = UserFactory(username="second")
    PermissionService.create_or_update_permission(
        second_owner, plan, permission_level=PermissionLevel.OWNER
    )

    client.force_login(owner)
    page = client.get(reverse("gift_manager:relation_reveal", kwargs={"pk": plan.relation_id}))
    [gift] = received_gifts.reveal_plan(plan, owner)

    assert set(page.context["co_owners"]) == {owner, second_owner}
    assert set(gift.giver_accounts.all()) == {owner, second_owner}
    assert "Ines" not in gift.source_givers_text
    # Records the current behaviour: the contact of the deactivated owner is linked as a giver,
    # although their account is not.
    assert set(gift.giver_persons.all()) == set(contacts[:2])


def test_a_reaction_is_shared_with_a_plan_while_any_owner_is_a_friend(
    share, inactive_owner, editor
):
    plan = share(RelationFactory(status=RelationStatusFactory(status="Given")))
    recipient = UserFactory()
    gift = ReceivedGiftFactory(recipient_user=recipient, source_relation=plan, reaction_rating=5)

    recipient.profile.friends.set([editor.profile])
    assert received_gifts.can_share_reaction(gift, recipient) is False

    recipient.profile.friends.set([inactive_owner.profile])
    assert received_gifts.can_share_reaction(gift, recipient) is True


def test_a_surprise_is_never_hidden_from_an_owner_of_the_plan(share, inactive_owner, editor):
    for recipient, hidden in ((inactive_owner, set()), (editor, {editor.pk})):
        plan = share(RelationFactory(person__account=recipient, is_surprise=True))

        assert plan_coordination.can_be_surprise(plan) is bool(hidden)
        assert plan_coordination.hidden_recipient_ids(plan) == hidden


def test_owning_the_recipient_group_is_not_owning_the_plan(share, owner):
    group_owner = UserFactory()
    group = PersonGroupFactory()
    PermissionService.create_or_update_permission(
        group_owner, group, permission_level=PermissionLevel.OWNER
    )
    for member in (owner, group_owner):
        PersonFactory(account=member, groups=[group])
    plan = share(GroupRelationFactory(group=group, is_surprise=True))

    assert plan_coordination.hidden_recipient_ids(plan) == {group_owner.pk}


def test_giving_the_plan_a_recipient_who_owns_it_clears_the_surprise(
    share, owner, inactive_owner, editor
):
    for account, is_surprise in ((inactive_owner, False), (editor, True)):
        plan = share(RelationFactory(person__owner=owner, event=None))
        share(plan.gift)
        recipient = share(PersonFactory(account=account))
        data = {
            "gift": plan.gift_id,
            "status": plan.status_id,
            "recipient": f"person:{recipient.person_id}",
            "is_surprise": "on",
        }

        form = RelationForm(instance=plan, data=data, user=owner)

        assert form.is_valid(), form.errors
        assert form.save().is_surprise is is_surprise


def test_a_group_gift_uses_the_currency_of_the_first_registered_owner(
    editor, inactive_owner, owner, share
):
    assert editor.pk < inactive_owner.pk < owner.pk
    for user, currency in ((editor, "USD"), (inactive_owner, "GBP"), (owner, "CHF")):
        user.profile.currency = currency
        user.profile.save()

    assert group_gifts._resolve_currency(share(RelationFactory())) == "GBP"
