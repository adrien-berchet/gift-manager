"""Registry of the screenshots shown on the Help pages.

Each figure is captured in every Help language and theme by the on-demand Playwright module
``gift_manager/tests/e2e/help_screenshots/`` (see ``docs/ai/testing.md``), which also writes the
manifest of image sizes read here.
"""

import functools
import json
from pathlib import Path
from typing import NamedTuple

from django.utils.translation import gettext_lazy as _

HELP_LANGUAGES: tuple[str, ...] = ("en", "fr")
HELP_THEMES: tuple[str, ...] = ("light", "dark")

STATIC_PREFIX = "gift_manager/images/help"
MANIFEST_PATH = Path(__file__).resolve().parent / "static" / STATIC_PREFIX / "manifest.json"


class HelpFigure(NamedTuple):
    """One screenshot shown on a Help page."""

    name: str
    caption: str
    alt: str


HELP_FIGURES: tuple[HelpFigure, ...] = (
    HelpFigure(
        name="gift-plan-card",
        caption=_("A gift plan card, as it appears in your gift plans list."),
        alt=_("A gift plan card showing its status, gift day, recipient, gift and occasion"),
    ),
    HelpFigure(
        name="recipient-card",
        caption=_("A recipient card, as it appears in your recipients list."),
        alt=_("A recipient card showing the person and the group they belong to"),
    ),
    HelpFigure(
        name="gift-card",
        caption=_("A gift idea card, as it appears in your gifts list."),
        alt=_("A gift idea card showing the gift and its tags"),
    ),
    HelpFigure(
        name="gift-suggestion",
        caption=_("A suggestion on a recipient's page, ready to be accepted."),
        alt=_("A gift suggestion from your catalogue with its accept button"),
    ),
    HelpFigure(
        name="event-recipients",
        caption=_("The recipients of one date of an event, on the event page."),
        alt=_(
            "An event's recipient list showing who is covered by a gift plan and who still "
            "needs one"
        ),
    ),
    HelpFigure(
        name="wishlist-guest-link",
        caption=_("The guest link, at the bottom of your wishlist page."),
        alt=_("The wishlist page with the guest link section highlighted"),
    ),
    HelpFigure(
        name="gift-plan-claimed",
        caption=_("A shared gift plan claimed by a friend, so nobody buys it twice."),
        alt=_("The coordination section of a shared gift plan showing who claimed it"),
    ),
    HelpFigure(
        name="secret-santa-participant",
        caption=_("What a participant sees when they open their personal link."),
        alt=_("A Secret Santa participant page showing whom they drew"),
    ),
    HelpFigure(
        name="received-gift-card",
        caption=_("A received gift, with its thank-you still to write."),
        alt=_("A received gift card showing the gift, who gave it and the thank-you marker"),
    ),
    HelpFigure(
        name="bookmarklet",
        caption=_("Save from a website, in the preferences of your profile."),
        alt=_("The profile preferences with the button to save from a website highlighted"),
    ),
    HelpFigure(
        name="reminders-settings",
        caption=_("The Reminders section of your profile."),
        alt=_("The profile page with the Reminders section highlighted"),
    ),
)

FIGURE_NAMES: tuple[str, ...] = tuple(figure.name for figure in HELP_FIGURES)
_FIGURES_BY_NAME = {figure.name: figure for figure in HELP_FIGURES}


def get_help_figure(name: str) -> HelpFigure | None:
    """Return the registered figure called ``name``, or None."""
    return _FIGURES_BY_NAME.get(name)


def help_language(code: str | None) -> str:
    """Map an active language code (``fr-fr``, ``en-us``, None...) to a Help image language."""
    if code and code.lower().startswith("fr"):
        return "fr"
    return "en"


def figure_static_path(name: str, lang: str, theme: str) -> str:
    """Return the static path of one captured image."""
    return f"{STATIC_PREFIX}/{lang}/{theme}/{name}.webp"


def manifest_key(name: str, lang: str, theme: str) -> str:
    """Return the manifest key of one captured image."""
    return f"{lang}/{theme}/{name}"


@functools.cache
def load_manifest() -> dict[str, dict[str, int]]:
    """Return the CSS-pixel sizes of the captured images, keyed by :func:`manifest_key`."""
    if not MANIFEST_PATH.exists():
        return {}
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
