"""Event detail page: the per-recipient status list in the panel and on the full page."""

from datetime import date

import pytest
from django.urls import reverse
from django.utils.formats import date_format
from django.utils.html import escape

from gift_manager.expected_recipients import service
from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import RelationStatusFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 16)
HTMX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args, **kwargs: TODAY)


@pytest.fixture
def owner(client):
    user = UserFactory()
    client.force_login(user)
    return user


@pytest.fixture
def christmas(owner):
    return EventFactory(name="Christmas", date=date(2020, 12, 25), shared_with=[owner])


def detail_url(event, **params):
    url = reverse("gift_manager:event_detail", kwargs={"pk": event.event_id})
    if params:
        url += "?" + "&".join(f"{key}={value}" for key, value in params.items())
    return url


def make_plan(user, event, person, due, status="Planned", gift_name="Scarf", level=None):
    relation = RelationFactory(
        person=person,
        event=event,
        due_date=due,
        status=RelationStatusFactory(status=status),
        gift__name=gift_name,
    )
    PermissionService.create_or_update_permission(
        user, relation, permission_level=level or PermissionLevel.VIEWER
    )
    return relation


class TestStatusList:
    def test_full_page_shows_rows_summary_and_navigation(self, client, owner, christmas):
        anna = PersonFactory(first_name="Anna", family_name="Martin", shared_with=[owner])
        bob = PersonFactory(first_name="Bob", family_name="Dupont", shared_with=[owner])
        service.add_people(owner, christmas, [anna, bob])
        make_plan(owner, christmas, bob, date(2026, 12, 20), gift_name="Lego set")

        response = client.get(detail_url(christmas))

        content = response.content.decode()
        assert response.status_code == 200
        assert "Anna Martin" in content
        assert "Plan expected" in content
        assert "Lego set" in content
        assert "Covered" in content
        assert "<strong>1 of 2</strong> recipients covered" in content
        assert "1 plan expected" in content
        assert f'href="{detail_url(christmas, occurrence="2025-12-25")}"' in content
        assert f'href="{detail_url(christmas, occurrence="2027-12-25")}"' in content
        # The full page navigates with plain links, the panel with HTMX
        assert 'hx-target="#detailContent"' not in content
        assert "expected_for=" in content

    def test_panel_navigates_inside_the_panel(self, client, owner, christmas):
        response = client.get(detail_url(christmas), **HTMX)

        content = response.content.decode()
        assert f'hx-get="{detail_url(christmas, occurrence="2025-12-25")}"' in content
        assert 'hx-target="#detailContent"' in content

    def test_previous_occurrence_shows_its_plans(self, client, owner, christmas):
        claire = PersonFactory(first_name="Claire", shared_with=[owner])
        make_plan(owner, christmas, claire, date(2025, 12, 20), "Given", gift_name="Old scarf")

        current = client.get(detail_url(christmas)).content.decode()
        previous = client.get(detail_url(christmas, occurrence="2025-12-25")).content.decode()

        # Not under 2026 (it is last year's), but reachable on 2025
        assert "Old scarf" not in current
        assert "Old scarf" in previous
        assert date_format(date(2025, 12, 25), "DATE_FORMAT") in previous

    def test_invalid_occurrence_opens_the_next_one(self, client, owner, christmas):
        response = client.get(detail_url(christmas, occurrence="not-a-date"))

        assert response.status_code == 200
        assert date_format(date(2026, 12, 25), "DATE_FORMAT") in response.content.decode()

    def test_full_page_refresh_keeps_the_selected_occurrence(self, client, owner, christmas):
        content = client.get(detail_url(christmas, occurrence="2025-12-25")).content.decode()

        assert "?surface=page&amp;occurrence=2025-12-25" in content

    def test_other_gift_plans(self, client, owner, christmas):
        anna = PersonFactory(first_name="Anna", shared_with=[owner])
        make_plan(owner, christmas, anna, None, "Abandoned", gift_name="Dropped idea")

        content = client.get(detail_url(christmas)).content.decode()

        assert "Other gift plans" in content
        assert "Dropped idea" in content

    def test_plan_actions_follow_permissions(self, client, owner, christmas):
        anna = PersonFactory(first_name="Anna", shared_with=[owner])
        viewer_plan = make_plan(owner, christmas, anna, date(2026, 12, 20))
        owned_plan = make_plan(
            owner, christmas, anna, date(2026, 12, 21), level=PermissionLevel.OWNER
        )

        content = client.get(detail_url(christmas)).content.decode()

        detail = reverse("gift_manager:relation_detail", kwargs={"pk": viewer_plan.relation_id})
        edit = reverse("gift_manager:relation_edit", kwargs={"pk": viewer_plan.relation_id})
        owned_edit = reverse("gift_manager:relation_edit", kwargs={"pk": owned_plan.relation_id})
        owned_delete = reverse(
            "gift_manager:relation_delete", kwargs={"pk": owned_plan.relation_id}
        )
        assert detail in content
        assert edit not in content
        assert owned_edit in content
        assert f'href="{owned_delete}"' in content

    def test_unscheduled_event_shows_all_its_plans(self, client, owner):
        someday = EventFactory(
            schedule_type=Event.ScheduleType.UNSCHEDULED,
            recurrence=None,
            date=None,
            shared_with=[owner],
        )
        anna = PersonFactory(first_name="Anna", shared_with=[owner])
        make_plan(owner, someday, anna, date(2019, 3, 1), "Given", gift_name="Old book")

        content = client.get(detail_url(someday)).content.decode()

        assert "Old book" in content
        assert "This event has no date: all its gift plans are shown." in content
        assert 'data-occurrence-nav="previous"' not in content

    def test_section_is_shown_without_any_plan(self, client, owner, christmas):
        content = client.get(detail_url(christmas), **HTMX).content.decode()

        assert f'id="event-recipients-{christmas.event_id}"' in content


