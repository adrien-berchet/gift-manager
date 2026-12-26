"""Guards against user-facing text and formats that bypass the French translation."""

import ast
import json
import re
from pathlib import Path

import pytest
from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string
from django.test import Client
from django.urls import reverse
from django.utils import translation
from django.utils.translation import override
from django.utils.translation import trans_real

from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_ROOT = PROJECT_ROOT / "gift_manager/templates"


# Format names that follow the active locale (Django's DATE_FORMAT family)
LOCALE_DATE_FORMAT = re.compile(r"^[A-Z][A-Z_]*_FORMAT$")


def test_templates_do_not_hardcode_english_date_formats():
    offenders = [
        f"{path.relative_to(TEMPLATE_ROOT)}: {match.group(0)}"
        for path in TEMPLATE_ROOT.rglob("*.html")
        for match in re.finditer(r'\|date:"([^"]*)"', path.read_text(encoding="utf-8"))
        if not LOCALE_DATE_FORMAT.match(match.group(1))
    ]
    assert offenders == [], "Use DATE_FORMAT / SHORT_DATE_FORMAT so dates follow the locale"


@pytest.mark.django_db
def test_base_template_follows_the_active_language():
    english = Client().get("/en/").content.decode()
    french = Client().get("/fr/").content.decode()

    assert '<html lang="en">' in english
    assert '<html lang="fr">' in french
    assert 'aria-label="Dark mode"' in english
    assert 'aria-label="Mode sombre"' in french
    # Labels handed to the static scripts are translated too
    assert "loading: 'Chargement...'" in french
    assert "deleting: 'Suppression...'" in french
    assert "fieldRequired: 'Ce champ est obligatoire'" in french


def test_script_labels_in_base_template_have_french_translations():
    """Every msgid passed to the JS config must be translated, not silently English."""
    base = (TEMPLATE_ROOT / "gift_manager/base.html").read_text(encoding="utf-8")
    msgids = set(re.findall(r'\{% trans "([^"]+)" as t %\}', base))
    assert len(msgids) > 20  # the i18n and uiTranslations objects

    # Look entries up in the catalog: some words (e.g. "Tags") are legitimately identical
    catalog = trans_real.translation("fr")._catalog
    untranslated = sorted(m for m in msgids if not catalog.get(m))
    assert untranslated == []


@pytest.mark.django_db
def test_delete_confirmation_details_are_translated(monkeypatch):
    from gift_manager.views.base import DeleteConfirmationMixin

    class FakeObject:
        date_summary = "Chaque année"
        is_scheduled = True

    class Probe(DeleteConfirmationMixin):
        object = FakeObject()

    with override("fr"):
        assert Probe().get_entity_details() == ["Planification : Chaque année"]
    with override("en"):
        assert Probe().get_entity_details() == ["Schedule: Chaque année"]


@pytest.mark.django_db
@pytest.mark.parametrize("headers", [{}, {"HX-Request": "true"}], ids=["page", "dialog"])
@pytest.mark.parametrize(
    ("url_name", "id_field", "factory", "label"),
    [
        ("person_delete", "person_id", PersonFactory, "Personne"),
        ("person_group_delete", "group_id", PersonGroupFactory, "Groupe"),
        ("gift_delete", "gift_id", GiftFactory, "Cadeau"),
        ("gift_tag_delete", "tag_id", GiftTagFactory, "Tag"),
        ("event_delete", "event_id", EventFactory, "Événement"),
        ("relation_delete", "relation_id", RelationFactory, "Projet De Cadeau"),
    ],
)
def test_delete_confirmation_names_the_type_in_french(
    authenticated_client, user, url_name, id_field, factory, label, headers
):
    obj = factory()
    PermissionService.create_or_update_permission(user, obj, permission_level=PermissionLevel.OWNER)
    with override("fr"):
        url = reverse(f"gift_manager:{url_name}", kwargs={"pk": getattr(obj, id_field)})

    content = authenticated_client.get(url, headers=headers).content.decode()

    assert f"Êtes-vous sûr de vouloir supprimer cet élément ({label}) ?" in content
    assert "Cette action ne peut pas être annulée." in content


@pytest.mark.django_db
@pytest.mark.parametrize("headers", [{}, {"HX-Request": "true"}], ids=["page", "dialog"])
def test_delete_confirmation_counts_related_objects_in_french(authenticated_client, user, headers):
    tag = GiftTagFactory()
    tag.gifts.set([GiftFactory(), GiftFactory()])
    plan = RelationFactory(event=EventFactory())
    for obj in (tag, plan, plan.event):
        PermissionService.create_or_update_permission(
            user, obj, permission_level=PermissionLevel.OWNER
        )
    with override("fr"):
        tag_url = reverse("gift_manager:gift_tag_delete", kwargs={"pk": tag.tag_id})
        event_url = reverse("gift_manager:event_delete", kwargs={"pk": plan.event.event_id})

    for url, count in ((tag_url, "2 cadeaux"), (event_url, "1 projet de cadeau")):
        content = authenticated_client.get(url, headers=headers).content.decode()
        assert "Cela affectera également :" in content
        assert count in content


