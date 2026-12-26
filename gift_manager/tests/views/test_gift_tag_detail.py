import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from gift_manager.permissions import PermissionLevel
from gift_manager.permissions import create_or_update_permission


@pytest.mark.django_db
class TestGiftTagDetail:
    """Tests for GiftTag Detail view."""

    @pytest.fixture
    def other_user(self):
        return User.objects.create_user(
            username="other", password="password", email="other@example.com"
        )

    def test_gift_tag_detail_shared_users(self, client, user, other_user, gift_tag):
        """Test accessing gift tag detail when shared with other users."""
        # Share with current user (so they can access it)
        create_or_update_permission(user, gift_tag, permission_level=PermissionLevel.EDITOR)

        # Share with other user (to trigger the loop in SharedUsersMixin)
        create_or_update_permission(other_user, gift_tag, permission_level=PermissionLevel.VIEWER)

        client.force_login(user)
        url = reverse("gift_manager:gift_tag_detail", kwargs={"pk": gift_tag.tag_id})

        response = client.get(url)

        assert response.status_code == 200

    def test_page_lists_the_gifts_in_a_table_and_the_panel_in_a_list(
        self, client, user, gift_tag, gift
    ):
        for obj in (gift_tag, gift):
            create_or_update_permission(user, obj, permission_level=PermissionLevel.OWNER)
        gift.tags.add(gift_tag)
        client.force_login(user)
        url = reverse("gift_manager:gift_tag_detail", kwargs={"pk": gift_tag.tag_id})
        htmx = {"HX-Request": "true"}

        page = client.get(url).content.decode()
        refreshed_page = client.get(f"{url}?surface=page", headers=htmx).content.decode()
        panel = client.get(url, headers=htmx).content.decode()

        for content in (page, refreshed_page, panel):
            assert gift.name in content
        assert page.count('id="gifts-grid"') == refreshed_page.count('id="gifts-grid"') == 1
        assert 'id="gifts-grid"' not in panel
