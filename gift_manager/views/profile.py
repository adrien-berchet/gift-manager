"""Profile-related views."""

import uuid

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.http import Http404
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.shortcuts import redirect
from django.shortcuts import render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.html import format_html_join
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy
from django.utils.translation import ngettext
from django.views.generic import DetailView
from django.views.generic import TemplateView
from django.views.generic import View

from gift_manager import account_links
from gift_manager.account_links import remove_links_after_unfriending
from gift_manager.capture import build_bookmarklet
from gift_manager.email_encoding import encode_email
from gift_manager.email_layout import layout_context
from gift_manager.forms import AppPreferencesForm
from gift_manager.forms import InvitationForm
from gift_manager.forms import ProfilePreferencesForm
from gift_manager.forms import ReminderPreferencesForm
from gift_manager.invitations import accept_invitation_with_message
from gift_manager.invitations import get_pending_invitation
from gift_manager.invitations import invitation_send_limit_exceeded
from gift_manager.invitations import pending_invitation_for
from gift_manager.invitations import store_pending_invitation_token
from gift_manager.invitations import user_has_email
from gift_manager.invitations import user_is_friends_with_email
from gift_manager.mixins.notifications import settings_form_response
from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import GiftTag
from gift_manager.models import Invitation
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Profile
from gift_manager.models import Relation
from gift_manager.public_lists.service import stop_sharing_after_unfriending
from gift_manager.services import PermissionService
from gift_manager.suggestions import tastes
from gift_manager.suggestions.ai.client import get_ai_client
from gift_manager.wishlist import release_claims_after_unfriending

TASTES_DRAFT_NOTICES = {
    "limit": gettext_lazy("You have reached the daily limit of AI requests. Try again tomorrow."),
    "unavailable": gettext_lazy("The draft is unavailable right now. Try again later."),
    "up_to_date": gettext_lazy("Your tastes are up to date: there is nothing to add."),
}


class ProfileSectionView(LoginRequiredMixin, DetailView):
    """One section of the profile, next to the menu of all the sections."""

    model = Profile
    context_object_name = "profile"
    url_name = ""

    def get_object(self, *args):
        return self.request.user.profile

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["sections"] = self._sections(context["profile"])
        return context

    def _sections(self, profile) -> list[dict]:
        """Return the menu entries, each with the current state of its section."""
        friends_count = profile.friends.count()
        entries = [
            (
                "profile_tastes",
                "fas fa-heart",
                gettext("My tastes"),
                gettext("Visible to your friends"),
            ),
            (
                "profile_friends",
                "fas fa-users",
                gettext("My Friends"),
                ngettext("%(count)d friend", "%(count)d friends", friends_count)
                % {"count": friends_count},
            ),
            (
                "profile_reminders",
                "fas fa-bell",
                gettext("Reminders"),
                profile.digest_state,
            ),
            (
                "profile_preferences",
                "fas fa-sliders-h",
                gettext("Preferences"),
                gettext("Currency, lists, AI"),
            ),
            ("profile_account", "fas fa-cog", gettext("Account"), profile.email),
        ]
        return [
            {
                "url_name": url_name,
                "url": reverse(f"gift_manager:{url_name}"),
                "icon": icon,
                "label": label,
                "state": state,
                "current": url_name == self.url_name,
            }
            for url_name, icon, label, state in entries
        ]


def _tastes_context(profile: Profile, notice: str = "") -> dict:
    """Return the context of the "My tastes" section."""
    form = ProfilePreferencesForm(instance=profile)
    draft_groups = [
        (
            form.fields[field].label,
            [line for line in profile.tastes_draft or [] if line["field"] == field],
        )
        for field in tastes.DRAFT_FIELDS
    ]
    return {
        "preferences_form": form,
        "draft_available": get_ai_client() is not None,
        "draft_groups": [(label, lines) for label, lines in draft_groups if lines],
        "draft_notice": notice,
        "received_gifts_count": profile.user.received_gifts.count(),
    }


