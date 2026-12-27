import json
from unittest.mock import Mock
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.test import override_settings
from django.urls import reverse

from gift_manager.models import Gift
from gift_manager.models import GiftTag
from gift_manager.models import Person
from gift_manager.permissions import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.permissions import get_permission
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import UserFactory
from gift_manager.views import FilterByUserMixin
from gift_manager.views import GetObjectByTokenMixin


class TestFilterByUserMixin:
    """Tests for FilterByUserMixin."""

    def test_get_queryset(self):
        """Test queryset is filtered by current user."""
        # Arrange
        mixin = FilterByUserMixin()
        mixin.model = Mock()
        mixin.request = Mock()
        mixin.request.user = Mock(spec=User)

        mock_queryset = Mock()
        mixin.model.objects.accessible_by.return_value = mock_queryset

        # Act
        result = mixin.get_queryset()

        # Assert
        mixin.model.objects.accessible_by.assert_called_once_with(mixin.request.user)
        assert result == mock_queryset


class TestGetObjectByTokenMixin:
    """Tests for GetObjectByTokenMixin."""

    def test_get_object_success(self):
        """Test getting object by token successfully."""
        # Arrange
        mixin = GetObjectByTokenMixin()
        mixin.pk_name = "test_id"
        mixin.get_queryset = Mock(return_value=Mock())
        mixin.kwargs = {"pk": "123"}

        with patch(
            "gift_manager.views.base.get_object_or_404", return_value="found_object"
        ) as mock_get:
            # Act
            result = mixin.get_object()

            # Assert
            mock_get.assert_called_once_with(mixin.get_queryset.return_value, test_id="123")
            assert result == "found_object"


