"""Helpers that capture Help screenshots from a live page and store them as WebP.

Playwright is only imported for type checking, so the pure helpers stay usable (and tested) in
the unit-test environment.
"""

from __future__ import annotations

import io
import json
import math
from typing import TYPE_CHECKING

from PIL import Image
from PIL import features

if TYPE_CHECKING:
    from pathlib import Path

    from playwright.sync_api import Browser
    from playwright.sync_api import BrowserContext
    from playwright.sync_api import Page

DEVICE_SCALE_FACTOR = 2
VIEWPORT = {"width": 1280, "height": 900}
WEBP_QUALITY = 80
PADDING = 8
HIGHLIGHT_CONTEXT_PX = 120
BROWSER_LOCALES = {"en": "en-US", "fr": "fr-FR"}

# Document coordinates (viewport rect + scroll offset) of the first match of each selector.
_DOCUMENT_BOXES_JS = """selectors => selectors.map(selector => {
    const element = document.querySelector(selector);
    if (!element) { throw new Error('No element for ' + selector); }
    const rect = element.getBoundingClientRect();
    return {x: rect.left + window.scrollX, y: rect.top + window.scrollY,
            width: rect.width, height: rect.height};
})"""
_DOCUMENT_SIZE_JS = """() => ({
    width: document.documentElement.scrollWidth,
    height: document.documentElement.scrollHeight,
})"""
_HIGHLIGHT_CSS = """%s {
    outline: 3px solid var(--color-primary) !important;
    outline-offset: 4px !important;
}"""


def clip_rect(
    boxes: list[dict[str, float]], padding: int, doc_width: int, doc_height: int
) -> dict[str, int]:
    """Return the integer rectangle around ``boxes`` grown by ``padding``, inside the document."""
    if not boxes:
        msg = "no element to capture"
        raise ValueError(msg)
    left = max(0, math.floor(min(box["x"] for box in boxes)) - padding)
    top = max(0, math.floor(min(box["y"] for box in boxes)) - padding)
    right = min(doc_width, math.ceil(max(box["x"] + box["width"] for box in boxes)) + padding)
    bottom = min(doc_height, math.ceil(max(box["y"] + box["height"] for box in boxes)) + padding)
    return {"x": left, "y": top, "width": right - left, "height": bottom - top}


def save_webp(png_bytes: bytes, dest: Path) -> tuple[int, int]:
    """Store a PNG screenshot as WebP and return its size in CSS pixels."""
    if not features.check("webp"):
        msg = "This Pillow build has no WebP support; install a Pillow wheel with libwebp."
        raise RuntimeError(msg)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(png_bytes)) as image:
        image.save(dest, format="WEBP", quality=WEBP_QUALITY, method=6)
        width, height = image.size
    return width // DEVICE_SCALE_FACTOR, height // DEVICE_SCALE_FACTOR


def write_manifest(entries: dict[str, dict[str, int]], path: Path) -> None:
    """Replace the manifest with ``entries``, sorted so that regenerating gives a stable diff."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def new_capture_context(
    browser: Browser,
    base_url: str,
    lang: str,
    theme: str,
    session_cookie: dict[str, str] | None = None,
) -> BrowserContext:
    """Open a browser context in ``lang`` and ``theme``, signed in when given a session."""
    context = browser.new_context(
        base_url=base_url,
        viewport=VIEWPORT,
        device_scale_factor=DEVICE_SCALE_FACTOR,
        locale=BROWSER_LOCALES[lang],
        color_scheme=theme,
        reduced_motion="reduce",
        extra_http_headers={"Accept-Language": BROWSER_LOCALES[lang]},
    )
    cookies = [{"name": "django_language", "value": lang, "url": base_url}]
    if session_cookie:
        cookies.append({**session_cookie, "url": base_url})
    context.add_cookies(cookies)
    context.add_init_script(
        f"if (location.origin !== 'null') {{ localStorage.setItem('theme', '{theme}'); }}"
    )
    return context


def _screenshot(page: Page, rect: dict[str, int], dest: Path) -> tuple[int, int]:
    page.evaluate("() => document.fonts.ready")
    png = page.screenshot(
        clip=rect, full_page=True, animations="disabled", caret="hide", type="png"
    )
    return save_webp(png, dest)


def capture_region(
    page: Page, selectors: list[str], dest: Path, padding: int = PADDING
) -> tuple[int, int]:
    """Capture the area covering the first match of every selector, plus ``padding``."""
    boxes = page.evaluate(_DOCUMENT_BOXES_JS, selectors)
    size = page.evaluate(_DOCUMENT_SIZE_JS)
    return _screenshot(page, clip_rect(boxes, padding, size["width"], size["height"]), dest)


def capture_element(page: Page, selector: str, dest: Path) -> tuple[int, int]:
    """Capture one element with a small padding."""
    return capture_region(page, [selector], dest)


def capture_highlighted(
    page: Page, selector: str, dest: Path, container: str = "main"
) -> tuple[int, int]:
    """Outline ``selector`` and capture it with some page around it, across ``container``."""
    page.add_style_tag(content=_HIGHLIGHT_CSS % selector)
    page.locator(selector).first.scroll_into_view_if_needed()
    target, frame = page.evaluate(_DOCUMENT_BOXES_JS, [selector, container])
    size = page.evaluate(_DOCUMENT_SIZE_JS)
    area = {
        "x": frame["x"],
        "y": target["y"] - HIGHLIGHT_CONTEXT_PX,
        "width": frame["width"],
        "height": target["height"] + 2 * HIGHLIGHT_CONTEXT_PX,
    }
    return _screenshot(page, clip_rect([area], 0, size["width"], size["height"]), dest)
