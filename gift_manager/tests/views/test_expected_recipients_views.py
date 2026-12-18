"""Managing expected recipients from the event page: add, add a group's members, remove, window."""

from datetime import date

import pytest
from django.urls import reverse

from gift_manager.expected_recipients import service
from gift_manager.models import Event
from gift_manager.models import ExpectedRecipientList
from gift_manager.models import PermissionLevel
from gift_manager.models import PersonGroup
from gift_manager.models import Relation
from gift_manager.services import PermissionService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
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


def url(name, event, **kwargs):
    return reverse(f"gift_manager:{name}", kwargs={"pk": event.event_id, **kwargs})


def typed(recipient):
    """Return the value of a person or group in the recipients selector."""
    if isinstance(recipient, PersonGroup):
        return f"group:{recipient.group_id}"
    return f"person:{recipient.person_id}"


def detail_url(event, occurrence=None):
    base = reverse("gift_manager:event_detail", kwargs={"pk": event.event_id})
    return f"{base}?occurrence={occurrence}" if occurrence else base


class TestAddPeople:
    def test_add_several_people_without_javascript(self, client, owner, christmas):
        anna = PersonFactory(shared_with=[owner])
        bob = PersonFactory(shared_with=[owner])

        response = client.post(
            url("event_expected_recipients_add", christmas),
            {"recipients": [typed(anna), typed(bob)], "occurrence": "2025-12-25"},
        )

        assert response.status_code == 302
        assert response.url == detail_url(christmas, "2025-12-25")
        assert set(service.expected_people(owner, christmas)) == {anna, bob}

    def test_htmx_returns_the_section_with_the_manage_section_open(self, client, owner, christmas):
        anna = PersonFactory(first_name="Annabelle", shared_with=[owner])

        response = client.post(
            url("event_expected_recipients_add", christmas),
            {"recipients": [typed(anna)], "occurrence": "2026-12-25", "keep_manage_open": "1"},
            **HTMX,
        )

        content = response.content.decode()
        assert response.status_code == 200
        assert content.lstrip().startswith("<section")
        assert f'id="event-recipients-{christmas.event_id}"' in content
        assert "Annabelle" in content
        assert "Plan expected" in content
        assert '<details class="event-recipients-manage" open' in content

    def test_always_expect_keeps_the_manage_section_closed(self, client, owner, christmas):
        marie = PersonFactory(shared_with=[owner])

        content = client.post(
            url("event_expected_recipients_add", christmas),
            {"recipients": [typed(marie)], "occurrence": "2026-12-25"},
            **HTMX,
        ).content.decode()

        assert '<details class="event-recipients-manage">' in content

    def test_adding_someone_already_expected_is_harmless(self, client, owner, christmas):
        anna = PersonFactory(shared_with=[owner])
        service.add_people(owner, christmas, [anna])

        response = client.post(
            url("event_expected_recipients_add", christmas), {"recipients": [typed(anna)]}, **HTMX
        )

        assert response.status_code == 200
        assert service.expected_people(owner, christmas) == [anna]

    def test_person_the_user_cannot_see_is_refused(self, client, owner, christmas):
        hidden = PersonFactory()

        response = client.post(
            url("event_expected_recipients_add", christmas), {"recipients": [typed(hidden)]}, **HTMX
        )

        assert response.status_code == 422
        assert service.expected_people(owner, christmas) == []

    def test_refused_form_still_offers_only_people_not_yet_expected(self, client, owner, christmas):
        anna = PersonFactory(shared_with=[owner])
        bob = PersonFactory(shared_with=[owner])
        service.add_people(owner, christmas, [anna])

        response = client.post(url("event_expected_recipients_add", christmas), {}, **HTMX)

        content = response.content.decode()
        assert response.status_code == 422
        assert f'<option value="{typed(bob)}"' in content
        assert f'<option value="{typed(anna)}"' not in content

    def test_add_people_and_groups_at_once(self, client, owner, christmas):
        anna = PersonFactory(shared_with=[owner])
        family = PersonGroupFactory(shared_with=[owner])
        PersonFactory(groups=[family], shared_with=[owner])

        response = client.post(
            url("event_expected_recipients_add", christmas),
            {"recipients": [typed(anna), typed(family)]},
        )

        assert response.status_code == 302
        assert service.expected_people(owner, christmas) == [anna]
        assert service.expected_groups(owner, christmas) == [family]

    def test_groups_are_offered_until_expected(self, client, owner, christmas):
        family = PersonGroupFactory(name="Family", shared_with=[owner])
        friends = PersonGroupFactory(name="Friends", shared_with=[owner])
        service.add_groups(owner, christmas, [family])

        content = client.get(detail_url(christmas)).content.decode()

        assert '<optgroup label="Groups">' in content
        assert f'<option value="{typed(friends)}"' in content
        assert f'<option value="{typed(family)}"' not in content

    @pytest.mark.parametrize("value", ["group:{hidden}", "group:not-a-uuid", "{hidden}", "x:1"])
    def test_invalid_or_hidden_group_is_refused(self, client, owner, christmas, value):
        hidden = PersonGroupFactory()

        response = client.post(
            url("event_expected_recipients_add", christmas),
            {"recipients": [value.format(hidden=hidden.group_id)]},
            **HTMX,
        )

        assert response.status_code == 422
        assert service.expected_groups(owner, christmas) == []

    def test_nothing_selected_without_javascript(self, client, owner, christmas):
        response = client.post(url("event_expected_recipients_add", christmas), {}, follow=True)

        assert response.status_code == 200
        assert ExpectedRecipientList.objects.count() == 0

    def test_get_is_not_allowed(self, client, owner, christmas):
        assert client.get(url("event_expected_recipients_add", christmas)).status_code == 405


