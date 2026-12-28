"""Public Help pages."""

from django.http import Http404
from django.views.generic import TemplateView

from gift_manager.getting_started import compute_getting_started
from gift_manager.help_topics import HELP_TOPICS
from gift_manager.help_topics import get_help_topic


class HelpIndexView(TemplateView):
    """List every Help topic. Public."""

    template_name = "gift_manager/help/index.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["topics"] = HELP_TOPICS
        user = self.request.user
        # A checklist with nothing left to do is not shown on the dashboard
        context["can_show_getting_started"] = (
            user.is_authenticated
            and user.profile.getting_started_hidden_at is not None
            and not compute_getting_started(user).all_done
        )
        return context


class HelpTopicView(TemplateView):
    """Render one registered Help topic. Public."""

    template_name = "gift_manager/help/topic.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        topic = get_help_topic(kwargs["topic"])
        if topic is None:
            raise Http404
        context["topic"] = topic
        context["topics"] = HELP_TOPICS
        return context
