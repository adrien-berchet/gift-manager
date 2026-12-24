"""Tests for the recipient gift history and the repeat-gift hint."""

from datetime import date
from datetime import datetime

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.models import RelationStatus
from gift_manager.permissions import create_or_update_permission
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GroupRelationFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory


def _status(name: str) -> RelationStatus:
    return RelationStatus.objects.get_or_create(status_en=name, defaults={"status": name})[0]


@pytest.fixture
def user():
    return UserFactory()


@pytest.fixture
def client(user):
    client = Client()
    client.force_login(user)
    return client


def _share(user, obj, level=PermissionLevel.VIEWER):
    create_or_update_permission(user, obj, permission_level=level)


def _plan(user, person, status="Given", event_year=2023, given_on=None, **kwargs):
    if "event" not in kwargs:
        kwargs["event"] = EventFactory(date=date(event_year, 12, 25)) if event_year else None
    relation = RelationFactory(person=person, status=_status(status), **kwargs)
    if given_on is not None:
        # ``status_changed_at`` is not editable: it records the day the plan was given
        changed_at = datetime(
            given_on.year, given_on.month, given_on.day, 12, tzinfo=timezone.get_current_timezone()
        )
        Relation.objects.filter(pk=relation.pk).update(status_changed_at=changed_at)
        relation.refresh_from_db()
    _share(user, relation)
    return relation


def _history_url(person):
    return reverse("gift_manager:person_gift_history", kwargs={"pk": person.person_id})