class TestAddGroup:
    def test_add_the_members_of_a_group(self, client, owner, christmas):
        family = PersonGroupFactory(shared_with=[owner])
        kids = PersonGroupFactory(shared_with=[owner])
        kids.parent_groups.add(family)
        parent = PersonFactory(groups=[family], shared_with=[owner])
        child = PersonFactory(groups=[kids], shared_with=[owner])

        response = client.post(
            url("event_expected_recipients_add_group", christmas), {"group": family.group_id}
        )

        assert response.status_code == 302
        assert set(service.expected_people(owner, christmas)) == {parent, child}

    def test_group_the_user_cannot_see_is_refused(self, client, owner, christmas):
        hidden = PersonGroupFactory()
        PersonFactory(groups=[hidden], shared_with=[owner])

        response = client.post(
            url("event_expected_recipients_add_group", christmas),
            {"group": hidden.group_id},
            **HTMX,
        )

        assert response.status_code == 422
        assert service.expected_people(owner, christmas) == []


class TestAccessibility:
    def test_refused_input_is_announced(self, client, owner, christmas):
        content = client.post(
            url("event_expected_recipients_window", christmas), {"days": "0"}, **HTMX
        ).content.decode()

        assert '<div class="invalid-feedback d-block" role="alert">' in content

    def test_manage_buttons_keep_their_id_across_swaps(self, client, owner, christmas):
        """Htmx puts the focus back on an element with the same id after the swap."""
        page = client.get(detail_url(christmas), **HTMX).content.decode()
        swapped = client.post(
            url("event_expected_recipients_window", christmas), {"days": "7"}, **HTMX
        ).content.decode()

        for name in ("add-recipients", "add-group", "window"):
            button_id = f'id="expected-{name}-{christmas.event_id}"'
            assert button_id in page
            assert button_id in swapped

    def test_create_links_name_the_person(self, client, owner, christmas):
        anna = PersonFactory(first_name="Anna", family_name="Martin", shared_with=[owner])
        service.add_people(owner, christmas, [anna])

        content = client.get(detail_url(christmas)).content.decode()

        assert 'aria-label="Create a gift plan for Anna Martin"' in content


