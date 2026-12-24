"""Browser test for the event page layout: details in columns above the recipients."""

from datetime import timedelta

import pytest
from django.utils import timezone
from playwright.sync_api import Page

from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.services import PermissionService
from gift_manager.tests.e2e.test_dashboard_layout import login

# Number of sections of the overview on each of its rows
SECTIONS_PER_ROW = """el => {
    const rows = {};
    for (const child of el.children) {
        const top = Math.round(child.getBoundingClientRect().top);
        rows[top] = (rows[top] || 0) + 1;
    }
    return Object.keys(rows).map(Number).sort((a, b) => a - b).map(top => rows[top]);
}"""


@pytest.fixture
def shared_event(seed_data_e2e):
    """An event with the four sections: details, schedule, sharing and budget."""
    event = Event.objects.create(
        name="Housewarming",
        comment="Bring something for the garden.",
        schedule_type=Event.ScheduleType.ONE_TIME,
        date=timezone.localdate() + timedelta(days=10),
    )
    plan = Relation.objects.create(
        person=seed_data_e2e.persons["colleague"],
        gift=next(iter(seed_data_e2e.gifts.values())),
        event=event,
        status=seed_data_e2e.relations[0].status,
        price=20,
    )
    for obj in (event, plan):
        PermissionService.create_or_update_permission(
            seed_data_e2e.alice, obj, permission_level=PermissionLevel.OWNER
        )
    PermissionService.create_or_update_permission(
        seed_data_e2e.bob, event, permission_level=PermissionLevel.VIEWER
    )
    return event


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
def test_overview_columns_adapt_to_the_screen(page: Page, live_server, shared_event):
    login(page, live_server.url)
    page.goto(f"{live_server.url}/events/{shared_event.event_id}/", wait_until="networkidle")
    overview = page.locator(".event-overview")
    recipients = page.locator(f"#event-recipients-{shared_event.event_id}")
    expected = page.locator(".expected-recipients-card")

    for width, rows in ((1280, [4]), (820, [2, 2]), (390, [1, 1, 1, 1])):
        page.set_viewport_size({"width": width, "height": 900})
        assert overview.evaluate(SECTIONS_PER_ROW) == rows, f"at {width}px"

        overview_box = overview.bounding_box()
        recipients_box = recipients.bounding_box()
        expected_box = expected.bounding_box()
        assert overview_box["y"] + overview_box["height"] <= recipients_box["y"]
        if width >= 992:
            # Plans and expected recipients side by side
            assert recipients_box["x"] + recipients_box["width"] <= expected_box["x"]
        else:
            assert recipients_box["y"] + recipients_box["height"] <= expected_box["y"]
        assert page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )
