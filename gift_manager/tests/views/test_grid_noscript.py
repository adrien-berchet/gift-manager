"""Pages whose tables are drawn by Grid.js say so to visitors without JavaScript."""

import re

import pytest
from django.urls import reverse
from django.utils.translation import override

from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

MESSAGES = {
    "en": "JavaScript is needed to show this list.",
    "fr": "JavaScript est nécessaire pour afficher cette liste.",
}


def assert_every_grid_has_a_message(response, language="en"):
    content = response.content.decode()
    grids = re.findall(r'<div id="[\w-]+-grid"', content)
    messages = [
        noscript
        for noscript in re.findall(r"<noscript>(.*?)</noscript>", content, re.DOTALL)
        if MESSAGES[language] in noscript
    ]
    assert grids
    assert len(messages) == len(grids)


@pytest.mark.parametrize("language", ["en", "fr"])
@pytest.mark.parametrize(
    "url_name",
    [
        "gifts",
        "persons",
        "events",
        "person_groups",
        "relation_advanced_list",
        "relation_statuses",
    ],
)
def test_lists_explain_that_they_need_javascript(authenticated_client, user, url_name, language):
    GiftFactory(shared_with=[user])  # the gift list has no table without a gift

    with override(language):
        response = authenticated_client.get(reverse(f"gift_manager:{url_name}"))

    assert_every_grid_has_a_message(response, language)


def test_detail_pages_explain_that_their_tables_need_javascript(authenticated_client, user):
    shared_with = [user, UserFactory()]
    tag = GiftTagFactory(shared_with=shared_with)
    gift = GiftFactory(shared_with=[user])
    gift.tags.add(tag)
    group = PersonGroupFactory(shared_with=shared_with)
    PersonFactory(shared_with=[user]).groups.add(group)
    plan = RelationFactory(shared_with=[user], gift=gift)

    for url in (
        reverse("gift_manager:gift_tag_detail", kwargs={"pk": tag.tag_id}),
        reverse("gift_manager:person_group_detail", kwargs={"pk": group.group_id}),
        reverse("gift_manager:relation_status_detail", kwargs={"pk": plan.status_id}),
    ):
        assert_every_grid_has_a_message(authenticated_client.get(url))
