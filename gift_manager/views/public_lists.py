"""Public gift list views.

Organizer pages are behind login and scoped to the lists the user organizes. The pages of the
guests are opened by a secret token, without login, as standalone pages: the page of a list says
what is taken but never by whom, and the page of a guest shows their own reservations only.
"""

from __future__ import annotations

from functools import wraps
from typing import TYPE_CHECKING

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count
from django.db.models import Prefetch
from django.db.models import Q
from django.http import Http404
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods
from django.views.decorators.http import require_POST
from django.views.decorators.http import require_safe

from gift_manager.invitations import best_email_for_account
from gift_manager.public_lists import emails
from gift_manager.public_lists import service
from gift_manager.public_lists.forms import AmountForm
from gift_manager.public_lists.forms import GuestNameForm
from gift_manager.public_lists.forms import PublicListForm
from gift_manager.public_lists.forms import PublicListItemForm
from gift_manager.public_lists.forms import QuantityForm
from gift_manager.public_lists.forms import ReservationForm
from gift_manager.public_lists.models import PublicList
from gift_manager.public_lists.models import PublicListGuest
from gift_manager.public_lists.models import PublicListItem
from gift_manager.public_lists.models import PublicListReservation
from gift_manager.public_lists.service import PublicListError
from gift_manager.views.private_pages import PERSONAL_PAGE_REFERRER_POLICY
from gift_manager.views.private_pages import private
from gift_manager.views.private_pages import see_other

if TYPE_CHECKING:
    from collections.abc import Callable

# The guests this browser confirmed: the token of their page, by list
GUESTS_SESSION_KEY = "public_list_guests"
# The reservations this browser asked for and did not confirm yet, by gift
REQUESTS_SESSION_KEY = "public_list_requests"
# Set on the address of the list once a reservation waits for its confirmation
CHECK_EMAIL_PARAM = "check_email"
# Set on the address of the personal page once the guest confirmed
CONFIRMED_PARAM = "confirmed"


# ---------------------------------------------------------------------------
# Organizer pages
# ---------------------------------------------------------------------------


def _get_list(request, list_id) -> PublicList:
    """Return a list the user organizes, or 404 (never 403)."""
    return get_object_or_404(service.organized_by(request.user), list_id=list_id)


def _get_item(public_list: PublicList, item_id) -> PublicListItem:
    return get_object_or_404(public_list.items.filter(removed=False), item_id=item_id)


def _to_detail(public_list: PublicList) -> HttpResponse:
    return redirect("gift_manager:public_list_detail", list_id=public_list.list_id)


@login_required
@require_safe
def public_lists(request):
    """List the public lists the user organizes."""
    lists = service.organized_by(request.user).annotate(
        item_count=Count("items", filter=Q(items__removed=False))
    )
    return render(request, "gift_manager/public_lists/list_index.html", {"lists": lists})


def _list_form_page(request, form, public_list=None) -> HttpResponse:
    return render(
        request,
        "gift_manager/public_lists/list_form.html",
        {"form": form, "public_list": public_list},
    )


@login_required
@require_http_methods(["GET", "POST"])
def public_list_create(request):
    """Create a list, as a draft."""
    form = PublicListForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.instance.organizer = request.user
        form.instance.currency = request.user.profile.currency
        return _to_detail(form.save())
    return _list_form_page(request, form)


@login_required
@require_http_methods(["GET", "POST"])
def public_list_edit(request, list_id):
    public_list = _get_list(request, list_id)
    form = PublicListForm(request.POST or None, instance=public_list)
    if request.method == "POST" and form.is_valid():
        return _to_detail(form.save())
    return _list_form_page(request, form, public_list)