@pytest.mark.django_db
def test_deletion_message_agrees_with_a_feminine_type_in_french(authenticated_client, user):
    person = PersonFactory()
    PermissionService.create_or_update_permission(
        user, person, permission_level=PermissionLevel.OWNER
    )
    with override("fr"):
        url = reverse("gift_manager:person_delete", kwargs={"pk": person.person_id})

    response = authenticated_client.post(url, headers={"HX-Request": "true"})

    message = json.loads(response["HX-Trigger"])["showNotification"]["message"]
    assert message == "Élément (Personne) supprimé avec succès"


def test_allauth_layout_sets_language_attribute(rf):
    request = rf.get("/accounts/login/")
    request.user = AnonymousUser()
    with override("fr"):
        html = render_to_string("allauth/layouts/entrance.html", request=request)
    assert '<html lang="fr"' in html


def _catalog_entries():
    """Msgid -> True for every French catalog entry that has a translation."""
    return {msgid for msgid, msgstr in trans_real.translation("fr")._catalog.items() if msgstr}


def test_every_template_and_python_string_has_a_french_translation():
    """Catch strings added without updating locale/fr (they would silently render in English)."""
    translated = _catalog_entries()
    trans_tag = re.compile(r"""\{%\s*trans\s+(?:"([^"]*)"|'([^']*)')""")
    used = {}
    for path in TEMPLATE_ROOT.rglob("*.html"):
        for match in trans_tag.finditer(path.read_text(encoding="utf-8")):
            msgid = match.group(1) if match.group(1) is not None else match.group(2)
            if msgid:
                used.setdefault(msgid, path.relative_to(PROJECT_ROOT).as_posix())

    packages = [PROJECT_ROOT / "gift_manager", PROJECT_ROOT / "GiftManager"]
    for package in packages:
        for path in package.rglob("*.py"):
            if {"tests", "migrations"} & set(path.parts):
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call) or not node.args:
                    continue
                func = node.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
                first = node.args[0]
                if (
                    name in {"gettext", "gettext_lazy", "_"}
                    and isinstance(first, ast.Constant)
                    and isinstance(first.value, str)
                ):
                    used.setdefault(
                        first.value, f"{path.relative_to(PROJECT_ROOT).as_posix()}:{node.lineno}"
                    )

    missing = sorted(
        f"{where}: {msgid}" for msgid, where in used.items() if msgid not in translated
    )
    assert missing == [], "Add these strings to locale/fr/LC_MESSAGES/django.po and compile it"


@pytest.mark.django_db
def test_dashboard_renders_in_french(client, user):
    client.force_login(user)
    french = client.get("/fr/").content.decode()

    for expected in ("Prochaines actions", "Bibliothèque", "Tableau de bord"):
        assert expected in french
    for english in ("Next actions", ">Library<", "Dashboard summary"):
        assert english not in french


# French names stored with the canonical gift plan statuses (seed data, Help screenshots)
STORED_STATUS_NAMES_FR = {
    "Idea": "Idée",
    "Planned": "Planifié",
    "Purchased": "Acheté",
    "Given": "Offert",
    "Abandoned": "Abandonné",
}


@pytest.mark.parametrize(("english", "french"), STORED_STATUS_NAMES_FR.items())
def test_status_labels_match_the_stored_status_names(english, french):
    """A status reads the same whether it comes from the database or from a template."""
    from gift_manager.tests.e2e.help_screenshots.sample_data import STATUS_NAMES

    with override("fr"):
        assert translation.gettext(english) == french
    assert STATUS_NAMES[english] == french


def test_planned_budget_amount_keeps_its_own_french_label():
    """The budget's planned amount is not the Planned status."""
    with override("fr"):
        assert translation.pgettext("budget amount", "Planned") == "Prévu"


def test_budget_summary_labels_the_planned_amount_in_french():
    from decimal import Decimal
    from types import SimpleNamespace

    budget = SimpleNamespace(has_data=True, planned=Decimal(50), spent=Decimal(20), without_price=0)
    request = SimpleNamespace(user=SimpleNamespace(profile=SimpleNamespace(currency="EUR")))
    with override("fr"):
        html = render_to_string(
            "gift_manager/includes/budget_summary.html", {"budget": budget, "request": request}
        )

    assert '<dt class="col-6">Prévu</dt>' in html
