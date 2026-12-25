"""Tests for the alphabetical order of names in lists and selectors."""

import re
from pathlib import Path

import pytest
from django.db import connection
from django.urls import reverse

from gift_manager.forms import ReceivedGiftForm
from gift_manager.guided_plan import GuidedGiftForm
from gift_manager.guided_plan import GuidedOccasionForm
from gift_manager.guided_plan import GuidedRecipientForm
from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.name_ordering import by_name
from gift_manager.name_ordering import name_sort_key
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory

NAMES = ["Zoo", "Écharpe", "apple", "Eclair", "œuf", "Banana", "Ours", "ficelle"]
SORTED_NAMES = ["apple", "Banana", "Écharpe", "Eclair", "ficelle", "œuf", "Ours", "Zoo"]


def test_name_sort_key_ignores_case_and_accents():
    assert sorted(NAMES, key=name_sort_key) == SORTED_NAMES
    assert sorted(["Øystein", "Paul", "Olga", "łukasz", "Marc"], key=name_sort_key) == [
        "łukasz",
        "Marc",
        "Olga",
        "Øystein",
        "Paul",
    ]


def test_name_sort_key_gives_names_that_only_differ_by_case_or_accents_a_fixed_order():
    expected = ["Ete", "ete", "été"]
    assert sorted(["été", "Ete", "ete"], key=name_sort_key) == expected
    assert sorted(["ete", "été", "Ete"], key=name_sort_key) == expected


@pytest.fixture
def byte_order_names(db):
    """Sort names by character code in the database, as the "C" collations of some hosts do."""
    if connection.vendor != "postgresql":
        pytest.skip("SQLite already sorts names by character code")
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT table_name, column_name FROM information_schema.columns"
            " WHERE table_schema = current_schema() AND data_type IN ('text', 'character varying')"
            " AND table_name IN ('gift_manager_person', 'gift_manager_persongroup',"
            " 'gift_manager_gift', 'gift_manager_event', 'gift_manager_gifttag')"
            " AND column_name ~ '(^|_)name(_|$)'"
        )
        columns = cursor.fetchall()
        assert columns
        for table, column in columns:
            cursor.execute(f'ALTER TABLE "{table}" ALTER COLUMN "{column}" TYPE text COLLATE "C"')


@pytest.fixture
def named_objects(byte_order_names, user):
    def share(obj):
        create_or_update_permission(user, obj, permission_level=PermissionLevel.EDITOR)

    for name in NAMES:
        for obj in (
            GiftFactory(name=name),
            EventFactory(name=name),
            GiftTagFactory(name=name),
            PersonGroupFactory(name=name),
            PersonFactory(first_name="Ann", family_name=name),
        ):
            share(obj)
    for first_name in ("Zoé", "élodie", "Bob"):
        share(PersonFactory(first_name=first_name, family_name="apple"))


PEOPLE = ["Ann apple", "Bob apple", "élodie apple", "Zoé apple"] + [
    f"Ann {name}" for name in SORTED_NAMES[1:]
]


def labels(field) -> list[str]:
    return [str(label) for value, label in field.choices if value and str(label) in NAMES]


def sections(field) -> list[list[str]]:
    return [[label for _, label in options] for value, options in field.choices if value]


def test_guided_selectors_ignore_case_and_accents(named_objects, user):
    assert sections(GuidedRecipientForm(user=user).fields["recipient"]) == [PEOPLE, SORTED_NAMES]
    assert labels(GuidedGiftForm(user=user).fields["gift"]) == SORTED_NAMES
    assert labels(GuidedOccasionForm(user=user).fields["event"]) == SORTED_NAMES


def test_full_form_selectors_ignore_case_and_accents(named_objects, user, client):
    client.force_login(user)

    form = client.get(reverse("gift_manager:relation_create")).context["form"]

    assert sections(form.fields["recipient"]) == [PEOPLE, SORTED_NAMES]
    assert labels(form.fields["gift"]) == SORTED_NAMES
    assert labels(form.fields["event"]) == SORTED_NAMES
    assert next(iter(form.fields["gift"].choices))[0] == ""


@pytest.fixture
def plan(byte_order_names, user):
    """Return a plan the user may edit, whose gift and event they can no longer see.

    Other gifts and events belong to the user or are shared with them, whatever the level.
    Three names only differ in case or accents.
    """
    for name, level in {
        "Zoo": PermissionLevel.OWNER,
        "café": PermissionLevel.OWNER,
        "Cafe": PermissionLevel.EDITOR,
        "cafe": PermissionLevel.VIEWER,
        "Banana": PermissionLevel.VIEWER,
    }.items():
        for obj in (GiftFactory(name=name), EventFactory(name=name)):
            create_or_update_permission(user, obj, permission_level=level)
    relation = RelationFactory(gift__name="Apple", event__name="Apple", person__owner=user)
    create_or_update_permission(user, relation, permission_level=PermissionLevel.EDITOR)
    return relation


def all_labels(field) -> list[str]:
    return [str(label) for _value, label in field.choices]