@login_required
@require_safe
def public_list_detail(request, list_id):
    """Show the gifts and, unless the organizer wants a surprise, who takes care of them."""
    public_list = _get_list(request, list_id)
    items = public_list.items.for_display()
    hides_reservations = public_list.hides_reservations
    if hides_reservations:
        items = items.filter(removed=False)
    else:
        # A removed gift only matters to those who reserved it
        items = items.exclude(removed=True, taken=0, promised=0).prefetch_related(
            Prefetch(
                "reservations",
                queryset=PublicListReservation.objects.holding().select_related("guest"),
                to_attr="held_reservations",
            )
        )
    return render(
        request,
        "gift_manager/public_lists/list_detail.html",
        {
            "public_list": public_list,
            "items": items,
            "hides_reservations": hides_reservations,
            "needs_payment_details": not public_list.has_payment_details
            and public_list.items.filter(removed=False, accepts_contributions=True).exists(),
            "shared_url": request.build_absolute_uri(_shared_url(public_list)),
        },
    )


def _list_action(action: Callable[[PublicList], None]) -> Callable:
    """Wrap a POST that changes the whole list and goes back to it."""

    @wraps(action)
    @login_required
    @require_POST
    def view(request, list_id) -> HttpResponse:
        public_list = _get_list(request, list_id)
        action(public_list)
        return _to_detail(public_list)

    return view


public_list_open = _list_action(service.open_list)
public_list_close = _list_action(service.close_list)
public_list_regenerate_link = _list_action(service.regenerate_link)


@login_required
@require_POST
def public_list_delete(request, list_id):
    _get_list(request, list_id).delete()
    messages.success(request, gettext("List deleted."))
    return redirect("gift_manager:public_lists")


def _item_form_page(request, form, public_list, item=None) -> HttpResponse:
    return render(
        request,
        "gift_manager/public_lists/item_form.html",
        {"form": form, "public_list": public_list, "item": item},
    )


@login_required
@require_http_methods(["GET", "POST"])
def public_list_item_add(request, list_id):
    public_list = _get_list(request, list_id)
    form = PublicListItemForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.instance.public_list = public_list
        form.save()
        return _to_detail(public_list)
    return _item_form_page(request, form, public_list)


def _tell_guests(request, item: PublicListItem) -> None:
    """Email the guests who reserved a gift that changed.

    The organizer is told too, unless they do not want to know that the gift was reserved.
    """
    told = emails.tell_item_changed(item, request.build_absolute_uri)
    if told and not item.public_list.hides_reservations:
        messages.info(
            request,
            ngettext(
                "%(count)d guest who reserved this gift was told by email.",
                "%(count)d guests who reserved this gift were told by email.",
                told,
            )
            % {"count": told},
        )


@login_required
@require_http_methods(["GET", "POST"])
def public_list_item_edit(request, list_id, item_id):
    public_list = _get_list(request, list_id)
    item = _get_item(public_list, item_id)
    form = PublicListItemForm(request.POST or None, instance=item)
    if request.method == "POST" and form.is_valid():
        if service.update_item(item):
            _tell_guests(request, item)
        return _to_detail(public_list)
    return _item_form_page(request, form, public_list, item)


@login_required
@require_POST
def public_list_item_remove(request, list_id, item_id):
    public_list = _get_list(request, list_id)
    item = _get_item(public_list, item_id)
    service.remove_item(item)
    if item.removed:
        _tell_guests(request, item)
    messages.success(request, gettext("Gift removed from the list."))
    return _to_detail(public_list)


def _promise_action(action: Callable) -> Callable:
    """Wrap a POST of the organizer on a contribution, which they must be allowed to see."""

    @wraps(action)
    @login_required
    @require_POST
    def view(request, list_id, reservation_id) -> HttpResponse:
        public_list = _get_list(request, list_id)
        if public_list.hides_reservations:
            raise Http404
        promise = get_object_or_404(
            PublicListReservation.objects.select_related("item", "guest__public_list"),
            item__public_list=public_list,
            reservation_id=reservation_id,
            amount__isnull=False,
            confirmed_at__isnull=False,
        )
        try:
            action(request, promise)
        except PublicListReservation.DoesNotExist:  # cancelled meanwhile by the guest
            raise Http404 from None
        except PublicListError as error:
            messages.error(request, error.message)
        return _to_detail(public_list)

    return view


