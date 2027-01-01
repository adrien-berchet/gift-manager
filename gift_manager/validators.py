"""Reusable field validators."""

import re
from datetime import date
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy

ALLOWED_URL_SCHEMES = frozenset({"http", "https"})
# Years a plan can be for: a birthday has no first or last occurrence
PLAN_YEARS = range(1900, 2100)


def validate_http_url(value: str) -> None:
    """Reject anything that is not an absolute http(s) URL with a host."""
    try:
        parts = urlsplit(value)
        hostname = parts.hostname
    except ValueError:
        raise ValidationError(gettext_lazy("Enter a valid http or https URL.")) from None
    # Credentials in the URL ("https://shop.example@evil.example") disguise the real host
    if parts.scheme.lower() not in ALLOWED_URL_SCHEMES or not hostname or "@" in parts.netloc:
        raise ValidationError(gettext_lazy("Enter a valid http or https URL."))


def validate_iban(value: str) -> None:
    """Check an IBAN written without spaces, with the check digits that catch a typing error."""
    if re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", value):
        # ISO 13616: country and check digits go last, letters count from A = 10
        digits = "".join(str(int(character, 36)) for character in value[4:] + value[:4])
        if int(digits) % 97 == 1:
            return
    raise ValidationError(gettext_lazy("Enter a valid IBAN."))


def parse_day(value) -> date | None:
    """Return a form value as a date, or None when it is empty or not a date a plan can have."""
    try:
        day = value if isinstance(value, date) else date.fromisoformat(value or "")
        validate_year(day)
    except (ValueError, ValidationError):
        return None
    return day


def validate_year(day: date) -> None:
    """Refuse the dates whose neighbouring occasions may not exist, such as in the year 9999."""
    if day.year not in PLAN_YEARS:
        raise ValidationError(
            gettext("Enter a date between %(first)s and %(last)s."),
            params={"first": PLAN_YEARS[0], "last": PLAN_YEARS[-1]},
        )
