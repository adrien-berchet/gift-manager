"""Share one object with friends, from a short form that opens beside it."""

from django.contrib import messages
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Model
from django.http import Http404
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.shortcuts import redirect
from django.shortcuts import render
from django.utils.translation import gettext

from gift_manager.forms import ShareObjectForm
from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Relation
from gift_manager.name_ordering import by_name
from gift_manager.plan_coordination import CONFIRM_RECIPIENTS_PARAM
from gift_manager.services import PermissionService
from gift_manager.views.base import HTMXResponseMixin
from gift_manager.views.sharing import ShareObjectsView


class ShareObjectView(HTMXResponseMixin, ShareObjectsView):
    """Share the object that the user is looking at, by the rules of the general Share page."""

    template_name = "gift_manager/share_object.html"
    htmx_template_name = "gift_manager/includes/share_object_partial.html"
    MODELS = {
        "person": Person,
        "persongroup": PersonGroup,
        "gift": Gift,
        "event": Event,
        "relation": Relation,
    }

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.surprise_warnings = []

    def _get_object(self) -> Model:
        """Return the object of the URL, which the user must be allowed to share."""
        entity_type = self.kwargs["entity_type"]
        if entity_type not in self.MODELS:
            raise Http404
        model = self.MODELS[entity_type]
        _key, id_field = self.PRESELECTION_TARGETS[entity_type]
        obj = get_object_or_404(
            model.objects.accessible_by(self.request.user), **{id_field: self.kwargs["pk"]}
        )
        if self._get_actor_permission(self.request.user, obj) < self.minimum_share_permission:
            raise PermissionDenied(gettext("You cannot share this item."))
        return obj

    def _build_form(self, obj, data=None) -> ShareObjectForm:
        friends = User.objects.filter(profile__in=self.request.user.profile.friends.all()).order_by(
            by_name("username")
        )
        return ShareObjectForm(
            data,
            friends=friends,
            access=PermissionService.get_permission_map(obj),
            is_group=isinstance(obj, PersonGroup),
        )

    def _render(
        self, obj, form: ShareObjectForm, *, status: int = 200, warning: str = ""
    ) -> HttpResponse:
        """Render the form, with the ``warning`` that the user has to confirm, if any."""
        return render(
            self.request,
            self.htmx_template_name if self.is_htmx else self.template_name,
            {
                "form": form,
                "object": obj,
                "object_name": obj.gift.name if isinstance(obj, Relation) else str(obj),
                "warning": warning,
                "confirm_param": CONFIRM_RECIPIENTS_PARAM,
            },
            status=status,
        )

    def get(self, request, *args, **kwargs):  # noqa: ARG002
        obj = self._get_object()
        return self._render(obj, self._build_form(obj))

    def post(self, request, *args, **kwargs):
        obj = self._get_object()
        form = self._build_form(obj, request.POST)
        if not form.is_valid():
            return self._render(obj, form, status=422)

        friends = list(form.cleaned_data["friends"])
        try:
            if isinstance(obj, Relation):
                warnings = self._recipient_warnings(
                    request.user,
                    [obj.relation_id],
                    friends,
                    form.cleaned_data["permission_level"],
                )
                # The confirmation is for the recipients it named, not for one ticked afterwards
                if warnings and request.POST.get(CONFIRM_RECIPIENTS_PARAM) != warnings[0][1]:
                    return self._render(obj, form, status=422, warning=warnings[0][1])
            with transaction.atomic():
                self._share(obj, friends, form)
        except PermissionDenied:
            form.add_error(
                None, gettext("You don't have permission to share one or more selected objects.")
            )
            return self._render(obj, form, status=422)
        return self._shared_response(obj, friends)

    def _share(self, obj, friends: list[User], form: ShareObjectForm) -> None:
        """Give ``friends`` the chosen access to ``obj``, and to what comes with it."""
        user = self.request.user
        level = form.cleaned_data["permission_level"]
        if isinstance(obj, Relation):
            self._share_relations([obj.relation_id], friends, level, actor=user)
        elif isinstance(obj, PersonGroup):
            self._share_person_groups(
                [obj.group_id],
                friends,
                share_members=form.cleaned_data["share_group_persons"],
                share_children=form.cleaned_data["share_child_groups"],
                permission_level=level,
                actor=user,
            )
        else:
            for friend in friends:
                self._share_object_with_friend(user, friend, obj, level)

    def _shared_response(self, obj, friends: list[User]) -> HttpResponse:
        """Return to the object, with a message that names the friends."""
        names = ", ".join(friend.username for friend in friends)
        parts = [gettext("Shared with %(names)s.") % {"names": names}]
        if kept_message := self._kept_permissions_message():
            parts.append(kept_message)
        message = " ".join([*parts, *self.surprise_warnings])
        level = messages.WARNING if self.surprise_warnings else messages.SUCCESS
        if not self.is_htmx:
            messages.add_message(self.request, level, message)
            return redirect(obj.get_absolute_url())
        response = HttpResponse("")
        response["HX-Reswap"] = "none"
        response["HX-Trigger"] = self.build_hx_trigger_header(
            [
                "list:update",
                "offcanvas:close",
                {
                    "showNotification": {
                        "message": message,
                        "type": messages.DEFAULT_TAGS[level],
                    }
                },
            ]
        )
        return response