@pytest.mark.django_db
class TestBaseCreateView:
    """Tests for BaseCreateView."""

    @pytest.fixture(autouse=True)
    def setup(self, user):
        """Setup test fixtures."""
        self.user = user
        self.client = Client()
        self.client.force_login(user)

    @override_settings(USE_I18N=False)
    def test_gift_create_view_with_shared_permissions(self):
        """Test creating an object with sharing permissions."""
        # Create a friend user using factory
        friend = UserFactory(username="testfriend", email="friend@example.com")
        # Add the friend to the user's profile
        self.user.profile.friends.add(friend.profile)

        # Create gift with sharing
        url = reverse("gift_manager:gift_create")
        data = {
            "name": "Test Shared Gift",
            "comment": "Gift with sharing",
            "share_with_" + str(friend.id): PermissionLevel.VIEWER,
        }

        # Act
        response = self.client.post(url, data)

        # Assert
        assert response.status_code == 302  # Redirect after success
        assert response.url == reverse("gift_manager:gifts")

        # Check that gift was created
        gift = Gift.objects.get(name="Test Shared Gift")
        assert gift is not None

        # Check that sharing was created
        permissions = get_permission(gift, friend)
        assert permissions == PermissionLevel.VIEWER

    @override_settings(USE_I18N=False)
    def test_gift_create_can_redirect_to_new_gift_plan_form(self):
        """The secondary save action continues into the new gift's gift plan flow."""
        url = reverse("gift_manager:gift_create")

        response = self.client.post(
            url,
            {
                "name": "Gift with immediate plan",
                "comment": "Continue planning after save",
                "after_save": "create_gift_plan",
            },
        )

        gift = Gift.objects.get(name="Gift with immediate plan")
        assert response.status_code == 302
        assert response.url == reverse(
            "gift_manager:gift_relation_create", kwargs={"pk": gift.gift_id}
        )
        assert get_permission(gift, self.user) == PermissionLevel.OWNER

    @override_settings(USE_I18N=False)
    def test_htmx_gift_create_can_continue_to_new_gift_plan_form(self):
        """The offcanvas secondary save action swaps in the new gift's plan form."""
        friend = UserFactory(username="friend", email="friend@example.com")
        self.user.profile.friends.add(friend.profile)
        url = reverse("gift_manager:gift_create")

        response = self.client.post(
            url,
            {
                "name": "HTMX gift with immediate plan",
                f"share_with_{friend.id}": PermissionLevel.VIEWER,
                "comment": "Continue planning after save",
                "after_save": "create_gift_plan",
            },
            HTTP_HX_REQUEST="true",
        )

        gift = Gift.objects.get(name="HTMX gift with immediate plan")
        plan_url = reverse("gift_manager:gift_relation_create", kwargs={"pk": gift.gift_id})
        content = response.content.decode()
        triggers = json.loads(response["HX-Trigger"])

        assert response.status_code == 200
        assert response.context["is_shared"] is False
        assert "HX-Redirect" not in response
        assert "offcanvas:close" not in triggers
        assert "list:update" in triggers
        assert "showNotification" not in triggers
        assert 'id="relation-form"' in content
        assert f'action="{plan_url}"' in content
        assert f'hx-post="{plan_url}"' in content
        assert 'name="recipient"' in content
        assert get_permission(gift, self.user) == PermissionLevel.OWNER

    @override_settings(USE_I18N=False)
    def test_invalid_gift_create_does_not_redirect_to_new_gift_plan_form(self):
        """Invalid secondary submissions stay on the gift form."""
        response = self.client.post(
            reverse("gift_manager:gift_create"),
            {
                "name": "",
                "comment": "Missing name",
                "after_save": "create_gift_plan",
            },
        )

        assert response.status_code == 200
        assert "HX-Redirect" not in response
        assert not Gift.objects.filter(comment="Missing name").exists()

    @override_settings(USE_I18N=False)
    def test_gift_create_rejects_forged_non_friend_share(self):
        """Test create forms do not trust forged non-friend share IDs."""
        non_friend = UserFactory(username="stranger", email="stranger@example.com")

        url = reverse("gift_manager:gift_create")
        response = self.client.post(
            url,
            {
                "name": "Forged Shared Gift",
                "comment": "Gift with forged sharing",
                f"share_with_{non_friend.id}": str(PermissionLevel.VIEWER),
            },
        )

        assert response.status_code == 403
        assert not Gift.objects.filter(name="Forged Shared Gift").exists()

    @override_settings(USE_I18N=False)
    def test_gift_create_rejects_invalid_share_permission_level(self):
        """Test create forms reject forged permission levels."""
        friend = UserFactory(username="testfriend", email="friend@example.com")
        self.user.profile.friends.add(friend.profile)

        url = reverse("gift_manager:gift_create")
        response = self.client.post(
            url,
            {
                "name": "Invalid Permission Gift",
                "comment": "Gift with invalid sharing",
                f"share_with_{friend.id}": "999",
            },
        )

        assert response.status_code == 403
        assert not Gift.objects.filter(name="Invalid Permission Gift").exists()


