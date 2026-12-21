"""The read-only MCP tools: what each one returns, and to whom.

Every tool reads through ``accessible_by``: the permission matrix (owner, editor, viewer, no
access) and surprise-plan hiding are checked through the endpoint, the way an agent calls it.
"""

from datetime import date
from datetime import timedelta

import pytest
from django.utils import timezone

from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import RelationStatusFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

NOTE = "NOTE-sizes-M-9c1e"
COMMENT = "COMMENT-buy-in-red-4b2d"
REACTION = "REACTION-loved-it-77aa"
LEVELS = {
    "owner": PermissionLevel.OWNER,
    "editor": PermissionLevel.EDITOR,
    "viewer": PermissionLevel.VIEWER,
}


PERMISSION_ATTRS = {
    "Person": "person",
    "PersonGroup": "group",
    "Gift": "gift",
    "Event": "event",
    "Relation": "relation",
}


def grant(obj, user, level=PermissionLevel.VIEWER):
    PermissionService.create_or_update_permission(
        user, obj, permission_level=level, object_attr=PERMISSION_ATTRS[type(obj).__name__]
    )


def in_days(days: int) -> date:
    return timezone.localdate() + timedelta(days=days)


def birthday_in(days: int) -> dict:
    day = in_days(days)
    if (day.month, day.day) == (2, 29):  # keep the test away from leap-day rounding
        day += timedelta(days=1)
    return {"birthday_day": day.day, "birthday_month": day.month, "birthday_year": 1990}


def plan_for(user, level=PermissionLevel.VIEWER, **kwargs):
    """Create a plan with its person, gift and event, all shared with ``user``."""
    plan = RelationFactory(**kwargs)
    grant(plan, user, level)
    for related in (plan.person, plan.group, plan.gift, plan.event):
        if related is not None:
            grant(related, user)
    return plan


def plan_ids(result) -> list[str]:
    return [item["plan_id"] for item in result["structuredContent"]["items"]]


# --- Catalogue ---


def test_every_tool_is_listed(mcp):
    names = {tool["name"] for tool in mcp.request("tools/list")["result"]["tools"]}

    assert names == {"search_people", "list_gift_plans", "upcoming_occasions", "gift_history"}


def test_unknown_argument_is_a_tool_error(mcp):
    result = mcp.call_tool("search_people", {"name": "x"})

    assert result["isError"] is True
    assert "name" in result["content"][0]["text"]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("search_people", {"limit": 0}),
        ("search_people", {"limit": 101}),
        ("search_people", {"offset": -1}),
        ("search_people", {"query": 5}),
        ("list_gift_plans", {"unclaimed_only": "yes"}),
        ("list_gift_plans", {"status": "not-a-status"}),
        ("list_gift_plans", {"person_id": "not-a-uuid"}),
        ("upcoming_occasions", {"days": 0}),
        ("upcoming_occasions", {"days": 367}),
        ("gift_history", {}),
        ("gift_history", {"person_id": "not-a-uuid"}),
    ],
)
def test_invalid_arguments_are_tool_errors(mcp, tool, arguments):
    result = mcp.call_tool(tool, arguments)

    assert result["isError"] is True


def test_result_text_mirrors_the_structured_content(mcp, agent_user):
    grant(PersonFactory(first_name="Alice"), agent_user)

    result = mcp.call_tool("search_people")

    assert '"Alice' in result["content"][0]["text"]
    assert result["structuredContent"]["items"][0]["name"].startswith("Alice")


# --- search_people ---


@pytest.mark.parametrize("level", list(LEVELS))
def test_people_shared_at_any_level_are_found(mcp, agent_user, level):
    person = PersonFactory(first_name="Alice", family_name="Martin")
    grant(person, agent_user, LEVELS[level])

    items = mcp.call_tool("search_people")["structuredContent"]["items"]

    assert [item["person_id"] for item in items] == [str(person.person_id)]
    assert items[0]["name"] == "Alice Martin"


def test_people_not_shared_are_never_returned(mcp):
    PersonFactory(first_name="Stranger")

    content = mcp.call_tool("search_people", {"query": "Stranger"})["structuredContent"]

    assert content["items"] == []
    assert content["total"] == 0


def test_query_matches_first_or_family_name(mcp, agent_user):
    for first, family in (("Alice", "Martin"), ("Bob", "Alison"), ("Carol", "Dupont")):
        grant(PersonFactory(first_name=first, family_name=family), agent_user)

    items = mcp.call_tool("search_people", {"query": "ali"})["structuredContent"]["items"]

    assert sorted(item["name"] for item in items) == ["Alice Martin", "Bob Alison"]


