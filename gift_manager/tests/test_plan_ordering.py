"""Tests for the date gift plans are listed by, newest first, and the lists that use it."""

from datetime import date
from datetime import datetime
from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from gift_manager.expected_recipients.status import build_event_recipient_status
from gift_manager.expected_recipients.status import event_plans
from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.permissions import create_or_update_permission
from gift_manager.plan_ordering import by_plan_date
from gift_manager.plan_ordering import by_status_then_plan_date
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GroupRelationFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

TODAY = timezone.localdate()


def _changed_on(relation: Relation, day: date | None) -> Relation:
    """Set the day the plan's status last changed (``status_changed_at`` is not editable)."""
    changed_at = (
        datetime(day.year, day.month, day.day, 12, tzinfo=timezone.get_current_timezone())
        if day
        else None
    )
    Relation.objects.filter(pk=relation.pk).update(status_changed_at=changed_at)
    relation.refresh_from_db()
    return relation


def _plan(user, *, name, status="Planned", due=None, changed=None, **kwargs) -> Relation:
    kwargs.setdefault("event", None)
    relation = RelationFactory(
        gift=GiftFactory(name=name), status=RelationStatus[status.upper()], gift_date=due, **kwargs
    )
    create_or_update_permission(user, relation, permission_level=PermissionLevel.OWNER)
    if changed is not None or status in ("Given", "Abandoned"):
        _changed_on(relation, changed)
    return relation


def _names(relations) -> list[str]:
    return [relation.gift.name for relation in relations]


@pytest.fixture
def user():
    return UserFactory()


@pytest.fixture
def client(user):
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def person(user):
    person = PersonFactory(first_name="Alice", family_name="Martin")
    create_or_update_permission(user, person, permission_level=PermissionLevel.OWNER)
    return person


@pytest.mark.django_db
class TestPlanDate:
    def test_plan_in_progress_uses_its_gift_date(self, user):
        relation = _plan(user, name="Lamp", due=date(2026, 5, 1), changed=date(2026, 1, 1))

        assert relation.plan_date == date(2026, 5, 1)

    @pytest.mark.parametrize("status", ["Given", "Abandoned"])
    def test_finished_plan_uses_the_day_its_status_changed(self, user, status):
        relation = _plan(
            user, name="Lamp", status=status, due=date(2026, 5, 1), changed=date(2026, 6, 2)
        )

        assert relation.plan_date == date(2026, 6, 2)

    @pytest.mark.parametrize("status", ["Given", "Abandoned"])
    def test_finished_plan_without_status_change_falls_back_to_gift_date(self, user, status):
        relation = _plan(user, name="Lamp", status=status, due=date(2026, 5, 1))

        assert relation.plan_date == date(2026, 5, 1)

    def test_plan_without_date(self, user):
        assert _plan(user, name="Lamp").plan_date is None


@pytest.mark.django_db
class TestSortKeys:
    def test_by_plan_date_lists_newest_first_and_undated_last(self, user):
        plans = [
            _plan(user, name="Undated"),
            _plan(user, name="Old", due=date(2025, 1, 1)),
            _plan(user, name="Given late", status="Given", changed=date(2026, 3, 1)),
            _plan(user, name="B same day", due=date(2026, 1, 1)),
            _plan(user, name="A same day", due=date(2026, 1, 1)),
        ]

        assert _names(by_plan_date(plans)) == [
            "Given late",
            "A same day",
            "B same day",
            "Old",
            "Undated",
        ]

    def test_by_status_then_plan_date_keeps_status_first(self, user):
        given = _plan(user, name="Given", status="Given", changed=date(2020, 1, 1))
        idea_old = _plan(user, name="Old idea", status="Idea", due=date(2024, 1, 1))
        idea_new = _plan(user, name="New idea", status="Idea", due=date(2026, 1, 1))

        ordered = by_status_then_plan_date([given, idea_old, idea_new])

        assert ordered == sorted(ordered, key=lambda relation: relation.status)
        assert _names(r for r in ordered if r.status == idea_old.status) == [
            "New idea",
            "Old idea",
        ]