@_promise_action
def public_list_mark_received(request, promise):
    PublicListReservation.objects.filter(pk=promise.pk).update(
        received=request.POST.get("received") == "1"
    )


@_promise_action
def public_list_cancel_promise(request, promise):
    service.cancel_promise(promise)
    if emails.tell_promise_cancelled(promise, request.build_absolute_uri):
        messages.success(request, gettext("Contribution cancelled. The guest was told by email."))
    else:
        messages.success(request, gettext("Contribution cancelled. The guest was not told."))


# ---------------------------------------------------------------------------
# Page of a list, for its guests (no login)
# ---------------------------------------------------------------------------


def _shared_url(public_list: PublicList) -> str:
    return reverse("gift_manager:public_list_shared", args=[public_list.token])


def _guest_url(guest: PublicListGuest) -> str:
    return reverse("gift_manager:public_list_guest", args=[guest.token])


def _render_guest_page(request, template: str, context: dict, *, status: int = 200) -> HttpResponse:
    return private(
        render(request, template, context, status=status),
        referrer_policy=PERSONAL_PAGE_REFERRER_POLICY,
    )


def _shared_list(request, token: str) -> PublicList:
    """Return the list of a link, or 404. Only its organizer sees a draft."""
    public_list = get_object_or_404(
        PublicList.objects.select_related("organizer"), token=token, organizer__is_active=True
    )
    if public_list.is_draft and request.user != public_list.organizer:
        raise Http404
    return public_list


def _remember_guest(request, guest: PublicListGuest) -> None:
    """Let this browser reserve again without an email."""
    guests = request.session.get(GUESTS_SESSION_KEY, {})
    request.session[GUESTS_SESSION_KEY] = {**guests, str(guest.public_list_id): guest.token}


def _known_guest(request, public_list: PublicList) -> tuple[PublicListGuest | None, str]:
    """Return the confirmed guest of this browser and the verified address of the account.

    Either one is enough to reserve without confirming an email.
    """
    token = request.session.get(GUESTS_SESSION_KEY, {}).get(str(public_list.pk))
    if token:
        guest = public_list.guests.filter(token=token, confirmed_at__isnull=False).first()
        if guest is not None:
            return guest, ""
    email = ""
    if request.user.is_authenticated:
        email = best_email_for_account(request.user) or ""
    guest = service.find_guest(public_list, email) if email else None
    # Anyone may have typed the name of a guest who did not confirm: ask for it again
    return (guest if guest and guest.confirmed_at else None), email


def _own_requests(request, public_list: PublicList) -> dict[int, PublicListReservation]:
    """Return what this browser asked for and did not confirm yet, by gift."""
    asked = request.session.get(REQUESTS_SESSION_KEY, {}).values()
    reservations = PublicListReservation.objects.filter(
        reservation_id__in=asked, item__public_list=public_list, confirmed_at__isnull=True
    )
    return {reservation.item_id: reservation for reservation in reservations}


@require_safe
def public_list_shared(request, token):
    """Show what the list holds and what is left. The organizer gets a preview."""
    public_list = _shared_list(request, token)
    is_organizer = request.user == public_list.organizer
    items = public_list.items.filter(removed=False).for_display()
    requests = _own_requests(request, public_list)
    for item in items:
        own = requests.get(item.pk)
        # Once lapsed, the gift can be reserved again like any other
        item.own_request = own if own and own.is_held else None
    return _render_guest_page(
        request,
        "gift_manager/public_lists/shared_list.html",
        {
            "public_list": public_list,
            "items": items,
            "is_organizer": is_organizer,
            "hides_reservations": is_organizer and public_list.hides_reservations,
            "guest": _known_guest(request, public_list)[0],
            "check_email": CHECK_EMAIL_PARAM in request.GET,
        },
    )


