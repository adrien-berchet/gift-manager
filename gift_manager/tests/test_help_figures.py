"""Tests for the Help page figures: registry, manifest and the ``help_figure`` tag."""

import json
import logging
import re
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.exceptions import ImproperlyConfigured
from django.template import Context
from django.template import Template
from django.template.loader import get_template
from django.urls import reverse
from django.utils import translation

from gift_manager import help_figures
from gift_manager.help_figures import FIGURE_NAMES
from gift_manager.help_figures import HELP_FIGURES
from gift_manager.help_figures import figure_static_path
from gift_manager.help_figures import help_language
from gift_manager.help_figures import load_manifest
from gift_manager.help_figures import manifest_key
from gift_manager.help_topics import HELP_TOPICS


@pytest.fixture(autouse=True)
def _restore_active_language():
    """Requests to /fr/ activate French and nothing resets it; do not leak into later tests."""
    yield
    translation.activate(settings.LANGUAGE_CODE)


@pytest.fixture
def fake_manifest(tmp_path, monkeypatch):
    """Point the manifest at a temporary file holding ``gift-card`` in every language and theme."""
    path = tmp_path / "manifest.json"
    entries = {
        manifest_key("gift-card", lang, theme): {"width": 400, "height": 200}
        for lang in help_figures.HELP_LANGUAGES
        for theme in help_figures.HELP_THEMES
    }
    path.write_text(json.dumps(entries))
    monkeypatch.setattr(help_figures, "MANIFEST_PATH", path)
    load_manifest.cache_clear()
    yield path
    load_manifest.cache_clear()


def render(source: str) -> str:
    return Template("{% load help_tags %}" + source).render(Context({}))


def test_registry_names_are_unique_and_complete():
    """Every planned figure is registered once, with a caption and an alt text."""
    assert len(FIGURE_NAMES) == len(set(FIGURE_NAMES)) == 11
    assert set(FIGURE_NAMES) == {
        "gift-plan-card",
        "recipient-card",
        "gift-card",
        "gift-suggestion",
        "wishlist-guest-link",
        "gift-plan-claimed",
        "secret-santa-participant",
        "received-gift-card",
        "bookmarklet",
        "reminders-settings",
        "event-recipients",
    }
    for figure in HELP_FIGURES:
        assert str(figure.caption)
        assert str(figure.alt)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("en", "en"),
        ("en-us", "en"),
        ("fr", "fr"),
        ("fr-fr", "fr"),
        (None, "en"),
        ("de", "en"),
    ],
)
def test_help_language_normalises(code, expected):
    assert help_language(code) == expected


def test_figure_static_path():
    assert (
        figure_static_path("gift-card", "fr", "dark")
        == "gift_manager/images/help/fr/dark/gift-card.webp"
    )


def test_missing_manifest_file_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(help_figures, "MANIFEST_PATH", tmp_path / "absent.json")
    load_manifest.cache_clear()
    try:
        assert load_manifest() == {}
    finally:
        load_manifest.cache_clear()


def test_figure_renders_both_themes_with_dimensions(fake_manifest):
    html = render('{% help_figure "gift-card" %}')

    assert html.count("<img") == 2
    assert "help-figure__img--light" in html
    assert "help-figure__img--dark" in html
    assert "images/help/en/light/gift-card.webp" in html
    assert "images/help/en/dark/gift-card.webp" in html
    assert html.count('loading="lazy"') == 2
    assert html.count('width="400"') == 2
    assert html.count('height="200"') == 2
    figure = next(f for f in HELP_FIGURES if f.name == "gift-card")
    assert html.count(f'alt="{figure.alt}"') == 2
    assert "<figcaption" in html
    assert str(figure.caption) in html


def test_figure_uses_french_images_under_french(fake_manifest):
    with translation.override("fr"):
        html = render('{% help_figure "gift-card" %}')

    assert "images/help/fr/light/gift-card.webp" in html
    assert "images/help/fr/dark/gift-card.webp" in html
    assert "images/help/en/" not in html


def test_unregistered_figure_renders_nothing_and_logs(fake_manifest, caplog, settings):
    settings.TESTING = False
    with caplog.at_level(logging.ERROR):
        html = render('{% help_figure "nope" %}')

    assert "<figure" not in html
    assert "nope" in caplog.text


def test_uncaptured_figure_renders_nothing_and_logs(fake_manifest, caplog, settings):
    """Outside tests, a registered figure missing from the manifest does not break the page."""
    settings.TESTING = False
    with caplog.at_level(logging.ERROR):
        html = render('{% help_figure "gift-plan-card" %}')

    assert "<figure" not in html
    assert "gift-plan-card" in caplog.text


@pytest.mark.parametrize("name", ["nope", "gift-plan-card"])
def test_missing_figure_fails_loudly_in_tests(fake_manifest, settings, name):
    """A figure placed anywhere without a capture breaks the test suite, not a production page."""
    settings.TESTING = True

    with pytest.raises(ImproperlyConfigured, match=name):
        render(f'{{% help_figure "{name}" %}}')


FIGURE_TAG = re.compile(r"""\{%\s*help_figure\s+["']([a-z-]+)["']""")


def _figures_used_in_help_topics() -> list[str]:
    used = []
    for topic in HELP_TOPICS:
        source = Path(get_template(topic.template).origin.name).read_text(encoding="utf-8")
        used += FIGURE_TAG.findall(source)
    return used


def test_every_figure_is_placed_once_in_the_help_topics():
    used = _figures_used_in_help_topics()

    assert sorted(used) == sorted(FIGURE_NAMES)


@pytest.mark.parametrize("name", FIGURE_NAMES)
def test_every_figure_is_captured_for_every_language_and_theme(name):
    load_manifest.cache_clear()
    manifest = load_manifest()

    for lang in help_figures.HELP_LANGUAGES:
        for theme in help_figures.HELP_THEMES:
            assert manifest_key(name, lang, theme) in manifest
            assert finders.find(figure_static_path(name, lang, theme))


@pytest.mark.django_db
@pytest.mark.parametrize("lang", ["en", "fr"])
def test_help_topic_shows_figures_in_the_page_language(client, lang):
    load_manifest.cache_clear()
    with translation.override(lang):
        url = reverse("gift_manager:help_topic", args=["how-it-works"])

    html = client.get(url).content.decode()

    assert f"images/help/{lang}/light/gift-plan-card.webp" in html
    assert f"images/help/{lang}/dark/gift-plan-card.webp" in html
