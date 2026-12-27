"""Private tag/group metadata must not leak through visible gifts and persons (GM-AUD-002)."""

from datetime import date
from datetime import timedelta

import pytest
from django.urls import reverse

from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

PRIVATE_TAG = "PrivateTagZzz"
VISIBLE_TAG = "VisibleTagYyy"
PRIVATE_GROUP = "PrivateGroupZzz"
VISIBLE_GROUP = "VisibleGroupYyy"


@pytest.fixture
def viewer(client):
    user = UserFactory()
    client.force_login(user)
    return user


@pytest.fixture
def gift(viewer):
    """A gift visible to the viewer, tagged with a visible and a private tag."""
    owner = UserFactory()
    gift = GiftFactory(name="Shared gift", shared_with=[viewer])
    gift.tags.add(
        GiftTagFactory(name=VISIBLE_TAG, shared_with=[viewer]),
        GiftTagFactory(name=PRIVATE_TAG, shared_with=[owner]),
    )
    return gift


@pytest.fixture
def person(viewer):
    """A person visible to the viewer, in a visible and a private group."""
    owner = UserFactory()
    person = PersonFactory(shared_with=[viewer])
    person.groups.add(
        PersonGroupFactory(name=VISIBLE_GROUP, shared_with=[viewer]),
        PersonGroupFactory(name=PRIVATE_GROUP, shared_with=[owner]),
    )
    return person


def _assert_only_visible_tag(response):
    body = response.content.decode()
    assert response.status_code == 200
    assert PRIVATE_TAG not in body
    assert VISIBLE_TAG in body


def test_gift_detail_hides_private_tags(client, gift):
    response = client.get(reverse("gift_manager:gift_detail", kwargs={"pk": gift.gift_id}))

    _assert_only_visible_tag(response)


def test_gift_detail_tag_count_matches_visible_tags(client, gift):
    response = client.get(reverse("gift_manager:gift_detail", kwargs={"pk": gift.gift_id}))

    assert 'badge bg-secondary ms-2">1<' in response.content.decode()


def test_gift_list_hides_private_tags(client, gift):
    response = client.get(reverse("gift_manager:gifts"))

    _assert_only_visible_tag(response)


def test_person_list_hides_private_groups(client, person):
    response = client.get(reverse("gift_manager:persons"))

    body = response.content.decode()
    assert response.status_code == 200
    assert PRIVATE_GROUP not in body
    assert VISIBLE_GROUP in body
    # The name must be in the person's own row, not only somewhere on the page
    (row,) = response.context["grid_data"]
    groups = row[4]  # the columns are: checkbox, first name, family name, email, groups
    assert [group["name"] for group in groups] == [VISIBLE_GROUP]


def test_person_detail_hides_private_groups(client, person):
    response = client.get(reverse("gift_manager:person_detail", kwargs={"pk": person.person_id}))

    body = response.content.decode()
    assert response.status_code == 200
    assert PRIVATE_GROUP not in body
    assert VISIBLE_GROUP in body


def test_person_detail_hides_private_ancestor_groups(client, viewer, person):
    private_parent = PersonGroupFactory(name="PrivateAncestorZzz", shared_with=[UserFactory()])
    visible_group = person.groups.get(name=VISIBLE_GROUP)
    visible_group.parent_groups.add(private_parent)

    response = client.get(reverse("gift_manager:person_detail", kwargs={"pk": person.person_id}))

    assert "PrivateAncestorZzz" not in response.content.decode()


@pytest.mark.parametrize("htmx", [False, True], ids=["page", "offcanvas"])
def test_person_detail_groups_link_to_group_detail(client, viewer, person, htmx):
    visible_group = person.groups.get(name=VISIBLE_GROUP)
    parent = PersonGroupFactory(name="VisibleParentXxx", shared_with=[viewer])
    visible_group.parent_groups.add(parent)
    headers = {"HTTP_HX_REQUEST": "true"} if htmx else {}

    response = client.get(
        reverse("gift_manager:person_detail", kwargs={"pk": person.person_id}), **headers
    )

    body = response.content.decode()
    for group in (visible_group, parent):
        url = reverse("gift_manager:person_group_detail", kwargs={"pk": group.group_id})
        assert f'href="{url}"' in body


def test_relation_detail_hides_private_tags(client, viewer, gift):
    relation = RelationFactory(gift=gift, shared_with=[viewer])

    response = client.get(
        reverse("gift_manager:relation_detail", kwargs={"pk": relation.relation_id})
    )

    _assert_only_visible_tag(response)


