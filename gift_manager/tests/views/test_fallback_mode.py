import re
from html import unescape
from itertools import pairwise

import pytest
from django.urls import reverse
from django.utils.translation import override

from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("url_name", "factory", "factory_kwargs", "expected_text"),
    [
        (
            "persons",
            PersonFactory,
            {"first_name": "Ada", "family_name": "Lovelace"},
            "Ada",
        ),
        ("gifts", GiftFactory, {"name": "Warm socks"}, "Warm socks"),
        ("events", EventFactory, {"name": "Birthday dinner"}, "Birthday dinner"),
    ],
)
def test_list_views_render_explicit_fallback_mode(
    client,
    url_name,
    factory,
    factory_kwargs,
    expected_text,
):
    user = UserFactory()
    factory(shared_with=[user], **factory_kwargs)
    client.force_login(user)

    response = client.get(reverse(f"gift_manager:{url_name}"), {"no_js": "1"})

    assert response.status_code == 200
    assert response.context["is_fallback"] is True
    assert response.context["fallback_table_data"]["rows"]

    content = response.content.decode("utf-8")
    assert "Compatibility Mode" in content
    assert "fallback-mode.css" in content
    assert "progressive-enhancement.css" not in content
    assert "progressive-enhancement.js" not in content
    assert "fallback-table" in content
    assert expected_text in content


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("url_name", "factory", "detail_name", "uuid_field"),
    [
        ("persons", PersonFactory, "person", "person_id"),
        ("gifts", GiftFactory, "gift", "gift_id"),
        ("events", EventFactory, "event", "event_id"),
    ],
)
def test_fallback_list_actions_use_public_uuids(client, url_name, factory, detail_name, uuid_field):
    """GM-AUD-008: no-JS row actions must point at the UUID routes."""
    user = UserFactory()
    obj = factory(shared_with=[user])
    client.force_login(user)

    response = client.get(reverse(f"gift_manager:{url_name}"), {"no_js": "1"})

    kwargs = {"pk": getattr(obj, uuid_field)}
    detail_url = reverse(f"gift_manager:{detail_name}_detail", kwargs=kwargs)
    # Pick the row by its detail URL: the global Birthday event is listed for everyone
    (row,) = [
        row
        for row in response.context["fallback_table_data"]["rows"]
        if row["actions"][0]["url"] == detail_url
    ]
    assert [action["url"] for action in row["actions"]] == [
        detail_url,
        reverse(f"gift_manager:{detail_name}_edit", kwargs=kwargs) + "?no_js=1",
        reverse(f"gift_manager:{detail_name}_delete", kwargs=kwargs) + "?no_js=1",
    ]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("factory", "route_prefix", "uuid_field"),
    [
        (PersonFactory, "person", "person_id"),
        (GiftFactory, "gift", "gift_id"),
        (EventFactory, "event", "event_id"),
        (PersonGroupFactory, "person_group", "group_id"),
        (GiftTagFactory, "gift_tag", "tag_id"),
        (RelationFactory, "relation", "relation_id"),
    ],
)
def test_fallback_actions_resolve_for_every_uuid_model(factory, route_prefix, uuid_field):
    """Instances and values() rows of every UUID-routed model yield resolvable URLs."""
    from gift_manager.mixins.fallback_mode import FallbackModeListMixin

    obj = factory()
    view = FallbackModeListMixin()
    view.model = type(obj)
    expected = reverse(
        f"gift_manager:{route_prefix}_detail", kwargs={"pk": getattr(obj, uuid_field)}
    )

    from_instance = view.get_fallback_actions(obj)
    from_row = view.get_fallback_actions({uuid_field: getattr(obj, uuid_field)})

    assert from_instance[0]["url"] == expected
    assert from_row[0]["url"] == expected
    assert [a["label"] for a in from_row] == ["View", "Edit", "Delete"]


@pytest.mark.django_db
def test_fallback_actions_for_unrouted_models_are_empty():
    from gift_manager.mixins.fallback_mode import FallbackModeListMixin

    user = UserFactory()
    view = FallbackModeListMixin()
    view.model = type(user)

    assert view.get_fallback_actions(user) == []
    assert view.get_fallback_actions({"id": user.pk}) == []


