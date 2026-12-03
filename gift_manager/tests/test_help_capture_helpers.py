"""Unit tests for the pure helpers of the Help screenshot capture module."""

import io
import json

import pytest
from PIL import Image

from gift_manager.tests.e2e.help_screenshots.capture import DEVICE_SCALE_FACTOR
from gift_manager.tests.e2e.help_screenshots.capture import clip_rect
from gift_manager.tests.e2e.help_screenshots.capture import save_webp
from gift_manager.tests.e2e.help_screenshots.capture import write_manifest


def make_png(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (200, 30, 90)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_save_webp_returns_css_pixel_size(tmp_path):
    dest = tmp_path / "en" / "light" / "x.webp"

    size = save_webp(make_png(800, 400), dest)

    assert DEVICE_SCALE_FACTOR == 2
    assert size == (400, 200)
    with Image.open(dest) as image:
        assert image.format == "WEBP"
        assert image.size == (800, 400)


def test_write_manifest_overwrites_with_sorted_keys(tmp_path):
    path = tmp_path / "manifest.json"
    write_manifest({"en/light/stale": {"width": 1, "height": 2}}, path)

    write_manifest(
        {
            "en/light/b": {"width": 1, "height": 2},
            "en/light/a": {"width": 3, "height": 4},
        },
        path,
    )

    text = path.read_text()
    assert list(json.loads(text)) == ["en/light/a", "en/light/b"]
    assert text.endswith("\n")


def test_clip_rect_pads_rounds_and_clamps_to_the_document():
    boxes = [{"x": 10.4, "y": 30.6, "width": 100.2, "height": 50.1}]

    rect = clip_rect(boxes, padding=16, doc_width=120, doc_height=1000)

    assert rect == {"x": 0, "y": 14, "width": 120, "height": 83}


def test_clip_rect_unites_several_boxes():
    boxes = [
        {"x": 100, "y": 100, "width": 200, "height": 40},
        {"x": 80, "y": 300, "width": 300, "height": 100},
    ]

    rect = clip_rect(boxes, padding=0, doc_width=1280, doc_height=2000)

    assert rect == {"x": 80, "y": 100, "width": 300, "height": 300}


def test_clip_rect_rejects_no_boxes():
    with pytest.raises(ValueError, match="no element"):
        clip_rect([], padding=0, doc_width=100, doc_height=100)


def test_sample_text_has_the_same_keys_in_every_language():
    """Every sample string exists in each Help language, and the French data is French."""
    from gift_manager.help_figures import HELP_LANGUAGES
    from gift_manager.tests.e2e.help_screenshots.sample_data import SAMPLE_TEXT

    assert set(SAMPLE_TEXT) == set(HELP_LANGUAGES)
    assert set(SAMPLE_TEXT["en"]) == set(SAMPLE_TEXT["fr"])
    assert SAMPLE_TEXT["fr"]["event"] == "Noël"
    assert SAMPLE_TEXT["en"]["username"] != SAMPLE_TEXT["fr"]["username"]
