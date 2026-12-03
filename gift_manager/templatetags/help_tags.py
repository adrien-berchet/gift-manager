"""Template tags for the Help pages."""

import logging

from django import template
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.templatetags.static import static
from django.utils.translation import get_language

from gift_manager.help_figures import HELP_THEMES
from gift_manager.help_figures import figure_static_path
from gift_manager.help_figures import get_help_figure
from gift_manager.help_figures import help_language
from gift_manager.help_figures import load_manifest
from gift_manager.help_figures import manifest_key

logger = logging.getLogger(__name__)

register = template.Library()


@register.inclusion_tag("gift_manager/help/figure.html")
def help_figure(name: str) -> dict:
    """Render a Help screenshot in the active language, one image per theme.

    A figure that is not registered or not captured renders nothing, so a Help page never
    breaks in production; under the test settings it raises instead, so tests catch it.
    """
    figure = get_help_figure(name)
    lang = help_language(get_language())
    manifest = load_manifest()
    keys = [manifest_key(name, lang, theme) for theme in HELP_THEMES]
    if figure is None or any(key not in manifest for key in keys):
        message = f"Help figure {name} is missing for language {lang}"
        if getattr(settings, "TESTING", False):
            raise ImproperlyConfigured(message)
        logger.error(message)
        return {"figure": None}

    images = [
        {
            "theme": theme,
            "url": static(figure_static_path(name, lang, theme)),
            "width": manifest[key]["width"],
            "height": manifest[key]["height"],
        }
        for theme, key in zip(HELP_THEMES, keys, strict=True)
    ]
    return {"figure": figure, "images": images}