@pytest.mark.django_db
class TestOrderByPlanDateInDatabase:
    def test_matches_the_python_order(self, user):
        event = EventFactory(date=date(2020, 12, 25))
        for index, (status, due, changed) in enumerate(
            [
                ("Idea", None, date(2026, 1, 1)),
                ("Planned", date(2027, 1, 1), date(2020, 1, 1)),
                ("Purchased", date(2026, 3, 1), date(2026, 9, 1)),
                ("Given", date(2025, 1, 1), date(2026, 6, 1)),
                ("Given", date(2024, 1, 1), None),
                ("Abandoned", date(2028, 1, 1), date(2025, 1, 1)),
                ("Abandoned", date(2026, 3, 1), None),
                ("Planned", date(2026, 3, 1), None),
                ("Planned", None, None),
            ]
        ):
            _plan(user, name=f"Gift {index}", status=status, due=due, changed=changed, event=event)
        plans = Relation.objects.accessible_by(user).with_related_objects()

        assert list(plans.order_by_plan_date()) == by_plan_date(plans)

    def test_given_plan_with_no_date_is_undated(self, user):
        """Without a status change or a gift day, only the Python order uses the event."""
        event = EventFactory(
            schedule_type=Event.ScheduleType.ONE_TIME, date=date(2025, 12, 25), recurrence=""
        )
        legacy = _plan(user, name="Legacy", status="Given", event=event)
        _plan(user, name="Dated", due=date(2024, 1, 1))
        plans = Relation.objects.accessible_by(user).with_related_objects()

        assert legacy.plan_date == date(2025, 12, 25)
        assert _names(by_plan_date(plans)) == ["Legacy", "Dated"]
        assert _names(plans.order_by_plan_date()) == ["Dated", "Legacy"]


@pytest.mark.django_db
class TestGiftHistory:
    def test_plans_of_a_year_are_listed_by_given_date_newest_first(self, client, user, person):
        event = EventFactory(date=date(2025, 12, 25))
        for name, given_on in (
            ("A early", date(2025, 2, 1)),
            ("Z late", date(2025, 11, 1)),
            ("M middle", date(2025, 6, 1)),
        ):
            _plan(user, name=name, status="Given", person=person, event=event, changed=given_on)

        response = client.get(
            reverse("gift_manager:person_gift_history", kwargs={"pk": person.person_id})
        )

        (year,) = response.context["history"]
        assert [entry.relation.gift.name for entry in year.entries] == [
            "Z late",
            "M middle",
            "A early",
        ]


@pytest.mark.django_db
class TestPersonDetail:
    def test_plans_by_status_then_newest_first(self, client, user, person):
        _plan(user, name="Old", person=person, due=date(2026, 1, 1))
        _plan(user, name="New", person=person, due=date(2027, 1, 1))
        _plan(user, name="Undated", person=person)
        _plan(
            user, name="Dropped early", status="Abandoned", person=person, changed=date(2025, 1, 1)
        )
        _plan(
            user, name="Dropped late", status="Abandoned", person=person, changed=date(2026, 1, 1)
        )

        response = client.get(
            reverse("gift_manager:person_detail", kwargs={"pk": person.person_id})
        )

        assert _names(response.context["relations"]) == ["New", "Old", "Undated"]
        assert _names(response.context["abandoned_relations"]) == [
            "Dropped late",
            "Dropped early",
        ]


@pytest.mark.django_db
class TestGroupDetail:
    def test_group_plans_and_nested_plans(self, client, user):
        group = PersonGroupFactory(name="Family")
        create_or_update_permission(user, group, permission_level=PermissionLevel.OWNER)
        member = PersonFactory(first_name="Bob", family_name="Zed")
        member.groups.add(group)
        create_or_update_permission(user, member, permission_level=PermissionLevel.OWNER)
        for name, due in (("Old", date(2026, 1, 1)), ("New", date(2027, 1, 1))):
            relation = GroupRelationFactory(
                group=group,
                gift=GiftFactory(name=name),
                status=RelationStatus.PLANNED,
                gift_date=due,
            )
            create_or_update_permission(user, relation, permission_level=PermissionLevel.OWNER)
        _plan(user, name="Member old", person=member, due=date(2026, 2, 1))
        _plan(user, name="Member new", person=member, due=date(2027, 2, 1))

        response = client.get(
            reverse("gift_manager:person_group_detail", kwargs={"pk": group.group_id})
        )

        assert _names(response.context["relations"]) == ["New", "Old"]
        assert response.context["gift_count"] == 2
        # Status, then recipient ("Bob Zed" before "Family"), then newest first
        assert _names(response.context["nested_gifts"]) == [
            "Member new",
            "Member old",
            "New",
            "Old",
        ]
        assert response.context["nested_gift_count"] == 4


@pytest.mark.django_db
class TestGiftDetail:
    def test_plans_by_status_then_newest_first_then_recipient(self, client, user, person):
        gift = GiftFactory(name="Lamp")
        create_or_update_permission(user, gift, permission_level=PermissionLevel.OWNER)
        other = PersonFactory(first_name="Zoe", family_name="Adams")
        olds = []
        for recipient, due in ((other, date(2026, 1, 1)), (person, date(2026, 1, 1))):
            relation = RelationFactory(
                gift=gift,
                person=recipient,
                status=RelationStatus.PLANNED,
                gift_date=due,
                event=None,
            )
            create_or_update_permission(user, relation, permission_level=PermissionLevel.OWNER)
            olds.append(relation)
        newest = RelationFactory(
            gift=gift,
            person=other,
            status=RelationStatus.PLANNED,
            gift_date=date(2027, 1, 1),
            event=None,
        )
        create_or_update_permission(user, newest, permission_level=PermissionLevel.OWNER)

        response = client.get(reverse("gift_manager:gift_detail", kwargs={"pk": gift.gift_id}))

        assert [r.pk for r in response.context["relations"]] == [
            newest.pk,
            olds[1].pk,  # Alice Martin
            olds[0].pk,  # Zoe Adams
        ]