class TestPrivacy:
    def test_another_user_does_not_see_my_expected_recipients(self, client, owner, christmas):
        other = UserFactory()
        PermissionService.create_or_update_permission(
            other, christmas, permission_level=PermissionLevel.VIEWER
        )
        anna = PersonFactory(first_name="Annabelle", shared_with=[owner, other])
        service.add_people(owner, christmas, [anna])
        client.force_login(other)

        content = client.get(detail_url(christmas)).content.decode()

        # Annabelle is only offered in the other user's own "Add recipients" picker
        assert "Plan expected" not in content
        assert "0 recipients · only you see them" in content
        assert 'class="event-recipient-name">Annabelle' not in content

    def test_event_the_user_cannot_see(self, client, owner):
        hidden = EventFactory()

        assert client.get(detail_url(hidden)).status_code == 404


class TestNewPlanButton:
    """The Recipients section offers a plan for anyone, not only for expected recipients."""

    @staticmethod
    def href(event, occurrence):
        return f'href="{escape(service.expected_plan_url(None, event, occurrence))}"'

    @pytest.mark.parametrize("headers", [{}, HTMX])
    def test_prefills_the_next_occurrence(self, client, christmas, headers):
        content = client.get(detail_url(christmas), **headers).content.decode()

        assert content.count(self.href(christmas, date(2026, 12, 25))) == 1

    def test_follows_the_occurrence_shown(self, client, christmas):
        response = client.get(detail_url(christmas, occurrence="2027-12-25"))

        assert self.href(christmas, date(2027, 12, 25)) in response.content.decode()

    def test_undated_event_has_no_occurrence(self, client, owner):
        event = EventFactory(
            name="Someday",
            schedule_type=Event.ScheduleType.UNSCHEDULED,
            date=None,
            shared_with=[owner],
        )

        assert self.href(event, None) in client.get(detail_url(event)).content.decode()

    @pytest.mark.parametrize("headers", [{}, HTMX])
    def test_birthday_event_has_no_button(self, client, owner, headers):
        birthday = Event.objects.get_birthday_event()

        content = client.get(detail_url(birthday), **headers).content.decode()

        assert "event-new-plan" not in content