@pytest.mark.django_db
@pytest.mark.parametrize("is_superuser", [False, True])
@pytest.mark.parametrize(
    ("list_name", "create_name", "label", "french_label"),
    [
        ("gifts", "gift_create", "New gift", "Nouveau cadeau"),
        ("persons", "person_create", "New person", "Nouvelle personne"),
        ("events", "event_create", "New event", "Nouvel événement"),
    ],
)
def test_no_js_list_names_its_create_button_like_the_standard_list(
    client, django_user_model, is_superuser, list_name, create_name, label, french_label
):
    user = django_user_model.objects.create_user(
        username="nojs", password="password", is_superuser=is_superuser
    )
    client.force_login(user)

    for language, expected in (("en", label), ("fr", french_label)):
        with override(language):
            response = client.get(reverse(f"gift_manager:{list_name}"), {"no_js": "1"})
            create_url = reverse(f"gift_manager:{create_name}") + "?no_js=1"
        content = response.content.decode()
        assert response.status_code == 200
        assert "gift_manager/fallback/list_fallback.html" in [t.name for t in response.templates]
        button = re.search(rf'<a href="{re.escape(create_url)}".*?</a>', content, re.DOTALL)
        assert button is not None
        assert expected in button.group()


FALLBACK_FORMS = [
    ("person", PersonFactory, "person_id", "first_name", {}),
    ("gift", GiftFactory, "gift_id", "name", {}),
    ("event", EventFactory, "event_id", "name", {"schedule_type": "unscheduled"}),
]


@pytest.mark.django_db
@pytest.mark.parametrize(("route", "factory", "uuid_field", "field", "extra"), FALLBACK_FORMS)
def test_fallback_create_form_opens_reports_errors_and_saves(
    client, route, factory, uuid_field, field, extra
):
    """The "New ..." button of the no-JS lists must lead to a working form."""
    client.force_login(UserFactory())
    url = reverse(f"gift_manager:{route}_create") + "?no_js=1"
    model = factory._meta.model

    assert client.get(url).status_code == 200

    invalid = client.post(url, {field: "", **extra})
    assert invalid.status_code == 200
    assert field in invalid.context["form"].errors

    saved = client.post(url, {field: "Fallback name", **extra})
    assert saved.status_code == 302
    assert "no_js=1" in saved.url
    assert model.objects.filter(**{field: "Fallback name"}).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(("route", "factory", "uuid_field", "field", "extra"), FALLBACK_FORMS)
def test_fallback_edit_form_opens_and_saves(client, route, factory, uuid_field, field, extra):
    """The "Edit" button of the no-JS lists must lead to a working form."""
    user = UserFactory()
    obj = factory()
    create_or_update_permission(user, obj, permission_level=PermissionLevel.OWNER)
    client.force_login(user)
    kwargs = {"pk": getattr(obj, uuid_field)}
    url = reverse(f"gift_manager:{route}_edit", kwargs=kwargs) + "?no_js=1"

    assert client.get(url).status_code == 200

    invalid = client.post(url, {field: "", **extra})
    assert invalid.status_code == 200
    assert field in invalid.context["form"].errors

    saved = client.post(url, {field: "Renamed", **extra})
    assert saved.status_code == 302
    obj.refresh_from_db()
    assert getattr(obj, field) == "Renamed"