@pytest.mark.django_db
class TestPersonGiftHistory:
    @pytest.fixture(autouse=True)
    def person(self, user):
        self.person = PersonFactory()
        _share(user, self.person)

    def test_groups_by_year_newest_first(self, client, user):
        _plan(user, self.person, given_on=date(2021, 3, 1), gift=GiftFactory(name="Old gift"))
        _plan(user, self.person, given_on=date(2024, 3, 1), gift=GiftFactory(name="New gift"))

        response = client.get(_history_url(self.person))

        assert response.status_code == 200
        years = [group.year for group in response.context["history"]]
        assert years == [2024, 2021]
        content = response.content.decode()
        assert content.index("New gift") < content.index("Old gift")

    def test_year_is_the_year_the_gift_was_given(self, client, user):
        """A repeating event keeps its first date: it does not set the year of the plans."""
        recurring = EventFactory(date=date(2019, 12, 25), recurrence="yearly")
        _plan(
            user,
            self.person,
            event=recurring,
            due_date=date(2025, 12, 25),
            given_on=date(2026, 1, 3),
            gift=GiftFactory(name="Late gift"),
        )

        response = client.get(_history_url(self.person))

        assert [group.year for group in response.context["history"]] == [2026]

    def test_year_falls_back_to_due_date_when_given_day_is_unknown(self, client, user):
        relation = _plan(user, self.person, due_date=date(2022, 6, 1), gift=GiftFactory())
        Relation.objects.filter(pk=relation.pk).update(status_changed_at=None)

        response = client.get(_history_url(self.person))

        assert [group.year for group in response.context["history"]] == [2022]

    @pytest.mark.parametrize("status", ["Idea", "Planned", "Purchased", "Abandoned"])
    def test_only_given_plans_are_history(self, client, user, status):
        _plan(user, self.person, status=status, gift=GiftFactory(name="Not given"))
        _plan(user, self.person, status="Given", gift=GiftFactory(name="Was given"))

        content = client.get(_history_url(self.person)).content.decode()

        assert "Was given" in content
        assert "Not given" not in content

    def test_other_users_plans_are_hidden(self, client, user):
        RelationFactory(
            person=self.person, status=_status("Given"), gift=GiftFactory(name="Secret gift")
        )

        response = client.get(_history_url(self.person))

        assert "Secret gift" not in response.content.decode()

    def test_person_without_access_is_not_found(self, client):
        stranger = PersonFactory()

        assert client.get(_history_url(stranger)).status_code == 404

    def test_anonymous_is_redirected(self):
        assert Client().get(_history_url(self.person)).status_code == 302

    def test_plan_comment_is_shown(self, client, user):
        _plan(user, self.person, gift=GiftFactory(name="Generic"), comment="Blue size 42")

        content = client.get(_history_url(self.person)).content.decode()

        assert "Blue size 42" in content

    def test_rating_note_and_awaiting_reaction(self, client, user):
        _plan(
            user,
            self.person,
            gift=GiftFactory(name="Rated"),
            reaction_rating=4,
            reaction_note="Loved it",
        )
        _plan(user, self.person, gift=GiftFactory(name="Unrated"))

        content = client.get(_history_url(self.person)).content.decode()

        assert "Loved it" in content
        assert content.count("Awaiting reaction") == 1

    def test_unrated_plan_shows_inline_rating_for_editor(self, client, user):
        relation = _plan(user, self.person, gift=GiftFactory(name="Unrated"))
        _share(user, relation, level=PermissionLevel.EDITOR)

        content = client.get(_history_url(self.person)).content.decode()

        assert "data-rating-inline" in content
        assert (
            reverse("gift_manager:relation_reaction", kwargs={"pk": relation.relation_id})
            in content
        )
        assert "Awaiting reaction" not in content

    def test_unrated_plan_shows_awaiting_reaction_for_viewer(self, client, user):
        relation = _plan(user, self.person, gift=GiftFactory(name="Unrated"))
        _share(user, relation, level=PermissionLevel.VIEWER)

        content = client.get(_history_url(self.person)).content.decode()

        assert "data-rating-inline" not in content
        assert "Awaiting reaction" in content

    def test_unrated_plan_shows_inline_rating_for_owner(self, client, user):
        relation = _plan(user, self.person, gift=GiftFactory(name="Unrated"))
        _share(user, relation, level=PermissionLevel.OWNER)

        content = client.get(_history_url(self.person)).content.decode()

        assert "data-rating-inline" in content
        assert "Awaiting reaction" not in content

    def test_unrated_plan_shows_inline_rating_for_superuser(self, client, user):
        user.is_superuser = True
        user.save()
        _plan(user, self.person, gift=GiftFactory(name="Unrated"))

        content = client.get(_history_url(self.person)).content.decode()

        assert "data-rating-inline" in content
        assert "Awaiting reaction" not in content

    def test_rated_plan_never_shows_inline_rating(self, client, user):
        relation = _plan(user, self.person, gift=GiftFactory(name="Rated"), reaction_rating=5)
        _share(user, relation, level=PermissionLevel.OWNER)

        content = client.get(_history_url(self.person)).content.decode()

        assert "data-rating-inline" not in content
        assert "rating-stars" in content

    def test_group_plans_show_group_only_when_visible(self, client, user):
        visible_group = PersonGroupFactory(name="Visible family")
        hidden_group = PersonGroupFactory(name="Hidden club")
        self.person.groups.add(visible_group, hidden_group)
        _share(user, visible_group)
        for group, gift_name in ((visible_group, "Family gift"), (hidden_group, "Club gift")):
            relation = GroupRelationFactory(
                group=group, status=_status("Given"), gift=GiftFactory(name=gift_name)
            )
            _share(user, relation)

        content = client.get(_history_url(self.person)).content.decode()

        assert "Family gift" in content
        assert "Visible family" in content
        assert "Club gift" in content
        assert "Hidden club" not in content

    def test_viewed_person_is_not_badged(self, client, user):
        _plan(user, self.person, gift=GiftFactory(name="Direct gift"))

        response = client.get(_history_url(self.person))

        assert "Direct gift" in response.content.decode()
        assert "recipient-type-badge--person" not in response.content.decode()

    def test_query_count_is_bounded(self, client, user):
        def count_queries():
            with CaptureQueriesContext(connection) as queries:
                assert client.get(_history_url(self.person)).status_code == 200
            return len(queries)

        _plan(user, self.person, gift=GiftFactory())
        baseline = count_queries()
        for year in range(2015, 2025):
            given_on = date(year, 12, 25)
            _plan(user, self.person, given_on=given_on, gift=GiftFactory(), reaction_rating=3)
            _plan(user, self.person, given_on=given_on, gift=GiftFactory())

        assert count_queries() == baseline