class ProfileTastesView(ProfileSectionView):
    url_name = "profile_tastes"
    template_name = "gift_manager/profile/tastes.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        return context | _tastes_context(context["profile"])


class ProfileDetailView(ProfileTastesView):
    """Entry page: the menu alone on a phone, the menu and the first section on a computer."""

    extra_context = {"is_index": True}


class ProfileFriendsView(ProfileSectionView):
    url_name = "profile_friends"
    template_name = "gift_manager/profile/friends.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["friend_link_rows"] = account_links.friend_link_rows(self.request.user)
        return context


class ProfileRemindersView(ProfileSectionView):
    url_name = "profile_reminders"
    template_name = "gift_manager/profile/reminders.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = context["profile"]
        context["reminder_form"] = ReminderPreferencesForm(instance=profile)
        if profile.calendar_token:
            context["calendar_feed_url"] = self.request.build_absolute_uri(
                reverse("gift_manager:calendar_feed", kwargs={"token": profile.calendar_token})
            )
        return context


class ProfilePreferencesView(ProfileSectionView):
    url_name = "profile_preferences"
    template_name = "gift_manager/profile/preferences.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["app_form"] = AppPreferencesForm(instance=context["profile"])
        context["bookmarklet_url"] = build_bookmarklet(
            self.request.build_absolute_uri(reverse("gift_manager:capture"))
        )
        return context


class ProfileAccountView(ProfileSectionView):
    url_name = "profile_account"
    template_name = "gift_manager/profile/account.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["own_records"] = account_links.own_records(self.request.user)
        return context


class SendInvitationView(LoginRequiredMixin, View):
    template_name = "gift_manager/send_invitation.html"

    def _render(self, request, form, status=200) -> HttpResponse:
        pending = [
            invitation
            for invitation in Invitation.objects.filter(
                sender=request.user, accepted=False
            ).order_by("-created_at")
            if not invitation.is_expired()
        ]
        return render(
            request,
            self.template_name,
            {"form": form, "pending_invitations": pending},
            status=status,
        )

    def get(self, request, *args, **kwargs):
        initial = {}
        person_param = request.GET.get("person")
        if person_param:
            try:
                person_uuid = uuid.UUID(person_param)
            except (ValueError, TypeError):
                person_uuid = None
            if person_uuid:
                person = (
                    Person.objects.accessible_by(request.user).filter(person_id=person_uuid).first()
                )
                if person and person.email:
                    initial = {
                        "recipient_email": person.email,
                        "person": person.person_id,
                    }
        return self._render(request, InvitationForm(initial=initial))

    def post(self, request, *args, **kwargs):
        form = InvitationForm(request.POST)
        if not form.is_valid():
            return self._render(request, form, status=400)
        recipient_email = form.cleaned_data["recipient_email"]

        if user_has_email(request.user, recipient_email):
            form.add_error("recipient_email", gettext("You cannot send an invitation to yourself."))
            return self._render(request, form, status=400)

        if user_is_friends_with_email(request.user, recipient_email):
            form.add_error("recipient_email", gettext("You are already friends with this user."))
            return self._render(request, form, status=400)

        if pending_invitation_for(request.user, recipient_email) is not None:
            form.add_error(
                "recipient_email",
                gettext(
                    "An invitation to this address is already pending. "
                    "Cancel it below, then send a new one."
                ),
            )
            return self._render(request, form, status=400)

        if invitation_send_limit_exceeded(request.user):
            form.add_error(
                None,
                gettext("You have sent too many invitations recently. Please try again later."),
            )
            return self._render(request, form, status=429)

        # Resolve attached person if provided and sender is OWNER
        person_to_attach = None
        person_uuid = form.cleaned_data.get("person")
        if person_uuid:
            person = (
                Person.objects.accessible_by(request.user).filter(person_id=person_uuid).first()
            )
            if (
                person
                and PermissionService.get_effective_permission(person, request.user)
                == PermissionLevel.OWNER
            ):
                person_to_attach = person

        # Store the email encoded for privacy
        invitation = Invitation.objects.create(
            sender=request.user,
            recipient_email=encode_email(recipient_email),
            person=person_to_attach,
        )
        invitation_link = request.build_absolute_uri(
            reverse("gift_manager:accept_invitation", args=[invitation.token])
        )
        # Use the plain email for sending
        sender_name = request.user.get_full_name().strip() or request.user.username
        context = {
            **layout_context(request.build_absolute_uri),
            "sender_name": sender_name,
            "invitation_link": invitation_link,
            "expires_at": invitation.expires_at,
        }
        send_mail(
            subject=gettext("%(sender)s invites you to Gift Manager") % {"sender": sender_name},
            message=render_to_string("gift_manager/email/friend_invitation.txt", context),
            html_message=render_to_string("gift_manager/email/friend_invitation.html", context),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[recipient_email],
        )
        return redirect("gift_manager:send_invitation")


