"""Template tags for progressive enhancement fallbacks."""

from django import template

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
