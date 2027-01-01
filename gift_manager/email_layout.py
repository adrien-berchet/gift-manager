"""What the layout of the HTML emails needs (``email/base.html``)."""

from collections.abc import Callable

from django.templatetags.static import static
from django.utils.translation import get_language


def layout_context(build_absolute_uri: Callable[[str], str]) -> dict[str, str]:
    """Return the values that every email template shares, in the active language."""
    return {
        "logo_url": build_absolute_uri(static("gift_manager/images/gift.png")),
        "LANGUAGE_CODE": get_language(),
    }