class CancelInvitationView(LoginRequiredMixin, View):
    """Let a sender withdraw one of their own pending invitations."""

    def post(self, request, invitation_id, *args, **kwargs):
        invitation = get_object_or_404(
            Invitation, pk=invitation_id, sender=request.user, accepted=False
        )
        invitation.delete()
        messages.success(request, gettext("Invitation cancelled."))
        return redirect("gift_manager:send_invitation")


class AcceptInvitationView(View):
    def get(self, request, *args, **kwargs):
        token = self.kwargs.get("token")
        invitation = get_pending_invitation(token)
        if invitation is None:
            return redirect("gift_manager:invitation_expired")

        # If the user is already logged in, establish the friendship relationship
        if request.user.is_authenticated:
            accept_invitation_with_message(request, invitation, request.user)
            return redirect("gift_manager:profile_friends")
        # Otherwise, redirect to the registration with the token
        # (to be handled in the registration process)
        store_pending_invitation_token(request, token)
        return redirect(f"{reverse('account_signup')}?invitation_token={token}")


class InvitationExpiredView(TemplateView):
    """View to display the expired invitation page."""

    template_name = "gift_manager/invitation_expired.html"


class UpdateAppPreferencesView(LoginRequiredMixin, View):
    """Save how the app behaves for the current user: currency, list display, AI consent."""

    def post(self, request, *args, **kwargs):
        form = AppPreferencesForm(request.POST, instance=request.user.profile)
        ok = form.is_valid()
        if ok:
            form.save()
        return settings_form_response(
            request,
            gettext("Preferences saved successfully.")
            if ok
            else gettext("Choose valid preferences."),
            redirect_to="gift_manager:profile_preferences",
            ok=ok,
        )


class HideGettingStartedView(LoginRequiredMixin, View):
    """Hide the getting-started checklist from the dashboard."""

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        # Keep the first hide time when the button is pressed again
        Profile.objects.filter(user=request.user, getting_started_hidden_at__isnull=True).update(
            getting_started_hidden_at=timezone.now()
        )
        return redirect("gift_manager:home")


class ShowGettingStartedView(LoginRequiredMixin, View):
    """Show the getting-started checklist on the dashboard again."""

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        Profile.objects.filter(user=request.user).update(getting_started_hidden_at=None)
        return redirect("gift_manager:home")