def _reserve(request, item, guest, form, account_email, replaces) -> PublicListGuest | None:
    """Reserve an item; return the guest whose page to show, or None when an email was sent."""
    public_list = item.public_list
    data = form.cleaned_data
    confirmed = guest is not None or bool(account_email)
    with transaction.atomic():
        if guest is None:
            guest = service.get_guest(
                public_list,
                name=data["name"],
                email=account_email or data["email"],
                confirmed=confirmed,
            )
        reservation = service.reserve(
            item,
            guest,
            quantity=data.get("quantity", 0),
            amount=data.get("amount"),
            message=data["message"],
            confirmed=confirmed,
            replaces=replaces,
        )
        if confirmed:
            return guest
        # The address set by the web server: a visitor can choose the other forwarded addresses
        visitor = request.headers.get("X-Real-IP") or request.META["REMOTE_ADDR"]
        emails.count_email(guest, visitor)
    if not emails.send_confirmation(reservation, request.build_absolute_uri):
        reservation.delete()
        raise PublicListError(gettext("The email could not be sent. Try again later."))
    requests = request.session.get(REQUESTS_SESSION_KEY, {})
    request.session[REQUESTS_SESSION_KEY] = {
        **requests,
        str(item.pk): str(reservation.reservation_id),
    }
    return None


@require_http_methods(["GET", "POST"])
def public_list_reserve(request, token, item_id, *, contributes=False):
    """Reserve a gift of the list, or contribute to it."""
    public_list = _shared_list(request, token)
    if request.user == public_list.organizer or (
        contributes and not public_list.has_payment_details
    ):
        return see_other(_shared_url(public_list))
    item = get_object_or_404(public_list.items.filter(removed=False).for_display(), item_id=item_id)
    guest, account_email = _known_guest(request, public_list)
    if guest and guest.reservations.ongoing().filter(item=item).exists():
        return see_other(_guest_url(guest))
    replaces = _own_requests(request, public_list).get(item.pk)
    if replaces and replaces.is_held:
        # Their own request does not keep the gift from them
        item.taken -= replaces.quantity
        item.promised -= replaces.amount or 0
    form = ReservationForm(
        request.POST or None,
        item=item,
        contributes=contributes,
        asks_name=guest is None,
        asks_email=guest is None and not account_email,
        initial={"name": request.user.get_full_name() if account_email else ""},
    )
    status, error = 200, ""
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                reserved_by = _reserve(request, item, guest, form, account_email, replaces)
            except PublicListError as refusal:
                error = refusal.message
            else:
                if reserved_by:
                    return see_other(_guest_url(reserved_by))
                return see_other(f"{_shared_url(public_list)}?{CHECK_EMAIL_PARAM}=1")
    return _render_guest_page(
        request,
        "gift_manager/public_lists/reserve.html",
        {
            "public_list": public_list,
            "item": item,
            "form": form,
            "contributes": contributes,
            "is_available": item.can_be_funded if contributes else item.can_be_bought,
            "guest": guest,
            # An account is known by its login, not by what the browser remembers
            "can_forget_guest": guest is not None and not account_email,
            "error": error,
        },
        status=status,
    )


@require_POST
def public_list_forget_guest(request, token):
    """Let someone else use this browser."""
    public_list = _shared_list(request, token)
    guests = request.session.get(GUESTS_SESSION_KEY, {})
    request.session[GUESTS_SESSION_KEY] = {
        pk: guest_token for pk, guest_token in guests.items() if pk != str(public_list.pk)
    }
    return see_other(_shared_url(public_list))


# ---------------------------------------------------------------------------
# Personal page of a guest (no login)
# ---------------------------------------------------------------------------


