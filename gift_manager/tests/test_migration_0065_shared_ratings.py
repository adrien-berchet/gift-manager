"""Migration 0065 finds the ratings that recipients had already shared."""

from datetime import timedelta
from importlib import import_module

import pytest
from django.apps import apps
from django.utils import timezone

from gift_manager.tests.factories import ReceivedGiftFactory
from gift_manager.tests.factories import RelationFactory

pytestmark = pytest.mark.django_db


def mark_shared_ratings():
    migration = import_module("gift_manager.migrations.0065_received_gift_rating_shared")
    migration.mark_shared_ratings(apps, None)


def test_only_the_rating_that_the_plan_got_is_marked():
    now = timezone.now()
    plan = RelationFactory(reaction_rating=5)
    shared, note_only, private = (
        ReceivedGiftFactory(source_relation=plan, reaction_rating=rating, reaction_shared_at=at)
        for rating, at in ((5, now), (None, now), (5, None))
    )

    mark_shared_ratings()

    for received, expected in ((shared, True), (note_only, False), (private, False)):
        received.refresh_from_db()
        assert received.reaction_rating_shared is expected


def test_only_the_first_of_two_equal_ratings_is_marked():
    now = timezone.now()
    plan = RelationFactory(reaction_rating=5)
    second, first = (
        ReceivedGiftFactory(source_relation=plan, reaction_rating=5, reaction_shared_at=at)
        for at in (now, now - timedelta(days=1))
    )

    mark_shared_ratings()

    first.refresh_from_db()
    second.refresh_from_db()
    assert (first.reaction_rating_shared, second.reaction_rating_shared) == (True, False)