@pytest.mark.django_db
class TestEditPermissionMixin:
    """Tests for EditPermissionMixin."""

    @pytest.fixture(autouse=True)
    def setup(self, user, person):
        """Setup test fixtures."""
        self.user = user
        self.person = person

        # Create a friend using factory
        self.friend = UserFactory(username="testfriend", email="friend@example.com")

        # Add the friend to the user's profile
        self.user.profile.friends.add(self.friend.profile)

        # Create a permission for the person
        create_or_update_permission(self.user, self.person, permission_level=PermissionLevel.OWNER)

        self.client = Client()
        self.client.force_login(user)

    @override_settings(USE_I18N=False)
    def test_viewer_cannot_get_update_form(self):
        """Test view-only users cannot access edit forms."""
        viewer = UserFactory(username="viewer", email="viewer@example.com")
        create_or_update_permission(viewer, self.person, permission_level=PermissionLevel.VIEWER)
        self.client.force_login(viewer)

        url = reverse("gift_manager:person_edit", kwargs={"pk": self.person.person_id})
        response = self.client.get(url)

        assert response.status_code == 403

    @override_settings(USE_I18N=False)
    def test_viewer_cannot_post_update_or_self_elevate(self):
        """Test view-only users cannot update objects or gain editor permission."""
        viewer = UserFactory(username="viewer", email="viewer@example.com")
        create_or_update_permission(viewer, self.person, permission_level=PermissionLevel.VIEWER)
        self.person.account = self.user
        self.person.save(update_fields=["account"])
        self.client.force_login(viewer)

        url = reverse("gift_manager:person_edit", kwargs={"pk": self.person.person_id})
        response = self.client.post(
            url,
            {
                "first_name": "Hacked",
                "family_name": "Person",
                "email_address": "hacked@example.com",
            },
        )

        assert response.status_code == 403
        self.person.refresh_from_db()
        assert self.person.first_name != "Hacked"
        assert self.person.account == self.user
        assert get_permission(self.person, viewer) == PermissionLevel.VIEWER

    @override_settings(USE_I18N=False)
    def test_editor_can_update_without_permission_escalation(self):
        """Test editors can update objects without being promoted to owner."""
        editor = UserFactory(username="editor", email="editor@example.com")
        editor.profile.friends.add(self.friend.profile)
        create_or_update_permission(editor, self.person, permission_level=PermissionLevel.EDITOR)
        self.person.account = self.user
        self.person.save(update_fields=["account"])
        self.client.force_login(editor)

        url = reverse("gift_manager:person_edit", kwargs={"pk": self.person.person_id})
        response = self.client.post(
            url,
            {
                "first_name": "Edited",
                "family_name": "Person",
                "email_address": "edited@example.com",
                f"permission_{self.friend.id}": "not_shared",
            },
        )

        assert response.status_code == 302
        self.person.refresh_from_db()
        assert self.person.first_name == "Edited"
        assert self.person.account == self.user
        assert get_permission(self.person, self.friend) == PermissionLevel.NONE
        assert get_permission(self.person, editor) == PermissionLevel.EDITOR
        assert get_permission(self.person, self.user) == PermissionLevel.OWNER

    @override_settings(USE_I18N=False)
    def test_editor_can_update_with_unchanged_existing_permission_field(self):
        """Test editors can save when submitted sharing fields are unchanged."""
        editor = UserFactory(username="editor", email="editor@example.com")
        editor.profile.friends.add(self.friend.profile)
        create_or_update_permission(editor, self.person, permission_level=PermissionLevel.EDITOR)
        create_or_update_permission(
            self.friend, self.person, permission_level=PermissionLevel.VIEWER
        )
        self.client.force_login(editor)

        url = reverse("gift_manager:person_edit", kwargs={"pk": self.person.person_id})
        response = self.client.post(
            url,
            {
                "first_name": "Edited Again",
                "family_name": "Person",
                "email_address": "edited-again@example.com",
                f"permission_{self.friend.id}": str(PermissionLevel.VIEWER),
            },
        )

        assert response.status_code == 302
        self.person.refresh_from_db()
        assert self.person.first_name == "Edited Again"
        assert get_permission(self.person, self.friend) == PermissionLevel.VIEWER
        assert get_permission(self.person, editor) == PermissionLevel.EDITOR

    @override_settings(USE_I18N=False)
    def test_owner_can_update_without_permission_change(self):
        """Test owners can update objects without changing ownership metadata."""
        self.person.account = self.user
        self.person.save(update_fields=["account"])

        url = reverse("gift_manager:person_edit", kwargs={"pk": self.person.person_id})
        response = self.client.post(
            url,
            {
                "first_name": "Owned",
                "family_name": "Person",
                "email_address": "owned@example.com",
            },
        )

        assert response.status_code == 302
        self.person.refresh_from_db()
        assert self.person.first_name == "Owned"
        assert self.person.account == self.user
        assert get_permission(self.person, self.user) == PermissionLevel.OWNER

    @override_settings(USE_I18N=False)
    def test_editor_main_form_permission_fields_do_not_mutate_permissions(self):
        """Test editors cannot smuggle permission changes through normal edit forms."""
        editor = UserFactory(username="editor", email="editor@example.com")
        editor.profile.friends.add(self.friend.profile)
        create_or_update_permission(editor, self.person, permission_level=PermissionLevel.EDITOR)
        self.client.force_login(editor)

        url = reverse("gift_manager:person_edit", kwargs={"pk": self.person.person_id})
        response = self.client.post(
            url,
            {
                "first_name": "Should Roll Back",
                "family_name": "Person",
                "email_address": "rollback@example.com",
                f"permission_{self.friend.id}": str(PermissionLevel.VIEWER),
            },
        )

        assert response.status_code == 403
        self.person.refresh_from_db()
        assert self.person.first_name != "Should Roll Back"
        assert get_permission(self.person, self.friend) == PermissionLevel.NONE
        assert get_permission(self.person, editor) == PermissionLevel.EDITOR

    @override_settings(USE_I18N=False)
    def test_owner_cannot_share_with_non_friend_via_main_form_field(self):
        """Test forged normal form permission fields reject non-friend targets."""
        non_friend = UserFactory(username="stranger", email="stranger@example.com")

        url = reverse("gift_manager:person_edit", kwargs={"pk": self.person.person_id})
        response = self.client.post(
            url,
            {
                "first_name": "Should Roll Back",
                "family_name": "Person",
                "email_address": "rollback@example.com",
                f"permission_{non_friend.id}": str(PermissionLevel.VIEWER),
            },
        )

        assert response.status_code == 403
        self.person.refresh_from_db()
        assert self.person.first_name != "Should Roll Back"
        assert get_permission(self.person, non_friend) == PermissionLevel.NONE

    @override_settings(USE_I18N=False)
    def test_gift_tag_update_does_not_reveal_inaccessible_tag(self):
        """Test inaccessible gift tag edit URLs use the filtered queryset."""
        tag = GiftTag.objects.create(name="Private")

        url = reverse("gift_manager:gift_tag_edit", kwargs={"pk": tag.tag_id})
        response = self.client.get(url)

        assert response.status_code == 404


