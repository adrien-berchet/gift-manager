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
