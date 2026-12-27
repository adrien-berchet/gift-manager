"""Query counts of the expected recipients dashboard section."""

from datetime import date

import pytest

from gift_manager.expected_recipients import service
from gift_manager.expected_recipients.dashboard import build_upcoming_expected_events
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GroupRelationFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 16)
# One query lists the user's lists; each event within its window then costs a fixed number
QUERIES_PER_EVENT = 7


def _events_with_a_missing_plan(user, count):
    for day in range(count):
        event = EventFactory(date=date(2020, 12, 20 + day), shared_with=[user])
        kids = PersonGroupFactory(shared_with=[user])
        child = PersonFactory(groups=[kids], shared_with=[user])
        service.add_people(user, event, [child, PersonFactory(shared_with=[user])])
        GroupRelationFactory(group=kids, event=event, gift_date=None, shared_with=[user])


@pytest.mark.parametrize("count", [1, 5])
def test_dashboard_queries_grow_by_a_fixed_amount_per_event(django_assert_max_num_queries, count):
    user = UserFactory()
    _events_with_a_missing_plan(user, count)

    with django_assert_max_num_queries(1 + QUERIES_PER_EVENT * count):
        entries = build_upcoming_expected_events(user, TODAY)

    assert len(entries) == count