@pytest.mark.parametrize(
    ("user_agent", "is_old"),
    [
        ("Mozilla/4.0 (compatible; MSIE 6.0; Windows NT 5.1)", True),
        ("Mozilla/4.0 (compatible; MSIE 7.0; Windows NT 6.0)", True),
        ("Mozilla/4.0 (compatible; MSIE 8.0; Windows NT 6.1)", True),
        ("Opera/9.80 (Windows NT 6.1) Presto/2.12.388 Version/12.16", True),
        ("Mozilla/5.0 (Windows; U; rv:1.9.2) Gecko/20100115 Firefox/3.6", True),
        ("Mozilla/5.0 (Windows NT 6.1; rv:30.0) Gecko/20100101 Firefox/30.0", False),
        ("Mozilla/5.0 (Windows NT 10.0; rv:39.0) Gecko/20100101 Firefox/39.0", False),
        ("Mozilla/5.0 (X11; Linux x86_64; rv:300.0) Gecko/20100101 Firefox/300.0", False),
        ("Mozilla/5.0 (compatible; MSIE 60.0)", False),
        ("Mozilla/5.0 (compatible; MSIE 70.0)", False),
        ("Mozilla/5.0 (compatible; MSIE 80.0)", False),
        ("Opera/90.0", False),
    ],
)
def test_old_browsers_are_recognised_by_their_whole_major_version(rf, user_agent, is_old):
    from gift_manager.mixins.fallback_mode import FallbackModeMixin

    request = rf.get("/", HTTP_USER_AGENT=user_agent)

    assert FallbackModeMixin().supports_standard_mode(request) is not is_old


def _search_fallback_list(client, list_name, term):
    response = client.get(reverse(f"gift_manager:{list_name}"), {"no_js": "1", "search": term})
    assert response.status_code == 200
    return response


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("list_name", "factory", "name_field"),
    [
        ("gifts", GiftFactory, "name"),
        ("events", EventFactory, "name"),
        ("persons", PersonFactory, "first_name"),
    ],
)
def test_no_js_list_search_filters_accessible_objects_by_name(
    client, list_name, factory, name_field
):
    user = UserFactory()
    factory(shared_with=[user], **{name_field: "Zebra match"})
    factory(shared_with=[user], **{name_field: "Unrelated"})
    factory(shared_with=[UserFactory()], **{name_field: "Zebra hidden"})
    client.force_login(user)

    response = _search_fallback_list(client, list_name, " zEBRA ")

    rows = response.context["fallback_table_data"]["rows"]
    assert [row[name_field] for row in rows] == ["Zebra match"]
    content = response.content.decode()
    assert "Zebra hidden" not in content

    response = _search_fallback_list(client, list_name, "Zebra hidden")

    assert response.context["fallback_table_data"]["rows"] == []
    assert "No results found for your search." in response.content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("term", "expected"),
    [
        ("ada love", ["Ada"]),
        ("lovelace", ["Ada"]),
        ("cher", ["Cher"]),
    ],
)
def test_no_js_person_search_matches_the_full_name(client, term, expected):
    user = UserFactory()
    PersonFactory(shared_with=[user], first_name="Ada", family_name="Lovelace")
    PersonFactory(shared_with=[user], first_name="Cher", family_name=None, email_address="")
    client.force_login(user)

    response = _search_fallback_list(client, "persons", term)

    rows = response.context["fallback_table_data"]["rows"]
    assert [row["first_name"] for row in rows] == expected


@pytest.mark.django_db
def test_no_js_event_search_finds_the_birthday_event_by_its_translated_name(client):
    client.force_login(UserFactory())

    with override("fr"):
        response = _search_fallback_list(client, "events", "Anniversaire")

    rows = response.context["fallback_table_data"]["rows"]
    assert [row["name"] for row in rows] == ["Anniversaire"]


@pytest.mark.django_db
@pytest.mark.parametrize("list_name", ["gifts", "persons", "events"])
def test_no_js_list_without_objects_says_so(client, list_name):
    Event.objects.filter(is_global=True).delete()  # the Birthday event shows in everyone's list
    client.force_login(UserFactory())

    response = client.get(reverse(f"gift_manager:{list_name}"), {"no_js": "1"})

    assert response.context["fallback_table_data"]["rows"] == []
    content = response.content.decode()
    assert "No items found." in content
    assert "No results found for your search." not in content


@pytest.mark.django_db
def test_no_js_list_headings_have_no_gap_between_levels(client):
    client.force_login(UserFactory())

    response = client.get(reverse("gift_manager:gifts"), {"no_js": "1"})

    main = re.search(r"<main\b.*?</main>", response.content.decode(), re.DOTALL).group()
    levels = [int(level) for level in re.findall(r"<h([1-6])\b", main)]
    assert len(levels) > 1
    assert all(after <= before + 1 for before, after in pairwise(levels)), levels


