"""The same action has the same button on every page (see grid-actions.js ACTION_CONFIG)."""

import re
from pathlib import Path

import pytest
from django.urls import reverse
from django.utils.html import escape

from gift_manager.permissions import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import ReceivedGiftFactory
from gift_manager.tests.factories import RelationFactory

TEMPLATE_ROOT = Path(__file__).resolve().parents[2] / "templates"
HTMX = {"HTTP_HX_REQUEST": "true"}

DETAIL_PAGES = {
    "person": (PersonFactory, "person_id", "person"),
    "group": (PersonGroupFactory, "group_id", "person_group"),
    "gift": (GiftFactory, "gift_id", "gift"),
    "tag": (GiftTagFactory, "tag_id", "gift_tag"),
    "event": (EventFactory, "event_id", "event"),
    "plan": (RelationFactory, "relation_id", "relation"),
}


def _create(kind, user, level=PermissionLevel.OWNER):
    """Return an object of ``kind`` the user can access, its public ID and its URL prefix."""
    if kind == "received gift":
        obj = ReceivedGiftFactory(recipient_user=user)
        return obj, obj.received_gift_id, "received_gift"
    factory, id_field, url_prefix = DETAIL_PAGES[kind]
    obj = factory()
    create_or_update_permission(user, obj, permission_level=level)
    return obj, getattr(obj, id_field), url_prefix


def _tag_with(content, *fragments):
    """Return the first link or button whose opening tag has all the fragments."""
    for match in re.finditer(r"<(a|button)\b[^>]*>.*?</\1>", content, re.DOTALL):
        opening = match.group(0).split(">", 1)[0]
        if all(fragment in opening for fragment in fragments):
            return match.group(0)
    return None


@pytest.mark.django_db
@pytest.mark.parametrize("kind", [*DETAIL_PAGES, "received gift"])
class TestDetailButtons:
    """Buttons of a detail page and of the same object's side panel."""

    def test_panel_links_to_the_full_page(self, client, user, kind):
        obj, pk, prefix = _create(kind, user)
        client.force_login(user)
        url = reverse(f"gift_manager:{prefix}_detail", kwargs={"pk": pk})

        assert obj.get_absolute_url() == url
        content = client.get(url, **HTMX).content.decode()
        link = _tag_with(content, f'href="{url}"', "btn-outline-secondary")
        assert link is not None
        assert "Full view" in link

    def test_page_opens_edit_in_the_panel_and_delete_in_the_dialog(self, client, user, kind):
        _obj, pk, prefix = _create(kind, user)
        client.force_login(user)
        content = client.get(
            reverse(f"gift_manager:{prefix}_detail", kwargs={"pk": pk})
        ).content.decode()

        edit_url = reverse(f"gift_manager:{prefix}_edit", kwargs={"pk": pk})
        edit = _tag_with(content, f'href="{edit_url}"', 'data-action="edit"')
        assert edit is not None
        assert "fa-pen" in edit

        delete_url = reverse(f"gift_manager:{prefix}_delete", kwargs={"pk": pk})
        delete = _tag_with(content, f'href="{delete_url}"', 'data-action="delete"')
        assert delete is not None
        assert "fa-trash" in delete
        # app-shell.js leaves the page once its own object is gone
        assert "data-page-delete" in delete

    def test_panel_uses_the_same_edit_and_delete_buttons(self, client, user, kind):
        _obj, pk, prefix = _create(kind, user)
        client.force_login(user)
        content = client.get(
            reverse(f"gift_manager:{prefix}_detail", kwargs={"pk": pk}), **HTMX
        ).content.decode()

        edit_url = reverse(f"gift_manager:{prefix}_edit", kwargs={"pk": pk})
        edit = _tag_with(content, f'data-edit-url="{edit_url}"')
        assert edit is not None
        assert "btn-primary" in edit
        assert "fa-pen" in edit
        delete_url = reverse(f"gift_manager:{prefix}_delete", kwargs={"pk": pk})
        delete = _tag_with(content, f'data-delete-url="{delete_url}"')
        assert delete is not None
        assert "btn-outline-danger" in delete


@pytest.mark.django_db
@pytest.mark.parametrize("kind", list(DETAIL_PAGES))
def test_viewer_gets_a_locked_edit_button(client, user, kind):
    _obj, pk, prefix = _create(kind, user, PermissionLevel.VIEWER)
    client.force_login(user)
    content = client.get(
        reverse(f"gift_manager:{prefix}_detail", kwargs={"pk": pk})
    ).content.decode()

    edit_url = reverse(f"gift_manager:{prefix}_edit", kwargs={"pk": pk})
    assert f'href="{edit_url}"' not in content
    locked = _tag_with(content, "disabled", "You do not have permission to edit this object")
    assert locked is not None
    assert "fa-lock" in locked