@pytest.mark.parametrize(
    ("url_name", "has_gift"),
    [
        ("relation_create", True),
        ("relation_edit", True),
        ("person_relation_create", True),
        ("person_group_relation_create", True),
        ("gift_relation_create", False),
        ("gift_create", False),
    ],
)
def test_plan_forms_offer_the_accessible_gifts_and_events_by_name(
    plan, user, client, url_name, has_gift
):
    client.force_login(user)
    if url_name == "gift_create":
        # "Save and create gift plan" answers with the plan form of the new gift
        response = client.post(
            reverse("gift_manager:gift_create"),
            {"name": "New", "after_save": "create_gift_plan"},
            HTTP_HX_REQUEST="true",
        )
    else:
        pk = {
            "relation_edit": plan.relation_id,
            "person_relation_create": plan.person.person_id,
            "person_group_relation_create": PersonGroupFactory(shared_with=[user]).group_id,
            "gift_relation_create": Gift.objects.get(name="Zoo").gift_id,
        }.get(url_name)
        response = client.get(
            reverse(f"gift_manager:{url_name}", kwargs={"pk": pk} if pk else None)
        )
    fields = response.context["form"].fields

    # The Birthday event is offered to everyone
    assert all_labels(fields["event"])[1:] == ["Banana", "Birthday", "cafe", "Cafe", "café", "Zoo"]
    assert ("gift" in fields) is has_gift
    if has_gift:
        assert all_labels(fields["gift"])[1:] == ["Banana", "cafe", "Cafe", "café", "Zoo"]


def test_plan_edit_refuses_its_own_gift_and_event_once_hidden(plan, user, client):
    client.force_login(user)

    response = client.post(
        reverse("gift_manager:relation_edit", kwargs={"pk": plan.relation_id}),
        {
            "recipient": plan.recipient_key,
            "gift": plan.gift_id,
            "event": plan.event_id,
            "status": plan.status_id,
        },
    )

    assert set(response.context["form"].errors) == {"gift", "event"}


def names(objects) -> list[str]:
    """Return the test names among objects or rows, in order."""
    found = [obj["name"] if isinstance(obj, dict) else str(obj) for obj in objects]
    return [name for name in found if name in NAMES]


def test_a_query_and_loaded_objects_sort_names_alike(named_objects):
    gifts = Gift.objects.filter(name__in=NAMES)
    assert names(gifts.order_by(by_name("name"))) == SORTED_NAMES
    assert names(sorted(gifts, key=lambda gift: name_sort_key(gift.name))) == SORTED_NAMES
    assert names(gifts.order_by(by_name("name").desc())) == SORTED_NAMES[::-1]


@pytest.mark.parametrize(
    ("url_name", "context_name"),
    [
        ("gifts", "data"),
        ("events", "data"),
        ("gift_tag_explorer", "root_tags"),
        ("gift_tag_explorer", "gifts"),
    ],
)
def test_lists_ignore_case_and_accents(named_objects, user, client, url_name, context_name):
    client.force_login(user)
    context = client.get(reverse(f"gift_manager:{url_name}")).context
    assert names(context[context_name]) == SORTED_NAMES


def test_recipients_page_ignores_case_and_accents(named_objects, user, client):
    client.force_login(user)
    context = client.get(reverse("gift_manager:recipients")).context
    listed = [item["name"] for item in context["recipients"]]
    assert listed == sorted(PEOPLE + SORTED_NAMES, key=name_sort_key)


@pytest.mark.parametrize(
    ("url_name", "field"),
    [
        ("person_create", "interests"),
        ("gift_create", "tags"),
        ("person_group_create", "parent_groups"),
        ("received_gift_create", "event"),
    ],
)
def test_other_selectors_ignore_case_and_accents(named_objects, user, client, url_name, field):
    client.force_login(user)
    form = client.get(reverse(f"gift_manager:{url_name}")).context["form"]
    assert names(form.fields[field].queryset) == SORTED_NAMES


def test_received_gift_givers_ignore_case_and_accents(named_objects, user):
    assert sections(ReceivedGiftForm(user=user).fields["givers"])[:2] == [PEOPLE, SORTED_NAMES]


APP_ROOT = Path(__file__).resolve().parents[1]
NAME_FIELD = re.compile(r"""["']-?(?:\w+__)?(?:\w*name|title)["']""")


def order_by_arguments(source: str):
    """Yield the arguments of each ``order_by()`` call of some source code."""
    for call in re.finditer(r"\border_by\(", source):
        depth, end = 1, call.end()
        while depth:
            depth += {"(": 1, ")": -1}.get(source[end], 0)
            end += 1
        yield source[call.end() : end - 1]


def test_queries_order_names_with_by_name():
    """Plain ``order_by("name")`` depends on the collation of the database."""
    offenders = []
    for path in APP_ROOT.rglob("*.py"):
        if {"tests", "migrations", "commands"} & set(path.relative_to(APP_ROOT).parts):
            continue
        for arguments in order_by_arguments(path.read_text(encoding="utf-8")):
            without_helper = re.sub(r"by_name\([^)]*\)", "", arguments)
            if NAME_FIELD.search(without_helper):
                offenders.append(f"{path.relative_to(APP_ROOT)}: order_by({arguments.strip()})")
    assert offenders == []
