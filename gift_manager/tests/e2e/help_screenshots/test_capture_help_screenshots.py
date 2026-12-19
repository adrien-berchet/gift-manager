"""Regenerate the Help page screenshots (on demand only).

Run with ``HELP_SCREENSHOTS=1 tox run -e e2e -- gift_manager/tests/e2e/help_screenshots/``.
It writes every figure of ``gift_manager.help_figures`` in each Help language and theme under
``gift_manager/static/gift_manager/images/help/``, and replaces the manifest of their sizes.
The server clock is frozen at ``FROZEN_NOW``, so the dates shown in the figures do not change
from one run to the next.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING
from unittest import mock

import pytest
from django.conf import settings
from django.urls import reverse
from django.utils import translation

from gift_manager import help_figures
from gift_manager.help_figures import FIGURE_NAMES
from gift_manager.help_figures import HELP_LANGUAGES
from gift_manager.help_figures import HELP_THEMES
from gift_manager.help_figures import figure_static_path
from gift_manager.help_figures import manifest_key
from gift_manager.tests.e2e.help_screenshots.capture import capture_element
from gift_manager.tests.e2e.help_screenshots.capture import capture_highlighted
from gift_manager.tests.e2e.help_screenshots.capture import capture_region
from gift_manager.tests.e2e.help_screenshots.capture import new_capture_context
from gift_manager.tests.e2e.help_screenshots.capture import write_manifest
from gift_manager.tests.e2e.help_screenshots.sample_data import HelpSampleData
from gift_manager.tests.e2e.help_screenshots.sample_data import build_help_sample_data

if TYPE_CHECKING:
    from collections.abc import Callable

pytestmark = [
    pytest.mark.frontend,
    pytest.mark.e2e,
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(
        os.environ.get("HELP_SCREENSHOTS") != "1",
        reason="set HELP_SCREENSHOTS=1 to regenerate the Help screenshots",
    ),
]

STATIC_DIR = Path(help_figures.__file__).resolve().parent / "static"
# Every capture runs at this instant (Dec. 13, 2026 in Paris), so due dates, claim and receipt
# dates and relative labels ("in 12 days") stay the same on each run. The sample Christmas
# event, 12 days later, then falls on Dec. 25.
FROZEN_NOW = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
WAIT_MS = 20_000
# Never part of a screenshot: the debug toolbar and transient messages. The fixed navbar
# scrolls away with the page so that it never covers a capture lower down.
HIDE_CSS = """
#djDebug, .toast-container, .alert-dismissible { display: none !important; }
#navigation.fixed-top { position: absolute !important; }
"""
# Links shown in fields (guest link, calendar feed) point at a neutral host, not the test server
NEUTRAL_LINKS_JS = """() => {
    const origin = location.origin;
    document.querySelectorAll('input, textarea').forEach(field => {
        if (field.value && field.value.includes(origin)) {
            field.value = field.value.replaceAll(origin, 'https://example.com');
        }
    });
}"""


def _card_grid(grid_id: str, object_id: object) -> tuple[str, str]:
    """Return (wait selector, capture selector) for one row of a Grid.js list in card view."""
    ready = (
        f'#{grid_id}[data-view="card"]:not(.grid-page-resizing):not([aria-busy="true"]) '
        "tbody tr.gridjs-tr"
    )
    return ready, f'#{grid_id} tbody tr.gridjs-tr:has(a[href*="{object_id}"])'


@dataclass(frozen=True)
class FigureSpec:
    """How to capture one figure from the sample account."""

    name: str
    url: Callable[[HelpSampleData], str]
    target: Callable[[HelpSampleData], str | list[str]]
    kind: str = "element"  # element, highlight or region
    wait: Callable[[HelpSampleData], str] | None = None
    signed_in: bool = True


FIGURES = (
    FigureSpec(
        name="gift-plan-card",
        url=lambda _: reverse("gift_manager:relations"),
        target=lambda d: f'article.gift-plan-card:has(a[href*="{d.plan.relation_id}"])',
    ),
    FigureSpec(
        name="recipient-card",
        url=lambda _: reverse("gift_manager:persons"),
        wait=lambda d: _card_grid("person-grid", d.recipient.person_id)[0],
        target=lambda d: _card_grid("person-grid", d.recipient.person_id)[1],
    ),
    FigureSpec(
        name="gift-card",
        url=lambda _: reverse("gift_manager:gifts"),
        wait=lambda d: _card_grid("gift-grid", d.gift_planned_id)[0],
        target=lambda d: _card_grid("gift-grid", d.gift_planned_id)[1],
    ),
    FigureSpec(
        name="gift-suggestion",
        url=lambda d: reverse("gift_manager:person_detail", args=[d.recipient.person_id]),
        wait=lambda _: '[data-gift-suggestion][data-suggestion-source="catalogue"]',
        target=lambda _: ".gift-suggestions-catalogue-block",
    ),
    FigureSpec(
        name="event-recipients",
        url=lambda d: reverse("gift_manager:event_detail", args=[d.event.event_id]),
        # The date, the summary and the rows: not the Other gift plans section below them
        target=lambda d: [
            f"#event-recipients-{d.event.event_id} .event-recipients-header",
            f"#event-recipients-{d.event.event_id} .event-recipient-rows",
        ],
        kind="region",
    ),
    FigureSpec(
        name="wishlist-guest-link",
        url=lambda _: reverse("gift_manager:wishlist_list"),
        target=lambda _: "section.wishlist-share",
        kind="highlight",
    ),
    FigureSpec(
        name="gift-plan-claimed",
        url=lambda d: reverse("gift_manager:relation_detail", args=[d.shared_plan.relation_id]),
        # The claim row only, not the comment thread below it
        target=lambda _: [
            "#relation-coordination h6 i",
            "#relation-coordination .badge",
            "#relation-coordination form button",
        ],
        kind="region",
    ),
    FigureSpec(
        name="secret-santa-participant",
        url=lambda d: reverse("gift_manager:secret_santa_participant", args=[d.participant.token]),
        target=lambda _: ["main h1", 'section[aria-labelledby="assignment-title"]'],
        kind="region",
        signed_in=False,
    ),
    FigureSpec(
        name="received-gift-card",
        url=lambda _: reverse("gift_manager:received_gift_list"),
        target=lambda _: "article.received-gift-item",
    ),
    FigureSpec(
        name="bookmarklet",
        url=lambda _: reverse("gift_manager:profile_detail"),
        target=lambda _: ".profile-section:has(.bookmarklet-link)",
        kind="highlight",
    ),
    FigureSpec(
        name="reminders-settings",
        url=lambda _: reverse("gift_manager:profile_detail"),
        target=lambda _: ".profile-section:has(#reminder-preferences-form)",
        kind="highlight",
    ),
)


def _session_cookie(client, user) -> dict[str, str]:
    client.force_login(user)
    return {
        "name": settings.SESSION_COOKIE_NAME,
        "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
    }


def _capture(context, spec: FigureSpec, data: HelpSampleData, dest: Path) -> tuple[int, int]:
    with translation.override(data.lang):
        url = spec.url(data)
    page = context.new_page()
    try:
        page.goto(url)
        page.add_style_tag(content=HIDE_CSS)
        page.evaluate(NEUTRAL_LINKS_JS)
        target = spec.target(data)
        first = target[-1] if isinstance(target, list) else target
        wait = spec.wait(data) if spec.wait else first
        page.wait_for_selector(wait, state="visible", timeout=WAIT_MS)
        page.wait_for_selector(first, state="visible", timeout=WAIT_MS)
        if spec.kind == "highlight":
            return capture_highlighted(page, target, dest)
        if spec.kind == "region":
            return capture_region(page, target, dest)
        return capture_element(page, target, dest)
    finally:
        page.close()


@pytest.fixture
def frozen_clock():
    """Freeze ``timezone.now`` (and so ``localdate`` and ``auto_now``) for the data and the server.

    The patch is process-wide, so it also covers the live server thread. The app reads the time
    through ``django.utils.timezone`` on every page these figures show.
    """
    with mock.patch("django.utils.timezone.now", return_value=FROZEN_NOW):
        yield


@pytest.mark.usefixtures("frozen_clock")
def test_capture_help_screenshots(browser, live_server, client):
    """Capture every Help figure in every language and theme, then rewrite the manifest."""
    assert {spec.name for spec in FIGURES} == set(FIGURE_NAMES)
    entries: dict[str, dict[str, int]] = {}
    for lang in HELP_LANGUAGES:
        data = build_help_sample_data(lang)
        session = _session_cookie(client, data.user)
        for theme in HELP_THEMES:
            signed_in = new_capture_context(browser, live_server.url, lang, theme, session)
            guest = new_capture_context(browser, live_server.url, lang, theme)
            try:
                for spec in FIGURES:
                    dest = STATIC_DIR / figure_static_path(spec.name, lang, theme)
                    context = signed_in if spec.signed_in else guest
                    width, height = _capture(context, spec, data, dest)
                    entries[manifest_key(spec.name, lang, theme)] = {
                        "width": width,
                        "height": height,
                    }
            finally:
                signed_in.close()
                guest.close()

    expected = len(FIGURE_NAMES) * len(HELP_LANGUAGES) * len(HELP_THEMES)
    assert len(entries) == expected
    write_manifest(entries, help_figures.MANIFEST_PATH)
