"""The form that creates a gift plan, along with the person, gift or event that it needs.

Each of the three is chosen in a list or described in place. A new one is described with the fields
of its own form, embedded under a prefix, so that its full data and rules apply.
"""

from django.db import transaction
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy

from gift_manager.forms import EventForm
from gift_manager.forms import GiftForm
from gift_manager.forms import PersonForm
from gift_manager.forms import RelationForm
from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import GiftTag
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.name_ordering import by_name
from gift_manager.services import PermissionService


class NewObjectMixin:
    """Form of an object that a gift plan may create, left blank when an existing one is chosen.

    ``values`` are those of the plan form, submitted or initial. Must come first in the bases.
    """

    chooser: str  # field of the plan form that offers the existing objects
    name_fields: tuple[str, ...]  # filled in from the text typed in the chooser
    main_fields: tuple[str, ...]  # always shown, the others are folded
    title: str
    details_title: str
    default_values: dict = {}

    def __init__(self, values, **kwargs):
        is_filled = any(name.startswith(f"{self.prefix}-") for name in values)
        super().__init__(
            values if is_filled else None,
            initial=self.default_values,
            empty_permitted=True,
            use_required_attribute=False,
            **kwargs,
        )

    @property
    def is_requested(self) -> bool:
        return self.is_bound and self.has_changed()

    @property
    def name_field_ids(self) -> str:
        return " ".join(self[name].id_for_label for name in self.name_fields)

    def shown_fields(self) -> list:
        return [self[name] for name in self.main_fields]

    def folded_fields(self) -> list:
        return [bound for bound in self if bound.name not in self.main_fields]

    @property
    def details_open(self) -> bool:
        return self.is_bound and any(
            bound.errors or bound.name in self.changed_data for bound in self.folded_fields()
        )

    def save_owned(self, user) -> Person | Gift | Event:
        """Create the object, owned by ``user``."""
        instance = self.save()
        PermissionService.create_or_update_permission(
            user, instance, permission_level=PermissionLevel.OWNER
        )
        return instance


class NewPersonForm(NewObjectMixin, PersonForm):
    prefix = "new_person"
    chooser = "recipient"
    name_fields = main_fields = ("first_name", "family_name")
    title = gettext_lazy("Or a new person")
    details_title = gettext_lazy("Complete this person")
    field_order = (
        "first_name",
        "family_name",
        "email_address",
        "birthday_day",
        "birthday_month",
        "birthday_year",
        "groups",
        "interests",
        "notes",
    )


class NewGiftForm(NewObjectMixin, GiftForm):
    prefix = "new_gift"
    chooser = "gift"
    name_fields = main_fields = ("name",)
    title = gettext_lazy("Or a new gift")
    details_title = gettext_lazy("Complete this gift")
    field_order = ("name", "price", "url", "tags", "comment")

    class Meta(GiftForm.Meta):
        # The plan has a comment of its own
        labels = {**GiftForm.Meta.labels, "comment": gettext_lazy("Comment on the gift")}
        help_texts = {"comment": gettext_lazy("Shown for every gift plan with this gift.")}

    def __init__(self, values, *, user):
        super().__init__(values)
        self.fields["tags"].queryset = GiftTag.objects.accessible_by(user).order_by(by_name("name"))


class NewEventForm(NewObjectMixin, EventForm):
    prefix = "new_event"
    chooser = "event"
    name_fields = ("name",)
    main_fields = ("name", "date")
    title = gettext_lazy("Or a new event")
    details_title = gettext_lazy("Complete this event")
    default_values = {"schedule_type": Event.ScheduleType.ONE_TIME}
    field_order = ("name", "date", "schedule_type", "recurrence", "comment")

    class Meta(EventForm.Meta):
        # The plan has dates and a comment of its own
        labels = {
            **EventForm.Meta.labels,
            "date": gettext_lazy("Event date"),
            "comment": gettext_lazy("Event comment"),
        }
        help_texts = {}


