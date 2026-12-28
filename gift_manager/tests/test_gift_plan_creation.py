"""The single form of a new gift plan, which may create the person, gift and event it needs."""

import re
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.urls import reverse
from django.utils.html import escape

from gift_manager.forms import RelationForm
from gift_manager.forms import decode_email
from gift_manager.gift_plan_creation import GiftPlanCreateForm
from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import Relation
from gift_manager.services import PermissionService
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

HTMX = {"HTTP_HX_REQUEST": "true"}

NEW_PERSON = {
    "new_person-first_name": "Anna",
    "new_person-family_name": "Martin",
    "new_person-email_address": "anna@example.com",
    "new_person-birthday_day": "4",
    "new_person-birthday_month": "5",
    "new_person-notes": "Likes tea",
}
NEW_GIFT = {
    "new_gift-name": "Scarf",
    "new_gift-comment": "Wool",
    "new_gift-url": "https://example.com/scarf",
    "new_gift-price": "19.90",
}
NEW_EVENT = {
    "new_event-name": "Housewarming",
    "new_event-schedule_type": "one_time",
    "new_event-date": "2030-05-04",
}
# What a browser without JavaScript sends for the new objects that are left alone
BLANK_NEW_OBJECTS = {
    **dict.fromkeys(
        (
            "new_person-first_name",
            "new_person-family_name",
            "new_person-email_address",
            "new_person-birthday_day",
            "new_person-birthday_month",
            "new_person-birthday_year",
            "new_person-notes",
            "new_gift-name",
            "new_gift-comment",
            "new_gift-url",
            "new_gift-price",
            "new_event-name",
            "new_event-comment",
            "new_event-date",
            "new_event-recurrence",
        ),
        "",
    ),
    "new_event-schedule_type": "one_time",
}


@pytest.fixture
def url():
    return reverse("gift_manager:relation_create")


@pytest.fixture
def person(user):
    return PersonFactory(first_name="Ada", family_name="Lovelace", shared_with=[user])


@pytest.fixture
def gift(user):
    return GiftFactory(name="Book", shared_with=[user])


def _key(person) -> str:
    return f"person:{person.person_id}"


def _plan(**fields) -> dict:
    return {"status": RelationStatus.IDEA, **fields}


def _own(user, obj):
    PermissionService.create_or_update_permission(user, obj, permission_level=PermissionLevel.OWNER)
    return obj


def _nothing_is_created() -> bool:
    return not (
        Relation.objects.exists()
        or Person.objects.filter(first_name="Anna").exists()
        or Gift.objects.filter(name="Scarf").exists()
        or Event.objects.filter(name="Housewarming").exists()
    )


class TestExistingObjects:
    def test_a_plan_is_created_from_the_lists(self, authenticated_client, url, user, person, gift):
        event = EventFactory(shared_with=[user], date=date(2030, 12, 25))

        response = authenticated_client.post(
            url,
            _plan(
                recipient=_key(person),
                gift=gift.pk,
                event=event.pk,
                comment="Wrap it",
                **BLANK_NEW_OBJECTS,
            ),
        )

        assert response.status_code == 302, response.context["form"].errors
        plan = Relation.objects.get()
        assert (plan.person, plan.gift, plan.event) == (person, gift, event)
        assert (plan.gift_date, plan.comment) == (date(2030, 12, 25), "Wrap it")
        assert PermissionService.get_permission(plan, user) == PermissionLevel.OWNER
        assert Gift.objects.count() == 1

    def test_the_event_is_optional(self, authenticated_client, url, person, gift):
        authenticated_client.post(url, _plan(recipient=_key(person), gift=gift.pk))

        assert Relation.objects.get().event is None

    def test_a_group_can_be_the_recipient(self, authenticated_client, url, user, gift):
        group = PersonGroupFactory(shared_with=[user])

        authenticated_client.post(url, _plan(recipient=f"group:{group.group_id}", gift=gift.pk))

        assert Relation.objects.get().group == group

    def test_a_recipient_and_a_gift_are_needed(self, user):
        form = GiftPlanCreateForm(_plan(**BLANK_NEW_OBJECTS), user=user)

        assert not form.is_valid()
        assert form.errors["recipient"] == ["Select a recipient."]
        assert form.errors["gift"] == ["Choose a gift or name a new one."]
        assert "event" not in form.errors

    @pytest.mark.parametrize("name", ["recipient", "gift", "event"])
    def test_an_object_of_someone_else_is_refused(self, user, person, gift, name):
        data = _plan(recipient=_key(person), gift=gift.pk)
        data[name] = {
            "recipient": lambda: _key(PersonFactory()),
            "gift": lambda: GiftFactory().pk,
            "event": lambda: EventFactory().pk,
        }[name]()

        form = GiftPlanCreateForm(data, user=user)

        assert not form.is_valid()
        assert name in form.errors


