"""Factory Boy factories for creating test data.

This module provides factory classes for creating model instances in tests.
Using factories instead of fixtures provides more flexibility and clearer tests.

Usage:
    from gift_manager.tests.factories import PersonFactory, GiftFactory

    # Create a single instance
    person = PersonFactory()

    # Create with specific attributes
    person = PersonFactory(first_name="John", family_name="Doe")

    # Create multiple instances
    persons = PersonFactory.create_batch(5)

    # Build without saving to database
    person = PersonFactory.build()
"""

from datetime import date
from datetime import timedelta
from decimal import Decimal

import factory
from django.contrib.auth.models import User
from django.utils import timezone
from factory.django import DjangoModelFactory

from gift_manager.email_encoding import encode_email
from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import GiftTag
from gift_manager.models import Invitation
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import ReceivedGift
from gift_manager.models import Relation
from gift_manager.models import RelationContribution
from gift_manager.models import Wish
from gift_manager.models import WishPriority
from gift_manager.public_lists.models import PublicList
from gift_manager.public_lists.models import PublicListGuest
from gift_manager.public_lists.models import PublicListItem
from gift_manager.public_lists.models import PublicListReservation
from gift_manager.public_lists.models import private_digest
from gift_manager.secret_santa.models import Exchange
from gift_manager.secret_santa.models import ExchangeParticipant
from gift_manager.secret_santa.models import ExchangeWish
from gift_manager.secret_santa.models import ExclusionSet
from gift_manager.statuses import RelationStatus


class UserFactory(DjangoModelFactory):
    """Factory for creating User instances."""

    class Meta:
        model = User
        skip_postgeneration_save = True

    username = factory.Sequence(lambda n: f"user{n}")
    # Email is stored encoded for privacy
    email = factory.LazyAttribute(lambda obj: encode_email(f"{obj.username}@example.com"))
    password = factory.PostGenerationMethodCall("set_password", "testpass123")
    first_name = factory.Faker("first_name")
    last_name = factory.Faker("last_name")
    is_active = True

    @classmethod
    def _after_postgeneration(cls, instance, create, results=None):
        """Save the instance after post-generation hooks."""
        if create:
            instance.save()


class PersonFactory(DjangoModelFactory):
    """Factory for creating Person instances."""

    class Meta:
        model = Person
        skip_postgeneration_save = True

    first_name = factory.Faker("first_name")
    family_name = factory.Faker("last_name")
    # Email is stored encoded for privacy
    email_address = factory.LazyAttribute(
        lambda obj: encode_email(f"{obj.first_name.lower()}.{obj.family_name.lower()}@example.com")
    )

    @factory.post_generation
    def groups(self, create, extracted, **kwargs):
        """Handle ManyToMany relationship with groups."""
        if not create or not extracted:
            return
        self.groups.add(*extracted)

    @factory.post_generation
    def shared_with(self, create, extracted, **kwargs):
        """Handle ManyToMany relationship with shared_with users."""
        if not create or not extracted:
            return
        for user in extracted:
            from gift_manager.models import PermissionLevel
            from gift_manager.models import PersonPermission

            PersonPermission.objects.create(
                user=user, person=self, permission_type=PermissionLevel.VIEWER
            )

    @factory.post_generation
    def owner(self, create, extracted, **kwargs):
        """Create or update owner permission rows for the person."""
        if not create or not extracted:
            return
        from gift_manager.models import PermissionLevel
        from gift_manager.models import PersonPermission

        users = extracted if isinstance(extracted, (list, tuple, set)) else [extracted]
        for user in users:
            PersonPermission.objects.update_or_create(
                user=user,
                person=self,
                defaults={"permission_type": PermissionLevel.OWNER},
            )


class PersonGroupFactory(DjangoModelFactory):
    """Factory for creating PersonGroup instances."""

    class Meta:
        model = PersonGroup
        skip_postgeneration_save = True

    name = factory.Sequence(lambda n: f"Group {n}")

    @factory.post_generation
    def shared_with(self, create, extracted, **kwargs):
        """Handle ManyToMany relationship with shared_with users."""
        if not create or not extracted:
            return
        for user in extracted:
            from gift_manager.models import PermissionLevel
            from gift_manager.models import PersonGroupPermission

            PersonGroupPermission.objects.create(
                user=user, group=self, permission_type=PermissionLevel.VIEWER
            )