def test_people_are_paginated(mcp, agent_user):
    for first in ("Ann", "Ben", "Cid"):
        grant(PersonFactory(first_name=first, family_name="X"), agent_user)

    first_page = mcp.call_tool("search_people", {"limit": 2})["structuredContent"]
    second_page = mcp.call_tool("search_people", {"limit": 2, "offset": 2})["structuredContent"]

    assert [item["name"] for item in first_page["items"]] == ["Ann X", "Ben X"]
    assert first_page["total"] == 3
    assert first_page["next_offset"] == 2
    assert [item["name"] for item in second_page["items"]] == ["Cid X"]
    assert second_page["next_offset"] is None


def test_person_birthday_is_returned(mcp, agent_user):
    grant(PersonFactory(birthday_day=14, birthday_month=7, birthday_year=None), agent_user)

    item = mcp.call_tool("search_people")["structuredContent"]["items"][0]

    assert item["birthday"] == {"day": 14, "month": 7, "year": None}
    assert item["next_birthday"].endswith("-07-14")


def test_notes_are_left_out_unless_asked_for(mcp, agent_user):
    grant(PersonFactory(notes=NOTE), agent_user)

    default = mcp.call_tool("search_people")
    asked = mcp.call_tool("search_people", {"include_notes": True})

    assert NOTE not in str(default)
    assert asked["structuredContent"]["items"][0]["notes"] == NOTE


def test_only_groups_and_interests_the_user_can_see_are_listed(mcp, agent_user):
    shared_group, private_group = PersonGroupFactory(name="Family"), PersonGroupFactory(name="Hid")
    person = PersonFactory(groups=[shared_group, private_group])
    grant(person, agent_user)
    grant(shared_group, agent_user)

    item = mcp.call_tool("search_people")["structuredContent"]["items"][0]

    assert item["groups"] == ["Family"]
    assert "Hid" not in str(item)


# --- list_gift_plans ---


@pytest.mark.parametrize("level", list(LEVELS))
def test_plans_shared_at_any_level_are_listed(mcp, agent_user, level):
    plan = plan_for(agent_user, LEVELS[level])

    assert plan_ids(mcp.call_tool("list_gift_plans")) == [str(plan.relation_id)]


def test_plans_not_shared_are_never_listed(mcp, agent_user):
    RelationFactory()

    content = mcp.call_tool("list_gift_plans")["structuredContent"]

    assert content["items"] == []
    assert content["total"] == 0


def test_plan_fields(mcp, agent_user):
    person = PersonFactory(first_name="Alice", family_name="Martin")
    plan = plan_for(
        agent_user,
        person=person,
        gift=GiftFactory(name="Scarf"),
        event=EventFactory(name="Winter party"),
        due_date=date(2030, 12, 1),
        price="25.50",
    )

    item = mcp.call_tool("list_gift_plans")["structuredContent"]["items"][0]

    assert item["plan_id"] == str(plan.relation_id)
    assert item["gift"] == "Scarf"
    assert item["recipient"] == {
        "type": "person",
        "id": str(person.person_id),
        "name": "Alice Martin",
    }
    assert item["event"] == {"id": str(plan.event.event_id), "name": "Winter party"}
    assert item["status"] == "idea"
    assert item["due_date"] == "2030-12-01"
    assert item["price"] == "25.50"
    assert item["claimed"] is False


def test_claims_say_who_only_when_it_is_the_user(mcp, agent_user):
    other = UserFactory()
    now = timezone.now()
    mine = plan_for(agent_user, claimed_by=agent_user, claimed_at=now, due_date=in_days(1))
    theirs = plan_for(agent_user, claimed_by=other, claimed_at=now, due_date=in_days(2))

    items = mcp.call_tool("list_gift_plans")["structuredContent"]["items"]

    by_id = {item["plan_id"]: item for item in items}
    assert by_id[str(mine.relation_id)]["claimed"] is True
    assert by_id[str(mine.relation_id)]["claimed_by_me"] is True
    assert by_id[str(theirs.relation_id)]["claimed"] is True
    assert by_id[str(theirs.relation_id)]["claimed_by_me"] is False
    assert other.username not in str(items)


def test_unclaimed_only(mcp, agent_user):
    plan_for(agent_user, claimed_by=UserFactory(), claimed_at=timezone.now())
    free = plan_for(agent_user)

    result = mcp.call_tool("list_gift_plans", {"unclaimed_only": True})

    assert plan_ids(result) == [str(free.relation_id)]