class TestNewObjects:
    def test_all_three_are_created_with_all_their_data(self, authenticated_client, url, user):
        groups = [_own(user, PersonGroupFactory()) for _ in range(2)]
        tags = [_own(user, GiftTagFactory()) for _ in range(2)]

        response = authenticated_client.post(
            url,
            _plan(
                **NEW_PERSON,
                **NEW_GIFT,
                **NEW_EVENT,
                **{
                    "new_person-groups": [group.pk for group in groups],
                    "new_person-interests": [tag.pk for tag in tags],
                    "new_gift-tags": [tag.pk for tag in tags],
                    "new_event-comment": "At their place",
                },
            ),
        )

        assert response.status_code == 302, response.context["form"].errors
        person = Person.objects.get(first_name="Anna")
        assert (person.family_name, person.notes) == ("Martin", "Likes tea")
        assert decode_email(person.email_address) == "anna@example.com"
        assert (person.birthday_day, person.birthday_month) == (4, 5)
        assert set(person.groups.all()) == set(groups)
        assert set(person.interests.all()) == set(tags)
        gift = Gift.objects.get(name="Scarf")
        assert (gift.comment, gift.url) == ("Wool", "https://example.com/scarf")
        assert gift.price == Decimal("19.90")
        assert set(gift.tags.all()) == set(tags)
        event = Event.objects.get(name="Housewarming")
        assert (event.date, event.is_one_time) == (date(2030, 5, 4), True)
        assert event.comment == "At their place"
        plan = Relation.objects.get()
        assert (plan.person, plan.gift, plan.event) == (person, gift, event)
        assert plan.occasion_date == plan.gift_date == date(2030, 5, 4)
        assert plan.effective_price == Decimal("19.90")
        for obj in (person, gift, event, plan):
            assert PermissionService.get_permission(obj, user) == PermissionLevel.OWNER

    def test_a_name_is_enough_for_a_person_and_a_gift(self, user):
        form = GiftPlanCreateForm(
            _plan(**{"new_person-first_name": "Anna", "new_gift-name": "  Scarf "}), user=user
        )

        assert form.is_valid(), form.errors
        plan = form.save()
        assert (plan.person.first_name, plan.gift.name) == ("Anna", "Scarf")

    def test_the_gift_day_of_a_new_event_can_be_another_one(self, user, person, gift):
        form = GiftPlanCreateForm(
            _plan(recipient=_key(person), gift=gift.pk, gift_date="2030-05-06", **NEW_EVENT),
            user=user,
        )

        assert form.is_valid(), form.errors
        plan = form.save()
        assert (plan.occasion_date, plan.gift_date) == (date(2030, 5, 4), date(2030, 5, 6))

    def test_a_plan_for_the_birthday_of_a_new_person_gets_its_date(self, user, gift):
        birthday = Event.objects.get_birthday_event()
        form = GiftPlanCreateForm(_plan(gift=gift.pk, event=birthday.pk, **NEW_PERSON), user=user)

        assert form.is_valid(), form.errors
        plan = form.save()
        assert (plan.occasion_date.day, plan.occasion_date.month) == (4, 5)
        assert plan.gift_date == plan.occasion_date

    @pytest.mark.parametrize(
        ("name", "missing", "field"),
        [
            ("new_person", "new_person-first_name", "first_name"),
            ("new_gift", "new_gift-name", "name"),
            ("new_event", "new_event-name", "name"),
            ("new_event", "new_event-date", "date"),
        ],
    )
    def test_what_is_typed_without_the_needed_field_is_reported(self, user, name, missing, field):
        data = _plan(**NEW_PERSON, **NEW_GIFT, **NEW_EVENT)
        data[missing] = " "

        form = GiftPlanCreateForm(data, user=user)

        assert not form.is_valid()
        assert field in getattr(form, name).errors

    @pytest.mark.parametrize(
        ("chooser", "new_object"),
        [("recipient", NEW_PERSON), ("gift", NEW_GIFT), ("event", NEW_EVENT)],
    )
    def test_choosing_one_and_describing_a_new_one_is_refused(
        self, user, person, gift, chooser, new_object
    ):
        event = EventFactory(shared_with=[user])
        data = _plan(recipient=_key(person), gift=gift.pk, event=event.pk, **new_object)

        form = GiftPlanCreateForm(data, user=user)

        assert not form.is_valid()
        assert form.errors == {chooser: ["Choose one in the list or create a new one, not both."]}

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("new_person-email_address", "not an address"),
            ("new_person-groups", lambda: PersonGroupFactory().pk),
            ("new_person-interests", lambda: GiftTagFactory().pk),
            ("new_gift-url", "not a link"),
            ("new_gift-tags", lambda: GiftTagFactory().pk),
            ("new_event-recurrence", "never"),
        ],
    )
    def test_an_error_in_a_new_object_creates_nothing_and_opens_it(
        self, authenticated_client, url, name, value
    ):
        data = _plan(**{**NEW_PERSON, **NEW_GIFT, **NEW_EVENT})
        data[name] = value() if callable(value) else value

        response = authenticated_client.post(url, data, **HTMX)

        assert response.status_code == 422
        assert _nothing_is_created()
        prefix, field = name.split("-")
        new_object = getattr(response.context["form"], prefix)
        [error] = new_object.errors[field]
        assert new_object.details_open
        summary = response.content.decode().split("form-error-summary")[1].split("</ul>")[0]
        assert f'href="#id_{name}"' in summary or "schedule" in name
        assert escape(error) in summary

    def test_an_error_in_the_plan_creates_nothing(self, authenticated_client, url):
        data = _plan(price="-1", **NEW_PERSON, **NEW_GIFT, **NEW_EVENT)

        response = authenticated_client.post(url, data)

        assert "price" in response.context["form"].errors
        assert response.context["form"].details_open
        assert _nothing_is_created()

    def test_a_failure_while_saving_the_plan_leaves_nothing_behind(self, user):
        form = GiftPlanCreateForm(_plan(**NEW_PERSON, **NEW_GIFT, **NEW_EVENT), user=user)
        assert form.is_valid()

        with patch.object(Relation, "save", side_effect=RuntimeError), pytest.raises(RuntimeError):
            form.save()

        assert _nothing_is_created()

    def test_saving_twice_creates_the_objects_once(self, user):
        form = GiftPlanCreateForm(_plan(**NEW_PERSON, **NEW_GIFT, **NEW_EVENT), user=user)
        assert form.is_valid()

        form.save(commit=False)
        form.save()

        assert Person.objects.filter(first_name="Anna").count() == 1
        assert Gift.objects.count() == 1

    def test_sharing_the_plan_shares_what_it_creates(self, authenticated_client, url, user):
        friend = UserFactory(username="friend")
        user.profile.friends.add(friend.profile)
        data = _plan(**NEW_PERSON, **NEW_GIFT, **NEW_EVENT)
        data[f"share_with_{friend.pk}"] = PermissionLevel.VIEWER

        authenticated_client.post(url, data)

        plan = Relation.objects.get()
        for obj in (plan, plan.person, plan.gift, plan.event):
            assert PermissionService.get_permission(obj, friend) == PermissionLevel.VIEWER

    def test_the_sharing_is_kept_when_the_form_comes_back(self, authenticated_client, url, user):
        friend = UserFactory(username="friend")
        user.profile.friends.add(friend.profile)
        share = {f"share_with_{friend.pk}": PermissionLevel.EDITOR}

        response = authenticated_client.post(url, _plan(**share), **HTMX)

        assert response.status_code == 422
        content = response.content.decode()
        assert f'<option value="{PermissionLevel.EDITOR:d}" selected>' in content
        assert "data-summary-private hidden>" in content
        assert "data-summary-shared>" in content

    def test_editing_a_plan_only_offers_existing_objects(self, user, person, gift):
        plan = RelationFactory(person=person, gift=gift, shared_with=[user])

        form = RelationForm({**_plan(recipient=_key(person)), **NEW_GIFT}, instance=plan, user=user)

        assert not form.is_valid()
        assert "gift" in form.errors


