"""Guards for the Font Awesome integration, so a major upgrade cannot silently change the UI.

Font Awesome 7 made every icon fixed width by default and renamed its font families
("Font Awesome 7 Free"). The app keeps the auto width (``fa-width-auto`` on ``<body>``) and
refers to the icon font through Font Awesome's own custom properties instead of family names.
"""

import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
APP_ROOT = PROJECT_ROOT / "gift_manager"
TEMPLATES = APP_ROOT / "templates"
CSS_DIR = APP_ROOT / "static/gift_manager/css"
FA_CDN = re.compile(r"cdnjs\.cloudflare\.com/ajax/libs/font-awesome/(\d+\.\d+\.\d+)/")


def _layouts_loading_font_awesome():
    """Templates that load the Font Awesome stylesheet: the standalone page layouts."""
    return [
        path
        for path in TEMPLATES.rglob("*.html")
        if FA_CDN.search(path.read_text()) and 'rel="stylesheet"' in path.read_text()
    ]


def _template_font_awesome_version():
    versions = {
        version
        for path in _layouts_loading_font_awesome()
        for version in FA_CDN.findall(path.read_text())
    }
    assert len(versions) == 1, f"templates load several Font Awesome versions: {versions}"
    return versions.pop()


def test_font_awesome_layouts_are_found():
    layouts = {path.relative_to(TEMPLATES).as_posix() for path in _layouts_loading_font_awesome()}

    assert "gift_manager/base.html" in layouts
    assert "gift_manager/wishlist_guest.html" in layouts
    assert "gift_manager/secret_santa/participant_page.html" in layouts


def test_layouts_keep_auto_width_icons():
    """Every layout opts out of Font Awesome 7 fixed-width icons on its <body>."""
    for path in _layouts_loading_font_awesome():
        body = re.search(r"<body\b[^>]*>", path.read_text())

        assert body, f"{path.name} has no <body> tag"
        body_class = re.search(r'class="([^"]*)"', body.group(0))
        assert body_class and "fa-width-auto" in body_class.group(1).split(), (
            f"{path.name}: <body> must have the fa-width-auto class"
        )


def test_css_does_not_hardcode_font_awesome_family_names():
    """Family names change with each major version: use var(--fa-font-solid) and friends."""
    offenders = [
        f"{path.name}:{number}"
        for path in CSS_DIR.glob("*.css")
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        if re.search(r"Font ?Awesome", line, re.IGNORECASE)
        and re.search(r"font(-family)?\s*:", line)
    ]

    assert offenders == []


def test_css_font_awesome_urls_match_the_templates():
    """Fonts loaded from CSS must come from the same release as the stylesheet."""
    expected = _template_font_awesome_version()
    mismatches = [
        f"{path.name}: {version}"
        for path in CSS_DIR.glob("*.css")
        for version in FA_CDN.findall(path.read_text())
        if version != expected
    ]

    assert mismatches == [], f"expected Font Awesome {expected}"


def test_deprecated_fixed_width_class_is_not_used():
    """fa-fw is deprecated in Font Awesome 7: fa-width-fixed replaces it."""
    sources = [
        *TEMPLATES.rglob("*.html"),
        *(APP_ROOT / "static/gift_manager/js").rglob("*.js"),
        *CSS_DIR.glob("*.css"),
        *(path for path in APP_ROOT.rglob("*.py") if "tests" not in path.parts),
    ]
    offenders = [path.name for path in sources if re.search(r"\bfa-fw\b", path.read_text())]

    assert offenders == []
