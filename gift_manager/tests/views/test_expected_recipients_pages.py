"""Expected recipients on the dashboard and on the person page."""

from datetime import date

import pytest
from django.urls import reverse
from django.utils.formats import date_format

from gift_manager.expected_recipients import service
from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 16)
HOME_URL = reverse("gift_manager:home")


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args, **kwargs: TODAY)


@pytest.fixture
def user(client):
    user = UserFactory()
    client.force_login(user)
    return user


@pytest.fixture
def christmas(user):
    return EventFactory(name="Christmas", date=date(2020, 12, 25), shared_with=[user])


@pytest.fixture
def anna(user):
    return PersonFactory(first_name="Annabelle", family_name="Martin", shared_with=[user])


class TestDashboard:
    def test_section_lists_missing_plans_with_the_shortcut(self, client, user, christmas, anna):
        bob = PersonFactory(first_name="Bobby", family_name="Dupont", shared_with=[user])
        service.add_people(user, christmas, [anna, bob])
        RelationFactory(
            person=bob, event=christmas, gift_date=date(2026, 12, 28), shared_with=[user]
        )

        response = client.get(HOME_URL)

        content = response.content.decode()
        assert [entry.event for entry in response.context["upcoming_expected_events"]] == [
            christmas
        ]
        assert "Upcoming events" in content
        assert reverse("gift_manager:event_detail", kwargs={"pk": christmas.event_id}) in content
        assert date_format(date(2026, 12, 25), "DATE_FORMAT") in content
        assert "In 9 days" in content
        assert "1 of 2 recipients covered" in content
        assert "Annabelle Martin" in content
        assert "Bobby Dupont" not in content
        shortcut = service.expected_plan_url(anna, christmas, date(2026, 12, 25))
        assert shortcut.replace("&", "&amp;") in content

    def test_card_renders_every_missing_person_and_a_hidden_pager(self, client, user, christmas):
        names = ["Anna", "Bob", "Chloe", "Dan"]
        service.add_people(
            user,
            christmas,
            [PersonFactory(first_name=name, family_name="Z", shared_with=[user]) for name in names],
        )

        content = client.get(HOME_URL).content.decode()

        # Without JavaScript, every row shows and the pager stays hidden
        for name in names:
            assert f"New gift plan for {name} Z" in content
        assert 'data-dashboard-items-per-page="3"' in content
        assert f'data-dashboard-page-key="expected-{christmas.event_id}-2026-12-25"' in content
        assert "expected-event-pager" in content
        assert 'aria-label="Previous recipients"' in content
        assert 'aria-label="Next recipients"' in content

    def test_card_has_no_pager_for_three_missing_people(self, client, user, christmas):
        service.add_people(
            user,
            christmas,
            [PersonFactory(first_name=name, shared_with=[user]) for name in ("A", "B", "C")],
        )

        content = client.get(HOME_URL).content.decode()

        assert "expected-event-pager" not in content
        assert "Next recipients" not in content

    def test_section_is_absent_when_everyone_is_covered(self, client, user, christmas, anna):
        service.add_people(user, christmas, [anna])
        RelationFactory(person=anna, event=christmas, gift_date=None, shared_with=[user])

        response = client.get(HOME_URL)

        assert response.context["upcoming_expected_events"] == []
        assert "Upcoming events" not in response.content.decode()

    def test_birthdays_section_is_unchanged(self, client, user, christmas, anna):
        service.add_people(user, christmas, [anna])

        response = client.get(HOME_URL)

        assert response.context["upcoming_birthdays"] == []

    def test_anonymous_visitor(self, client):
        response = client.get(HOME_URL)

        assert "upcoming_expected_events" not in (response.context or {})


class TestPersonPage:
    def url(self, person):
        return reverse("gift_manager:person_detail", kwargs={"pk": person.person_id})

    def test_lists_the_events_where_the_person_is_expected(self, client, user, christmas, anna):
        service.add_people(user, christmas, [anna])

        for headers in ({}, {"HTTP_HX_REQUEST": "true"}):
            content = client.get(self.url(anna), **headers).content.decode()

            assert "Expected for" in content
            assert (
                reverse("gift_manager:event_detail", kwargs={"pk": christmas.event_id}) in content
            )
            assert "Christmas" in content

    def test_hidden_when_expected_nowhere(self, client, user, christmas, anna):
        content = client.get(self.url(anna)).content.decode()

        assert "Expected for" not in content

    def test_another_users_list_is_not_shown(self, client, user, christmas, anna):
        other = UserFactory()
        for obj in (christmas, anna):
            PermissionService.create_or_update_permission(
                other, obj, permission_level=PermissionLevel.VIEWER
            )
        service.add_people(other, christmas, [anna])

        content = client.get(self.url(anna)).content.decode()

        assert "Expected for" not in content