def test_the_surprise_of_a_plan_opened_from_ones_own_page_is_kept(authenticated_client, user, gift):
    own_person = _own(user, PersonFactory(account=user))
    friend = _own(user, PersonFactory(account=UserFactory()))
    url = reverse("gift_manager:person_relation_create", kwargs={"pk": own_person.person_id})

    authenticated_client.post(
        url, _plan(recipient=_key(friend), gift=gift.pk, is_surprise="on"), **HTMX
    )

    assert Relation.objects.get(person=friend).is_surprise is True


class TestPage:
    def test_the_details_are_folded_and_summed_up(self, authenticated_client, url):
        content = authenticated_client.get(url).content.decode()

        details = content.split("data-plan-details")[1]
        assert not details.startswith(" open")
        summary = re.sub(r"<[^>]+>|\s+", " ", details.split("</summary>")[0])
        assert "Idea" in summary
        assert "not shared" in summary
        assert 'name="comment"' in content.split("data-plan-details")[0]
        assert 'name="status"' in details

    @pytest.mark.parametrize(
        ("chooser", "is_marked"), [("recipient", True), ("gift", True), ("event", False)]
    )
    def test_what_is_needed_is_marked(self, authenticated_client, url, chooser, is_marked):
        content = authenticated_client.get(url).content.decode()

        label = re.search(rf'<label for="id_{chooser}".*?</label>', content, re.DOTALL)[0]
        assert ("required" in label) == is_marked

    def test_the_gift_day_is_a_detail_until_there_is_an_event(
        self, authenticated_client, url, user
    ):
        content = authenticated_client.get(url).content.decode()
        assert content.index("data-plan-details") < content.index('name="gift_date"')

        event = EventFactory(shared_with=[user], date=date(2030, 12, 25))
        form = GiftPlanCreateForm(initial={"event": event.pk}, user=user)
        assert form.has_event

    def test_a_surprise_is_told_for_a_linked_recipient(self, authenticated_client, url, user):
        recipient = PersonFactory(account=UserFactory(), shared_with=[user])

        content = authenticated_client.get(url, {"recipient": _key(recipient)}).content.decode()

        assert "data-summary-surprise>" in content
        assert "data-summary-surprise hidden>" in authenticated_client.get(url).content.decode()

    def test_a_folded_value_that_is_not_summed_up_opens_the_details(self, user, person, gift):
        plan = RelationFactory(person=person, gift=gift, price=12, shared_with=[user])

        form = GiftPlanCreateForm(initial={"price": plan.price}, user=user)

        assert form.details_open
        assert not GiftPlanCreateForm(user=user).details_open

    def test_the_browser_never_requires_a_new_object(self, authenticated_client, url):
        content = authenticated_client.get(url).content.decode()

        for tag in re.findall(r"<(?:input|select|textarea)[^>]*name=\"new_[^>]*>", content):
            assert " required" not in tag

    def test_the_only_tags_and_groups_offered_are_accessible(self, user):
        mine, other = _own(user, GiftTagFactory()), GiftTagFactory()

        form = GiftPlanCreateForm(user=user)

        for field in (form.new_gift.fields["tags"], form.new_person.fields["interests"]):
            assert mine in field.queryset
            assert other not in field.queryset