class GiftPlanCreateForm(RelationForm):
    """Create a gift plan and, in the same save, the objects described for it.

    The initial values may describe them too, under the names of their fields
    (``new_gift-name``).
    """

    class Meta(RelationForm.Meta):
        labels = {
            **RelationForm.Meta.labels,
            "gift": gettext_lazy("Which gift?"),
            "event": gettext_lazy("For which event?"),
        }
        help_texts = {
            "event": gettext_lazy("Optional"),
            "comment": gettext_lazy("Size, color, shop idea…"),
        }

    def __init__(self, data=None, *, user, initial=None, **kwargs):
        values = (initial or {}) if data is None else data
        self.new_person = NewPersonForm(values, user=user)
        self.new_gift = NewGiftForm(values, user=user)
        self.new_event = NewEventForm(values)
        self.new_objects = (self.new_person, self.new_gift, self.new_event)
        super().__init__(data, user=user, initial=initial, **kwargs)
        self.set_gift_placeholders(
            self.fields["gift"].queryset.filter(pk=self.initial.get("gift")).first()
        )
        self.fields["recipient"].label = gettext_lazy("Who is it for?")
        self.fields["recipient"].help_text = ""
        texts = {
            "recipient": (gettext("Choose or type a name"), gettext("No one with this name")),
            "gift": (gettext("Choose or type a gift"), gettext("No gift with this name")),
            "event": (gettext("Choose or type an event"), gettext("No event with this name")),
        }
        for new_object in self.new_objects:
            field = self.fields[new_object.chooser]
            # Nothing is chosen in the list when the object is new
            field.required = False
            placeholder, no_match = texts[new_object.chooser]
            field.widget.attrs.update(
                {
                    "data-create-in": new_object.prefix,
                    "data-placeholder": placeholder,
                    "data-no-match": no_match,
                }
            )

    def _chosen_event(self) -> Event | None:
        event = super()._chosen_event()
        if event is None and self.new_event.is_requested and self.new_event.is_valid():
            return self.new_event.instance
        return event

    def _set_recipient(self, value: str) -> None:
        if value or not self.new_person.is_requested:
            super()._set_recipient(value)
        else:
            self.instance.person = self.new_person.instance

    def is_valid(self) -> bool:
        new_objects_valid = [new_object.is_valid() for new_object in self._requested_objects()]
        return super().is_valid() and all(new_objects_valid)

    def _requested_objects(self) -> list:
        return [new_object for new_object in self.new_objects if new_object.is_requested]

    @property
    def new_object_errors(self) -> bool:
        return any(new_object.errors for new_object in self.new_objects)

    def clean(self):
        cleaned_data = super().clean()
        for new_object in self._requested_objects():
            if cleaned_data.get(new_object.chooser):
                self.add_error(
                    new_object.chooser,
                    gettext("Choose one in the list or create a new one, not both."),
                )
        if (
            not cleaned_data.get("gift")
            and "gift" not in self.errors
            and not self.new_gift.is_requested
        ):
            self.add_error("gift", gettext("Choose a gift or name a new one."))
        return cleaned_data

    @property
    def details_open(self) -> bool:
        """Whether a folded field needs attention, or holds a value the summary does not tell."""
        told = {"status", "is_surprise"}
        names = {*told, "url", "price", "reaction_rating", "reaction_note"}
        if not self.has_event:
            names.add("gift_date")
        return any(
            self[name].errors or (name not in told and self[name].value() not in (None, ""))
            for name in names & self.fields.keys()
        )

    def save(self, *, commit=True):
        """Create the new objects first: sharing the plan then cascades to them."""
        with transaction.atomic():
            for new_object, attribute in (
                (self.new_person, "person"),
                (self.new_gift, "gift"),
                (self.new_event, "event"),
            ):
                # A second save (after commit=False) must not create the object twice
                if new_object.is_requested and not getattr(self.instance, f"{attribute}_id"):
                    setattr(self.instance, attribute, new_object.save_owned(self.user))
            return super().save(commit=commit)
