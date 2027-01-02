"""Public gift list models: a list, its items, its guests and their reservations.

Guests have no account: a guest is a name, an email address and a secret token that opens their
personal page. What is left of an item is always computed from its reservations: a guest takes a
number of it, or contributes an amount to its price.
"""

from __future__ import annotations

import secrets
import textwrap
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.translation import gettext_lazy
from django.utils.translation import pgettext_lazy

from gift_manager.email_encoding import decode_email
from gift_manager.email_encoding import encode_email
from gift_manager.models import ReceivedGift
from gift_manager.models import WishPriority
from gift_manager.name_ordering import by_name
from gift_manager.validators import validate_http_url
from gift_manager.validators import validate_year

__all__ = [
    "PublicList",
    "PublicListEmail",
    "PublicListGuest",
    "PublicListItem",
    "PublicListReservation",
]

# Limits of what anyone may write from a page that needs no login
MAX_NAME_LENGTH = 120
MAX_MESSAGE_LENGTH = 1000
MAX_ITEM_QUANTITY = 999


def new_token() -> str:
    """Return a new secret for a link."""
    return secrets.token_urlsafe(32)


def private_digest(value: str) -> str:
    """Return a keyed digest that finds a value again without storing it in clear."""
    return salted_hmac(
        "gift_manager.public_lists", value.casefold(), algorithm="sha256"
    ).hexdigest()


def _decoded(field: str) -> property:
    """Give access in clear to a field that is stored encoded for privacy."""

    def read(instance) -> str:
        return decode_email(getattr(instance, field)) or ""

    def write(instance, value: str) -> None:
        setattr(instance, field, encode_email(value) or "")

    return property(read, write)


class PublicList(models.Model):
    """A list of gifts that an organizer shares through a secret link."""

    class Kind(models.TextChoices):
        BIRTH = "birth", gettext_lazy("Birth")
        WEDDING = "wedding", gettext_lazy("Wedding")
        BIRTHDAY = "birthday", gettext_lazy("Birthday")
        HOUSEWARMING = "housewarming", gettext_lazy("Housewarming")
        OTHER = "other", gettext_lazy("Other occasion")

    class Status(models.TextChoices):
        DRAFT = "draft", gettext_lazy("Draft")
        OPEN = "open", pgettext_lazy("status of a public list", "Open")
        CLOSED = "closed", pgettext_lazy("status of a public list", "Closed")

    list_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    organizer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="public_lists"
    )
    # A friend who manages the list too: only the organizer deletes it and chooses them
    co_organizer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        verbose_name=gettext_lazy("Managed with"),
    )
    kind = models.CharField(
        gettext_lazy("Occasion"), max_length=20, choices=Kind.choices, default=Kind.BIRTH
    )
    title = models.CharField(gettext_lazy("Title"), max_length=120)
    event_date = models.DateField(
        gettext_lazy("Date"), null=True, blank=True, validators=[validate_year]
    )
    welcome_text = models.TextField(gettext_lazy("Welcome text"), blank=True, max_length=2000)
    # Stored encoded for privacy - use the properties below for decoded access
    encoded_delivery_address = models.TextField(blank=True, editable=False)
    encoded_iban = models.TextField(blank=True, editable=False)
    encoded_account_holder = models.TextField(blank=True, editable=False)
    encoded_payment_url = models.TextField(blank=True, editable=False)
    # Copied from the organizer's profile at creation, so the prices keep their meaning
    currency = models.CharField(max_length=3, editable=False)
    token = models.CharField(max_length=64, unique=True, editable=False, default=new_token)
    surprise = models.BooleanField(gettext_lazy("Hide the reservations from me"), default=False)
    surprise_until = models.DateField(
        gettext_lazy("Show me the reservations from"),
        null=True,
        blank=True,
        validators=[validate_year],
    )
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.DRAFT, editable=False
    )
    closed_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = gettext_lazy("Public list")
        verbose_name_plural = gettext_lazy("Public lists")

    def __str__(self) -> str:
        return str(self.title)

    delivery_address = _decoded("encoded_delivery_address")
    iban = _decoded("encoded_iban")
    account_holder = _decoded("encoded_account_holder")
    payment_url = _decoded("encoded_payment_url")

    def is_managed_by(self, user) -> bool:
        # An anonymous visitor has no key, like a missing co-organizer
        return user.is_authenticated and user.pk in (self.organizer_id, self.co_organizer_id)

    @property
    def grouped_iban(self) -> str:
        """Return the IBAN as banks print it, in groups of four characters."""
        return " ".join(textwrap.wrap(self.iban, 4))

    @property
    def has_payment_details(self) -> bool:
        return bool(self.encoded_iban or self.encoded_payment_url)

    @property
    def is_draft(self) -> bool:
        return self.status == self.Status.DRAFT

    @property
    def is_open(self) -> bool:
        return self.status == self.Status.OPEN

    @property
    def is_closed(self) -> bool:
        return self.status == self.Status.CLOSED

    @property
    def hides_reservations(self) -> bool:
        """Return whether the organizers asked not to see the reservations for now."""
        if not self.surprise or self.is_closed:
            return False
        return self.surprise_until is None or timezone.localdate() < self.surprise_until