@pytest.mark.django_db
class TestGroupGiftHistory:
    def test_group_unrated_plan_shows_inline_rating_for_editor(self, client, user):
        group = PersonGroupFactory()
        _share(user, group)
        relation = GroupRelationFactory(
            group=group, status=_status("Given"), gift=GiftFactory(name="Group Unrated")
        )
        _share(user, relation, level=PermissionLevel.EDITOR)

        response = client.get(
            reverse("gift_manager:person_group_gift_history", kwargs={"pk": group.group_id})
        )

        assert response.status_code == 200
        content = response.content.decode()
        assert "data-rating-inline" in content
        assert "Awaiting reaction" not in content

    def test_lists_plans_targeted_at_the_group(self, client, user):
        group = PersonGroupFactory()
        _share(user, group)
        relation = GroupRelationFactory(
            group=group, status=_status("Given"), gift=GiftFactory(name="Team gift")
        )
        _share(user, relation)

        response = client.get(
            reverse("gift_manager:person_group_gift_history", kwargs={"pk": group.group_id})
        )

        assert response.status_code == 200
        assert "Team gift" in response.content.decode()

    def test_lists_given_plans_of_its_members(self, client, user):
        group = PersonGroupFactory()
        _share(user, group)
        member = PersonFactory(first_name="Ada", family_name="Member")
        member.groups.add(group)
        _share(user, member)
        _plan(user, member, gift=GiftFactory(name="Member gift"))

        response = client.get(
            reverse("gift_manager:person_group_gift_history", kwargs={"pk": group.group_id})
        )

        content = response.content.decode()
        assert response.status_code == 200
        assert "Member gift" in content
        assert "recipient-type-badge--person" in content
        assert "Ada Member" in content

    def test_lists_given_plans_of_members_of_child_groups(self, client, user):
        group = PersonGroupFactory()
        child = PersonGroupFactory()
        child.parent_groups.add(group)
        _share(user, group)
        member = PersonFactory()
        member.groups.add(child)
        _share(user, member)
        _plan(user, member, gift=GiftFactory(name="Nested gift"))

        response = client.get(
            reverse("gift_manager:person_group_gift_history", kwargs={"pk": group.group_id})
        )

        assert "Nested gift" in response.content.decode()

    def test_viewed_group_is_not_badged(self, client, user):
        group = PersonGroupFactory(name="Viewed team")
        _share(user, group)
        relation = GroupRelationFactory(
            group=group, status=_status("Given"), gift=GiftFactory(name="Team gift")
        )
        _share(user, relation)

        response = client.get(
            reverse("gift_manager:person_group_gift_history", kwargs={"pk": group.group_id})
        )

        content = response.content.decode()
        assert "Team gift" in content
        assert "recipient-type-badge--group" not in content

    def test_member_of_nested_groups_plan_is_listed_once(self, client, user):
        group = PersonGroupFactory()
        child = PersonGroupFactory()
        child.parent_groups.add(group)
        _share(user, group)
        member = PersonFactory()
        member.groups.add(group, child)
        _share(user, member)
        _plan(user, member, gift=GiftFactory(name="Shared member gift"))

        response = client.get(
            reverse("gift_manager:person_group_gift_history", kwargs={"pk": group.group_id})
        )

        entries = [entry for year in response.context["history"] for entry in year.entries]
        assert [entry.relation.gift.name for entry in entries] == ["Shared member gift"]

    def test_group_without_access_is_not_found(self, client):
        group = PersonGroupFactory()

        response = client.get(
            reverse("gift_manager:person_group_gift_history", kwargs={"pk": group.group_id})
        )

        assert response.status_code == 404


@pytest.mark.django_db
class TestDetailPagesLoadHistory:
    def test_person_detail_points_to_history(self, client, user):
        person = PersonFactory()
        _share(user, person)

        content = client.get(
            reverse("gift_manager:person_detail", kwargs={"pk": person.person_id})
        ).content.decode()

        assert _history_url(person) in content


