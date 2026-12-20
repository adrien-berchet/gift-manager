"""Form to create an agent token."""

from datetime import timedelta

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy

from gift_manager.mcp.models import AgentToken

NEVER = "never"
EXPIRY_CHOICES = [
    ("30", gettext_lazy("In 30 days")),
    ("90", gettext_lazy("In 90 days")),
    ("365", gettext_lazy("In 1 year")),
    (NEVER, gettext_lazy("Never")),
]


class AgentTokenForm(forms.Form):
    """Name a new agent token and choose when it expires."""

    name = forms.CharField(
        label=gettext_lazy("Agent name"),
        max_length=AgentToken.NAME_MAX_LENGTH,
        help_text=gettext_lazy("For example, the app or computer that will use it."),
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "off"}),
    )
    expires_in = forms.ChoiceField(
        label=gettext_lazy("Expires"),
        choices=EXPIRY_CHOICES,
        initial="90",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def expires_at(self):
        """Return the expiry date of the token to create, or None for a token that never expires."""
        choice = self.cleaned_data["expires_in"]
        if choice == NEVER:
            return None
        return timezone.now() + timedelta(days=int(choice))
