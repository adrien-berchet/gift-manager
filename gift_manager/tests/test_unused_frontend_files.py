"""Every template, script and stylesheet is used by the application."""

import re
from pathlib import Path

import allauth

from gift_manager.help_topics import HELP_TOPICS
from gift_manager.public_lists.emails import CONFIRM
from gift_manager.public_lists.emails import ITEM_CHANGED
from gift_manager.public_lists.emails import PROMISE_CANCELLED
from gift_manager.secret_santa.emails import ASSIGNMENT
from gift_manager.secret_santa.emails import INVITATION
from gift_manager.secret_santa.emails import WISHES_CHANGED

PROJECT_ROOT = Path(__file__).resolve().parents[2]
APP_ROOT = PROJECT_ROOT / "gift_manager"
TESTS_ROOT = APP_ROOT / "tests"
VENDOR_ROOT = APP_ROOT / "static/gift_manager/vendor"
ALLAUTH_TEMPLATES = Path(allauth.__file__).parent / "templates"

# help_topics.py and the emails.py modules build the names of these templates
HELP_TEMPLATES = {topic.template for topic in HELP_TOPICS}
EMAIL_TEMPLATES = {
    f"gift_manager/email/{kind}.{extension}"
    for kind in (
        *(f"secret_santa_{kind}" for kind in (ASSIGNMENT, INVITATION, WISHES_CHANGED)),
        *(f"public_list_{kind}" for kind in (CONFIRM, ITEM_CHANGED, PROMISE_CANCELLED)),
    )
    for extension in ("html", "txt")
}
# Django renders it for an address that leads nowhere
ERROR_TEMPLATES = {"404.html"}


def frontend_files() -> dict[str, Path]:
    """Return the templates, scripts and stylesheets by the name that Django loads them with."""
    templates = APP_ROOT / "templates"
    static = APP_ROOT / "static"
    files = {
        path.relative_to(templates).as_posix(): path
        for path in templates.rglob("*")
        if path.is_file()
    }
    files |= {
        path.relative_to(static).as_posix(): path
        for path in static.rglob("*")
        if path.suffix in {".js", ".css"} and not path.is_relative_to(VENDOR_ROOT)
    }
    return files


def application_sources() -> dict[Path, str]:
    """Return the text of the application files, without the tests: they do not make a file used."""
    return {
        path: path.read_text(encoding="utf-8")
        for root in (APP_ROOT, PROJECT_ROOT / "GiftManager")
        for path in root.rglob("*")
        if path.suffix in {".py", ".html", ".txt", ".js", ".css"}
        and not path.is_relative_to(TESTS_ROOT)
    }


def is_loaded_by_allauth(name: str) -> bool:
    """Tell whether a template replaces one of django-allauth, which loads it by name.

    ``h1__entrance.html`` is the variant of the ``h1.html`` element for the "entrance" tag.
    An email has an HTML version when there is one next to the text version of allauth.
    """
    replaced = re.sub(r"__\w+\.html$", ".html", name)
    replaced = re.sub(r"^(account/email/\w+_message)\.html$", r"\1.txt", replaced)
    return (ALLAUTH_TEMPLATES / replaced).is_file()


def test_every_template_script_and_stylesheet_is_used():
    sources = application_sources()

    unused = [
        str(path.relative_to(PROJECT_ROOT))
        for name, path in sorted(frontend_files().items())
        if name not in HELP_TEMPLATES | EMAIL_TEMPLATES | ERROR_TEMPLATES
        and not is_loaded_by_allauth(name)
        and not any(name in text for source, text in sources.items() if source != path)
    ]

    assert not unused, (
        "No application file mentions the full name of these files (such as "
        "gift_manager/base.html):\n  "
        + "\n  ".join(unused)
        + "\nRemove them with everything only they used. If the code builds the name of one of "
        "them, add it to the exceptions of this test, taken from where the code builds it."
    )
