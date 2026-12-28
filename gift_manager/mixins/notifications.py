"""Notification helpers for Django views."""

import json

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect


def settings_form_response(request, message, *, redirect_to, ok=True, content=""):
    """Answer a settings form post.

    An HTMX post gets a toast and nothing to swap in place of the form, so the page is neither
    reloaded nor moved (422 for refused values). ``content`` holds the out-of-band fragments that
    a successful save changes elsewhere on the page. Any other post keeps the classic behaviour:
    a flash message and a redirect.
    """
    if request.headers.get("HX-Request") == "true":
        # HTMX ignores the body of a 204
        success_status = 200 if content else 204
        response = HttpResponse(content, status=success_status if ok else 422)
        response["HX-Trigger"] = json.dumps(
            {"showNotification": {"message": str(message), "type": "success" if ok else "error"}}
        )
        return response
    (messages.success if ok else messages.error)(request, message)
    return redirect(redirect_to)