def _render_personal_page(
    request, guest: PublicListGuest, *, status: int = 200, error: str = ""
) -> HttpResponse:
    reservations = list(guest.reservations.select_related("item"))
    confirmed = [r for r in reservations if r.confirmed_at]
    for reservation in confirmed:
        auto_id = f"%s-{reservation.reservation_id}"
        if reservation.is_contribution:
            reservation.amount_form = AmountForm(
                initial={"amount": reservation.amount}, auto_id=auto_id
            )
            continue
        form = QuantityForm(initial={"quantity": reservation.quantity}, auto_id=auto_id)
        # The gift may have been reduced below what this guest already offers
        form.fields["quantity"].widget.attrs["max"] = max(
            reservation.item.quantity, reservation.quantity
        )
        reservation.quantity_form = form
    return _render_guest_page(
        request,
        "gift_manager/public_lists/guest_page.html",
        {
            "guest": guest,
            "public_list": guest.public_list,
            "reservations": confirmed,
            "to_pay": [r for r in confirmed if r.is_contribution and not r.is_paid],
            "pending": [r for r in reservations if not r.confirmed_at],
            "name_form": None
            if guest.confirmed_at
            else GuestNameForm(initial={"name": guest.name}),
            "just_confirmed": CONFIRMED_PARAM in request.GET,
            "error": error,
        },
        status=status,
    )


def _guest_by_token(token: str) -> PublicListGuest:
    return get_object_or_404(
        PublicListGuest.objects.select_related("public_list__organizer"),
        token=token,
        public_list__organizer__is_active=True,
    )


@require_safe
def public_list_guest(request, token):
    """Show a guest what they reserved. Opening the page never confirms: mail scanners do it."""
    guest = _guest_by_token(token)
    if guest.confirmed_at:
        _remember_guest(request, guest)
    return _render_personal_page(request, guest)


def _guest_action(action: Callable) -> Callable:
    """Wrap a POST of the personal page: 404 for a bad link, errors shown on the page."""

    @wraps(action)
    @require_POST
    def view(request, token, **kwargs) -> HttpResponse:
        guest = _guest_by_token(token)
        if "reservation_id" in kwargs:
            kwargs["reservation"] = get_object_or_404(
                guest.reservations.select_related("item"),
                reservation_id=kwargs.pop("reservation_id"),
            )
        try:
            return action(request, guest, **kwargs) or see_other(_guest_url(guest))
        except PublicListReservation.DoesNotExist:  # cancelled meanwhile in another tab
            raise Http404 from None
        except PublicListError as error:
            return _render_personal_page(request, guest, status=400, error=error.message)

    return view


@_guest_action
def public_list_confirm(request, guest):
    name = guest.name
    if guest.confirmed_at is None:
        form = GuestNameForm(request.POST)
        if not form.is_valid():
            raise PublicListError(form.errors["name"][0])
        name = form.cleaned_data["name"]
    gone = service.confirm(guest, name=name)
    _remember_guest(request, guest)
    if gone:
        raise PublicListError(
            gettext("No longer available: %(gifts)s.")
            % {"gifts": ", ".join(item.title for item in gone)}
        )
    return see_other(f"{_guest_url(guest)}?{CONFIRMED_PARAM}=1")


@_guest_action
def public_list_change_offer(request, guest, reservation):  # noqa: ARG001
    """Change the quantity or the amount that a guest offers."""
    form_class = AmountForm if reservation.is_contribution else QuantityForm
    form = form_class(request.POST)
    if not form.is_valid():
        [errors] = form.errors.values()
        raise PublicListError(errors[0])
    if reservation.confirmed_at is None:
        raise Http404
    [value] = form.cleaned_data.values()
    service.change_offer(reservation, value)


@_guest_action
def public_list_cancel(request, guest, reservation):  # noqa: ARG001
    service.cancel(reservation)


@_guest_action
def public_list_mark_bought(request, guest, reservation):
    # Once the organizer has the money, there is nothing left to say
    guest.reservations.filter(pk=reservation.pk, received=False).update(
        bought=request.POST.get("bought") == "1"
    )
