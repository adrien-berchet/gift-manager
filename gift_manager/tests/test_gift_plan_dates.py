"""The occasion and gift day fields of the gift plan forms."""

import html
from datetime import UTC
from datetime import date
from datetime import datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from gift_manager.forms import GiftRelationForm
from gift_manager.forms import PersonRelationForm
from gift_manager.forms import RelationForm
from gift_manager.guided_plan import GuidedOccasionForm
from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory

pytestmark = pytest.mark.django_db

CHRISTMAS_2025 = date(2025, 12, 25)
CHRISTMAS_2026 = date(2026, 12, 25)
CHRISTMAS_2027 = date(2027, 12, 25)
DAY = date(2026, 12, 28)


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    now = datetime(2026, 12, 13, 10, tzinfo=UTC)
    monkeypatch.setattr(timezone, "now", lambda: now)


@pytest.fixture
def christmas(user):
    return EventFactory(name="Christmas", date=date(2020, 12, 25), shared_with=[user])


@pytest.fixture
def wedding(user):
    return EventFactory(
        name="Wedding",
        schedule_type="one_time",
        recurrence=None,
        date=date(2027, 6, 5),
        shared_with=[user],
    )


@pytest.fixture
def person(user):
    return PersonFactory(birthday_day=3, birthday_month=4, shared_with=[user])


def _choices(form):
    return [value for value, _ in form.fields["occasion_date"].widget.choices]


class TestForm:
    def test_an_event_fills_in_both_dates(self, user, christmas):
        form = RelationForm(initial={"event": christmas.pk}, user=user)

        assert form["occasion_date"].value() == CHRISTMAS_2026
        assert form["gift_date"].value() == CHRISTMAS_2026
        assert form.fields["occasion_date"].widget.choices == [
            ("2025-12-25", "Christmas 2025 (December 25)"),
            ("2026-12-25", "Christmas 2026 (December 25)"),
            ("2027-12-25", "Christmas 2027 (December 25)"),
        ]

    def test_an_old_occasion_stays_offered(self, user, christmas, person):
        old = date(2022, 12, 25)
        plan = RelationFactory(event=christmas, person=person, occasion_date=old, gift_date=None)

        form = RelationForm(instance=plan, user=user)

        assert form["occasion_date"].value() == old
        assert _choices(form)[0] == old.isoformat()

    def test_nothing_to_choose_without_several_dates(self, user, wedding):
        for event in ("", wedding.pk):
            form = RelationForm(initial={"event": event}, user=user)
            assert form["occasion_date"].is_hidden

    @pytest.mark.parametrize("kind", ["recipient", "person", "gift"])
    def test_a_birthday_is_the_one_of_the_recipient(self, user, person, kind):
        initial = {"event": Event.objects.get_birthday_event().pk}
        recipient = {"recipient": f"person:{person.person_id}"}
        form = {
            "recipient": lambda: RelationForm(initial=initial | recipient, user=user),
            "person": lambda: PersonRelationForm(
                initial=initial, person_id=person.person_id, user=user
            ),
            "gift": lambda: GiftRelationForm(initial=initial | recipient, user=user),
        }[kind]()

        assert form["occasion_date"].value() == date(2027, 4, 3)
        assert form["gift_date"].value() == date(2027, 4, 3)


class TestSaving:
    def _post(self, client, person, gift, **values):
        response = client.post(
            reverse("gift_manager:relation_create"),
            {
                "recipient": f"person:{person.person_id}",
                "gift": gift.pk,
                "status": RelationStatus.IDEA,
                **values,
            },
        )
        assert response.status_code == 302, response.context["form"].errors
        plan = Relation.objects.get()
        return plan.occasion_date, plan.gift_date

    @pytest.fixture
    def gift(self, user):
        gift = GiftFactory(shared_with=[user])
        create_or_update_permission(user, gift, permission_level=PermissionLevel.OWNER)
        return gift

    def test_both_dates_are_saved(self, client, user, christmas, person, gift):
        client.force_login(user)

        assert self._post(
            client,
            person,
            gift,
            event=christmas.pk,
            occasion_date="2026-12-25",
            gift_date="2026-12-28",
        ) == (CHRISTMAS_2026, DAY)

    def test_dates_left_empty_without_javascript(self, client, user, christmas, person, gift):
        client.force_login(user)

        assert self._post(client, person, gift, event=christmas.pk) == (
            CHRISTMAS_2026,
            CHRISTMAS_2026,
        )

    def test_the_occasion_of_another_event_is_replaced(self, client, user, wedding, person, gift):
        client.force_login(user)

        assert self._post(client, person, gift, event=wedding.pk, occasion_date="2026-12-25") == (
            wedding.date,
            wedding.date,
        )


