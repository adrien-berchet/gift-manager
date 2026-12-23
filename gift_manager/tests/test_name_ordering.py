"""Tests for the order of the entries in the gift plan selectors."""

import pytest
from django.db import connection
from django.urls import reverse

from gift_manager.guided_plan import GuidedGiftForm
from gift_manager.guided_plan import GuidedOccasionForm
from gift_manager.guided_plan import GuidedRecipientForm
from gift_manager.models import PermissionLevel
from gift_manager.name_ordering import name_sort_key
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory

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
            " 'gift_manager_gift', 'gift_manager_event')"
            " AND column_name ~ '(^|_)name(_|$)'"
        )
        columns = cursor.fetchall()
        assert columns
        for table, column in columns:
            cursor.execute(f'ALTER TABLE "{table}" ALTER COLUMN "{column}" TYPE text COLLATE "C"')


@pytest.fixture
def named_objects(byte_order_names, user):
    def share(obj):
        create_or_update_permission(user, obj, permission_level=PermissionLevel.VIEWER)

    for name in NAMES:
        for obj in (
            GiftFactory(name=name),
            EventFactory(name=name),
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
