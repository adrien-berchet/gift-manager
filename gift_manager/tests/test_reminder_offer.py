"""Tests for the one-time offer of the reminder emails, made when a first date is saved."""

from datetime import date

import pytest
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import Profile
from gift_manager.permissions import create_or_update_permission
from gift_manager.reminders import make_unsubscribe_token
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory

OFFER_URL = "gift_manager:reminder_offer"
BIRTHDAY = {"birthday_day": 20, "birthday_month": 1}


def _is_offered(client) -> bool:
    """Whether the pages show the offer."""
    page = client.get(reverse("gift_manager:home")).content.decode()
    fragment = client.get(reverse(OFFER_URL)).content.decode()
    assert ("reminder-offer-title" in page) == ("reminder-offer-title" in fragment)
    return "reminder-offer-title" in page


def _post(client, name, data, *args, **headers):
    response = client.post(reverse(f"gift_manager:{name}", args=args), data, headers=headers)
    assert response.status_code in (200, 302)
    return response


def _create_person(client, **data):
    return _post(client, "person_create", {"first_name": "Julie", **data})


def _own(user, instance):
    create_or_update_permission(user, instance, permission_level=PermissionLevel.OWNER)
    return instance


@pytest.mark.django_db
class TestOfferIsMade:
    def test_not_before_a_date_is_saved(self, authenticated_client):
        _create_person(authenticated_client)

        assert not _is_offered(authenticated_client)

    def test_after_a_birthday(self, authenticated_client):
        _create_person(authenticated_client, **BIRTHDAY)

        assert _is_offered(authenticated_client)

    def test_after_a_birthday_is_added_to_a_person(self, authenticated_client, user):
        person = _own(user, PersonFactory())

        _post(
            authenticated_client,
            "person_edit",
            {"first_name": "Julie", **BIRTHDAY},
            person.person_id,
        )

        assert _is_offered(authenticated_client)

    def test_after_a_dated_event(self, authenticated_client):
        _post(
            authenticated_client,
            "event_create",
            {"name": "Wedding", "date": "2030-06-01", "schedule_type": "one_time"},
        )

        assert _is_offered(authenticated_client)

    def test_after_a_dated_gift_plan(self, authenticated_client, user):
        person, gift = _own(user, PersonFactory()), _own(user, GiftFactory())

        _post(
            authenticated_client,
            "relation_create",
            {
                "recipient": f"person:{person.person_id}",
                "gift": gift.pk,
                "status": RelationStatus.IDEA.value,
                "gift_date": "2030-06-01",
            },
        )

        assert _is_offered(authenticated_client)

    def test_after_an_undated_gift_plan_that_creates_a_person_with_a_birthday(
        self, authenticated_client, user
    ):
        _post(
            authenticated_client,
            "relation_create",
            {
                "new_person-first_name": "Julie",
                "new_person-birthday_day": 20,
                "new_person-birthday_month": 1,
                "gift": _own(user, GiftFactory()).pk,
                "status": RelationStatus.IDEA.value,
            },
        )

        assert _is_offered(authenticated_client)

    def test_after_the_day_of_a_plan_is_set_from_its_card(self, authenticated_client, user):
        plan = _own(
            user, RelationFactory(event=None, gift_date=None, status=RelationStatus.PLANNED)
        )

        _post(
            authenticated_client,
            "relation_quick_action",
            {"action": "set_date", "gift_date": "2030-06-01"},
            plan.relation_id,
        )

        assert _is_offered(authenticated_client)

    def test_after_an_idea_is_planned_for_a_day(self, authenticated_client, user):
        idea = _own(user, RelationFactory(event=None, gift_date=None, status=RelationStatus.IDEA))

        _post(
            authenticated_client,
            "relation_quick_action",
            {
                "action": "plan",
                "event": str(Event.objects.get_birthday_event().event_id),
                "gift_date": "2030-06-01",
            },
            idea.relation_id,
        )

        assert _is_offered(authenticated_client)

    def test_after_the_day_of_several_plans_is_set(self, authenticated_client, user):
        plan = _own(user, RelationFactory(event=None, gift_date=None))

        _post(
            authenticated_client,
            "bulk_gift_day",
            {"plans": str(plan.relation_id), "gift_date": "2030-06-01"},
        )

        assert _is_offered(authenticated_client)

    def test_after_birthdays_are_imported(self, authenticated_client):
        contacts = SimpleUploadedFile(
            "contacts.vcf",
            b"BEGIN:VCARD\nVERSION:3.0\nN:Bernard;Julie\nFN:Julie Bernard\n"
            b"BDAY:1990-01-20\nEND:VCARD\n",
        )
        preview = _post(authenticated_client, "contact_import", {"file": contacts}).url

        authenticated_client.post(preview, {"selected": "0", "group": ""})

        assert _is_offered(authenticated_client)


