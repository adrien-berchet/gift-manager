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
from gift_manager.gift_plan_dates import occasion_page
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
            ("other", "Other date…"),
        ]

    def test_an_old_occasion_stays_offered(self, user, christmas, person):
        old = date(2022, 12, 25)
        plan = RelationFactory(event=christmas, person=person, occasion_date=old, gift_date=None)

        form = RelationForm(instance=plan, user=user)

        assert form["occasion_date"].value() == old
        assert _choices(form)[0] == old.isoformat()

    def test_a_hidden_occasion_is_sent_back(self, user, wedding, person):
        """The event may have moved since: only the form knows what the plan was made for."""
        plan = RelationFactory(event=wedding, person=person, gift_date=None)

        occasion = str(RelationForm(instance=plan, user=user)["occasion_date"])

        assert 'type="hidden"' in occasion
        assert 'value="2027-06-05"' in occasion
        assert "disabled" not in occasion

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


class TestOccasionPage:
    @staticmethod
    def _days(page):
        return [cell.day for cell in page.cells if cell.day]

    def test_years(self, christmas):
        page = occasion_page(christmas, None, CHRISTMAS_2026)

        assert page.title == "2020 to 2031"
        assert self._days(page) == [date(year, 12, 25) for year in range(2020, 2032)]
        # The event starts on the first year of the page
        assert page.previous is None
        assert occasion_page(christmas, None, page.following).title == "2032 to 2043"

    def test_birthdays_have_no_first_year(self, user, person):
        birthday = Event.objects.get_birthday_event()

        page = occasion_page(birthday, person, date(2027, 4, 3))
        earlier = occasion_page(birthday, person, page.previous)

        assert earlier.title == "2008 to 2019"
        assert self._days(earlier)[0] == date(2008, 4, 3)

    def test_months_have_their_own_last_day(self):
        event = EventFactory(recurrence="monthly", date=date(2026, 1, 31))

        page = occasion_page(event, None, date(2026, 6, 30))

        assert page.title == "2026"
        assert [cell.label for cell in page.cells[:4]] == [
            "Jan. 31",
            "Feb. 28",
            "March 31",
            "April 30",
        ]
        assert page.previous is None
        assert page.following == date(2027, 1, 1)

    def test_months_before_the_start_have_no_date(self):
        event = EventFactory(recurrence="monthly", date=date(2026, 3, 15))

        page = occasion_page(event, None, date(2026, 6, 15))

        assert [(cell.label, cell.day) for cell in page.cells[1:3]] == [
            ("Feb.", None),
            ("March 15", date(2026, 3, 15)),
        ]

    def test_days_of_a_weekly_event(self):
        event = EventFactory(recurrence="weekly", date=date(2026, 12, 8))

        page = occasion_page(event, None, date(2026, 12, 15))

        assert page.title == "December 2026"
        assert self._days(page) == [date(2026, 12, day) for day in (8, 15, 22, 29)]
        # Weeks start on Sunday in English, and December 1 is a Tuesday
        assert page.weekdays[0] == "Sun"
        assert [cell.label for cell in page.cells[:3]] == ["", "", "1"]

    def test_days_of_a_daily_event(self):
        event = EventFactory(recurrence="daily", date=date(2026, 1, 1))

        page = occasion_page(event, None, date(2026, 12, 15))

        assert len(self._days(page)) == 31
        assert page.previous == date(2026, 11, 1)

    @pytest.mark.parametrize("day", [date(1, 1, 1), date(9999, 12, 31)])
    def test_browsing_is_limited(self, person, day):
        birthday = Event.objects.get_birthday_event()

        assert occasion_page(birthday, person, day).title == "2020 to 2031"
        assert occasion_page(birthday, person, date(1900, 1, 1)).previous is None
        assert occasion_page(birthday, person, date(2099, 1, 1)).following is None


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