class TestLinks:
    def test_a_link_can_describe_a_new_gift_and_a_new_person(self, authenticated_client, url):
        response = authenticated_client.get(
            url,
            {
                "new_gift-name": "Lamp",
                "new_gift-url": "https://example.com/lamp",
                "new_gift-price": "24.99",
                "new_person-first_name": "Bob",
                "status": "3",
            },
        )

        form = response.context["form"]
        assert form.new_gift.is_requested
        assert form.new_gift["price"].value() == "24.99"
        assert form.new_gift.details_open
        assert form.new_person["first_name"].value() == "Bob"
        assert form["status"].value() == RelationStatus.IDEA

    @pytest.mark.parametrize("kind", ["person", "person_group", "gift"])
    def test_the_page_of_an_object_opens_the_form_with_it(self, authenticated_client, user, kind):
        obj, pk, chooser, value = {
            "person": lambda o: (o, o.person_id, "recipient", _key(o)),
            "person_group": lambda o: (o, o.group_id, "recipient", f"group:{o.group_id}"),
            "gift": lambda o: (o, o.gift_id, "gift", o.pk),
        }[kind](
            {"person": PersonFactory, "person_group": PersonGroupFactory, "gift": GiftFactory}[
                kind
            ](shared_with=[user])
        )
        link = reverse(f"gift_manager:{kind}_relation_create", args=[pk])

        response = authenticated_client.get(link)
        assert response.context["form"][chooser].value() == value
        assert response.context["form_action_url"] == link

        data = {**_plan(**NEW_PERSON, **NEW_GIFT), chooser: value}
        prefix = "new_gift-" if chooser == "gift" else "new_person-"
        data = {name: value for name, value in data.items() if not name.startswith(prefix)}
        response = authenticated_client.post(link, data)

        assert response.status_code == 302, response.context["form"].errors
        assert response.url.startswith(reverse(f"gift_manager:{kind}_detail", args=[pk]))
        assert obj in (Relation.objects.get().recipient, Relation.objects.get().gift)

    @pytest.mark.parametrize(
        ("kind", "factory", "pk_name"),
        [
            ("person", PersonFactory, "person_id"),
            ("person_group", PersonGroupFactory, "group_id"),
            ("gift", GiftFactory, "gift_id"),
        ],
    )
    def test_the_page_of_an_inaccessible_object_is_not_found(
        self, authenticated_client, kind, factory, pk_name
    ):
        link = reverse(f"gift_manager:{kind}_relation_create", args=[getattr(factory(), pk_name)])

        assert authenticated_client.get(link).status_code == 404
        assert authenticated_client.post(link, _plan()).status_code == 404

    def test_one_button_leads_to_the_form(self, authenticated_client, url):
        for page in ("home", "relations", "relation_advanced_list"):
            content = authenticated_client.get(reverse(f"gift_manager:{page}")).content.decode()
            assert f'href="{url}"' in content
            assert "guided" not in content.lower()


