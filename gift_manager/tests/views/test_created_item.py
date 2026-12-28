"""The forms creating an item say which one it is, so that the page can point it out."""

import json

import pytest
from django.urls import reverse

from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import GiftTag
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import Relation
from gift_manager.statuses import RelationStatus

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("url_name", "data", "model", "message"),
    [
        ("gift_create", {"name": "Tea {set}"}, Gift, "Gift created: Tea {set}"),
        (
            "person_create",
            {"first_name": "Zoe", "family_name": "Petit"},
            Person,
            "Person created: Zoe Petit",
        ),
        (
            "event_create",
            {"name": "Housewarming", "schedule_type": Event.ScheduleType.UNSCHEDULED},
            Event,
            "Event created: Housewarming",
        ),
        ("person_group_create", {"name": "Neighbours"}, PersonGroup, "Group created: Neighbours"),
        ("gift_tag_create", {"name": "Kitchen"}, GiftTag, "Tag created: Kitchen"),
        (
            "relation_create",
            {
                "new_person-first_name": "Zoe",
                "new_person-family_name": "Petit",
                "new_gift-name": "Apron",
                "status": RelationStatus.IDEA,
            },
            Relation,
            "Gift plan created: Apron for Zoe Petit",
        ),
    ],
)
def test_a_panel_form_names_the_item_it_created(client, user, url_name, data, model, message):
    client.force_login(user)
    existing = set(model.objects.values_list("pk", flat=True))

    response = client.post(
        reverse(f"gift_manager:{url_name}"), data, headers={"HX-Request": "true"}
    )

    created = model.objects.exclude(pk__in=existing).get()
    assert json.loads(response.headers["HX-Trigger"])["item:created"] == {
        "url": created.get_absolute_url(),
        "message": message,
    }


def test_a_gift_followed_by_its_plan_form_is_not_announced(client, user):
    client.force_login(user)

    response = client.post(
        reverse("gift_manager:gift_create"),
        {"name": "Apron", "after_save": "create_gift_plan"},
        headers={"HX-Request": "true"},
    )

    assert "item:created" not in json.loads(response.headers["HX-Trigger"])
