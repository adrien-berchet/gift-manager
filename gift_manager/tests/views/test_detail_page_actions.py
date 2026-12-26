"""Actions offered on the detail pages and panels, depending on what the user may do."""

import re
from urllib.parse import parse_qs
from urllib.parse import urlsplit

import pytest
from django.urls import reverse
from django.utils import timezone

from gift_manager.models import RelationStatus
from gift_manager.permissions import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import ReceivedGiftFactory
from gift_manager.tests.factories import RelationFactory

pytestmark = pytest.mark.django_db

HTMX = {"HX-Request": "true"}
SURFACES = pytest.mark.parametrize("headers", [{}, HTMX], ids=["page", "panel"])

# Factory, public ID field, URL prefix and key of the Share page's preselection
SHAREABLE = {
    "person": (PersonFactory, "person_id", "person", "persons"),
    "group": (PersonGroupFactory, "group_id", "person_group", "person_groups"),
    "gift": (GiftFactory, "gift_id", "gift", "gifts"),
    "event": (EventFactory, "event_id", "event", "events"),
    "plan": (RelationFactory, "relation_id", "relation", "relations"),
}


def _grant(user, obj, level=PermissionLevel.OWNER):
    create_or_update_permission(user, obj, permission_level=level)
    return obj


def _content(client, name, pk, headers=None) -> str:
    response = client.get(reverse(f"gift_manager:{name}", args=[pk]), headers=headers or {})
    assert response.status_code == 200
    return response.content.decode()


def _share_links(content: str) -> list[str]:
    """Return the links to the Share page with a selection."""
    share_page = re.escape(reverse("gift_manager:share_objects"))
    links = re.findall(rf'href="({share_page}\?[^"]+)"', content)
    return [link.replace("&amp;", "&") for link in links]


@SURFACES
class TestShareButton:
    @pytest.mark.parametrize("kind", SHAREABLE)
    def test_owner_opens_the_share_page_with_the_object_selected(
        self, authenticated_client, user, kind, headers
    ):
        factory, id_field, prefix, selection = SHAREABLE[kind]
        obj = _grant(user, factory())
        _grant(user, factory())
        pk = getattr(obj, id_field)

        [link] = _share_links(
            _content(authenticated_client, f"{prefix}_detail", pk, headers=headers)
        )

        preselected = authenticated_client.get(link).context["preselected"]
        assert preselected.pop(selection) == [str(pk)]
        assert not any(preselected.values())

    @pytest.mark.parametrize("kind", SHAREABLE)
    @pytest.mark.parametrize("level", [PermissionLevel.EDITOR, PermissionLevel.VIEWER])
    def test_others_do_not_see_it(self, authenticated_client, user, kind, level, headers):
        factory, id_field, prefix, _selection = SHAREABLE[kind]
        obj = _grant(user, factory(), level)

        content = _content(
            authenticated_client, f"{prefix}_detail", getattr(obj, id_field), headers=headers
        )

        assert _share_links(content) == []

    def test_objects_the_share_page_does_not_list_have_none(
        self, authenticated_client, user, headers
    ):
        tag = _grant(user, GiftTagFactory())
        birthday = _grant(user, EventFactory(is_global=True))

        for name, pk in (("gift_tag_detail", tag.tag_id), ("event_detail", birthday.event_id)):
            content = _content(authenticated_client, name, pk, headers=headers)
            assert _share_links(content) == []


def test_share_action_of_the_group_tree_selects_the_group(authenticated_client, user):
    parent = _grant(user, PersonGroupFactory(name="Parent"))
    child = _grant(user, PersonGroupFactory(name="Child"))
    child.parent_groups.add(parent)

    content = authenticated_client.get(reverse("gift_manager:person_groups")).content.decode()

    selections = [parse_qs(urlsplit(link).query) for link in _share_links(content)]
    assert all(selection["entity_type"] == ["persongroup"] for selection in selections)
    assert {selection["ids"][0] for selection in selections} == {
        str(parent.group_id),
        str(child.group_id),
    }


def _plan(user, level, *, status="Planned", due_date=None):
    status, _created = RelationStatus.objects.get_or_create(status=status)
    return _grant(user, RelationFactory(status=status, due_date=due_date), level)


@SURFACES
class TestPlanQuickActions:
    @staticmethod
    def actions(client, plan, headers) -> list[str]:
        content = _content(client, "relation_detail", plan.relation_id, headers=headers)
        url = reverse("gift_manager:relation_quick_action", args=[plan.relation_id])
        forms = re.findall(rf'<form[^>]*hx-post="{url}".*?</form>', content, re.DOTALL)
        return [re.search(r'name="action" value="(\w+)"', form).group(1) for form in forms]

    def test_editor_gets_the_status_actions_of_the_card(self, authenticated_client, user, headers):
        plan = _plan(user, PermissionLevel.EDITOR, due_date=timezone.localdate())
        assert self.actions(authenticated_client, plan, headers) == ["given", "purchased"]

    def test_actions_that_need_a_picker_stay_on_the_card(self, authenticated_client, user, headers):
        plan = _plan(user, PermissionLevel.EDITOR, status="Idea")
        assert self.actions(authenticated_client, plan, headers) == ["abandoned"]

    def test_viewer_gets_none(self, authenticated_client, user, headers):
        plan = _plan(user, PermissionLevel.VIEWER, due_date=timezone.localdate())
        assert self.actions(authenticated_client, plan, headers) == []


