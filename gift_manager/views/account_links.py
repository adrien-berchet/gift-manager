"""Views for linking person records to user accounts."""

from __future__ import annotations

import uuid

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import View

from gift_manager import account_links
from gift_manager.account_links import LinkRefused
from gift_manager.account_links import link_choices
from gift_manager.account_links import revealed_surprise_count
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import Profile
from gift_manager.services import PermissionService


def linked_message(account: User, new_surprises: int) -> str:
    """Return the message shown once a person is linked to ``account``."""
    message = _("Linked to %(username)s.") % {"username": account.username}
    if not new_surprises:
        return message
    return "{} {}".format(
        message,
        ngettext(
            "%(count)d open gift plan is now a surprise: %(username)s cannot see it.",
            "%(count)d open gift plans are now surprises: %(username)s cannot see them.",
            new_surprises,
        )
        % {"count": new_surprises, "username": account.username},
    )


class PersonLinkAccountView(LoginRequiredMixin, View):
    """Form and action for linking a person record to an account or unlinking it."""

    def _get_person(self, request, pk) -> Person:
        person = get_object_or_404(Person.objects.accessible_by(request.user), person_id=pk)
        if (
            PermissionService.get_effective_permission(person, request.user)
            < PermissionLevel.EDITOR
        ):
            raise PermissionDenied(_("You do not have permission to edit this person."))
        return person

    def get(self, request, pk):
        person = self._get_person(request, pk)
        choices = link_choices(person, request.user)
        selected_account_id = str(person.account_id) if person.account_id else ""
        context = {
            "person": person,
            "choices": choices,
            "selected_account_id": selected_account_id,
            "confirm_required": False,
            "confirm_account_id": "",
            "confirmation_message": "",
            "error_message": "",
        }
        is_htmx = request.headers.get("HX-Request") == "true"
        template_name = (
            "gift_manager/includes/person_link_form_partial.html"
            if is_htmx
            else "gift_manager/person_link_account.html"
        )
        return render(request, template_name, context)

    def post(self, request, pk):
        person = self._get_person(request, pk)
        is_htmx = request.headers.get("HX-Request") == "true"
        template_name = (
            "gift_manager/includes/person_link_form_partial.html"
            if is_htmx
            else "gift_manager/person_link_account.html"
        )

        if "account" not in request.POST:
            choices = link_choices(person, request.user)
            context = {
                "person": person,
                "choices": choices,
                "selected_account_id": str(person.account_id) if person.account_id else "",
                "error_message": _("Please select who this person is."),
                "confirm_required": False,
                "confirm_account_id": "",
                "confirmation_message": "",
            }
            return render(request, template_name, context, status=400)

        account_val = request.POST["account"]
        target_user = None
        if account_val != "":
            try:
                target_user = User.objects.get(pk=int(account_val))
            except (ValueError, User.DoesNotExist):
                choices = link_choices(person, request.user)
                context = {
                    "person": person,
                    "choices": choices,
                    "selected_account_id": account_val,
                    "error_message": _("Invalid account selection."),
                    "confirm_required": False,
                    "confirm_account_id": "",
                    "confirmation_message": "",
                }
                return render(request, template_name, context, status=400)

        try:
            with transaction.atomic():
                PermissionService.lock_object(person)
                person.refresh_from_db(fields=["account"])
                target_id = target_user.id if target_user else None

                if person.account_id and target_id != person.account_id:
                    # Before the count, which would tell the recipient about their surprises
                    account_links.check_can_remove_link(person, request.user)
                    count = revealed_surprise_count(person)
                    confirmed = request.POST.get("confirm") == "1" and request.POST.get(
                        "confirm_account", str(person.account_id)
                    ) == str(person.account_id)
                    if count > 0 and not confirmed:
                        account_username = person.account.username
                        warning_msg = ngettext(
                            "%(count)d surprise plan shared with %(username)s "
                            "would become visible to them.",
                            "%(count)d surprise plans shared with %(username)s "
                            "would become visible to them.",
                            count,
                        ) % {"count": count, "username": account_username}
                        choices = link_choices(person, request.user)
                        context = {
                            "person": person,
                            "choices": choices,
                            "selected_account_id": account_val,
                            "confirm_required": True,
                            "confirm_account_id": str(person.account_id),
                            "confirmation_message": warning_msg,
                            "error_message": "",
                        }
                        return render(request, template_name, context, status=200)

                if target_user is None:
                    account_links.unlink(person, request.user)
                    messages.success(request, _("Link removed."))
                else:
                    new_surprises = account_links.link(person, target_user, request.user)
                    messages.success(request, linked_message(target_user, new_surprises))

        except LinkRefused as exc:
            choices = link_choices(person, request.user)
            context = {
                "person": person,
                "choices": choices,
                "selected_account_id": account_val,
                "error_message": exc.message if hasattr(exc, "message") else str(exc),
                "confirm_required": False,
                "confirm_account_id": "",
                "confirmation_message": "",
            }
            return render(request, template_name, context, status=400)

        success_url = reverse("gift_manager:person_detail", kwargs={"pk": person.person_id})
        if is_htmx:
            response = HttpResponse(status=204)
            response["HX-Redirect"] = success_url
            return response
        return redirect(success_url)