@pytest.mark.django_db
class TestDeleteSharedMixin:
    """Tests for DeleteSharedMixin."""

    @pytest.fixture(autouse=True)
    def setup(self, user):
        """Setup test fixtures."""
        self.user = user
        self.client = Client()
        self.client.force_login(user)

        # Create another user using factory
        self.other_user = UserFactory(username="otheruser", email="other@example.com")

        # Create a test person shared with both users using factory
        self.person = PersonFactory(first_name="Shared", family_name="Person")
        create_or_update_permission(user, self.person, permission_level=PermissionLevel.OWNER)
        create_or_update_permission(
            self.other_user, self.person, permission_level=PermissionLevel.VIEWER
        )

        # Create a test person shared only with current user
        self.person_not_shared = PersonFactory(first_name="Not", family_name="Shared")
        create_or_update_permission(
            user, self.person_not_shared, permission_level=PermissionLevel.OWNER
        )

    @override_settings(USE_I18N=False)
    def test_delete_shared_object_keeps_last_owner(self):
        """Test owners cannot unshare themselves when no other owner remains."""
        url = reverse("gift_manager:person_delete", kwargs={"pk": self.person.person_id})

        # Act
        response = self.client.post(url)

        # Assert
        assert response.status_code == 403
        self.person.refresh_from_db()
        assert get_permission(self.person, self.user) == PermissionLevel.OWNER
        assert get_permission(self.person, self.other_user) == PermissionLevel.VIEWER

    @override_settings(USE_I18N=False)
    def test_delete_shared_object_with_another_owner_removes_current_user(self):
        """Test deleting a shared object can remove current user when another owner remains."""
        other_owner = UserFactory(username="otherowner", email="owner@example.com")
        create_or_update_permission(
            other_owner, self.person, permission_level=PermissionLevel.OWNER
        )

        url = reverse("gift_manager:person_delete", kwargs={"pk": self.person.person_id})
        response = self.client.post(url)

        assert response.status_code == 302
        self.person.refresh_from_db()
        assert get_permission(self.person, self.user) == PermissionLevel.NONE
        assert get_permission(self.person, other_owner) == PermissionLevel.OWNER
        assert get_permission(self.person, self.other_user) == PermissionLevel.VIEWER

    @override_settings(USE_I18N=False)
    def test_viewer_cannot_use_delete_post_to_leave_shared_object(self):
        """Viewer delete posts must not delete or silently unshare the object."""
        self.client.force_login(self.other_user)
        url = reverse("gift_manager:person_delete", kwargs={"pk": self.person.person_id})

        response = self.client.post(url)

        assert response.status_code == 403
        self.person.refresh_from_db()
        assert get_permission(self.person, self.user) == PermissionLevel.OWNER
        assert get_permission(self.person, self.other_user) == PermissionLevel.VIEWER

    @override_settings(USE_I18N=False)
    def test_viewer_can_explicitly_leave_shared_object(self):
        """The explicit leave-access action removes only the viewer's share."""
        self.client.force_login(self.other_user)
        url = reverse("gift_manager:person_delete", kwargs={"pk": self.person.person_id})

        response = self.client.post(url, {"leave_access": "1"})

        assert response.status_code == 302
        self.person.refresh_from_db()
        assert get_permission(self.person, self.user) == PermissionLevel.OWNER
        assert get_permission(self.person, self.other_user) == PermissionLevel.NONE

    @override_settings(USE_I18N=False)
    def test_delete_preserves_person_with_other_owner(self):
        """Test editors cannot delete a person when another owner exists."""
        other_owner = UserFactory(username="otherowner", email="owner@example.com")
        editor = UserFactory(username="editor", email="editor@example.com")
        person = PersonFactory(
            owner=other_owner,
            first_name="Real",
            family_name="Owner",
        )
        create_or_update_permission(editor, person, permission_level=PermissionLevel.EDITOR)
        self.client.force_login(editor)

        url = reverse("gift_manager:person_delete", kwargs={"pk": person.person_id})
        response = self.client.post(url)

        assert response.status_code == 302
        person.refresh_from_db()
        assert get_permission(person, editor) == PermissionLevel.NONE

    @override_settings(USE_I18N=False)
    def test_delete_deletes_person_when_only_linked_account_remains(self):
        """Test a link alone does not preserve the person when editor deletes it."""
        linked_account = UserFactory(username="linkedaccount", email="linked@example.com")
        editor = UserFactory(username="editor", email="editor@example.com")
        person = PersonFactory(
            account=linked_account,
            first_name="Linked",
            family_name="Only",
        )
        create_or_update_permission(editor, person, permission_level=PermissionLevel.EDITOR)
        self.client.force_login(editor)

        url = reverse("gift_manager:person_delete", kwargs={"pk": person.person_id})
        response = self.client.post(url)

        assert response.status_code == 302
        assert not Person.objects.filter(pk=person.pk).exists()

    @override_settings(USE_I18N=False)
    def test_delete_non_shared_object(self):
        """Test deleting an object not shared with other users."""
        url = reverse("gift_manager:person_delete", kwargs={"pk": self.person_not_shared.person_id})

        # Act
        response = self.client.post(url)

        # Assert
        assert response.status_code == 302  # Redirect after action

        # The person should be completely deleted
        with pytest.raises(Person.DoesNotExist):
            self.person_not_shared.refresh_from_db()

    @override_settings(USE_I18N=False)
    def test_htmx_delete_keeps_confirmation_toast(self):
        """The deleted row disappears, so a deletion still confirms with a toast."""
        url = reverse("gift_manager:person_delete", kwargs={"pk": self.person_not_shared.person_id})

        response = self.client.post(url, HTTP_HX_REQUEST="true")

        assert response.status_code == 200
        triggers = json.loads(response["HX-Trigger"])
        assert triggers["showNotification"]["type"] == "success"
        assert "list:update" in triggers