class GiftTagFactory(DjangoModelFactory):
    """Factory for creating GiftTag instances."""

    class Meta:
        model = GiftTag
        skip_postgeneration_save = True

    name = factory.Sequence(lambda n: f"Tag {n}")
    is_public = False

    @factory.post_generation
    def parent_tags(self, create, extracted, **kwargs):
        """Handle ManyToMany relationship with parent_tags."""
        if not create or not extracted:
            return
        self.parent_tags.add(*extracted)

    @factory.post_generation
    def shared_with(self, create, extracted, **kwargs):
        """Handle ManyToMany relationship with shared_with users."""
        if not create or not extracted:
            return
        for user in extracted:
            from gift_manager.models import GiftTagPermission
            from gift_manager.models import PermissionLevel

            GiftTagPermission.objects.create(
                user=user, gift_tag=self, permission_type=PermissionLevel.VIEWER
            )


class GiftFactory(DjangoModelFactory):
    """Factory for creating Gift instances."""

    class Meta:
        model = Gift
        skip_postgeneration_save = True

    name = factory.Sequence(lambda n: f"Gift {n}")
    comment = factory.Faker("sentence")

    @factory.post_generation
    def tags(self, create, extracted, **kwargs):
        """Handle ManyToMany relationship with tags."""
        if not create or not extracted:
            return
        self.tags.add(*extracted)

    @factory.post_generation
    def shared_with(self, create, extracted, **kwargs):
        """Handle ManyToMany relationship with shared_with users."""
        if not create or not extracted:
            return
        for user in extracted:
            from gift_manager.models import GiftPermission
            from gift_manager.models import PermissionLevel

            GiftPermission.objects.create(
                user=user, gift=self, permission_type=PermissionLevel.VIEWER
            )


class EventFactory(DjangoModelFactory):
    """Factory for creating Event instances."""

    class Meta:
        model = Event
        skip_postgeneration_save = True

    name = factory.Sequence(lambda n: f"Event {n}")
    comment = factory.Faker("sentence")
    schedule_type = Event.ScheduleType.RECURRING
    date = factory.LazyFunction(lambda: date.today() + timedelta(days=30))
    recurrence = "yearly"

    @factory.post_generation
    def shared_with(self, create, extracted, **kwargs):
        """Handle ManyToMany relationship with shared_with users."""
        if not create or not extracted:
            return
        for user in extracted:
            from gift_manager.models import EventPermission
            from gift_manager.models import PermissionLevel

            EventPermission.objects.create(
                user=user, event=self, permission_type=PermissionLevel.VIEWER
            )


class RelationFactory(DjangoModelFactory):
    """Factory for creating Relation instances."""

    class Meta:
        model = Relation
        skip_postgeneration_save = True

    person = factory.SubFactory(PersonFactory)
    group = None
    gift = factory.SubFactory(GiftFactory)
    event = factory.SubFactory(EventFactory)
    status = RelationStatus.IDEA
    comment = factory.Faker("sentence")
    gift_date = factory.LazyFunction(lambda: date.today() + timedelta(days=30))
    wish = None

    @factory.post_generation
    def shared_with(self, create, extracted, **kwargs):
        """Handle ManyToMany relationship with shared_with users."""
        if not create or not extracted:
            return
        for user in extracted:
            from gift_manager.models import PermissionLevel
            from gift_manager.models import RelationPermission

            RelationPermission.objects.create(
                user=user, relation=self, permission_type=PermissionLevel.VIEWER
            )


class GroupRelationFactory(RelationFactory):
    """Factory for creating Relation instances for groups (not persons)."""

    person = None
    group = factory.SubFactory(PersonGroupFactory)


class RelationContributionFactory(DjangoModelFactory):
    """Factory for creating RelationContribution instances.

    Traits: ``external`` (no linked user) and ``paid`` (marked as paid).
    """

    class Meta:
        model = RelationContribution

    class Params:
        external = factory.Trait(user=None, name="External Contributor")
        paid = factory.Trait(is_paid=True)

    relation = factory.SubFactory(RelationFactory)
    user = factory.SubFactory(UserFactory)
    name = factory.LazyAttribute(lambda o: o.user.username if o.user else "External Contributor")
    amount = Decimal("0.00")
    is_paid = False
    paid_at = factory.Maybe("is_paid", factory.LazyFunction(timezone.now), None)


class InvitationFactory(DjangoModelFactory):
    """Factory for creating Invitation instances."""

    class Meta:
        model = Invitation

    sender = factory.SubFactory(UserFactory)
    # Email is stored encrypted for privacy
    recipient_email = factory.LazyAttribute(
        lambda obj: encode_email(f"recipient{obj.sender.username}@example.com")
    )
    accepted = False