def test_relation_cards_hide_private_tags(client, viewer, gift):
    RelationFactory(gift=gift, shared_with=[viewer])

    response = client.get(reverse("gift_manager:relations"), {"view": "cards"})

    _assert_only_visible_tag(response)


def test_dashboard_gift_plan_cards_hide_private_tags(client, viewer, gift):
    RelationFactory(gift=gift, shared_with=[viewer], gift_date=date.today() + timedelta(days=2))

    response = client.get(reverse("gift_manager:home"))

    _assert_only_visible_tag(response)


def test_person_detail_gift_plan_hides_private_tags(client, viewer, gift, person):
    RelationFactory(gift=gift, person=person, shared_with=[viewer])

    response = client.get(reverse("gift_manager:person_detail", kwargs={"pk": person.person_id}))

    _assert_only_visible_tag(response)


def test_person_detail_gift_plans_hide_private_group_plans(client, viewer, person):
    """A plan for a group the viewer cannot see must not reveal it on the member's page."""
    private_group = person.groups.get(name=PRIVATE_GROUP)
    RelationFactory(group=private_group, person=None, shared_with=[viewer])

    response = client.get(reverse("gift_manager:person_detail", kwargs={"pk": person.person_id}))

    assert response.status_code == 200
    assert PRIVATE_GROUP not in response.content.decode()


def test_person_detail_gift_plans_keep_visible_group_plans(client, viewer, person):
    visible_group = person.groups.get(name=VISIBLE_GROUP)
    parent = PersonGroupFactory(name="VisibleParentXxx", shared_with=[viewer])
    visible_group.parent_groups.add(parent)
    RelationFactory(
        gift__name="DirectGroupPlanGift", group=visible_group, person=None, shared_with=[viewer]
    )
    RelationFactory(
        gift__name="ParentGroupPlanGift", group=parent, person=None, shared_with=[viewer]
    )

    response = client.get(reverse("gift_manager:person_detail", kwargs={"pk": person.person_id}))

    body = response.content.decode()
    assert "DirectGroupPlanGift" in body
    assert "ParentGroupPlanGift" in body


def test_tag_explorer_hides_private_sibling_tags(client, viewer, gift):
    visible_tag = gift.tags.get(name=VISIBLE_TAG)

    response = client.get(
        reverse("gift_manager:gift_tag_explorer_with_tag", kwargs={"pk": visible_tag.tag_id})
    )

    _assert_only_visible_tag(response)


def test_gift_form_keeps_tags_the_user_cannot_see(viewer, gift):
    from gift_manager.forms import GiftForm
    from gift_manager.models import GiftTag

    visible = gift.tags.get(name=VISIBLE_TAG)
    hidden = gift.tags.get(name=PRIVATE_TAG)
    form = GiftForm(
        data={"name": gift.name, "comment": "", "tags": [visible.pk]},
        instance=gift,
    )
    form.fields["tags"].queryset = GiftTag.objects.accessible_by(viewer)

    assert form.is_valid(), form.errors
    form.save()

    assert set(gift.tags.all()) == {visible, hidden}


def test_gift_form_still_removes_visible_tags(viewer, gift):
    from gift_manager.forms import GiftForm
    from gift_manager.models import GiftTag

    hidden = gift.tags.get(name=PRIVATE_TAG)
    form = GiftForm(data={"name": gift.name, "comment": "", "tags": []}, instance=gift)
    form.fields["tags"].queryset = GiftTag.objects.accessible_by(viewer)

    assert form.is_valid(), form.errors
    form.save()

    assert set(gift.tags.all()) == {hidden}


def test_visible_metadata_is_not_shared_between_requests(viewer):
    from django.test import RequestFactory

    from gift_manager.metadata_visibility import VisibleMetadata

    tag = GiftTagFactory(name="LateTag", shared_with=[UserFactory()])
    first, second = RequestFactory().get("/"), RequestFactory().get("/")
    first.user = second.user = viewer

    assert tag.pk not in VisibleMetadata.for_request(first).tag_ids
    from gift_manager.permissions import create_or_update_permission

    create_or_update_permission(viewer, tag)

    assert tag.pk in VisibleMetadata.for_request(second).tag_ids
    assert VisibleMetadata.for_request(first) is VisibleMetadata.for_request(first)
