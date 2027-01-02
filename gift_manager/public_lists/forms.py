"""Forms of the public gift lists: the organizer's pages and the pages of the guests."""

from __future__ import annotations

from decimal import Decimal

from django import forms
from django.contrib.auth.models import User
from django.utils.translation import gettext_lazy

from gift_manager.name_ordering import by_name
from gift_manager.public_lists.models import MAX_ITEM_QUANTITY
from gift_manager.public_lists.models import MAX_MESSAGE_LENGTH
from gift_manager.public_lists.models import MAX_NAME_LENGTH
from gift_manager.public_lists.models import PublicList
from gift_manager.public_lists.models import PublicListItem
from gift_manager.public_lists.models import PublicListReservation
from gift_manager.validators import validate_http_url
from gift_manager.validators import validate_iban


def _text_input() -> forms.TextInput:
    return forms.TextInput(attrs={"class": "form-control", "autocomplete": "off"})


def _date_input() -> forms.DateInput:
    return forms.DateInput(attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d")


def _textarea(rows: int = 3) -> forms.Textarea:
    return forms.Textarea(attrs={"class": "form-control", "rows": rows})


def _amount_input() -> forms.NumberInput:
    return forms.NumberInput(
        attrs={"class": "form-control", "step": "0.01", "min": "0", "inputmode": "decimal"}
    )


class QuantityInput(forms.NumberInput):
    """A number with buttons to change it by one, easier than the keyboard on a phone."""

    template_name = "gift_manager/widgets/quantity_input.html"

    def __init__(self):
        super().__init__(attrs={"class": "form-control", "inputmode": "numeric"})


class PublicListForm(forms.ModelForm):
    """Create or edit a list."""

    # Stored encoded: the model only gives them as properties
    ENCODED_FIELDS = ("delivery_address", "iban", "account_holder", "payment_url")

    delivery_address = forms.CharField(
        label=gettext_lazy("Delivery address"),
        required=False,
        max_length=500,
        widget=_textarea(),
        help_text=gettext_lazy(
            "Shown only to the guests who confirmed their email address, on their own page."
        ),
    )
    iban = forms.CharField(
        label=gettext_lazy("IBAN"), required=False, max_length=50, widget=_text_input()
    )
    account_holder = forms.CharField(
        label=gettext_lazy("Account holder"),
        required=False,
        max_length=MAX_NAME_LENGTH,
        widget=_text_input(),
        help_text=gettext_lazy(
            "The exact name on the account: banks compare it with the IBAN before a transfer."
        ),
    )
    payment_url = forms.URLField(
        label=gettext_lazy("Payment link"),
        required=False,
        max_length=500,
        validators=[validate_http_url],
        widget=forms.URLInput(attrs={"class": "form-control", "autocomplete": "off"}),
        help_text=gettext_lazy("A link to your own page on PayPal or another service."),
    )

    class Meta:
        model = PublicList
        fields = (
            "kind",
            "title",
            "event_date",
            "welcome_text",
            "co_organizer",
            "surprise",
            "surprise_until",
        )
        widgets = {
            "kind": forms.Select(attrs={"class": "form-select"}),
            "title": _text_input(),
            "event_date": _date_input(),
            "welcome_text": _textarea(),
            "co_organizer": forms.Select(attrs={"class": "form-select"}),
            "surprise": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "surprise_until": _date_input(),
        }
        help_texts = {
            "welcome_text": gettext_lazy("Shown to the guests at the top of the list."),
            "co_organizer": gettext_lazy(
                "One of your friends on Gift Manager, who then does everything you do except "
                "delete the list. They also see and change the payment details."
            ),
            "surprise": gettext_lazy(
                "You do not see what is reserved, nor by whom. This only avoids seeing it by "
                "accident: the page of the guests shows what is taken."
            ),
            "surprise_until": gettext_lazy(
                "Without a date, you see the reservations once you close the list."
            ),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.organizer != user:
            del self.fields["co_organizer"]
        else:
            friends = User.objects.filter(profile__friends=user.profile)
            self.fields["co_organizer"].queryset = friends.order_by(by_name("username"))
            self.fields["co_organizer"].empty_label = gettext_lazy("Nobody")
            self.fields["co_organizer"].label_from_instance = lambda friend: (
                friend.get_full_name() or friend.username
            )
        for name in self.ENCODED_FIELDS:
            self.fields[name].initial = getattr(self.instance, name)

    def clean_iban(self):
        iban = "".join(self.cleaned_data["iban"].split()).upper()
        if iban:
            validate_iban(iban)
        return iban

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("surprise"):
            cleaned["surprise_until"] = None
        if cleaned.get("iban") and not cleaned.get("account_holder"):
            self.add_error(
                "account_holder", gettext_lazy("Give the name of the holder of this account.")
            )
        return cleaned

    def save(self, commit=True):  # noqa: FBT002 - the signature of ModelForm
        for name in self.ENCODED_FIELDS:
            setattr(self.instance, name, self.cleaned_data[name])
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
            "accepts_contributions",
            "section",
            "priority",
        )
        widgets = {
            "title": _text_input(),
            "description": _textarea(),
            "url": forms.URLInput(attrs={"class": "form-control", "autocomplete": "off"}),
            "quantity": QuantityInput(),
            "price": _amount_input(),
            "accepts_contributions": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "section": _text_input(),
            "priority": forms.Select(attrs={"class": "form-select"}),
        }
        help_texts = {
            "url": gettext_lazy("Without a link, the gift is a general idea."),
            "quantity": gettext_lazy("How many you would like. Guests share them out."),
            "accepts_contributions": gettext_lazy(
                "Several guests share the price, for a quantity of 1. Without a price, the gift "
                "is a pot: everyone gives what they want."
            ),
            "section": gettext_lazy('Groups the gifts of a long list, such as "Bedroom".'),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The limits of the database column are wider than the ones of the model
        self.fields["quantity"].widget.attrs.update(min=1, max=MAX_ITEM_QUANTITY)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("accepts_contributions"):
            if cleaned.get("quantity", 1) > 1:
                self.add_error(
                    "quantity", gettext_lazy("Guests can only contribute to a quantity of 1.")
                )
            if cleaned.get("price") == 0:
                self.add_error(
                    "price", gettext_lazy("Leave the price empty to let guests give any amount.")
                )
        return cleaned


class GuestNameForm(forms.Form):
    """Say who the guest is for the organizer."""

    name = forms.CharField(
        label=gettext_lazy("Your name"),
        max_length=MAX_NAME_LENGTH,
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "name"}),
    )


def _amount_field() -> forms.DecimalField:
    amount = PublicListReservation._meta.get_field("amount")  # noqa: SLF001
    return forms.DecimalField(
        label=gettext_lazy("Your contribution"),
        min_value=Decimal("0.01"),
        max_digits=amount.max_digits,
        decimal_places=amount.decimal_places,
        widget=_amount_input(),
    )


class ReservationForm(GuestNameForm):
    """Reserve an item of a list or contribute to it, without an account."""

    field_order = ("quantity", "amount", "name", "email", "message")

    quantity = forms.IntegerField(
        label=gettext_lazy("How many do you offer?"),
        min_value=1,
        max_value=MAX_ITEM_QUANTITY,
        initial=1,
        widget=QuantityInput(),
    )
    amount = _amount_field()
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

    def __init__(self, *args, item, contributes: bool, asks_name: bool, asks_email: bool, **kwargs):
        super().__init__(*args, **kwargs)
        del self.fields["quantity" if contributes else "amount"]
        if contributes:
            if item.price is not None:
                self.fields["amount"].widget.attrs["max"] = item.left_to_fund
        elif item.quantity == 1:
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


class AmountForm(forms.Form):
    """Change how much a guest contributes."""

    amount = _amount_field()