def test_finished_plans_are_left_out_by_default(mcp, agent_user):
    given = plan_for(agent_user, status=RelationStatusFactory(status="Given"))
    open_plan = plan_for(agent_user)

    default = mcp.call_tool("list_gift_plans")
    everything = mcp.call_tool("list_gift_plans", {"include_finished": True})

    assert plan_ids(default) == [str(open_plan.relation_id)]
    assert set(plan_ids(everything)) == {str(open_plan.relation_id), str(given.relation_id)}


def test_status_filter(mcp, agent_user):
    purchased = plan_for(agent_user, status=RelationStatusFactory(status="Purchased"))
    plan_for(agent_user)

    result = mcp.call_tool("list_gift_plans", {"status": "purchased"})

    assert plan_ids(result) == [str(purchased.relation_id)]


def test_person_filter(mcp, agent_user):
    alice = PersonFactory()
    for_alice = plan_for(agent_user, person=alice)
    plan_for(agent_user)

    result = mcp.call_tool("list_gift_plans", {"person_id": str(alice.person_id)})

    assert plan_ids(result) == [str(for_alice.relation_id)]


def test_plans_are_ordered_by_due_date_then_paginated(mcp, agent_user):
    late = plan_for(agent_user, due_date=in_days(20))
    soon = plan_for(agent_user, due_date=in_days(2))
    undated = plan_for(agent_user, due_date=None)

    first = mcp.call_tool("list_gift_plans", {"limit": 2})["structuredContent"]
    rest = mcp.call_tool("list_gift_plans", {"limit": 2, "offset": 2})["structuredContent"]

    assert [item["plan_id"] for item in first["items"]] == [
        str(soon.relation_id),
        str(late.relation_id),
    ]
    assert first["next_offset"] == 2
    assert [item["plan_id"] for item in rest["items"]] == [str(undated.relation_id)]


def test_plan_comments_are_left_out_unless_asked_for(mcp, agent_user):
    plan_for(agent_user, comment=COMMENT)

    default = mcp.call_tool("list_gift_plans")
    asked = mcp.call_tool("list_gift_plans", {"include_comments": True})

    assert COMMENT not in str(default)
    assert asked["structuredContent"]["items"][0]["comment"] == COMMENT


# --- Surprise plans ---


@pytest.fixture(params=["person", "group"])
def surprise(request, agent_user):
    """A surprise plan for the agent's own user, who can also see it as a viewer."""
    me = PersonFactory(account=agent_user, **birthday_in(5))
    grant(me, agent_user)
    if request.param == "group":
        group = PersonGroupFactory()
        me.groups.add(group)
        recipient = {"group": group, "person": None}
    else:
        recipient = {"person": me}
    return plan_for(
        agent_user,
        is_surprise=True,
        comment=COMMENT,
        due_date=in_days(5),
        status=RelationStatusFactory(status="Given"),
        **recipient,
    )


def test_surprise_plans_for_the_user_are_never_listed(mcp, surprise):
    content = mcp.call_tool("list_gift_plans", {"include_finished": True})["structuredContent"]

    assert content["items"] == []
    assert content["total"] == 0


def test_surprise_plans_stay_out_of_the_gift_history(mcp, surprise, agent_user):
    me = agent_user.linked_persons.get()

    result = mcp.call_tool("gift_history", {"person_id": str(me.person_id)})

    assert result["structuredContent"]["years"] == []
    assert COMMENT not in str(result)


def test_a_surprise_plan_does_not_count_as_planned_for_the_user(mcp, surprise):
    birthdays = mcp.call_tool("upcoming_occasions")["structuredContent"]["birthdays"]

    assert [item["has_plan"] for item in birthdays] == [False]


def test_collaborator_still_sees_the_surprise_plan(client, mcp_enabled, surprise):
    from gift_manager.mcp import tokens
    from gift_manager.tests.mcp.conftest import McpClient

    collaborator = UserFactory()
    grant(surprise, collaborator, PermissionLevel.EDITOR)
    _, raw = tokens.create_token(collaborator, name="Collaborator agent")

    result = McpClient(client, raw).call_tool("list_gift_plans", {"include_finished": True})

    assert plan_ids(result) == [str(surprise.relation_id)]


# --- upcoming_occasions ---