@pytest.mark.django_db
@pytest.mark.parametrize("kind", [*DETAIL_PAGES, "received gift"])
def test_page_refresh_brings_the_buttons_up_to_date(client, user, kind):
    _obj, pk, prefix = _create(kind, user)
    client.force_login(user)
    url = reverse(f"gift_manager:{prefix}_detail", kwargs={"pk": pk})

    page = client.get(url).content.decode()
    assert page.count('id="detail-page-actions"') == 1
    refreshed = client.get(f"{url}?surface=page", **HTMX).content.decode()
    assert refreshed.count('id="detail-page-actions"') == 1
    panel = client.get(url, **HTMX).content.decode()
    assert "detail-page-actions" not in panel


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("kind", "list_name"),
    [
        ("person", "recipients"),
        ("group", "person_groups"),
        ("gift", "gifts"),
        ("tag", "gift_tag_explorer"),
        ("event", "events"),
        ("plan", "relations"),
        ("received gift", "received_gift_list"),
    ],
)
def test_page_starts_with_the_back_link_the_name_and_the_buttons(client, user, kind, list_name):
    obj, pk, prefix = _create(kind, user)
    client.force_login(user)
    content = client.get(
        reverse(f"gift_manager:{prefix}_detail", kwargs={"pk": pk})
    ).content.decode()

    header, details = content.split("detail-page-shell", 1)[1].split('class="detail-fields', 1)
    back_link = _tag_with(header, f'href="{reverse(f"gift_manager:{list_name}")}"')
    assert back_link is not None
    assert "fa-arrow-left" in back_link
    name = obj.title if kind == "received gift" else escape(str(obj))
    title = re.search(r"<h1>(.*?)</h1>", header, re.DOTALL)
    assert name in title.group(1)
    assert content.count("<h1") == 1
    assert header.index(back_link) < title.start() < header.index('id="detail-page-actions"')
    assert 'id="detail-page-actions"' not in details


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("kind", "label"),
    [
        ("person", "New gift plan"),
        ("group", "New gift plan"),
        ("gift", "New gift plan"),
        ("tag", "New gift with this tag"),
        ("event", "Edit event"),
        ("plan", "Edit gift plan"),
        ("received gift", "Edit received gift"),
    ],
)
def test_page_has_one_main_button_and_a_menu(client, user, kind, label):
    _obj, pk, prefix = _create(kind, user)
    client.force_login(user)
    content = client.get(
        reverse(f"gift_manager:{prefix}_detail", kwargs={"pk": pk})
    ).content.decode()

    main = _tag_with(content, 'id="detail-page-main-action"', "btn-primary")
    assert label in main
    menu = content.split('id="detail-page-more-actions"', 1)[1].split("</ul>", 1)[0]
    assert "Delete" in menu
    assert "btn-primary" not in menu


@pytest.mark.django_db
def test_own_person_page_does_not_offer_a_gift_plan(client, user):
    person, pk, _prefix = _create("person", user)
    person.account = user
    person.save()
    client.force_login(user)
    content = client.get(reverse("gift_manager:person_detail", kwargs={"pk": pk})).content.decode()

    assert "Edit person" in _tag_with(content, 'id="detail-page-main-action"')


def _template_buttons():
    """Yield (location, opening tag, whole element) for every .btn of the templates."""
    pattern = re.compile(
        r"<(a|button)\b((?:[^>\"']|\"[^\"]*\"|'[^']*'|(?<=-)>)*?)>(.*?)</\1>", re.DOTALL
    )
    for path in sorted(TEMPLATE_ROOT.rglob("*.html")):
        content = path.read_text(encoding="utf-8")
        for match in pattern.finditer(content):
            css = re.search(r'class="([^"]*)"', match.group(2), re.DOTALL)
            if css and re.search(r"\bbtn\b", css.group(1)):
                line = content.count("\n", 0, match.start()) + 1
                yield f"{path.relative_to(TEMPLATE_ROOT)}:{line}", css.group(1), match.group(0)


def test_templates_use_one_icon_and_one_colour_per_action():
    retired_icons = {
        "fa-edit": "fa-pen",
        "fa-trash-alt": "fa-trash",
        "fa-share-alt": "fa-share-nodes",
    }
    offenders = []
    for location, css, html in _template_buttons():
        offenders += [
            f"{location}: {old} instead of {new}"
            for old, new in retired_icons.items()
            if re.search(rf"\b{old}\b(?!-)", html)
        ]
        if re.search(r"fa-pen\b(?!-)", html) and "btn-primary" not in css:
            offenders.append(f"{location}: Edit is not btn-primary")
        if re.search(r"fa-(eye|copy)\b(?!-)", html) and re.search(
            r"btn-(outline-)?(primary|info)|btn-secondary", css
        ):
            offenders.append(f"{location}: Details and Duplicate are not btn-outline-secondary")
    assert offenders == []


def test_create_buttons_are_all_named_new():
    pattern = re.compile(
        r"trans [\"'](Create new |Create (group|tag|gift|person|a gift plan)[\"']|"
        r"New (Gift|Person|Group|Event)\b)"
    )
    offenders = [location for location, _css, html in _template_buttons() if pattern.search(html)]
    assert offenders == []


def test_new_plan_button_of_a_person_opens_as_a_creation():
    content = (TEMPLATE_ROOT / "gift_manager/includes/relation_cards_partial.html").read_text(
        encoding="utf-8"
    )
    button = _tag_with(content, "person_relation_create", 'data-action="create"')
    assert button is not None
    assert "New gift plan" in button


def test_french_uses_one_verb_for_edit():
    catalog = (TEMPLATE_ROOT.parents[1] / "locale" / "fr" / "LC_MESSAGES" / "django.po").read_text(
        encoding="utf-8"
    )
    assert "Éditer" not in catalog