@pytest.mark.django_db
class TestStatusDetail:
    def test_given_plans_newest_given_first(self, client, user, person):
        given = RelationStatus.GIVEN
        _plan(
            user,
            name="Early",
            status="Given",
            person=person,
            due=date(2027, 1, 1),
            changed=date(2025, 1, 1),
        )
        _plan(
            user,
            name="Late",
            status="Given",
            person=person,
            due=date(2024, 1, 1),
            changed=date(2026, 1, 1),
        )

        response = client.get(reverse("gift_manager:relation_status_detail", kwargs={"pk": given}))

        assert _names(response.context["relations"]) == ["Late", "Early"]


@pytest.mark.django_db
class TestEventPlans:
    def test_event_plans_by_status_then_newest_first(self, user, person):
        event = EventFactory(date=date(2020, 12, 25))
        create_or_update_permission(user, event, permission_level=PermissionLevel.OWNER)
        _plan(user, name="Old", person=person, event=event, due=date(2025, 12, 20))
        _plan(user, name="New", person=person, event=event, due=date(2026, 12, 20))
        _plan(user, name="Idea", status="Idea", person=person, event=event, due=date(2024, 1, 1))

        plans = event_plans(user, event)

        assert plans == by_status_then_plan_date(plans)
        planned = [p for p in plans if p.status == RelationStatus.PLANNED]
        assert _names(planned) == ["New", "Old"]

    def test_other_plans_newest_first(self, user, person):
        event = EventFactory(schedule_type=Event.ScheduleType.UNSCHEDULED, date=None, recurrence="")
        create_or_update_permission(user, event, permission_level=PermissionLevel.OWNER)
        for name, changed in (("Early", date(2025, 1, 1)), ("Late", date(2026, 1, 1))):
            _plan(user, name=name, status="Abandoned", person=person, event=event, changed=changed)

        status = build_event_recipient_status(user, event, TODAY)

        assert _names(status.other_plans) == ["Late", "Early"]


@pytest.mark.django_db
class TestAdvancedList:
    def test_rows_by_status_recipient_then_newest_first(self, client, user, person):
        other = PersonFactory(first_name="Zoe", family_name="Adams")
        create_or_update_permission(user, other, permission_level=PermissionLevel.OWNER)
        _plan(user, name="Zoe gift", person=other, due=date(2028, 1, 1))
        _plan(user, name="Old", person=person, due=date(2026, 1, 1))
        _plan(user, name="New", person=person, due=date(2027, 1, 1))

        response = client.get(reverse("gift_manager:relation_advanced_list"))

        names = [row[1]["name"] for row in response.context["grid_data"]]
        assert names == ["New", "Old", "Zoe gift"]


@pytest.mark.django_db
class TestRepeatHint:
    def test_repeats_newest_first(self, client, user, person):
        gift = GiftFactory(name="Lamp")
        create_or_update_permission(user, gift, permission_level=PermissionLevel.OWNER)
        plans = {}
        for label, status, changed in (
            ("early", "Given", date(2024, 1, 1)),
            ("late", "Given", date(2026, 1, 1)),
        ):
            relation = RelationFactory(
                gift=gift,
                person=person,
                status=RelationStatus[status.upper()],
                gift_date=None,
                event=None,
            )
            create_or_update_permission(user, relation, permission_level=PermissionLevel.OWNER)
            plans[label] = _changed_on(relation, changed)

        response = client.get(
            reverse("gift_manager:repeat_gift_hint"),
            {"recipient": f"person:{person.person_id}", "gift": gift.pk},
        )

        assert [r.pk for r in response.context["repeats"]] == [
            plans["late"].pk,
            plans["early"].pk,
        ]


@pytest.mark.django_db
class TestGlobalSearch:
    def test_gift_plans_newest_first(self, client, user, person):
        _plan(user, name="Lamp old", person=person, due=TODAY - timedelta(days=400))
        _plan(user, name="Lamp new", person=person, due=TODAY + timedelta(days=30))
        _plan(user, name="Lamp given", status="Given", person=person, changed=TODAY)

        response = client.get(reverse("gift_manager:global_search"), {"q": "Lamp"})

        titles = [
            result["title"]
            for result in response.json()["results"]
            if result["type"] == "gift_plan"
        ]
        assert titles == ["Lamp new", "Lamp given", "Lamp old"]