class TestDatesFragment:
    def _get(self, client, **values):
        response = client.get(reverse("gift_manager:gift_plan_dates"), values)
        assert response.status_code == 200
        return response.context["dates_form"], html.unescape(response.content.decode())

    @pytest.fixture(autouse=True)
    def _login(self, client, user):
        client.force_login(user)

    def test_choosing_an_event_fills_in_the_dates(self, client, christmas):
        form, content = self._get(client, event=christmas.pk, offered_occasion="", gift_date="")

        assert form["gift_date"].value() == CHRISTMAS_2026
        assert 'name="occasion_date"' in content
        assert "Back to" not in content

    def test_the_day_follows_a_new_occasion(self, client, christmas):
        form, _ = self._get(
            client,
            event=christmas.pk,
            occasion_date="2027-12-25",
            offered_occasion="2026-12-25",
            gift_date="2026-12-25",
        )

        assert form["occasion_date"].value() == CHRISTMAS_2027
        assert form["gift_date"].value() == CHRISTMAS_2027

    def test_a_chosen_day_is_kept_and_its_distance_shown(self, client, christmas):
        form, content = self._get(
            client,
            event=christmas.pk,
            occasion_date="2026-12-25",
            offered_occasion="2026-12-25",
            gift_date="2026-12-28",
        )

        assert form["gift_date"].value() == DAY
        assert "3 days after Christmas 2026." in content
        assert "Back to December 25" in content

    def test_the_day_of_a_given_plan_does_not_follow(self, client, user, christmas):
        plan = RelationFactory(
            event=christmas,
            status=RelationStatus.GIVEN,
            occasion_date=CHRISTMAS_2025,
            gift_date=CHRISTMAS_2025,
            shared_with=[user],
        )

        form, _ = self._get(
            client,
            relation=plan.relation_id,
            event=christmas.pk,
            occasion_date="2024-12-25",
            offered_occasion="2025-12-25",
            gift_date="2025-12-25",
        )

        assert form["occasion_date"].value() == date(2024, 12, 25)
        assert form["gift_date"].value() == CHRISTMAS_2025

    def test_the_occasion_of_a_plan_is_kept_when_the_event_has_moved(self, client, user, person):
        event = EventFactory(date=date(2020, 12, 25), shared_with=[user])
        plan = RelationFactory(
            person=person, event=event, occasion_date=CHRISTMAS_2025, shared_with=[user]
        )
        event.date = date(2020, 12, 24)
        event.save()

        form, _ = self._get(
            client,
            relation=plan.relation_id,
            event=event.pk,
            recipient=f"person:{person.person_id}",
            occasion_date="2025-12-25",
            offered_occasion="2025-12-25",
            gift_date="2025-12-28",
        )

        assert form["occasion_date"].value() == CHRISTMAS_2025
        assert form["gift_date"].value() == date(2025, 12, 28)

    def test_a_plan_of_someone_else_is_ignored(self, client, christmas):
        private = RelationFactory(event=christmas, occasion_date=date(2021, 12, 25))
        for relation in (private.relation_id, "nonsense"):
            form, _ = self._get(client, relation=relation, event=christmas.pk)
            assert form["occasion_date"].value() == CHRISTMAS_2026

    def test_removing_the_event_removes_the_day_it_gave(self, client):
        form, _ = self._get(client, event="", offered_occasion="2026-12-25", gift_date="2026-12-25")

        assert not form["gift_date"].value()
        assert form["occasion_date"].is_hidden

    def test_a_hidden_event_of_the_guided_form_does_not_count(self, client, christmas):
        form, _ = self._get(client, event=christmas.pk, event_mode="new")

        assert form.offered_occasion is None

    @pytest.mark.parametrize("value", ["nonsense", "2026-13-45"])
    def test_invalid_values_are_ignored(self, client, christmas, value):
        self._get(client, event=value, recipient=value, occasion_date=value, gift_date=value)
        form, _ = self._get(client, event=christmas.pk, occasion_date=value, gift_date=value)
        assert form["occasion_date"].value() == CHRISTMAS_2026

    def test_an_event_of_someone_else_reveals_nothing(self, client):
        private = EventFactory(name="Secret party")

        form, content = self._get(client, event=private.pk)

        assert form.offered_occasion is None
        assert "Secret party" not in content


def test_guided_form_gives_another_recipient_their_own_birthday(user, person):
    values = {
        "event_mode": "existing",
        "event": str(Event.objects.get_birthday_event().pk),
        "occasion_date": "2027-03-05",
        "offered_occasion": "2027-03-05",
        "gift_date": "2027-03-05",
    }

    form = GuidedOccasionForm(
        user=user, recipient_value=f"person:{person.person_id}", initial_values=values
    )

    assert "offered_occasion" in GuidedOccasionForm.all_input_names()
    assert form["occasion_date"].value() == form["gift_date"].value() == date(2027, 4, 3)


def test_guided_form_keeps_the_dates_when_coming_back(user, christmas):
    values = {
        "event_mode": "existing",
        "event": str(christmas.pk),
        "occasion_date": "2025-12-25",
        "gift_date": "2025-12-28",
    }

    form = GuidedOccasionForm(user=user, initial_values=values)

    assert form["occasion_date"].value() == CHRISTMAS_2025
    assert form["gift_date"].value() == date(2025, 12, 28)
    assert form.gift_day_distance == "3 days after Christmas 2025."