class TestNewOccasionWithoutJavascript:
    """The gift day filled in for the previous occasion is sent with the new occasion."""

    def _save(self, user, christmas, person, stored_status=RelationStatus.PLANNED, **values):
        plan = RelationFactory(event=christmas, person=person, status=stored_status)
        create_or_update_permission(user, plan.gift, permission_level=PermissionLevel.OWNER)
        data = {
            "recipient": f"person:{person.person_id}",
            "gift": plan.gift.pk,
            "event": christmas.pk,
            "occasion_date": "2027-12-25",
            "offered_occasion": "2026-12-25",
            "gift_date": "2026-12-25",
            "status": plan.status,
            **values,
        }
        form = RelationForm(data, instance=Relation.objects.get(pk=plan.pk), user=user)
        assert form.is_valid(), form.errors
        plan = form.save()
        return plan.occasion_date, plan.gift_date

    def test_a_day_that_was_filled_in_follows(self, user, christmas, person):
        assert self._save(user, christmas, person) == (CHRISTMAS_2027, CHRISTMAS_2027)

    def test_a_chosen_day_is_kept(self, user, christmas, person):
        dates = self._save(user, christmas, person, gift_date="2026-12-28")

        assert dates == (CHRISTMAS_2027, DAY)

    def test_the_day_of_the_previous_occasion_can_be_chosen(self, user, christmas, person):
        """With JavaScript, the offered occasion is already the new one."""
        dates = self._save(user, christmas, person, offered_occasion="2027-12-25")

        assert dates == (CHRISTMAS_2027, CHRISTMAS_2026)

    def test_a_refused_form_shows_the_day_that_will_be_saved(self, user, christmas):
        data = {
            "event": christmas.pk,
            "occasion_date": "2027-12-25",
            "offered_occasion": "2026-12-25",
            "gift_date": "2026-12-25",
            "status": RelationStatus.IDEA,
            "price": "many",
        }

        for form in (RelationForm(data, user=user), GuidedOccasionForm(data, user=user)):
            assert not form.is_valid()
            assert 'value="2027-12-25"' in str(form["gift_date"])
            assert form.offered_occasion == CHRISTMAS_2027
            assert form.gift_day_distance == ""

    def test_a_refused_form_shows_the_dates_of_the_new_event(self, user, christmas):
        bastille_day = EventFactory(date=date(2020, 7, 14), shared_with=[user])
        data = {
            "event": bastille_day.pk,
            "occasion_date": "2026-12-25",
            "offered_occasion": "2026-12-25",
            "gift_date": "2026-12-25",
            "status": RelationStatus.IDEA,
            "price": "many",
        }

        for form in (RelationForm(data, user=user), GuidedOccasionForm(data, user=user)):
            assert not form.is_valid()
            assert '<option value="2027-07-14" selected>' in str(form["occasion_date"])
            assert 'value="2027-07-14"' in str(form["gift_date"])

    def test_a_given_plan_moved_to_an_event_without_dates_is_given_today(
        self, user, christmas, person
    ):
        someday = EventFactory(
            schedule_type="unscheduled", recurrence=None, date=None, shared_with=[user]
        )
        dates = self._save(
            user,
            christmas,
            person,
            event=someday.pk,
            occasion_date="2025-12-25",
            offered_occasion="2025-12-25",
            gift_date="2025-12-25",
            status=RelationStatus.GIVEN,
        )

        assert dates == (None, date(2026, 12, 13))

    def test_a_new_event_gives_its_date(self, user, christmas, wedding, person):
        dates = self._save(user, christmas, person, event=wedding.pk, occasion_date="2026-12-25")

        assert dates == (wedding.date, wedding.date)

    def test_the_day_of_an_abandoned_plan_does_not_move(self, user, christmas, person):
        dates = self._save(user, christmas, person, stored_status=RelationStatus.ABANDONED)

        assert dates == (CHRISTMAS_2027, CHRISTMAS_2026)

    def test_the_day_of_a_given_plan_does_not_move_when_it_is_planned_again(
        self, user, christmas, person
    ):
        dates = self._save(
            user,
            christmas,
            person,
            stored_status=RelationStatus.GIVEN,
            offered_occasion="2025-12-25",
            gift_date="2025-12-25",
            status=RelationStatus.PLANNED,
        )

        assert dates == (CHRISTMAS_2027, CHRISTMAS_2025)

    def test_a_new_event_gives_its_next_date(self, user, christmas, person):
        """Not the date closest to the day of the previous event."""
        bastille_day = EventFactory(date=date(2020, 7, 14), shared_with=[user])
        dates = self._save(
            user,
            christmas,
            person,
            event=bastille_day.pk,
            occasion_date="2027-12-25",
            offered_occasion="2027-12-25",
            gift_date="2027-12-25",
        )

        assert dates == (date(2027, 7, 14), date(2027, 7, 14))

    @pytest.mark.parametrize("status", [RelationStatus.GIVEN, RelationStatus.ABANDONED])
    def test_the_day_follows_when_the_plan_is_finished_at_the_same_time(
        self, user, christmas, person, status
    ):
        dates = self._save(user, christmas, person, occasion_date="2025-12-25", status=status)

        assert dates == (CHRISTMAS_2025, CHRISTMAS_2025)

    @pytest.mark.parametrize(
        "status", [RelationStatus.IDEA, RelationStatus.GIVEN, RelationStatus.ABANDONED]
    )
    def test_guided_form(self, client, user, christmas, person, status):
        client.force_login(user)

        client.post(
            reverse("gift_manager:relation_guided_create"),
            {
                "step": 3,
                "recipient_mode": "existing",
                "recipient": f"person:{person.person_id}",
                "gift_mode": "new",
                "new_gift-name": "Book",
                "event_mode": "existing",
                "event": christmas.pk,
                "occasion_date": "2025-12-25",
                "offered_occasion": "2026-12-25",
                "gift_date": "2026-12-25",
                "status": status,
            },
        )

        plan = Relation.objects.get()
        assert plan.occasion_date == plan.gift_date == CHRISTMAS_2025


