"""Managing a user's expected recipients of an event from the event page.

Expected recipients are private to their owner: any user who can see the event manages their
own list, and nobody else's. Events are looked up through ``Event.objects.accessible_by`` (404
otherwise; the Birthday event has no expected recipients). HTMX requests (the event panel) get
the refreshed recipients section, with 422 when the input is refused; other requests are
redirected to the event page, at the occurrence they came from.
"""

from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from gift_manager.expected_recipients import service
from gift_manager.expected_recipients.forms import AddExpectedGroupForm
from gift_manager.expected_recipients.forms import AddExpectedRecipientsForm
from gift_manager.expected_recipients.forms import ExpectedWindowForm
from gift_manager.expected_recipients.status import build_event_recipient_status
from gift_manager.models import Event
from gift_manager.models import Person
from gift_manager.models import PersonGroup

SECTION_TEMPLATE = "gift_manager/includes/event_recipient_status.html"


def manage_forms(user, status, **bound) -> dict:
    """Return the forms of the managing controls, unbound unless given in ``bound``."""
    return {
        "add_recipients_form": bound.get("add_recipients_form")
        or AddExpectedRecipientsForm(
            user=user,
            expected_people=status.expected_people,
            expected_groups=status.expected_groups,
            auto_id="id_recipients_%s",
        ),
        "add_group_form": bound.get("add_group_form")
        or AddExpectedGroupForm(user=user, auto_id="id_group_%s"),
        "window_form": bound.get("window_form")
        or ExpectedWindowForm(
            initial={"days": status.dashboard_window_days}, auto_id="id_window_%s"
        ),
    }


def _event_or_404(request, pk) -> Event:
    event = get_object_or_404(Event.objects.accessible_by(request.user), event_id=pk)
    if not service.supports_expected_recipients(event):
        raise Http404
    return event


def _occurrence(request) -> date | None:
    return service.parse_occurrence(request.POST.get(service.OCCURRENCE_PARAM))


def _safe_back_url(request) -> str | None:
    """Return the panel's Back link sent with the form, when it points into this site."""
    back = request.POST.get("back", "")
    if back and url_has_allowed_host_and_scheme(
        back, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return back
    return None


def _respond(request, event, *, refused: bool = False, **bound) -> HttpResponse:
    """Return the refreshed section (HTMX) or redirect to the event page (anything else)."""
    occurrence = _occurrence(request)
    if request.headers.get("HX-Request") != "true":
        for form in bound.values():
            for errors in form.errors.values():
                for error in errors:
                    messages.error(request, error)
        url = reverse("gift_manager:event_detail", kwargs={"pk": event.event_id})
        if occurrence is not None:
            url += f"?{service.OCCURRENCE_PARAM}={occurrence.isoformat()}"
        return redirect(url)

    status = build_event_recipient_status(request.user, event, timezone.localdate(), occurrence)
    context = {
        "status": status,
        "full_page_detail": False,
        "back_url": _safe_back_url(request),
        "keep_manage_open": request.POST.get("keep_manage_open") == "1",
        **manage_forms(request.user, status, **bound),
    }
    return render(request, SECTION_TEMPLATE, context, status=422 if refused else 200)


@login_required
@require_POST
def expected_recipients_add(request, pk):
    """Add one or more people or groups (also "Always expect" from a covered row)."""
    event = _event_or_404(request, pk)
    form = AddExpectedRecipientsForm(
        request.POST,
        user=request.user,
        expected_people=service.expected_people(request.user, event),
        expected_groups=service.expected_groups(request.user, event),
        auto_id="id_recipients_%s",
    )
    if not form.is_valid():
        return _respond(request, event, refused=True, add_recipients_form=form)
    chosen = form.cleaned_data["recipients"]
    with transaction.atomic():
        service.add_people(request.user, event, chosen["people"])
        service.add_groups(request.user, event, chosen["groups"])
    return _respond(request, event)


@login_required
@require_POST
def expected_recipients_add_group(request, pk):
    """Add the current members of a group, expanded once through its subgroups."""
    event = _event_or_404(request, pk)
    form = AddExpectedGroupForm(request.POST, user=request.user, auto_id="id_group_%s")
    if not form.is_valid():
        return _respond(request, event, refused=True, add_group_form=form)
    service.add_group_members(request.user, event, form.cleaned_data["group"])
    return _respond(request, event)


@login_required
@require_POST
def expected_recipients_remove(request, pk, person_id):
    """Stop expecting a person; their gift plans are never changed."""
    event = _event_or_404(request, pk)
    person = get_object_or_404(Person.objects.accessible_by(request.user), person_id=person_id)
    service.remove_person(request.user, event, person)
    return _respond(request, event)


@login_required
@require_POST
def expected_recipients_remove_group(request, pk, group_id):
    """Stop expecting a group; its gift plans are never changed."""
    event = _event_or_404(request, pk)
    group = get_object_or_404(PersonGroup.objects.accessible_by(request.user), group_id=group_id)
    service.remove_group(request.user, event, group)
    return _respond(request, event)


@login_required
@require_POST
def expected_recipients_window(request, pk):
    """Change how many days before the event its missing plans show on the dashboard."""
    event = _event_or_404(request, pk)
    form = ExpectedWindowForm(request.POST, auto_id="id_window_%s")
    if not form.is_valid():
        return _respond(request, event, refused=True, window_form=form)
    service.set_window(request.user, event, form.cleaned_data["days"])
    return _respond(request, event)