class TestBackLink:
    @pytest.mark.parametrize(
        "back", ["javascript:alert(1)", "//evil.example/", "https://evil.example/events/"]
    )
    def test_unsafe_back_values_are_dropped(self, client, owner, christmas, back):
        content = client.post(
            url("event_expected_recipients_window", christmas),
            {"days": "7", "back": back},
            **HTMX,
        ).content.decode()

        assert "evil.example" not in content
        assert "javascript:" not in content

    def test_local_back_value_is_kept(self, client, owner, christmas):
        content = client.post(
            url("event_expected_recipients_window", christmas),
            {"days": "7", "back": "/en/events/"},
            **HTMX,
        ).content.decode()

        assert 'name="back" value="/en/events/"' in content


class TestRemove:
    def test_remove_never_touches_gift_plans(self, client, owner, christmas):
        anna = PersonFactory(shared_with=[owner])
        service.add_people(owner, christmas, [anna])
        plan = RelationFactory(person=anna, event=christmas, due_date=date(2026, 12, 20))
        PermissionService.create_or_update_permission(
            owner, plan, permission_level=PermissionLevel.OWNER
        )

        response = client.post(
            url("event_expected_recipients_remove", christmas, person_id=anna.person_id),
            {"occurrence": "2026-12-25", "keep_manage_open": "1"},
            **HTMX,
        )

        assert response.status_code == 200
        assert service.expected_people(owner, christmas) == []
        assert Relation.objects.filter(pk=plan.pk).exists()
        # Still covered on the occurrence where they have a plan
        assert "Covered" in response.content.decode()

    def test_remove_someone_the_user_cannot_see(self, client, owner, christmas):
        hidden = PersonFactory()

        response = client.post(
            url("event_expected_recipients_remove", christmas, person_id=hidden.person_id)
        )

        assert response.status_code == 404


class TestRemoveGroup:
    def test_remove_a_group(self, client, owner, christmas):
        family = PersonGroupFactory(shared_with=[owner])
        service.add_groups(owner, christmas, [family])

        response = client.post(
            url("event_expected_recipients_remove_group", christmas, group_id=family.group_id),
            {"occurrence": "2026-12-25"},
        )

        assert response.status_code == 302
        assert response.url == detail_url(christmas, "2026-12-25")
        assert service.expected_groups(owner, christmas) == []

    def test_remove_a_group_the_user_cannot_see(self, client, owner, christmas):
        hidden = PersonGroupFactory()

        response = client.post(
            url("event_expected_recipients_remove_group", christmas, group_id=hidden.group_id)
        )

        assert response.status_code == 404


class TestWindow:
    def test_change_the_window(self, client, owner, christmas):
        response = client.post(url("event_expected_recipients_window", christmas), {"days": "7"})

        assert response.status_code == 302
        assert service.dashboard_window_days(owner, christmas) == 7

    @pytest.mark.parametrize("days", ["0", "366", "abc"])
    def test_invalid_window(self, client, owner, christmas, days):
        response = client.post(
            url("event_expected_recipients_window", christmas), {"days": days}, **HTMX
        )

        assert response.status_code == 422
        assert service.dashboard_window_days(owner, christmas) == 30


class TestAccess:
    @pytest.mark.parametrize(
        "name",
        [
            "event_expected_recipients_add",
            "event_expected_recipients_add_group",
            "event_expected_recipients_window",
        ],
    )
    def test_event_the_user_cannot_see(self, client, owner, name):
        hidden = EventFactory()

        assert client.post(url(name, hidden), {"days": "7"}).status_code == 404
        assert not ExpectedRecipientList.objects.exists()

    def test_birthday_event(self, client, owner):
        birthday = Event.objects.get_birthday_event()
        anna = PersonFactory(shared_with=[owner])

        response = client.post(
            url("event_expected_recipients_add", birthday), {"recipients": [typed(anna)]}
        )

        assert response.status_code == 404

    def test_login_required(self, client, christmas):
        client.logout()

        response = client.post(url("event_expected_recipients_add", christmas), {})

        assert response.status_code == 302
        assert "login" in response.url

    def test_a_viewer_of_the_event_manages_their_own_list(self, client, owner, christmas):
        other = UserFactory()
        PermissionService.create_or_update_permission(
            other, christmas, permission_level=PermissionLevel.VIEWER
        )
        anna = PersonFactory(shared_with=[owner, other])
        service.add_people(owner, christmas, [anna])
        client.force_login(other)

        client.post(url("event_expected_recipients_add", christmas), {"recipients": [typed(anna)]})
        client.post(url("event_expected_recipients_remove", christmas, person_id=anna.person_id))

        assert service.expected_people(owner, christmas) == [anna]
        assert service.expected_people(other, christmas) == []

    def test_a_viewer_of_the_event_cannot_remove_my_expected_group(self, client, owner, christmas):
        other = UserFactory()
        PermissionService.create_or_update_permission(
            other, christmas, permission_level=PermissionLevel.VIEWER
        )
        family = PersonGroupFactory(shared_with=[owner, other])
        service.add_groups(owner, christmas, [family])
        client.force_login(other)

        client.post(
            url("event_expected_recipients_remove_group", christmas, group_id=family.group_id)
        )

        assert service.expected_groups(owner, christmas) == [family]
        assert service.expected_groups(other, christmas) == []


