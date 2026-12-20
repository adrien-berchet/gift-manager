"""URL configuration for GiftManager project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.1/topics/http/urls/

Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.conf.urls.i18n import i18n_patterns
from django.contrib import admin
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import include
from django.urls import path

from gift_manager.mcp.views import mcp_endpoint
from gift_manager.views.i18n import set_language
from gift_manager.views.reminders import cron_send_gift_digest

from . import views


def admin_redirect(request):  # noqa: ARG001
    return redirect("/admin/")


def health_check(request):  # noqa: ARG001
    """Health check endpoint for load balancers and monitoring."""
    return JsonResponse({"status": "healthy", "version": "1.0.0"})


urlpatterns = [
    path("health/", health_check, name="health_check"),
    path("cron/send-gift-digest/", cron_send_gift_digest, name="cron_send_gift_digest"),
    # Outside i18n_patterns: a language redirect would break the POST of an MCP client
    path("mcp/", mcp_endpoint, name="mcp_endpoint"),
    path("admin/", admin.site.urls),
    path("admin_redirect/", admin_redirect, name="admin_redirect"),
    path("i18n/setlang/", set_language, name="set_language"),
    path("i18n/", include("django.conf.urls.i18n")),
    path("accounts/login/", views.CustomLoginView.as_view(), name="account_login"),
    path("accounts/signup/", views.InvitationBoundSignupView.as_view(), name="account_signup"),
    path(
        "accounts/user_deactivate",
        views.UserAccountDeactivateView.as_view(),
        name="deactivate_account",
    ),
    path("accounts/user_delete", views.UserAccountDeleteView.as_view(), name="delete_account"),
    path(
        "accounts/user_reactivate/",
        views.UserAccountReactivateView.as_view(),
        name="reactivate_account",
    ),
    path("accounts/", include("allauth.urls")),
]

# Add debug toolbar URLs only in debug mode and if debug_toolbar is installed
if settings.DEBUG and "debug_toolbar" in settings.INSTALLED_APPS:
    try:
        from debug_toolbar.toolbar import debug_toolbar_urls

        urlpatterns += debug_toolbar_urls()
    except ImportError:
        pass

urlpatterns += i18n_patterns(
    path("", include("gift_manager.urls", namespace="gift_manager")),
)
