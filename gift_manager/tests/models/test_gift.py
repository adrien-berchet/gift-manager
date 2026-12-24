# pylint: disable=redefined-outer-name
import uuid
from datetime import datetime

import pytest

from gift_manager.models import GiftPermission
from gift_manager.models import PermissionLevel


@pytest.mark.django_db
class TestGift:
    """Tests for the Gift model."""

    def test_gift_creation(self, gift):
        """Test creating a gift."""
        assert gift.name == "Smartphone"
        assert gift.comment == "Latest model"
        assert gift.gift_id is not None
        assert isinstance(gift.gift_id, uuid.UUID)
        assert isinstance(gift.creation_date, datetime)

    def test_gift_string_representation(self, gift):
        """Test the string representation of a gift."""
        assert str(gift) == "Smartphone"

    def test_gift_with_tags(self, gift, gift_tag):
        """Test adding tags to a gift."""
        gift.tags.add(gift_tag)
        assert gift_tag in gift.tags.all()

    def test_gift_permission(self, user, username, gift, gift_name):
        """Test adding a permission to a gift."""
        permission = GiftPermission.objects.create(
            user=user, gift=gift, permission_type=PermissionLevel.OWNER
        )
        assert permission.permission_type == PermissionLevel.OWNER
        assert permission.user == user
        assert permission.gift == gift
        assert str(permission) == f"{username} - {gift_name} -> owner"
        assert user in gift.shared_with.all()
