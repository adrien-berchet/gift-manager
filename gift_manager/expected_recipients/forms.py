"""Forms of the expected recipients controls on the event page."""

from django import forms
from django.utils.translation import gettext_lazy as _

from gift_manager.expected_recipients.models import MAX_DASHBOARD_WINDOW_DAYS
from gift_manager.expected_recipients.models import MIN_DASHBOARD_WINDOW_DAYS
from gift_manager.models import Person
from gift_manager.models import PersonGroup


class AddExpectedPeopleForm(forms.Form):
    """Add one or more people the user can see.

    Every person the user can see is accepted, so adding someone already expected (a double
    click, a stale page, "Always expect") is harmless; only the others are offered.
    """

    people = forms.ModelMultipleChoiceField(
        queryset=Person.objects.none(),
        to_field_name="person_id",
        label=_("Add people"),
        widget=forms.SelectMultiple(attrs={"class": "form-select", "size": "6"}),
        error_messages={"required": _("Choose at least one person.")},
    )

    def __init__(self, *args, user, expected_ids=(), **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["people"]
        field.queryset = Person.objects.accessible_by(user).order_by("first_name", "family_name")
        field.widget.choices = [
            (person.person_id, str(person))
            for person in field.queryset.exclude(pk__in=list(expected_ids))
        ]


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
        self.fields["group"].queryset = PersonGroup.objects.accessible_by(user).order_by("name")


class ExpectedWindowForm(forms.Form):
    """How many days before the event its missing plans show on the dashboard."""

    days = forms.IntegerField(
        label=_("Show on the dashboard"),
        min_value=MIN_DASHBOARD_WINDOW_DAYS,
        max_value=MAX_DASHBOARD_WINDOW_DAYS,
        widget=forms.NumberInput(attrs={"class": "form-control", "inputmode": "numeric"}),
    )
