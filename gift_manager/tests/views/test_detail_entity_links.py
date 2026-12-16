"""Tags and groups shown on detail pages link to their own detail page."""

import pytest
from django.urls import reverse

from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

SURFACES = pytest.mark.parametrize("htmx", [False, True], ids=["page", "offcanvas"])


@pytest.fixture
def viewer(client):
    user = UserFactory()
    client.force_login(user)
    return user


def _get(client, url_name, pk, htmx):
    headers = {"HTTP_HX_REQUEST": "true"} if htmx else {}
    response = client.get(reverse(f"gift_manager:{url_name}", kwargs={"pk": pk}), **headers)
    assert response.status_code == 200
    return response.content.decode()


def _tag_href(tag):
    return f'href="{reverse("gift_manager:gift_tag_detail", kwargs={"pk": tag.tag_id})}"'


def _group_href(group):
    return f'href="{reverse("gift_manager:person_group_detail", kwargs={"pk": group.group_id})}"'


@pytest.fixture
def tagged_gift(viewer):
    gift = GiftFactory(shared_with=[viewer])
    tag = GiftTagFactory(shared_with=[viewer])
    gift.tags.add(tag)
    return gift, tag


@SURFACES
def test_gift_detail_tags_link_to_tag_detail(client, tagged_gift, htmx):
    gift, tag = tagged_gift

    assert _tag_href(tag) in _get(client, "gift_detail", gift.gift_id, htmx)


@SURFACES
def test_relation_detail_tags_link_to_tag_detail(client, viewer, tagged_gift, htmx):
    gift, tag = tagged_gift
    relation = RelationFactory(gift=gift, shared_with=[viewer])

    assert _tag_href(tag) in _get(client, "relation_detail", relation.relation_id, htmx)


@SURFACES
def test_person_detail_gift_plan_tags_link_to_tag_detail(client, viewer, tagged_gift, htmx):
    gift, tag = tagged_gift
    person = PersonFactory(shared_with=[viewer])
    RelationFactory(gift=gift, person=person, shared_with=[viewer])

    assert _tag_href(tag) in _get(client, "person_detail", person.person_id, htmx)


@SURFACES
def test_person_detail_interests_link_to_tag_detail(client, viewer, htmx):
    person = PersonFactory(shared_with=[viewer])
    tag = GiftTagFactory(shared_with=[viewer])
    person.interests.add(tag)

    assert _tag_href(tag) in _get(client, "person_detail", person.person_id, htmx)


def test_group_detail_offcanvas_hierarchy_links_to_group_detail(client, viewer):
    grandparent = PersonGroupFactory(shared_with=[viewer])
    parent = PersonGroupFactory(shared_with=[viewer])
    group = PersonGroupFactory(shared_with=[viewer])
    child = PersonGroupFactory(shared_with=[viewer])
    parent.parent_groups.add(grandparent)
    group.parent_groups.add(parent)
    child.parent_groups.add(group)

    body = _get(client, "person_group_detail", group.group_id, htmx=True)

    for linked in (grandparent, parent, child):
        assert _group_href(linked) in body


def test_tag_detail_offcanvas_hierarchy_links_to_tag_detail(client, viewer):
    grandparent = GiftTagFactory(shared_with=[viewer])
    parent = GiftTagFactory(shared_with=[viewer])
    tag = GiftTagFactory(shared_with=[viewer])
    child = GiftTagFactory(shared_with=[viewer])
    parent.parent_tags.add(grandparent)
    tag.parent_tags.add(parent)
    child.parent_tags.add(tag)

    body = _get(client, "gift_tag_detail", tag.tag_id, htmx=True)

    for linked in (grandparent, parent, child):
        assert _tag_href(linked) in body
