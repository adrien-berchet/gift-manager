"""Forms of the expected recipients controls on the event page."""

import uuid

from django import forms
from django.utils.translation import gettext_lazy as _

from gift_manager.expected_recipients.models import MAX_DASHBOARD_WINDOW_DAYS
from gift_manager.expected_recipients.models import MIN_DASHBOARD_WINDOW_DAYS
from gift_manager.forms import person_group_choices
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.name_ordering import by_name

INVALID_RECIPIENT = _("Choose a valid recipient.")


class RecipientsField(forms.MultipleChoiceField):
    """Typed ``person:<id>`` / ``group:<id>`` values, checked by the form against access.

    The offered choices leave out who is already expected, yet those values stay valid: see
    ``AddExpectedRecipientsForm``.
    """

    def valid_value(self, _value) -> bool:
        return True


class AddExpectedRecipientsForm(forms.Form):
    """Add one or more people or groups the user can see.

    Every person or group the user can see is accepted, so adding one already expected (a double
    click, a stale page, "Always expect") is harmless; only the others are offered. A group is
    expected itself, not its members (see ``AddExpectedGroupForm`` for those).
    """

    recipients = RecipientsField(
        label=_("Add recipients"),
        widget=forms.SelectMultiple(attrs={"class": "form-select", "size": "8"}),
        error_messages={"required": _("Choose at least one person or group.")},
    )

    def __init__(self, *args, user, expected_people=(), expected_groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        people = (
            Person.objects.accessible_by(user)
            .exclude(pk__in=[person.pk for person in expected_people])
            .order_by(by_name("first_name"), by_name("family_name"))
        )
        groups = (
            PersonGroup.objects.accessible_by(user)
            .exclude(pk__in=[group.pk for group in expected_groups])
            .order_by(by_name("name"))
        )
        self.fields["recipients"].choices = person_group_choices(people, groups)

    def clean_recipients(self) -> dict:
        """Return the chosen ``people`` and ``groups``, all of them visible to the user."""
        ids = {"person": set(), "group": set()}
        for value in self.cleaned_data["recipients"]:
            kind, _separator, object_id = value.partition(":")
            try:
                ids[kind].add(uuid.UUID(object_id))
            except (KeyError, ValueError):
                raise forms.ValidationError(INVALID_RECIPIENT) from None
        people = list(Person.objects.accessible_by(self.user).filter(person_id__in=ids["person"]))
        groups = list(
            PersonGroup.objects.accessible_by(self.user).filter(group_id__in=ids["group"])
        )
        if len(people) != len(ids["person"]) or len(groups) != len(ids["group"]):
            raise forms.ValidationError(INVALID_RECIPIENT)
        return {"people": people, "groups": groups}


class AddExpectedGroupForm(forms.Form):
    """Add the current members of a group the user can see."""

    group = forms.ModelChoiceField(
        queryset=PersonGroup.objects.none(),
        to_field_name="group_id",
        label=_("Add a group's members"),
        empty_label=_("Choose a group"),
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["group"].queryset = PersonGroup.objects.accessible_by(user).order_by(
            by_name("name")
        )


class ExpectedWindowForm(forms.Form):
    """How many days before the event its missing plans show on the dashboard."""

    days = forms.IntegerField(
        label=_("Show on the dashboard"),
        min_value=MIN_DASHBOARD_WINDOW_DAYS,
        max_value=MAX_DASHBOARD_WINDOW_DAYS,
        widget=forms.NumberInput(attrs={"class": "form-control", "inputmode": "numeric"}),
    )