@pytest.mark.django_db
class TestRepeatGiftHint:
    @pytest.fixture(autouse=True)
    def setup(self, user):
        self.person = PersonFactory()
        _share(user, self.person)
        self.gift = GiftFactory(name="Kayak")
        _share(user, self.gift)

    def hint(self, client, recipient, gift, **extra):
        return client.get(
            reverse("gift_manager:repeat_gift_hint"),
            {"recipient": recipient, "gift": gift.pk, **extra},
        ).content.decode()

    def test_warns_for_same_recipient_and_gift(self, client, user):
        _plan(user, self.person, status="Planned", gift=self.gift)

        content = self.hint(client, f"person:{self.person.person_id}", self.gift)

        assert "data-repeat-gift-hint" in content

    def test_no_warning_for_other_recipient(self, client, user):
        other = PersonFactory()
        _share(user, other)
        _plan(user, self.person, status="Planned", gift=self.gift)

        assert "data-repeat-gift-hint" not in self.hint(
            client, f"person:{other.person_id}", self.gift
        )

    def test_abandoned_plans_do_not_count(self, client, user):
        _plan(user, self.person, status="Abandoned", gift=self.gift)

        content = self.hint(client, f"person:{self.person.person_id}", self.gift)

        assert "data-repeat-gift-hint" not in content

    def test_edited_plan_is_not_a_repeat_of_itself(self, client, user):
        relation = _plan(user, self.person, status="Planned", gift=self.gift)

        content = self.hint(
            client, f"person:{self.person.person_id}", self.gift, relation=relation.relation_id
        )

        assert "data-repeat-gift-hint" not in content

    def test_invalid_input_renders_nothing(self, client):
        response = client.get(
            reverse("gift_manager:repeat_gift_hint"), {"recipient": "bogus", "gift": "x"}
        )

        assert response.status_code == 200
        assert response.content.decode().strip() == ""

    def test_inaccessible_recipient_gets_no_hint(self, client, user):
        stranger = PersonFactory()
        RelationFactory(person=stranger, gift=self.gift, status=_status("Planned"))

        assert "data-repeat-gift-hint" not in self.hint(
            client, f"person:{stranger.person_id}", self.gift
        )

    def test_plan_form_embeds_the_hint_endpoint(self, client):
        response = client.get(reverse("gift_manager:relation_create"))

        assert reverse("gift_manager:repeat_gift_hint") in response.content.decode()

    def test_group_recipient_gets_repeat_warning_but_no_suggestions(self, client, user):
        group = PersonGroupFactory()
        _share(user, group)
        relation = GroupRelationFactory(group=group, gift=self.gift, status=_status("Planned"))
        _share(user, relation)

        content = self.hint(client, f"group:{group.group_id}", self.gift)

        assert "data-repeat-gift-hint" in content
        assert "data-interest-suggestions" not in content


@pytest.mark.django_db
class TestGroupDetailSplitsPlans:
    def test_group_panel_shows_each_plan_once(self, client, user):
        group = PersonGroupFactory()
        _share(user, group)
        planned = GroupRelationFactory(
            group=group, status=_status("Planned"), gift=GiftFactory(name="In progress gift")
        )
        given = GroupRelationFactory(
            group=group, status=_status("Given"), gift=GiftFactory(name="Given gift")
        )
        abandoned = GroupRelationFactory(
            group=group, status=_status("Abandoned"), gift=GiftFactory(name="Dropped gift")
        )
        for relation in (planned, given, abandoned):
            _share(user, relation)

        response = client.get(
            reverse("gift_manager:person_group_detail", kwargs={"pk": group.group_id}),
            HTTP_HX_REQUEST="true",
        )

        assert [r.pk for r in response.context["in_progress_relations"]] == [planned.pk]
        assert [r.pk for r in response.context["abandoned_relations"]] == [abandoned.pk]
        html = response.content.decode()
        assert "In progress gift" in html
        assert "Dropped gift" in html
        assert "Given gift" not in html
        history_url = reverse(
            "gift_manager:person_group_gift_history", kwargs={"pk": group.group_id}
        )
        assert history_url in html
        history = client.get(history_url, HTTP_HX_REQUEST="true").content.decode()
        assert history.count("Given gift") == 1