def _holding(prefix: str = "") -> Q:
    """Match the reservations that take a part of their item: confirmed or still held."""
    return Q(**{f"{prefix}confirmed_at__isnull": False}) | Q(
        **{f"{prefix}held_until__gt": timezone.now()}
    )


class PublicListReservationQuerySet(models.QuerySet):
    """QuerySet of the reservations of public lists."""

    def holding(self) -> models.QuerySet:
        return self.filter(_holding())

    def total(self) -> int:
        return self.aggregate(total=Coalesce(Sum("quantity"), 0))["total"]

    def promised(self) -> Decimal:
        return self.aggregate(total=Coalesce(Sum("amount"), Decimal(0)))["total"]

    def ongoing(self) -> models.QuerySet:
        """Return the confirmed ones that the guest changes instead of making another one.

        Once its money is sent, or the gift received, a reservation stays as it is and the guest
        can add another one.
        """
        return self.filter(confirmed_at__isnull=False, received=False).filter(
            Q(amount__isnull=True) | Q(bought=False)
        )


class PublicListItemQuerySet(models.QuerySet):
    """QuerySet of the items of public lists."""

    def for_display(self) -> models.QuerySet:
        """Return the items in the order of the list, with what the guests offer.

        That is the number already ``taken``, and the amounts ``promised`` and, of these, already
        ``received_amount``.
        """
        return self.annotate(
            taken=Coalesce(Sum("reservations__quantity", filter=_holding("reservations__")), 0),
            promised=Coalesce(
                Sum("reservations__amount", filter=_holding("reservations__")), Decimal(0)
            ),
            received_amount=Coalesce(
                Sum("reservations__amount", filter=Q(reservations__received=True)), Decimal(0)
            ),
        ).order_by(
            by_name("section"),
            models.F("priority").desc(nulls_last=True),
            "created_at",
            "pk",
        )


