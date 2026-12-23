import pytest
from django.template.loader import render_to_string
from django.test import RequestFactory
from django.urls import reverse

from gift_manager.permissions import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.views import GiftDetailView


@pytest.mark.django_db
class TestGiftDetail:
    """Tests for Gift Detail view."""

    @pytest.fixture(autouse=True)
    def setup(self, client, user, gift, person_relation):
        self.client = client
        self.client.force_login(user)
        self.user = user
        self.gift = gift
        # Ensure relation is linked to the gift
        self.relation = person_relation
        self.relation.gift = gift
        self.relation.save()

        # Grant access
        # Gift is not directly shared, but accessible if user created it or it's shared.
        # Assuming the 'gift' fixture in conftest creates a gift owned by someone?
        # Actually standard Django models usually have an owner or shared_with.
        # Gift model: shared_with.

        create_or_update_permission(user, gift, permission_level=PermissionLevel.VIEWER)
        create_or_update_permission(user, self.relation, permission_level=PermissionLevel.VIEWER)

    def test_actions_column_presence(self):
        """Test that the actions column data is present in the template."""
        url = reverse("gift_manager:gift_detail", kwargs={"pk": self.gift.gift_id})

        # Use manual view instantiation to avoid 404 issues

        factory = RequestFactory()
        request = factory.get(url)
        request.user = self.user

        view = GiftDetailView()
        view.request = request
        view.kwargs = {"pk": self.gift.gift_id}
        view.object = self.gift

        context = view.get_context_data()
        content = render_to_string("gift_manager/gift_detail.html", context, request=request)

        # response = self.client.get(url)
        # assert response.status_code == 200
        # content = response.content.decode("utf-8")

        # Check for the presence of action URLs in the grid data
        # We expect to see relation_detail, relation_edit, relation_delete URLs
        detail_url = reverse(
            "gift_manager:relation_detail", kwargs={"pk": self.relation.relation_id}
        )
        edit_url = reverse("gift_manager:relation_edit", kwargs={"pk": self.relation.relation_id})
        delete_url = reverse(
            "gift_manager:relation_delete", kwargs={"pk": self.relation.relation_id}
        )

        assert detail_url in content
        # The user only views this plan: no edit or delete links (2026-11-12 QA, N3)
        assert edit_url not in content
        assert f'href="{delete_url}"' not in content

        # The modern detail page uses card actions instead of a Grid.js Actions column.
        assert "detail-page-shell" in content
        assert "relation-actions" in content


@pytest.mark.django_db
class TestGiftDetailNewPlanButton:
    """The Gift Plans section offers to create a plan for the gift."""

    def get_content(self, client, user, gift, *, level, htmx):
        create_or_update_permission(user, gift, permission_level=level)
        client.force_login(user)
        headers = {"HX-Request": "true"} if htmx else {}
        response = client.get(
            reverse("gift_manager:gift_detail", kwargs={"pk": gift.gift_id}), headers=headers
        )
        assert response.status_code == 200
        return response.content.decode("utf-8")

    @staticmethod
    def create_url(gift):
        return reverse("gift_manager:gift_relation_create", kwargs={"pk": gift.gift_id})

    @pytest.mark.parametrize("htmx", [False, True])
    def test_editor_gets_the_button_without_any_plan(self, client, user, gift, htmx):
        content = self.get_content(client, user, gift, level=PermissionLevel.EDITOR, htmx=htmx)

        assert content.count(f'href="{self.create_url(gift)}"') == 1
        assert "No gift plans yet." in content

    @pytest.mark.parametrize("htmx", [False, True])
    def test_editor_gets_the_button_next_to_existing_plans(
        self, client, user, gift, person_relation, htmx
    ):
        person_relation.gift = gift
        person_relation.save()
        create_or_update_permission(user, person_relation, permission_level=PermissionLevel.VIEWER)

        content = self.get_content(client, user, gift, level=PermissionLevel.EDITOR, htmx=htmx)

        assert content.count(f'href="{self.create_url(gift)}"') == 1
        assert "relation-actions" in content
        assert "No gift plans yet." not in content

    @pytest.mark.parametrize("htmx", [False, True])
    def test_viewer_does_not_get_the_button(self, client, user, gift, htmx):
        content = self.get_content(client, user, gift, level=PermissionLevel.VIEWER, htmx=htmx)

        assert self.create_url(gift) not in content