class TestTypedOccasion:
    """Without JavaScript, another date is typed in a field of its own."""

    def _form(self, user, christmas, person, typed, **values):
        plan = RelationFactory(event=christmas, person=person, gift_date=None)
        data = {
            "recipient": f"person:{person.person_id}",
            "gift": plan.gift.pk,
            "event": christmas.pk,
            "occasion_date": "other",
            "other_occasion_date": typed,
            "offered_occasion": plan.occasion_date.isoformat(),
            "gift_date": plan.gift_date.isoformat(),
            "status": plan.status,
            **values,
        }
        create_or_update_permission(user, plan.gift, permission_level=PermissionLevel.OWNER)
        return RelationForm(data, instance=Relation.objects.get(pk=plan.pk), user=user)

    def test_any_date_of_the_event(self, user, christmas, person):
        form = self._form(user, christmas, person, "2031-12-25")

        assert form.is_valid(), form.errors
        plan = form.save()
        assert plan.occasion_date == plan.gift_date == date(2031, 12, 25)

    def test_a_day_without_the_event_names_the_closest_date(self, user, christmas, person):
        form = self._form(user, christmas, person, "2031-12-20")

        assert form.errors == {
            "occasion_date": ["Christmas is not on this day. The closest date is Dec. 25, 2031."]
        }
        assert '<option value="other" selected>' in str(form["occasion_date"])

    def test_a_rejected_form_shows_the_next_occasion(self, user, christmas):
        form = RelationForm({"event": christmas.pk, "occasion_date": ""}, user=user)

        assert not form.is_valid()
        assert '<option value="2026-12-25" selected>' in str(form["occasion_date"])

    @pytest.mark.parametrize("typed", ["", "nonsense", "9999-12-31"])
    def test_an_unusable_date_is_refused(self, user, christmas, person, typed):
        assert "occasion_date" in self._form(user, christmas, person, typed).errors

    def test_a_far_gift_day_is_refused(self, user, christmas, person):
        form = self._form(user, christmas, person, "2031-12-25", gift_date="9999-12-31")

        assert form.errors == {"gift_date": ["Enter a date between 1900 and 2099."]}

    def test_an_event_changed_at_the_same_time(self, user, christmas, person, wedding):
        form = self._form(user, christmas, person, "2031-12-25", event=wedding.pk)

        assert form.is_valid(), form.errors
        assert form.save().occasion_date == wedding.date

    @pytest.mark.parametrize(("typed", "saved"), [("2031-12-25", True), ("2031-12-20", False)])
    def test_guided_form(self, client, user, christmas, person, typed, saved):
        client.force_login(user)

        response = client.post(
            reverse("gift_manager:relation_guided_create"),
            {
                "step": 3,
                "recipient_mode": "existing",
                "recipient": f"person:{person.person_id}",
                "gift_mode": "new",
                "new_gift-name": "Book",
                "event_mode": "existing",
                "event": christmas.pk,
                "occasion_date": "other",
                "other_occasion_date": typed,
                "status": RelationStatus.IDEA,
            },
        )

        assert Relation.objects.filter(occasion_date="2031-12-25").exists() == saved
        assert ("The closest date is" in response.content.decode()) != saved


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

    @pytest.mark.parametrize(
        "asked",
        [{"occasion_date": "other"}, {"occasion_page": "2032-01-01"}, {"occasion_page": "?"}],
    )
    def test_browsing_the_other_dates_keeps_the_chosen_ones(self, client, christmas, asked):
        values = {"occasion_date": "2027-12-25", "offered_occasion": "2027-12-25"} | asked

        form, content = self._get(client, event=christmas.pk, gift_date="2026-12-28", **values)

        assert form["occasion_date"].value() == CHRISTMAS_2027
        assert form["gift_date"].value() == DAY
        assert "Later dates" in content

    def test_a_chosen_date_closes_the_other_dates(self, client, christmas):
        form, content = self._get(
            client,
            event=christmas.pk,
            occasion_date="2031-12-25",
            offered_occasion="2026-12-25",
            gift_date="2026-12-25",
        )

        assert form["gift_date"].value() == date(2031, 12, 25)
        assert "Later dates" not in content

    def test_a_single_date_has_no_other_dates(self, client, wedding):
        _, content = self._get(client, event=wedding.pk, occasion_page="2027-01-01")

        assert "Later dates" not in content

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
