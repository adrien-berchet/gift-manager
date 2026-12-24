"""Owner-affecting permission changes are serialized per object (GM-AUD-007)."""

import time
from concurrent.futures import Future
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connection
from django.db import transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from gift_manager.permissions import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.permissions import get_permission
from gift_manager.services import PermissionService
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

postgres_only = pytest.mark.skipif(
    connection.vendor != "postgresql", reason="Row locks need PostgreSQL"
)


@pytest.fixture
def owners():
    first, second = UserFactory(), UserFactory()
    first.profile.friends.add(second.profile)
    gift = GiftFactory()
    create_or_update_permission(first, gift, permission_level=PermissionLevel.OWNER)
    create_or_update_permission(second, gift, permission_level=PermissionLevel.OWNER)
    return first, second, gift


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _edit_url(gift):
    return reverse("gift_manager:gift_edit", kwargs={"pk": gift.gift_id})


def _locked(queries) -> bool:
    return any("FOR UPDATE" in query["sql"] for query in queries)


def test_locked_context_manager_runs_inside_a_transaction(owners):
    _first, _second, gift = owners

    with PermissionService.locked_for_permission_change(gift):
        assert connection.in_atomic_block


@postgres_only
def test_locked_context_manager_locks_the_object_row(owners):
    _first, _second, gift = owners

    with (
        CaptureQueriesContext(connection) as queries,
        PermissionService.locked_for_permission_change(gift),
    ):
        pass

    assert _locked(queries)


@postgres_only
def test_edit_form_permission_fields_take_the_row_lock(owners):
    first, second, gift = owners

    with CaptureQueriesContext(connection) as queries:
        _client(first).post(
            _edit_url(gift),
            {"name": gift.name, f"permission_{second.id}": str(PermissionLevel.VIEWER)},
        )

    assert _locked(queries)


def _wait_until_blocked_by_this_transaction(request: Future) -> None:
    """Wait until the request of another connection waits for this transaction's locks."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_locks"
                " WHERE NOT granted AND transactionid = pg_current_xact_id()::xid"
            )
            if cursor.fetchone()[0]:
                return
        if request.done():
            response = request.result()  # raises what the request raised
            pytest.fail(f"The request did not wait: it answered {response.status_code}")
        time.sleep(0.02)
    pytest.fail("The request never waited for the permission change")


@postgres_only
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("change", ["other_owner_removed", "own_level_lowered"])
def test_edit_form_sees_the_permission_change_it_waited_for(owners, change):
    """A submission is checked against the permissions left by a concurrent change.

    This pins the outcome, not ``select_for_update``: the request already waits when it saves the
    object, because that UPDATE needs the same row lock. ``test_sharing_form_permissions.py`` pins
    that the checks run after the explicit lock.
    """
    first, second, gift = owners
    friend = UserFactory()
    second.profile.friends.add(friend.profile)
    client = _client(second)
    target = second if change == "other_owner_removed" else friend
    data = {"name": "Edited", f"permission_{target.id}": str(PermissionLevel.VIEWER)}

    def post():
        try:
            return client.post(_edit_url(gift), data)
        finally:
            connection.close()

    # Leaving the executor waits for the request, also when the test fails: the transaction has
    # ended by then, so the request is no longer blocked.
    with ThreadPoolExecutor(max_workers=1) as executor:
        with transaction.atomic():
            PermissionService.lock_object(gift)
            if change == "other_owner_removed":
                PermissionService.delete_permission(first, gift)
            else:
                create_or_update_permission(second, gift, permission_level=PermissionLevel.EDITOR)
            request = executor.submit(post)
            _wait_until_blocked_by_this_transaction(request)
        response = request.result(timeout=30)

    assert response.status_code == 403
    expected = {
        "other_owner_removed": {second.id: PermissionLevel.OWNER},
        "own_level_lowered": {
            first.id: PermissionLevel.OWNER,
            second.id: PermissionLevel.EDITOR,
        },
    }
    assert PermissionService.get_permission_map(gift) == expected[change]


def test_edit_form_cannot_demote_after_the_other_owner_already_did(owners):
    """Sequential outcome of the race: the second demotion must be rejected."""
    first, second, gift = owners
    demote_second = {"name": "A", f"permission_{second.id}": str(PermissionLevel.VIEWER)}
    demote_first = {"name": "B", f"permission_{first.id}": str(PermissionLevel.VIEWER)}

    assert _client(first).post(_edit_url(gift), demote_second).status_code == 302
    assert _client(second).post(_edit_url(gift), demote_first).status_code == 403
    # first is now the only owner and cannot demote themselves either
    assert _client(first).post(_edit_url(gift), demote_first).status_code == 403

    assert get_permission(gift, first) == PermissionLevel.OWNER
    assert get_permission(gift, second) == PermissionLevel.VIEWER