@SURFACES
def test_received_gift_details_toggle_the_thank_you_status(authenticated_client, user, headers):
    gift = ReceivedGiftFactory(recipient_user=user, thank_you_sent=False)
    toggle_url = reverse(
        "gift_manager:received_gift_toggle_thank_you", args=[gift.received_gift_id]
    )

    def content():
        return _content(
            authenticated_client, "received_gift_detail", gift.received_gift_id, headers=headers
        )

    before = content()
    assert before.count(f'action="{toggle_url}"') == 1
    assert "Thank-you pending" in before

    authenticated_client.post(toggle_url, headers=HTMX)

    after = content()
    assert "Thanked" in after
    assert "Thank-you pending" not in after


class TestGroupPageButtons:
    URL_NAMES = (
        "add_person_group_person",
        "add_child_groups_to_group",
        "person_group_relation_create",
    )

    def shown(self, client, user, level) -> list[str]:
        group = _grant(user, PersonGroupFactory(), level)
        content = _content(client, "person_group_detail", group.group_id)
        return [
            name
            for name in self.URL_NAMES
            if f'href="{reverse(f"gift_manager:{name}", args=[group.group_id])}"' in content
        ]

    def test_editor_sees_them(self, authenticated_client, user):
        assert self.shown(authenticated_client, user, PermissionLevel.EDITOR) == list(
            self.URL_NAMES
        )

    def test_viewer_only_sees_the_new_plan(self, authenticated_client, user):
        assert self.shown(authenticated_client, user, PermissionLevel.VIEWER) == [
            "person_group_relation_create"
        ]

    def test_refreshed_details_keep_the_child_groups_button(self, authenticated_client, user):
        group = _grant(user, PersonGroupFactory(), PermissionLevel.EDITOR)
        url = reverse("gift_manager:person_group_detail", args=[group.group_id])
        add_url = reverse("gift_manager:add_child_groups_to_group", args=[group.group_id])

        refreshed = authenticated_client.get(f"{url}?surface=page", headers=HTMX).content.decode()

        assert f'href="{add_url}"' in refreshed


def test_viewer_can_give_but_not_edit_from_the_group_tree(authenticated_client, user):
    parent = _grant(user, PersonGroupFactory(), PermissionLevel.VIEWER)
    child = _grant(user, PersonGroupFactory(), PermissionLevel.VIEWER)
    child.parent_groups.add(parent)

    content = authenticated_client.get(reverse("gift_manager:person_groups")).content.decode()

    for group in (parent, child):
        give_url = reverse("gift_manager:person_group_relation_create", args=[group.group_id])
        edit_url = reverse("gift_manager:person_group_edit", args=[group.group_id])
        assert f'href="{give_url}"' in content
        assert f'href="{edit_url}"' not in content


@SURFACES
class TestNewPlanForAPerson:
    @staticmethod
    def offers_a_plan(client, person, headers) -> bool:
        url = reverse("gift_manager:person_relation_create", args=[person.person_id])
        content = _content(client, "person_detail", person.person_id, headers=headers)
        return f'href="{url}"' in content

    @pytest.mark.parametrize("has_plan", [True, False])
    def test_viewer_is_offered_one(self, authenticated_client, user, has_plan, headers):
        person = _grant(user, PersonFactory(), PermissionLevel.VIEWER)
        if has_plan:
            _grant(user, RelationFactory(person=person), PermissionLevel.VIEWER)

        assert self.offers_a_plan(authenticated_client, person, headers)

    def test_nobody_is_offered_one_for_themselves(self, authenticated_client, user, headers):
        person = _grant(user, PersonFactory(account=user), PermissionLevel.VIEWER)

        assert not self.offers_a_plan(authenticated_client, person, headers)


class TestNewGiftWithTag:
    @staticmethod
    def selected_tags(client, url) -> list[int]:
        response = client.get(url)
        assert response.status_code == 200
        return [
            int(option.data["value"].value)
            for option in response.context["form"]["tags"].subwidgets
            if option.data["selected"]
        ]

    @SURFACES
    @pytest.mark.parametrize("level", [PermissionLevel.OWNER, PermissionLevel.VIEWER])
    def test_tag_details_open_the_gift_form_with_the_tag(
        self, authenticated_client, user, level, headers
    ):
        tag = _grant(user, GiftTagFactory(is_public=False), level)
        _grant(user, GiftTagFactory(is_public=False))

        content = _content(authenticated_client, "gift_tag_detail", tag.tag_id, headers=headers)

        create_url = reverse("gift_manager:gift_create")
        [link] = re.findall(rf'<a href="({create_url}\?[^"]+)"', content)
        assert self.selected_tags(authenticated_client, link) == [tag.pk]

    def test_inaccessible_unknown_and_invalid_tags_are_ignored(self, authenticated_client):
        private_tag = GiftTagFactory(is_public=False)
        create_url = reverse("gift_manager:gift_create")

        for value in (private_tag.tag_id, "00000000-0000-4000-8000-000000000000", "nonsense", ""):
            assert self.selected_tags(authenticated_client, f"{create_url}?tag={value}") == []