class TestManageUi:
    def test_full_page_shows_the_controls(self, client, owner, christmas):
        anna = PersonFactory(first_name="Anna", shared_with=[owner])

        content = client.get(detail_url(christmas)).content.decode()

        assert "Expected recipients" in content
        assert url("event_expected_recipients_add", christmas) in content
        assert url("event_expected_recipients_add_group", christmas) in content
        assert url("event_expected_recipients_window", christmas) in content
        assert f'value="{typed(anna)}"' in content
        assert "<details" not in content

    def test_expected_groups_are_listed_with_a_remove_button(self, client, owner, christmas):
        family = PersonGroupFactory(name="Family", shared_with=[owner])
        service.add_groups(owner, christmas, [family])

        content = client.get(detail_url(christmas)).content.decode()

        assert 'aria-label="Remove Family from expected recipients"' in content
        remove_url = url(
            "event_expected_recipients_remove_group", christmas, group_id=family.group_id
        )
        assert remove_url in content
        assert 'aria-label="Create a gift plan for Family"' in content

    def test_always_expect_a_group(self, client, owner, christmas):
        family = PersonGroupFactory(shared_with=[owner])
        plan = RelationFactory(
            person=None, group=family, event=christmas, due_date=date(2026, 12, 20)
        )
        PermissionService.create_or_update_permission(
            owner, plan, permission_level=PermissionLevel.VIEWER
        )

        content = client.get(detail_url(christmas)).content.decode()

        assert f'name="recipients" value="{typed(family)}"' in content

    def test_panel_puts_the_controls_in_a_closed_section(self, client, owner, christmas):
        content = client.get(detail_url(christmas), **HTMX).content.decode()

        assert '<details class="event-recipients-manage">' in content
        assert "Manage expected recipients" in content
        assert f'hx-post="{url("event_expected_recipients_add", christmas)}"' in content

    def test_always_expect_only_on_recurring_events(self, client, owner, christmas):
        marie = PersonFactory(shared_with=[owner])
        plan = RelationFactory(person=marie, event=christmas, due_date=date(2026, 12, 20))
        PermissionService.create_or_update_permission(
            owner, plan, permission_level=PermissionLevel.VIEWER
        )

        content = client.get(detail_url(christmas)).content.decode()

        assert "Always expect" in content

        Event.objects.filter(pk=christmas.pk).update(
            schedule_type=Event.ScheduleType.ONE_TIME, recurrence=None, date=date(2026, 12, 25)
        )
        assert "Always expect" not in client.get(detail_url(christmas)).content.decode()

    def test_no_dashboard_window_on_an_undated_event(self, client, owner):
        someday = EventFactory(
            schedule_type=Event.ScheduleType.UNSCHEDULED,
            date=None,
            recurrence=None,
            shared_with=[owner],
        )

        content = client.get(detail_url(someday)).content.decode()

        assert url("event_expected_recipients_add", someday) in content
        assert url("event_expected_recipients_window", someday) not in content

    def test_birthday_event_has_no_controls(self, client, owner):
        birthday = Event.objects.get_birthday_event()

        content = client.get(detail_url(birthday)).content.decode()

        assert "Expected recipients" not in content
        assert "Manage expected recipients" not in content
