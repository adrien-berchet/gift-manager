"""Responses of the standalone pages that a secret link opens without login."""

from django.http import HttpResponse
from django.http import HttpResponseRedirect

# Some of these pages hold forms: with "no-referrer", browsers send "Origin: null" on their POST
# and the CSRF check refuses them. "strict-origin" never sends the path (where the secret token
# is) to anyone, only the site's origin, so the token does not leak either.
PERSONAL_PAGE_REFERRER_POLICY = "strict-origin"


def private(response: HttpResponse, *, referrer_policy: str = "no-referrer") -> HttpResponse:
    """Mark a response as private: no cache, no referrer path, no indexing."""
    response["Cache-Control"] = "private, no-store"
    response["Referrer-Policy"] = referrer_policy
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def see_other(url: str) -> HttpResponse:
    """Redirect after a POST of a personal page, without leaking it anywhere."""
    response = HttpResponseRedirect(url)
    response.status_code = 303
    return private(response)