class PublicListItem(models.Model):
    """A gift of a public list: a general idea, an exact product or an example."""

    item_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    public_list = models.ForeignKey(PublicList, on_delete=models.CASCADE, related_name="items")
    title = models.CharField(gettext_lazy("Title"), max_length=200)
    description = models.TextField(gettext_lazy("Description"), blank=True, max_length=2000)
    url = models.URLField(
        gettext_lazy("Link"), max_length=2000, blank=True, validators=[validate_http_url]
    )
    link_is_example = models.BooleanField(gettext_lazy("The link shows"), default=False)
    quantity = models.PositiveSmallIntegerField(
        gettext_lazy("Quantity"),
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_ITEM_QUANTITY)],
    )
    price = models.DecimalField(
        gettext_lazy("Approximate price"),
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    accepts_contributions = models.BooleanField(
        gettext_lazy("Guests can contribute an amount"), default=False
    )
    section = models.CharField(gettext_lazy("Section"), max_length=60, blank=True)
    priority = models.PositiveSmallIntegerField(
        gettext_lazy("Priority"), choices=WishPriority.choices, null=True, blank=True
    )
    # A reserved item that the organizer removed stays on the page of its guests
    removed = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = PublicListItemQuerySet.as_manager()

    class Meta:
        ordering = ["created_at", "pk"]
        verbose_name = gettext_lazy("Public list gift")
        verbose_name_plural = gettext_lazy("Public list gifts")

    def __str__(self) -> str:
        return str(self.title)

    @property
    def remaining(self) -> int:
        """Return how many are left (needs ``for_display``); 0 if more are reserved than wanted."""
        return max(self.quantity - self.taken, 0)

    @property
    def is_pot(self) -> bool:
        """Return whether guests give what they want: there is nothing to buy."""
        return self.accepts_contributions and self.price is None

    @property
    def left_to_fund(self) -> Decimal | None:
        """Return the amount still missing (needs ``for_display``); None without a price."""
        return None if self.price is None else max(self.price - self.promised, Decimal(0))

    @property
    def can_be_bought(self) -> bool:
        """Return whether a guest can offer it (needs ``for_display``): never bought and funded."""
        return self.remaining > 0 and not self.promised and not self.is_pot

    @property
    def can_be_funded(self) -> bool:
        """Return whether a guest can contribute (needs ``for_display``)."""
        return (
            self.accepts_contributions
            and self.public_list.has_payment_details
            and not self.taken
            and self.left_to_fund != 0
        )

    @property
    def is_complete(self) -> bool:
        """Return whether nothing is left to offer (needs ``for_display``)."""
        return self.remaining == 0 or (self.promised > 0 and self.left_to_fund == 0)


class PublicListGuest(models.Model):
    """Someone who reserves gifts of a list, reached through their personal secret link."""

    public_list = models.ForeignKey(PublicList, on_delete=models.CASCADE, related_name="guests")
    name = models.CharField(gettext_lazy("Your name"), max_length=MAX_NAME_LENGTH)
    # Email is stored encoded for privacy - use the email property for decoded access. Both
    # fields are emptied some time after the list is closed.
    email_address = models.TextField(blank=True)
    email_digest = models.CharField(max_length=64, blank=True)
    token = models.CharField(max_length=64, unique=True, editable=False, default=new_token)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        verbose_name = gettext_lazy("Public list guest")
        verbose_name_plural = gettext_lazy("Public list guests")
        constraints = [
            models.UniqueConstraint(
                fields=["public_list", "email_digest"],
                condition=~Q(email_digest=""),
                name="public_list_guest_unique_email",
            )
        ]

    def __str__(self) -> str:
        return str(self.name)

    @property
    def email(self) -> str:
        """Get the decoded email address."""
        return decode_email(self.email_address) or ""


class PublicListReservation(models.Model):
    """A number of an item that a guest takes care of, or an amount they contribute to it."""

    reservation_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    guest = models.ForeignKey(
        PublicListGuest, on_delete=models.CASCADE, related_name="reservations"
    )
    item = models.ForeignKey(PublicListItem, on_delete=models.CASCADE, related_name="reservations")
    # 0 for a contribution
    quantity = models.PositiveSmallIntegerField(default=1)
    amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    message = models.TextField(blank=True, max_length=MAX_MESSAGE_LENGTH)
    # Until then the gift is kept for a guest who did not confirm yet
    held_until = models.DateTimeField()
    confirmed_at = models.DateTimeField(null=True, blank=True)
    # The guest says that the gift is bought, or that the money is sent
    bought = models.BooleanField(default=False)
    # The organizer says that the gift, or the money of a contribution, arrived
    received = models.BooleanField(default=False)
    # Its entry in the private log of the organizer who received it, unless they deleted it
    received_gift = models.OneToOneField(
        ReceivedGift, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = PublicListReservationQuerySet.as_manager()

    class Meta:
        ordering = ["created_at", "pk"]
        verbose_name = gettext_lazy("Public list reservation")
        verbose_name_plural = gettext_lazy("Public list reservations")
        constraints = [
            models.CheckConstraint(
                # A check that is NULL passes, hence the explicit test of the amount
                condition=Q(amount__isnull=True, quantity__gt=0)
                | Q(amount__isnull=False, amount__gt=0, quantity=0),
                name="public_list_reservation_quantity_or_amount",
            )
        ]

    def __str__(self) -> str:
        return f"{self.guest} - {self.item} x{self.quantity}"

    @property
    def is_held(self) -> bool:
        return self.held_until > timezone.now()

    @property
    def is_contribution(self) -> bool:
        return self.amount is not None

    @property
    def is_final(self) -> bool:
        """Return whether the guest can no longer change it: it arrived, or its money is sent."""
        return self.received or (self.is_contribution and self.bought)

    @property
    def followed_gift(self) -> ReceivedGift | None:
        """Return its log entry, private again once its owner no longer manages the list."""
        gift, public_list = self.received_gift, self.item.public_list
        managers = (public_list.organizer_id, public_list.co_organizer_id)
        return gift if gift is not None and gift.recipient_user_id in managers else None

    @property
    def is_answered(self) -> bool:
        """Return whether the log entry of the gift holds a thank-you or a reaction."""
        gift = self.followed_gift
        return gift is not None and (
            gift.thank_you_sent or gift.reaction_rating is not None or bool(gift.reaction_note)
        )

    @property
    def reference(self) -> str:
        """Return a short text that lets the organizer recognize a bank transfer."""
        return f"GM-{self.reservation_id.hex[:8].upper()}"


class PublicListEmail(models.Model):
    """One email that a visitor made leave, kept to limit how many do in a day."""

    # Kept without its list: deleting a list must not reset the limits of an address
    public_list = models.ForeignKey(
        PublicList, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    address_digest = models.CharField(max_length=64, db_index=True)
    visitor_digest = models.CharField(max_length=64, db_index=True)
    sent_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = gettext_lazy("Public list email")
        verbose_name_plural = gettext_lazy("Public list emails")

    def __str__(self) -> str:
        return f"{self.public_list} - {self.sent_at}"
