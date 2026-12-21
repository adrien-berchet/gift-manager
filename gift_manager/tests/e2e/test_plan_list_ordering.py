"""Gift plan grids keep the newest-first order of the server for the ties of their own sort."""

from datetime import date

import pytest
from playwright.sync_api import Page

from gift_manager.models import PermissionLevel
from gift_manager.models import RelationStatus
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GroupRelationFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = [pytest.mark.frontend, pytest.mark.django_db(transaction=True)]

GIFT_NAMES = ("Old lamp", "New lamp", "Mid lamp", "Zoe lamp")


@pytest.fixture
def user():
    return UserFactory()


@pytest.fixture
def logged_in_page(page: Page, client, live_server, user, settings):
    client.force_login(user)
    page.context.add_cookies(
        [
            {
                "name": settings.SESSION_COOKIE_NAME,
                "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
                "url": live_server.url,
            }
        ]
    )
    return page


def _own(user, *objects):
    for obj in objects:
        create_or_update_permission(user, obj, permission_level=PermissionLevel.OWNER)


def _status(name: str) -> RelationStatus:
    return RelationStatus.objects.get_or_create(status_en=name, defaults={"status": name})[0]


def _gift_order(page: Page, grid: str) -> list[str]:
    """Return the gift names in the order the grid shows them, once its initial sort ran."""
    page.locator(f'#{grid}:not([aria-busy="true"]) .gridjs-tbody .gridjs-tr').first.wait_for()
    page.wait_for_timeout(500)  # the initial sort clicks run after a short delay
    texts = page.locator(f"#{grid} .gridjs-tbody .gridjs-tr").all_inner_texts()
    return [name for text in texts for name in GIFT_NAMES if name in text]


def test_advanced_list_keeps_newest_first_within_status_and_recipient(
    logged_in_page: Page, live_server, user
):
    alice = PersonFactory(first_name="Alice", family_name="Martin")
    zoe = PersonFactory(first_name="Zoe", family_name="Adams")
    _own(user, alice, zoe)
    planned = _status("Planned")
    for name, person, due in (
        ("Zoe lamp", zoe, date(2030, 1, 1)),
        ("Old lamp", alice, date(2027, 1, 1)),
        ("New lamp", alice, date(2029, 1, 1)),
        ("Mid lamp", alice, date(2028, 1, 1)),
    ):
        relation = RelationFactory(
            person=person, gift=GiftFactory(name=name), status=planned, due_date=due, event=None
        )
        _own(user, relation, relation.gift)

    logged_in_page.goto(f"{live_server.url}/en/relations/advanced/")

    assert _gift_order(logged_in_page, "relation-grid") == [
        "New lamp",
        "Mid lamp",
        "Old lamp",
        "Zoe lamp",
    ]


def test_group_gifts_grid_keeps_newest_first_within_status(logged_in_page: Page, live_server, user):
    group = PersonGroupFactory(name="Family")
    _own(user, group)
    planned = _status("Planned")
    for name, due in (
        ("Old lamp", date(2027, 1, 1)),
        ("New lamp", date(2029, 1, 1)),
        ("Mid lamp", date(2028, 1, 1)),
    ):
        relation = GroupRelationFactory(
            group=group, gift=GiftFactory(name=name), status=planned, due_date=due, event=None
        )
        _own(user, relation, relation.gift)

    logged_in_page.goto(f"{live_server.url}/en/person_groups/{group.group_id}/?tab=gifts")

    assert _gift_order(logged_in_page, "gifts-grid") == ["New lamp", "Mid lamp", "Old lamp"]