class UpdateProfilePreferencesView(LoginRequiredMixin, View):
    """View to update personal profile preferences (sizes, avoid, tags, AI consent)."""

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        profile = Profile.objects.select_for_update().get(user=request.user)
        form = ProfilePreferencesForm(request.POST, instance=profile)
        ok = form.is_valid()
        page_updates = ""
        if ok:
            form.save()
            message = " ".join(
                filter(
                    None,
                    (gettext("Profile preferences saved successfully."), form.kept_fields_notice()),
                )
            )
            # The page stays open: its next edits start from what is now saved
            saved_form = ProfilePreferencesForm(instance=profile)
            page_updates = format_html(
                '<div id="tastes-saved-values" hx-swap-oob="innerHTML">{}</div>{}',
                saved_form.saved_values(),
                format_html_join(
                    "",
                    "{}",
                    (
                        (saved_form[name].as_widget(attrs={"hx-swap-oob": "true"}),)
                        for name in form.kept_fields
                    ),
                ),
            )
        else:
            first_error = next(iter(form.errors.values()))[0] if form.errors else ""
            message = first_error or gettext("Choose valid profile preferences.")

        return settings_form_response(
            request,
            message,
            redirect_to="gift_manager:profile_tastes",
            ok=ok,
            content=page_updates,
        )


class WriteTastesDraftView(LoginRequiredMixin, View):
    """Have the AI write a private draft of the user's tastes."""

    def post(self, request, *args, **kwargs):
        client = get_ai_client()
        if client is None:
            raise Http404
        outcome = tastes.write_draft(request.user, client)
        notice = TASTES_DRAFT_NOTICES.get(outcome, "")
        if request.headers.get("HX-Request") == "true":
            profile = Profile.objects.get(user=request.user)
            return render(
                request,
                "gift_manager/profile/tastes_draft.html",
                _tastes_context(profile, notice),
            )
        if notice:
            messages.info(request, notice)
        return redirect("gift_manager:profile_tastes")


class ShareTastesDraftView(LoginRequiredMixin, View):
    """Add the ticked lines of the draft to the tastes that friends can read."""

    @transaction.atomic
    def _share(self, data, texts: dict[str, str]) -> tuple[Profile, int, str]:
        profile = Profile.objects.select_for_update().get(user=self.request.user)
        kept_fields_notice = ""
        if "likes_notes" in data:
            # The section is replaced: the fields being edited are saved with the lines
            form = ProfilePreferencesForm(data, instance=profile)
            if not form.is_valid():
                raise ValidationError(next(iter(form.errors.values()))[0])
            form.save()
            kept_fields_notice = form.kept_fields_notice()
        return profile, tastes.share_draft_lines(profile, texts), kept_fields_notice

    def post(self, request, *args, **kwargs):
        is_htmx = request.headers.get("HX-Request") == "true"
        texts = {key: request.POST.get(f"text-{key}", "") for key in request.POST.getlist("line")}
        try:
            profile, count, kept_fields_notice = self._share(request.POST, texts)
        except ValidationError as error:
            response = settings_form_response(
                request, error.messages[0], redirect_to="gift_manager:profile_tastes", ok=False
            )
            # The answer is empty: keep the draft on the page
            response["HX-Reswap"] = "none"
            return response

        message = ngettext("%(count)d line shared.", "%(count)d lines shared.", count) % {
            "count": count
        }
        sentences = [
            message,
            gettext("Your friends can read everything on this page."),
            gettext("Your ratings stay private."),
        ]
        if not profile.ai_share_self_profile:
            sentences.append(
                gettext("The AI does not use your tastes for your friends: you can allow it below.")
            )
        if kept_fields_notice:
            sentences.append(kept_fields_notice)
        notice = " ".join(sentences)
        content = (
            render_to_string(
                "gift_manager/profile/tastes_section.html",
                _tastes_context(profile, notice),
                request,
            )
            if is_htmx
            else ""
        )
        return settings_form_response(
            request,
            message if is_htmx else notice,
            redirect_to="gift_manager:profile_tastes",
            content=content,
        )