class PersonDismissLinkSuggestionView(LoginRequiredMixin, View):
    """Dismiss a link suggestion on an unlinked person record."""

    def post(self, request, pk):
        person = get_object_or_404(Person.objects.accessible_by(request.user), person_id=pk)
        if (
            PermissionService.get_effective_permission(person, request.user)
            < PermissionLevel.EDITOR
        ):
            raise PermissionDenied(_("You do not have permission to edit this person."))

        suggested = account_links.link_suggestion(person, request.user)
        account_val = request.POST.get("account")

        if suggested is not None and account_val == str(suggested.pk):
            account_links.dismiss_link_suggestion(person, suggested, request.user)

        success_url = reverse("gift_manager:person_detail", kwargs={"pk": person.person_id})
        if request.headers.get("HX-Request") == "true":
            response = HttpResponse(status=204)
            response["HX-Redirect"] = success_url
            return response
        return redirect(success_url)


class FriendLinkPersonView(LoginRequiredMixin, View):
    """List viewer's linkable persons to link to a friend, and handle linking."""

    def _get_friend_profile(self, request, friend_id: int) -> Profile:
        return get_object_or_404(
            Profile.objects.select_related("user"),
            pk=friend_id,
            friends=request.user.profile,
        )

    def get(self, request, friend_id: int):
        friend_profile = self._get_friend_profile(request, friend_id)
        persons = account_links.linkable_persons(request.user, friend_profile.user)
        context = {
            "friend": friend_profile,
            "persons": persons,
        }
        is_htmx = request.headers.get("HX-Request") == "true"
        template_name = (
            "gift_manager/includes/friend_link_form_partial.html"
            if is_htmx
            else "gift_manager/friend_link_person.html"
        )
        return render(request, template_name, context)

    def post(self, request, friend_id: int):
        friend_profile = self._get_friend_profile(request, friend_id)
        person_raw = request.POST.get("person")
        if not person_raw:
            return HttpResponse("Missing person", status=400)

        try:
            person_uuid = uuid.UUID(person_raw)
        except (ValueError, AttributeError):
            return HttpResponse("Invalid person ID", status=400)

        person = get_object_or_404(account_links.owned_persons(request.user), person_id=person_uuid)
        is_htmx = request.headers.get("HX-Request") == "true"

        with transaction.atomic():
            PermissionService.lock_object(person)
            person.refresh_from_db(fields=["account"])
            if person.account_id is not None:
                messages.error(request, _("This person is already linked."))
                target_url = reverse(
                    "gift_manager:friend_link_person", kwargs={"friend_id": friend_id}
                )
            else:
                try:
                    new_surprises = account_links.link(person, friend_profile.user, request.user)
                    messages.success(request, linked_message(friend_profile.user, new_surprises))
                    target_url = reverse("gift_manager:profile_friends")
                except LinkRefused as exc:
                    msg = exc.message if hasattr(exc, "message") else str(exc)
                    messages.error(request, msg)
                    target_url = reverse(
                        "gift_manager:friend_link_person", kwargs={"friend_id": friend_id}
                    )

        if is_htmx:
            response = HttpResponse(status=204)
            response["HX-Redirect"] = target_url
            return response
        return redirect(target_url)