def test_upcoming_birthdays_tell_whether_a_plan_covers_them(mcp, agent_user):
    planned = PersonFactory(first_name="Planned", **birthday_in(3))
    unplanned = PersonFactory(first_name="Unplanned", **birthday_in(6))
    later = PersonFactory(first_name="Later", **birthday_in(60))
    for person in (planned, unplanned, later):
        grant(person, agent_user)
    plan_for(agent_user, person=planned, due_date=planned.next_birthday())

    birthdays = mcp.call_tool("upcoming_occasions")["structuredContent"]["birthdays"]

    assert [(item["name"].split()[0], item["has_plan"]) for item in birthdays] == [
        ("Planned", True),
        ("Unplanned", False),
    ]
    assert birthdays[0]["days_until"] == 3
    assert birthdays[0]["person_id"] == str(planned.person_id)


def test_window_is_configurable(mcp, agent_user):
    grant(PersonFactory(first_name="Later", **birthday_in(60)), agent_user)

    birthdays = mcp.call_tool("upcoming_occasions", {"days": 90})["structuredContent"]["birthdays"]

    assert [item["days_until"] for item in birthdays] == [60]


def test_only_unplanned_occasions(mcp, agent_user):
    planned = PersonFactory(first_name="Planned", **birthday_in(3))
    unplanned = PersonFactory(first_name="Unplanned", **birthday_in(6))
    for person in (planned, unplanned):
        grant(person, agent_user)
    plan_for(agent_user, person=planned, due_date=planned.next_birthday())

    content = mcp.call_tool("upcoming_occasions", {"only_unplanned": True})["structuredContent"]

    assert [item["person_id"] for item in content["birthdays"]] == [str(unplanned.person_id)]


def test_events_without_a_plan_are_listed(mcp, agent_user):
    event = EventFactory(name="Anniversary", date=in_days(10), recurrence="yearly")
    grant(event, agent_user)
    hidden = EventFactory(name="Not shared", date=in_days(10), recurrence="yearly")

    events = mcp.call_tool("upcoming_occasions")["structuredContent"]["events_without_plan"]

    assert [item["event_id"] for item in events] == [str(event.event_id)]
    assert events[0]["date"] == in_days(10).isoformat()
    assert str(hidden.event_id) not in str(events)


def test_birthdays_of_people_not_shared_are_never_listed(mcp):
    PersonFactory(first_name="Stranger", **birthday_in(3))

    assert mcp.call_tool("upcoming_occasions")["structuredContent"]["birthdays"] == []


# --- gift_history ---


def test_gift_history_lists_given_plans_by_year(mcp, agent_user):
    person = PersonFactory()
    grant(person, agent_user)
    given = RelationStatusFactory(status="Given")
    old = plan_for(
        agent_user,
        person=person,
        status=given,
        event=None,
        due_date=date(2023, 12, 24),
        gift=GiftFactory(name="Book"),
    )
    recent = plan_for(
        agent_user,
        person=person,
        status=given,
        event=None,
        due_date=date(2025, 6, 1),
        gift=GiftFactory(name="Watch"),
        reaction_rating=5,
        reaction_note=REACTION,
    )
    plan_for(agent_user, person=person)  # not given: not part of the history

    years = mcp.call_tool("gift_history", {"person_id": str(person.person_id)})[
        "structuredContent"
    ]["years"]

    assert [year["year"] for year in years] == [2025, 2023]
    assert years[0]["gifts"][0]["plan_id"] == str(recent.relation_id)
    assert years[0]["gifts"][0]["gift"] == "Watch"
    assert years[0]["gifts"][0]["reaction_rating"] == 5
    assert years[1]["gifts"][0]["plan_id"] == str(old.relation_id)
    assert REACTION not in str(years)


def test_gift_history_reaction_notes_are_opt_in(mcp, agent_user):
    person = PersonFactory()
    grant(person, agent_user)
    plan_for(
        agent_user,
        person=person,
        status=RelationStatusFactory(status="Given"),
        reaction_note=REACTION,
    )

    result = mcp.call_tool(
        "gift_history", {"person_id": str(person.person_id), "include_notes": True}
    )

    assert result["structuredContent"]["years"][0]["gifts"][0]["reaction_note"] == REACTION


def test_gift_history_of_a_person_not_shared_is_refused(mcp):
    stranger = PersonFactory()
    RelationFactory(person=stranger, status=RelationStatusFactory(status="Given"))

    result = mcp.call_tool("gift_history", {"person_id": str(stranger.person_id)})

    assert result["isError"] is True
    assert "structuredContent" not in result


def test_gift_history_skips_plans_not_shared(mcp, agent_user):
    person = PersonFactory()
    grant(person, agent_user)
    RelationFactory(person=person, status=RelationStatusFactory(status="Given"))

    result = mcp.call_tool("gift_history", {"person_id": str(person.person_id)})

    assert result["structuredContent"]["years"] == []