class DeleteTastesDraftView(LoginRequiredMixin, View):
    """Delete the draft of the user's tastes without sharing any of it."""

    def post(self, request, *args, **kwargs):
        tastes.delete_draft(request.user)
        if request.headers.get("HX-Request") == "true":
            profile = Profile.objects.get(user=request.user)
            return render(
                request, "gift_manager/profile/tastes_draft.html", _tastes_context(profile)
            )
        return redirect("gift_manager:profile_tastes")


class HideTastesReminderView(LoginRequiredMixin, View):
    """Hide the offer to write a draft until the user has rated other gifts."""

    def post(self, request, *args, **kwargs):
        tastes.hide_reminder(request.user)
        if request.headers.get("HX-Request") == "true":
            return HttpResponse("")
        return redirect("gift_manager:received_gift_list")


class ConfirmRemoveFriendView(LoginRequiredMixin, View):
    """Non-JavaScript fallback page asking for confirmation before removing a friend."""

    def get(self, request, friend_id, *args, **kwargs):
        friend_profile = get_object_or_404(
            Profile.objects.select_related("user"),
            pk=friend_id,
            friends=request.user.profile,
        )
        return render(
            request,
            "gift_manager/confirm_remove_friend.html",
            {"friend": friend_profile},
        )


class RemoveFriendView(LoginRequiredMixin, View):
    shared_object_models = (Person, PersonGroup, Gift, GiftTag, Event, Relation)

    def post(self, request, friend_id, *args, **kwargs):
        with transaction.atomic():
            friend_profile = get_object_or_404(Profile, pk=friend_id)
            friend = friend_profile.user
            user_profile = get_object_or_404(Profile, user=request.user)

            is_confirmed_friend = user_profile.friends.filter(pk=friend_profile.pk).exists()
            if not is_confirmed_friend:
                return redirect("gift_manager:profile_friends")

            # Remove the friend relationship (symmetric)
            user_profile.friends.remove(friend_profile)

            # Symmetric removal
            if friend_profile.friends.filter(pk=user_profile.pk).exists():
                friend_profile.friends.remove(user_profile)

            self._cleanup_former_friend_permissions(request.user, friend)
            remove_links_after_unfriending(request.user, friend)
            release_claims_after_unfriending(request.user, friend)
            stop_sharing_after_unfriending(request.user, friend)

        messages.success(
            request,
            gettext("{username} was removed from your friends.").format(username=friend.username),
        )
        return redirect("gift_manager:profile_friends")

    def _cleanup_former_friend_permissions(self, user, friend) -> None:
        """Remove cross-access between former friends without revoking owners."""
        for model in self.shared_object_models:
            for obj in self._former_friend_cleanup_candidates(model, user, friend):
                self._cleanup_former_friend_permission(user, friend, obj)

    def _former_friend_cleanup_candidates(self, model, user, friend) -> object:
        """Return objects where either former friend has a direct sharing row."""
        return model.objects.filter(shared_with__in=(user, friend)).distinct()

    def _cleanup_former_friend_permission(self, user, friend, obj) -> None:
        """Remove the non-owner side of a two-user sharing relationship."""
        user_permission = PermissionService.get_effective_permission(obj, user)
        friend_permission = PermissionService.get_effective_permission(obj, friend)

        if user_permission == PermissionLevel.OWNER and friend_permission < PermissionLevel.OWNER:
            self._delete_direct_non_owner_permission(user, friend, obj)
        elif friend_permission == PermissionLevel.OWNER and user_permission < PermissionLevel.OWNER:
            self._delete_direct_non_owner_permission(user, user, obj)

    def _delete_direct_non_owner_permission(self, actor, user, obj) -> None:
        """Delete a direct permission row only when it is not an owner row."""
        permission = PermissionService.get_permission(obj, user)
        if PermissionLevel.NONE < permission < PermissionLevel.OWNER:
            PermissionService.change_access(actor, obj, user, PermissionLevel.NONE)

    def get(self, *args, **kwargs):
        # Removing a friend needs a POST: go back to the list
        return redirect("gift_manager:profile_friends")