@pytest.mark.django_db
def test_no_js_search_form_hides_its_icons_from_screen_readers(client):
    client.force_login(UserFactory())

    response = client.get(reverse("gift_manager:gifts"), {"no_js": "1", "search": "zebra"})

    form = _search_form(response.content.decode())
    icons = re.findall(r"<i\b[^>]*>", form)
    assert len(icons) == 2  # Search and Clear
    assert all('aria-hidden="true"' in icon for icon in icons)


def _search_form(content):
    (form,) = [
        form
        for form in re.findall(r"<form\b.*?</form>", content, re.DOTALL)
        if 'name="search"' in form
    ]
    return form


def _search_form_params(content):
    """The hidden fields a browser sends with the search form of a no-JS list."""
    return dict(
        re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', _search_form(content))
    )


@pytest.mark.django_db
def test_no_js_search_and_clear_keep_the_unassigned_filter(client):
    user = UserFactory()
    GiftFactory(shared_with=[user], name="Zebra free")
    planned = GiftFactory(shared_with=[user], name="Zebra planned")
    RelationFactory(shared_with=[user], gift=planned)
    client.force_login(user)
    url = reverse("gift_manager:gifts")

    listing = client.get(url, {"no_js": "1", "unassigned": "1"})
    params = _search_form_params(listing.content.decode())
    searched = client.get(url, {**params, "search": "zebra"})

    assert [row["name"] for row in searched.context["fallback_table_data"]["rows"]] == [
        "Zebra free"
    ]
    (clear_query,) = re.findall(
        r'<a href="(\?[^"]*)" class="btn[^"]*ms-2"', searched.content.decode()
    )
    cleared = client.get(url + unescape(clear_query))
    assert cleared.context["is_fallback"] is True
    assert [row["name"] for row in cleared.context["fallback_table_data"]["rows"]] == ["Zebra free"]


@pytest.mark.django_db
def test_no_js_search_of_the_whole_gift_list_does_not_filter_on_unassigned(client):
    client.force_login(UserFactory())

    response = client.get(reverse("gift_manager:gifts"), {"no_js": "1", "search": "zebra"})

    content = response.content.decode()
    assert _search_form_params(content) == {"no_js": "1"}
    assert 'href="?no_js=1"' in content


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("list_name", "factory", "name_field"),
    [
        ("gifts", GiftFactory, "name"),
        ("events", EventFactory, "name"),
        ("persons", PersonFactory, "first_name"),
        ("relation_advanced_list", RelationFactory, None),
    ],
)
def test_standard_lists_ignore_the_search_parameter(client, list_name, factory, name_field):
    """``?search=`` belongs to the no-JS form; the grids filter in the browser."""
    user = UserFactory()
    factory(shared_with=[user], **({name_field: "Unrelated"} if name_field else {}))
    client.force_login(user)
    url = reverse(f"gift_manager:{list_name}")

    unfiltered = client.get(url).context["grid_data"]
    searched = client.get(url, {"search": "zebra"}).context["grid_data"]

    assert unfiltered
    assert searched == unfiltered


@pytest.mark.django_db
def test_fallback_list_is_translated(client):
    user = UserFactory()
    GiftFactory(name="Warm socks", shared_with=[user])
    client.force_login(user)

    with override("fr"):
        response = client.get(reverse("gift_manager:gifts"), {"no_js": "1"})

    (row,) = response.context["fallback_table_data"]["rows"]
    assert [action["label"] for action in row["actions"]] == ["Voir", "Modifier", "Supprimer"]
    assert 'aria-label="Rechercher"' in response.content.decode()


@pytest.mark.parametrize(("value", "expected"), [(True, "Oui"), (False, "Non")])
def test_fallback_boolean_values_are_translated(value, expected):
    from gift_manager.mixins.fallback_mode import FallbackModeListMixin

    with override("fr"):
        assert FallbackModeListMixin().format_fallback_value(value, {"type": "boolean"}) == expected