class TestDatesOfANewEvent:
    @pytest.fixture
    def dates_url(self):
        return reverse("gift_manager:gift_plan_dates")

    def test_the_gift_day_follows_the_date_of_the_event(self, authenticated_client, dates_url):
        content = authenticated_client.get(dates_url, NEW_EVENT, **HTMX).content.decode()

        main, without_event = content.split('id="gift-day-without-event"')
        assert re.search(r'name="gift_date"[^>]*value="2030-05-04"', main) or re.search(
            r'value="2030-05-04"[^>]*name="gift_date"', main
        )
        assert "gift_date" not in without_event

    def test_a_repeating_event_offers_its_occasions(self, authenticated_client, dates_url):
        data = {
            **NEW_EVENT,
            "new_event-schedule_type": "recurring",
            "new_event-recurrence": "yearly",
        }

        content = authenticated_client.get(dates_url, data, **HTMX).content.decode()

        assert "Housewarming 2030" in content

    def test_the_gift_day_is_a_detail_while_the_event_has_no_date(
        self, authenticated_client, dates_url
    ):
        content = authenticated_client.get(
            dates_url, {**NEW_EVENT, "new_event-date": ""}, **HTMX
        ).content.decode()

        main, without_event = content.split('id="gift-day-without-event"')
        assert 'name="gift_date"' not in main
        assert 'name="gift_date"' in without_event
