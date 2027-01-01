from allauth.account.forms import LoginForm as AllAuthLoginForm
from allauth.account.forms import SignupForm as AllAuthSignupForm
from allauth.account.views import EmailView
from allauth.account.views import LoginView
from allauth.account.views import SignupView
from django import forms
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import MinimumLengthValidator
from django.contrib.auth.password_validation import get_default_password_validators
from django.contrib.auth.password_validation import password_validators_help_texts
from django.db.models import Count
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext
from django.views.generic import View

from gift_manager.adapters import ensure_user_email_encoded
from gift_manager.adapters import readable_user_email
from gift_manager.invitations import get_request_pending_invitation
from gift_manager.invitations import invitation_matches_email
from gift_manager.invitations import store_pending_invitation_token
from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import GiftTag
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Relation


def is_self_deactivated(user) -> bool:
    """Return whether the user deactivated their own account."""
    profile = getattr(user, "profile", None)
    return profile is not None and profile.self_deactivated_at is not None


def add_css_class(field, css_class: str) -> None:
    """Append a CSS class to the field widget without dropping existing ones."""
    classes = field.widget.attrs.get("class", "").split()
    if css_class not in classes:
        field.widget.attrs["class"] = " ".join([*classes, css_class])


def keep_as_typed(field) -> None:
    """Stop phone keyboards from altering a credential, which a password manager would then save."""
    field.widget.attrs.update(
        {"autocapitalize": "none", "autocorrect": "off", "spellcheck": "false"}
    )


class CustomAuthenticationForm(AllAuthLoginForm):
    """Login form with the Bootstrap classes of the sign-in page.

    Inactive accounts may submit it: CustomLoginView decides what happens to them.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("login", "password"):
            field = self.fields.get(name)
            if field is not None:
                add_css_class(field, "form-control")
        keep_as_typed(self.fields["login"])
        remember = self.fields.get("remember")
        if remember is not None:
            add_css_class(remember, "form-check-input")


class CustomSignupForm(AllAuthSignupForm):
    """Sign-up form with Bootstrap classes and short help texts."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            add_css_class(field, "form-control")
        keep_as_typed(self.fields["username"])
        # A plain text field while the password is shown
        keep_as_typed(self.fields["password1"])
        self.fields["username"].help_text = gettext("You log in with it, and your friends see it.")
        # The length is the only rule to know beforehand: an error explains the others if needed
        self.fields["password1"].help_text = " ".join(
            password_validators_help_texts(
                [
                    validator
                    for validator in get_default_password_validators()
                    if isinstance(validator, MinimumLengthValidator)
                ]
            )
        )


class CustomLoginView(LoginView):
    """Custom login view.

    If the user account is not active, redirect to the account reactivation page.
    """

    form_class = CustomAuthenticationForm

    def form_valid(self, form):
        user = form.user
        if not user.is_active:
            if not is_self_deactivated(user):
                # Disabled by an administrator: a password must not restore the account
                messages.error(
                    self.request,
                    gettext("This account is disabled. Please contact an administrator."),
                )
                return redirect("account_login")
            # Redirect to the account reactivation page
            self.request.session["inactive_user_id"] = user.pk
            return redirect("reactivate_account")
        with readable_user_email(user):
            return super().form_valid(form)


class AccountEmailView(EmailView):
    """Email page of the account."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)  # redirects to the login page
        with readable_user_email(request.user):
            return super().dispatch(request, *args, **kwargs)


class InvitationBoundSignupView(SignupView):
    """Signup view that keeps invitations bound to their intended recipient."""

    form_class = CustomSignupForm

    def dispatch(self, request, *args, **kwargs):
        self.invitation = get_request_pending_invitation(request)
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        initial = super().get_initial()
        invitation = getattr(self, "invitation", None)
        if invitation is not None:
            initial["email"] = invitation.email
        return initial

    def get_context_data(self, **kwargs):
        return super().get_context_data(invitation=self.invitation, **kwargs)

    def form_valid(self, form):
        invitation = getattr(self, "invitation", None)
        if invitation is not None:
            signup_email = form.cleaned_data.get("email")
            if not invitation_matches_email(invitation, signup_email):
                form.add_error(
                    "email",
                    forms.ValidationError(
                        gettext("Use the email address this invitation was sent to.")
                    ),
                )
                return self.form_invalid(form)
            store_pending_invitation_token(self.request, invitation.token)
        response = super().form_valid(form)
        if user := getattr(self, "user", None):
            ensure_user_email_encoded(user)
        return response


def account_page_cancel_url(request) -> str:
    """Return where Cancel leads on an account page: the previous page or the account section."""
    referer = request.META.get("HTTP_REFERER", "")
    if referer and url_has_allowed_host_and_scheme(
        referer, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return referer
    return reverse("gift_manager:profile_account")


class UserAccountDeactivateView(LoginRequiredMixin, View):
    """View to deactivate the user account."""

    template_name = "account/confirm_deactivate_user_account.html"

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name, {"cancel_url": account_page_cancel_url(request)})

    def post(self, request, *args, **kwargs):
        user = request.user

        # Deactivate the user account, remembering that the user chose to
        profile = user.profile
        profile.self_deactivated_at = timezone.now()
        profile.save()
        user.is_active = False
        user.save()

        logout(request)
        messages.success(request, gettext("Your account has been successfully deactivated."))
        return redirect("gift_manager:home")


class UserAccountDeleteView(LoginRequiredMixin, View):
    """View to delete the user account."""

    template_name = "account/confirm_delete_user_account.html"

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name, {"cancel_url": account_page_cancel_url(request)})

    def post(self, request, *args, **kwargs):
        user = request.user

        # Remove objects that are only shared with this user
        private_tags = GiftTag.objects.filter(is_public=False)  # public tags serve everyone
        for queryset in [
            Person.objects,
            PersonGroup.objects,
            Gift.objects,
            Event.objects,
            Relation.objects,
            private_tags,
        ]:
            queryset.annotate(user_count=Count("shared_with")).filter(
                user_count=1, shared_with=user
            ).delete()

        # Logout and delete the user account
        logout(request)
        user.delete()
        messages.success(request, gettext("Your account has been successfully deleted."))
        return redirect("gift_manager:home")


class UserAccountReactivateView(View):
    """View to reactivate the user account."""

    template_name = "account/account_inactive.html"

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name)

    def post(self, request, *args, **kwargs):
        uid = request.session.get("inactive_user_id")
        if not uid:
            messages.error(request, gettext("No inactive user found for reactivation."))
            return redirect("account_login")
        try:
            user = User.objects.get(pk=uid)
        except User.DoesNotExist:
            messages.error(request, gettext("This user does not exist."))
            return redirect("account_login")

        if not is_self_deactivated(user):
            messages.error(
                request, gettext("This account is disabled. Please contact an administrator.")
            )
            del request.session["inactive_user_id"]
            return redirect("account_login")

        # Activate the user account
        profile = user.profile
        profile.self_deactivated_at = None
        profile.save()
        user.is_active = True
        user.save()
        messages.success(request, gettext("Your account has been successfully reactivated."))
        del request.session["inactive_user_id"]
        return redirect("gift_manager:profile_detail")