@pytest.mark.django_db
class TestOfferIsNotMade:
    @pytest.mark.parametrize(
        "state",
        [
            {"digest_frequency": Profile.DIGEST_DAILY},
            {"last_digest_sent_on": date(2026, 1, 5)},
        ],
        ids=["reminders are on", "reminders were stopped"],
    )
    def test_to_a_user_who_already_chose(self, authenticated_client, user, state):
        Profile.objects.filter(user=user).update(**state)

        _create_person(authenticated_client, **BIRTHDAY)

        assert not _is_offered(authenticated_client)

    def test_to_a_user_without_an_email_address(self, authenticated_client, user):
        User.objects.filter(pk=user.pk).update(email="")

        _create_person(authenticated_client, **BIRTHDAY)

        assert not _is_offered(authenticated_client)

    def test_after_the_preferences_were_saved(self, authenticated_client):
        _post(
            authenticated_client,
            "update_reminder_preferences",
            {"digest_frequency": "off", "digest_lookahead_days": "14", "preferred_language": ""},
        )

        _create_person(authenticated_client, **BIRTHDAY)

        assert not _is_offered(authenticated_client)

    def test_on_the_page_of_the_reminder_settings(self, authenticated_client, user):
        """Its form would keep showing, and save again, the settings before the answer."""
        Profile.objects.filter(user=user).update(reminder_offer_open=True)

        page = authenticated_client.get(reverse("gift_manager:profile_reminders"))

        assert "reminder-offer-title" not in page.content.decode()

    def test_after_unsubscribing(self, authenticated_client, user):
        Profile.objects.filter(user=user).update(digest_frequency=Profile.DIGEST_WEEKLY)
        _post(authenticated_client, "digest_unsubscribe", {}, make_unsubscribe_token(user))

        _create_person(authenticated_client, **BIRTHDAY)

        assert not _is_offered(authenticated_client)


@pytest.mark.django_db
class TestAnswer:
    @pytest.fixture(autouse=True)
    def offer(self, user):
        Profile.objects.filter(user=user).update(reminder_offer_open=True)

    def test_yes_turns_the_weekly_emails_on_in_the_language_of_the_offer(self, client, user):
        client.force_login(user)

        response = client.post(f"/fr{reverse(OFFER_URL).removeprefix('/en')}", {"answer": "yes"})

        assert response.status_code == 302
        user.profile.refresh_from_db()
        assert user.profile.digest_frequency == Profile.DIGEST_WEEKLY
        assert user.profile.preferred_language == "fr"
        assert not _is_offered(client)

    def test_yes_keeps_the_language_chosen_before(self, authenticated_client, user):
        Profile.objects.filter(user=user).update(preferred_language="fr")

        _post(authenticated_client, "reminder_offer", {"answer": "yes"})

        user.profile.refresh_from_db()
        assert user.profile.preferred_language == "fr"

    def test_yes_from_an_old_page_keeps_the_frequency_chosen_since(
        self, authenticated_client, user
    ):
        Profile.objects.filter(user=user).update(digest_frequency=Profile.DIGEST_DAILY)

        _post(authenticated_client, "reminder_offer", {"answer": "yes"})

        user.profile.refresh_from_db()
        assert user.profile.digest_frequency == Profile.DIGEST_DAILY

    def test_no_changes_nothing_and_is_final(self, authenticated_client, user):
        _post(authenticated_client, "reminder_offer", {"answer": "no"})
        _create_person(authenticated_client, **BIRTHDAY)

        user.profile.refresh_from_db()
        assert user.profile.digest_frequency == Profile.DIGEST_OFF
        assert user.profile.preferred_language == ""
        assert not _is_offered(authenticated_client)

    @pytest.mark.parametrize(("answer", "confirmed"), [("yes", True), ("no", False)])
    def test_only_yes_is_confirmed_in_place(self, authenticated_client, answer, confirmed):
        response = _post(
            authenticated_client, "reminder_offer", {"answer": answer}, **{"HX-Request": "true"}
        )

        html = response.content.decode()
        assert (reverse("gift_manager:profile_reminders") in html) == confirmed
        assert "reminder-offer-title" not in html

    def test_login_is_required(self, client):
        response = client.post(reverse(OFFER_URL), {"answer": "yes"})

        assert response.status_code == 302
        assert "login" in response.url