class WishFactory(DjangoModelFactory):
    """Factory for creating Wish instances."""

    class Meta:
        model = Wish

    wisher = factory.SubFactory(UserFactory)
    title = factory.Sequence(lambda n: f"Wish {n}")
    url = factory.Faker("url")
    price_hint = Decimal("25.00")
    notes = factory.Faker("sentence")
    priority = WishPriority.MEDIUM
    is_archived = False
    is_fulfilled = False


class ReceivedGiftFactory(DjangoModelFactory):
    """Factory for creating ReceivedGift instances."""

    class Meta:
        model = ReceivedGift
        skip_postgeneration_save = True

    recipient_user = factory.SubFactory(UserFactory)
    title = factory.Sequence(lambda n: f"Received Gift {n}")
    description = factory.Faker("sentence")
    url = factory.Faker("url")
    received_on = factory.LazyFunction(timezone.localdate)
    occasion_text = "Birthday"
    giver_label = "Aunt Marie"
    thank_you_sent = False

    @factory.post_generation
    def giver_persons(self, create, extracted, **kwargs):
        if not create or not extracted:
            return
        self.giver_persons.add(*extracted)

    @factory.post_generation
    def giver_accounts(self, create, extracted, **kwargs):
        if not create or not extracted:
            return
        self.giver_accounts.add(*extracted)


class ExchangeFactory(DjangoModelFactory):
    """Factory for creating Secret Santa exchanges."""

    class Meta:
        model = Exchange

    organizer = factory.SubFactory(UserFactory)
    name = factory.Sequence(lambda n: f"Secret Santa {n}")
    exchange_date = factory.LazyFunction(lambda: timezone.localdate() + timedelta(days=30))
    budget = Decimal("30.00")
    currency = "EUR"


class ExchangeParticipantFactory(DjangoModelFactory):
    """Factory for creating Secret Santa participants."""

    class Meta:
        model = ExchangeParticipant

    exchange = factory.SubFactory(ExchangeFactory)
    name = factory.Sequence(lambda n: f"Participant {n}")
    # Email is stored encoded for privacy
    email_address = factory.LazyAttribute(
        lambda obj: encode_email(f"{obj.name.lower().replace(' ', '.')}@example.com")
    )


class ExclusionSetFactory(DjangoModelFactory):
    """Factory for creating Secret Santa exclusion sets."""

    class Meta:
        model = ExclusionSet
        skip_postgeneration_save = True

    exchange = factory.SubFactory(ExchangeFactory)
    name = factory.Sequence(lambda n: f"Household {n}")

    @factory.post_generation
    def participants(self, create, extracted, **kwargs):
        if not create or not extracted:
            return
        self.participants.add(*extracted)


class ExchangeWishFactory(DjangoModelFactory):
    """Factory for creating Secret Santa exchange wishes."""

    class Meta:
        model = ExchangeWish

    participant = factory.SubFactory(ExchangeParticipantFactory)
    title = factory.Sequence(lambda n: f"Exchange wish {n}")
    url = "https://example.com/wish"
    price = Decimal("20.00")


class PublicListFactory(DjangoModelFactory):
    """Factory for creating open public gift lists."""

    class Meta:
        model = PublicList

    organizer = factory.SubFactory(UserFactory)
    title = factory.Sequence(lambda n: f"Public list {n}")
    currency = "EUR"
    status = PublicList.Status.OPEN


class PublicListItemFactory(DjangoModelFactory):
    """Factory for creating gifts of public lists."""

    class Meta:
        model = PublicListItem

    public_list = factory.SubFactory(PublicListFactory)
    title = factory.Sequence(lambda n: f"Listed gift {n}")


class PublicListGuestFactory(DjangoModelFactory):
    """Factory for creating guests of public lists who confirmed their email address."""

    class Meta:
        model = PublicListGuest
        exclude = ("email",)

    public_list = factory.SubFactory(PublicListFactory)
    name = factory.Sequence(lambda n: f"Guest {n}")
    email = factory.Sequence(lambda n: f"guest{n}@example.com")
    # Email is stored encoded for privacy
    email_address = factory.LazyAttribute(lambda obj: encode_email(obj.email))
    email_digest = factory.LazyAttribute(lambda obj: private_digest(obj.email))
    confirmed_at = factory.LazyFunction(timezone.now)


class PublicListReservationFactory(DjangoModelFactory):
    """Factory for creating confirmed reservations."""

    class Meta:
        model = PublicListReservation

    item = factory.SubFactory(PublicListItemFactory)
    guest = factory.SubFactory(
        PublicListGuestFactory, public_list=factory.SelfAttribute("..item.public_list")
    )
    held_until = factory.LazyFunction(lambda: timezone.now() + timedelta(hours=24))
    confirmed_at = factory.LazyFunction(timezone.now)
