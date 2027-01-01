"""Forms of the public gift lists: the organizer's pages and the pages of the guests."""

from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy

from gift_manager.public_lists.models import MAX_ITEM_QUANTITY
from gift_manager.public_lists.models import MAX_MESSAGE_LENGTH
from gift_manager.public_lists.models import MAX_NAME_LENGTH
from gift_manager.public_lists.models import PublicList
from gift_manager.public_lists.models import PublicListItem


def _text_input() -> forms.TextInput:
    return forms.TextInput(attrs={"class": "form-control", "autocomplete": "off"})


def _date_input() -> forms.DateInput:
    return forms.DateInput(attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d")


def _textarea(rows: int = 3) -> forms.Textarea:
    return forms.Textarea(attrs={"class": "form-control", "rows": rows})


class QuantityInput(forms.NumberInput):
    """A number with buttons to change it by one, easier than the keyboard on a phone."""

    template_name = "gift_manager/widgets/quantity_input.html"

    def __init__(self):
        super().__init__(attrs={"class": "form-control", "inputmode": "numeric"})


class PublicListForm(forms.ModelForm):
    """Create or edit a list."""

    delivery_address = forms.CharField(
        label=gettext_lazy("Delivery address"),
        required=False,
        max_length=500,
        widget=_textarea(),
        help_text=gettext_lazy(
            "Shown only to the guests who confirmed their email address, on their own page."
        ),
    )

    class Meta:
        model = PublicList
        fields = ("kind", "title", "event_date", "welcome_text", "surprise", "surprise_until")
        widgets = {
            "kind": forms.Select(attrs={"class": "form-select"}),
            "title": _text_input(),
            "event_date": _date_input(),
            "welcome_text": _textarea(),
            "surprise": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "surprise_until": _date_input(),
        }
        help_texts = {
            "welcome_text": gettext_lazy("Shown to the guests at the top of the list."),
            "surprise": gettext_lazy(
                "You do not see what is reserved, nor by whom. This only avoids seeing it by "
                "accident: the page of the guests shows what is taken."
            ),
            "surprise_until": gettext_lazy(
                "Without a date, you see the reservations once you close the list."
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["delivery_address"].initial = self.instance.delivery_address

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("surprise"):
            cleaned["surprise_until"] = None
        return cleaned

    def save(self, commit=True):  # noqa: FBT002 - the signature of ModelForm
        self.instance.delivery_address = self.cleaned_data["delivery_address"]
        return super().save(commit=commit)


class PublicListItemForm(forms.ModelForm):
    """Add a gift to a list, or edit it."""

    link_is_example = forms.TypedChoiceField(
        label=gettext_lazy("The link shows"),
        choices=[
            (False, gettext_lazy("Exactly this product")),
            (True, gettext_lazy("An example")),
        ],
        coerce=lambda value: value == "True",
        empty_value=False,
        required=False,
        widget=forms.RadioSelect(attrs={"class": "form-check-input"}),
    )

    class Meta:
        model = PublicListItem
        fields = (
            "title",
            "description",
            "url",
            "link_is_example",
            "quantity",
            "price",
            "section",
            "priority",
        )
        widgets = {
            "title": _text_input(),
            "description": _textarea(),
            "url": forms.URLInput(attrs={"class": "form-control", "autocomplete": "off"}),
            "quantity": QuantityInput(),
            "price": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "section": _text_input(),
            "priority": forms.Select(attrs={"class": "form-select"}),
        }
        help_texts = {
            "url": gettext_lazy("Without a link, the gift is a general idea."),
            "quantity": gettext_lazy("How many you would like. Guests share them out."),
            "section": gettext_lazy('Groups the gifts of a long list, such as "Bedroom".'),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The limits of the database column are wider than the ones of the model
        self.fields["quantity"].widget.attrs.update(min=1, max=MAX_ITEM_QUANTITY)


class GuestNameForm(forms.Form):
    """Say who the guest is for the organizer."""

    name = forms.CharField(
        label=gettext_lazy("Your name"),
        max_length=MAX_NAME_LENGTH,
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "name"}),
    )


class ReservationForm(GuestNameForm):
    """Reserve an item of a list, without an account."""

    field_order = ("quantity", "name", "email", "message")

    quantity = forms.IntegerField(
        label=gettext_lazy("How many do you offer?"),
        min_value=1,
        max_value=MAX_ITEM_QUANTITY,
        initial=1,
        widget=QuantityInput(),
    )
    email = forms.EmailField(
        label=gettext_lazy("Your email"),
        widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "email"}),
        help_text=gettext_lazy(
            "To confirm your reservation and find it again. The organizer does not see it."
        ),
    )
    message = forms.CharField(
        label=gettext_lazy("A message for the organizer"),
        required=False,
        max_length=MAX_MESSAGE_LENGTH,
        widget=_textarea(rows=2),
    )

    def __init__(self, *args, item, asks_name: bool, asks_email: bool, **kwargs):
        super().__init__(*args, **kwargs)
        if item.quantity == 1:
            self.fields["quantity"].widget = forms.HiddenInput()
        else:
            self.fields["quantity"].widget.attrs["max"] = item.remaining
        if not asks_name:
            del self.fields["name"]
        if not asks_email:
            del self.fields["email"]


class QuantityForm(forms.Form):
    """Change how many a guest offers."""

    quantity = forms.IntegerField(
        label=gettext_lazy("How many do you offer?"),
        min_value=1,
        max_value=MAX_ITEM_QUANTITY,
        widget=QuantityInput(),
    )
