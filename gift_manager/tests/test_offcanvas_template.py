"""Tests for the reusable offcanvas panel template."""

from django.template.loader import render_to_string
from django.utils import translation


def test_script_strings_are_escaped_in_french():
    """French apostrophes must not break the inline script of the panel."""
    with translation.override("fr"):
        rendered = render_to_string("gift_manager/includes/offcanvas_base.html")

    assert "n'avez pas la permission d'effectuer" not in rendered
    assert "n\\u0027avez pas la permission d\\u0027effectuer cette action." in rendered
