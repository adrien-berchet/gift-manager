"""Pytest configuration and fixtures for end-to-end tests.

This module provides specialized fixtures for Playwright-based end-to-end testing,
including browser configuration, test data setup, and utility functions for
interacting with the modern UX interface components.
"""

import threading

import pytest
from allauth.account.models import EmailAddress
from django.core.signals import request_finished
from django.core.signals import request_started

from gift_manager.models import PermissionLevel
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import UserFactory

# =============================================================================
# Live Server
# =============================================================================


@pytest.fixture(autouse=True)
def finish_live_server_requests():
    """Finish the requests of a test before its database is reset, or both can deadlock.

    Closing a page does not stop the requests that the server still handles. pytest-django sets
    its database fixture up before this one and ``page`` comes after: this one ends once the page
    is closed, and before the reset.
    """
    # The threads of the live server cannot be joined instead: the browser keeps idle ones alive
    running = set()
    changed = threading.Condition()

    def on_start(**kwargs):
        with changed:
            running.add(threading.get_ident())

    def on_finish(**kwargs):
        with changed:
            running.discard(threading.get_ident())
            changed.notify_all()

    def finish():
        with changed:
            changed.wait_for(lambda: not running, timeout=10)

    request_started.connect(on_start)
    request_finished.connect(on_finish)
    yield finish
    finish()
    request_started.disconnect(on_start)
    request_finished.disconnect(on_finish)


# =============================================================================
# Seed Data Fixtures
# =============================================================================


@pytest.fixture
def seed_data_e2e(transactional_db):
    """Deterministic seed dataset for Playwright E2E tests.

    Returns a :class:`~gift_manager.seed_data.SeedData` frozen dataclass.
    Uses ``transactional_db`` which is required by the live-server fixture.
    """
    from gift_manager.seed_data import create_seed_data

    return create_seed_data()


# =============================================================================
# Browser Configuration
# =============================================================================


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args, browser_name):
    """Configure browser context for e2e tests with modern UX requirements."""
    args = {
        **browser_context_args,
        "viewport": {"width": 1920, "height": 1080},
        "ignore_https_errors": True,
        "extra_http_headers": {
            "Accept-Language": "en-US,en;q=0.9",
        },
    }
    if browser_name == "chromium":
        # clipboard-read/write are Chromium-only permission names; Firefox and
        # WebKit reject them with "Unknown permission" at context/page creation.
        args["permissions"] = ["clipboard-read", "clipboard-write"]
    return args


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args, browser_name):
    """Configure browser launch arguments for different browsers."""
    base_args = {
        **browser_type_launch_args,
        "headless": True,  # Override with --headed for debugging
    }

    # Browser-specific configurations
    if browser_name == "chromium":
        base_args["args"] = [
            "--disable-blink-features=AutomationControlled",
            "--disable-web-security",  # For AJAX testing
            "--disable-features=VizDisplayCompositor",
        ]
    elif browser_name == "firefox":
        base_args["firefox_user_prefs"] = {
            "dom.webnotifications.enabled": False,
            "media.navigator.permission.disabled": True,
        }

    return base_args


# =============================================================================
# Test Data Fixtures
# =============================================================================


@pytest.fixture
def test_user(transactional_db):
    """Create a test user for authentication in e2e tests."""
    user = UserFactory(
        username="testuser",
        email="test@example.com",
        first_name="Test",
        last_name="User",
    )
    EmailAddress.objects.create(
        user=user,
        email="test@example.com",
        primary=True,
        verified=True,
    )
    return user


@pytest.fixture
def sample_persons(transactional_db, test_user):
    """Create sample persons for testing list operations."""
    return [
        PersonFactory(first_name="Alice", family_name="Johnson", owner=test_user),
        PersonFactory(first_name="Bob", family_name="Smith", owner=test_user),
        PersonFactory(first_name="Carol", family_name="Williams", owner=test_user),
        PersonFactory(first_name="David", family_name="Brown", owner=test_user),
        PersonFactory(first_name="Eve", family_name="Davis", owner=test_user),
    ]


@pytest.fixture
def sample_gifts(transactional_db, test_user):
    """Create sample gifts for testing."""
    gifts = [
        GiftFactory(name="Smartphone", comment="Latest model"),
        GiftFactory(name="Book", comment="Programming guide"),
        GiftFactory(name="Coffee Mug", comment="Personalized"),
        GiftFactory(name="Headphones", comment="Noise cancelling"),
    ]
    for gift in gifts:
        create_or_update_permission(test_user, gift, permission_level=PermissionLevel.OWNER)
    return gifts


@pytest.fixture
def sample_events(transactional_db, test_user):
    """Create sample events for testing."""
    events = [
        EventFactory(name="Birthday", recurrence="yearly"),
        EventFactory(name="Anniversary", recurrence="yearly"),
        EventFactory(name="Christmas", recurrence="yearly"),
        EventFactory(name="Graduation", schedule_type="one_time", recurrence=None),
    ]
    for event in events:
        create_or_update_permission(test_user, event, permission_level=PermissionLevel.OWNER)
    return events
