"""Template tags for progressive enhancement fallbacks."""

from django import template
from django.urls import reverse

register = template.Library()


@register.filter
def lookup(dictionary, key):
    """Look up a key in a dictionary."""
    if isinstance(dictionary, dict):
        return dictionary.get(key, "")

    # Handle object attribute lookup
    if hasattr(dictionary, key):
        return getattr(dictionary, key)

    return ""


@register.simple_tag
def fallback_url(view_name, *args, **kwargs):
    """Generate URL with no_js parameter."""
    url = reverse(view_name, args=args, kwargs=kwargs)
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}no_js=1"
