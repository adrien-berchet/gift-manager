import re
import uuid
from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from gift_manager.models import Event
from gift_manager.models import GiftSuggestion
from gift_manager.models import GiftSuggestionGeneration
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.suggestions.service import budget_label
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory
from gift_manager.tests.suggestions.conftest import FakeAIClient

pytestmark = pytest.mark.django_db


def _share(user, obj, level=PermissionLevel.VIEWER):
    create_or_update_permission(user, obj, permission_level=level)


@pytest.fixture
def user():
    return UserFactory()


@pytest.fixture
def client(user):
    c = Client()
    c.force_login(user)
    return c


def test_person_detail_page_renders_placeholder(client, user):
    person = PersonFactory()
    _share(user, person, level=PermissionLevel.VIEWER)

    detail_url = reverse("gift_manager:person_detail", kwargs={"pk": person.person_id})
    suggestions_url = reverse("gift_manager:person_suggestions", kwargs={"pk": person.person_id})

    # Full page
    res_full = client.get(detail_url)
    assert res_full.status_code == 200
    assert "data-gift-suggestions-section" in res_full.content.decode()
    assert suggestions_url in res_full.content.decode()

    # HTMX partial
    res_partial = client.get(detail_url, HTTP_HX_REQUEST="true")
    assert res_partial.status_code == 200
    assert "data-gift-suggestions-section" in res_partial.content.decode()
    assert suggestions_url in res_partial.content.decode()


def test_group_detail_page_renders_placeholder(client, user):
    group = PersonGroupFactory()
    _share(user, group, level=PermissionLevel.VIEWER)

    detail_url = reverse("gift_manager:person_group_detail", kwargs={"pk": group.group_id})
    suggestions_url = reverse(
        "gift_manager:person_group_suggestions", kwargs={"pk": group.group_id}
    )

    # Full page
    res_full = client.get(detail_url)
    assert res_full.status_code == 200
    assert "data-gift-suggestions-section" in res_full.content.decode()
    assert suggestions_url in res_full.content.decode()

    # HTMX partial
    res_partial = client.get(detail_url, HTTP_HX_REQUEST="true")
    assert res_partial.status_code == 200
    assert "data-gift-suggestions-section" in res_partial.content.decode()
    assert suggestions_url in res_partial.content.decode()


def test_suggestions_partial_lists_ranked_items_with_reason(client, user):
    tag = GiftTagFactory(name="Books")
    _share(user, tag)

    person = PersonFactory()
    person.interests.add(tag)
    _share(user, person)

    gift = GiftFactory(name="Great Novel", tags=[tag])
    _share(user, gift)

    url = reverse("gift_manager:person_suggestions", kwargs={"pk": person.person_id})
    res = client.get(url)
    assert res.status_code == 200
    content = res.content.decode()

    assert "data-gift-suggestions" in content
    assert "Great Novel" in content
    assert "From your gifts" in content
    assert "Matches their interests: Books" in content
    assert "data-suggestion-accept" in content
    assert "data-suggestion-dismiss" in content


def test_show_more_returns_next_items_only(client, user):
    tag = GiftTagFactory(name="Tag")
    _share(user, tag)

    person = PersonFactory()
    person.interests.add(tag)
    _share(user, person)

    gifts = [GiftFactory(name=f"Gift {i}", tags=[tag]) for i in range(7)]
    for g in gifts:
        _share(user, g)

    url = reverse("gift_manager:person_suggestions", kwargs={"pk": person.person_id})

    # Page 1 (offset=0): returns section with 5 items + show more button
    res1 = client.get(url)
    assert res1.status_code == 200
    c1 = res1.content.decode()
    assert "data-gift-suggestions" in c1
    assert "data-suggestion-show-more" in c1

    # Page 2 (offset=5): returns only the items template
    res2 = client.get(url, {"offset": 5})
    assert res2.status_code == 200
    c2 = res2.content.decode()
    # Does NOT include the outer section wrapper
    assert "data-gift-suggestions=" not in c2 and 'data-gift-suggestions"' not in c2
    assert "data-gift-suggestions " not in c2 and "data-gift-suggestions>" not in c2
    # Has 2 items
    assert c2.count('data-suggestion-source="catalogue"') == 2
    # No more next page
    assert "data-suggestion-show-more" not in c2


@pytest.mark.parametrize(
    "level",
    [PermissionLevel.OWNER, PermissionLevel.EDITOR, PermissionLevel.VIEWER],
)
def test_permission_matrix_allows_access(client, user, level):
    person = PersonFactory()
    _share(user, person, level=level)

    tag = GiftTagFactory(name="Tag")
    _share(user, tag)
    person.interests.add(tag)

    gift = GiftFactory(tags=[tag])
    _share(user, gift)

    url = reverse("gift_manager:person_suggestions", kwargs={"pk": person.person_id})
    res = client.get(url)
    assert res.status_code == 200
    assert gift.name in res.content.decode()


def test_reason_never_mentions_data_from_unshared_plans(client, user):
    secret_tag = GiftTagFactory(name="Secret Tag")
    _share(user, secret_tag)

    person = PersonFactory()
    _share(user, person)

    other_user = UserFactory()
    other_person = PersonFactory()
    unshared_gift = GiftFactory(tags=[secret_tag])
    unshared_plan = RelationFactory(
        person=other_person, gift=unshared_gift, status=RelationStatus.GIVEN, reaction_rating=5
    )
    _share(other_user, unshared_plan, level=PermissionLevel.OWNER)

    candidate = GiftFactory(tags=[secret_tag])
    _share(user, candidate)

    url = reverse("gift_manager:person_suggestions", kwargs={"pk": person.person_id})
    res = client.get(url)
    assert res.status_code == 200
    assert "Secret Tag" not in res.content.decode()


def test_accept_htmx_returns_section_and_list_update_trigger(client, user):
    tag = GiftTagFactory(name="Tag")
    _share(user, tag)

    person = PersonFactory()
    person.interests.add(tag)
    _share(user, person)

    gift = GiftFactory(tags=[tag])
    _share(user, gift)

    accept_url = reverse("gift_manager:person_suggestion_accept", kwargs={"pk": person.person_id})
    res = client.post(
        accept_url,
        {"gift": str(gift.gift_id)},
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200
    assert "data-gift-suggestions" in res.content.decode()
    assert "list:update" in res.headers.get("HX-Trigger", "")


def test_accept_full_page_surface_refreshes(client, user):
    tag = GiftTagFactory(name="Tag")
    _share(user, tag)

    person = PersonFactory()
    person.interests.add(tag)
    _share(user, person)

    gift = GiftFactory(tags=[tag])
    _share(user, gift)

    accept_url = reverse("gift_manager:person_suggestion_accept", kwargs={"pk": person.person_id})
    res = client.post(
        accept_url,
        {"gift": str(gift.gift_id), "surface": "page"},
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code in {200, 204}
    assert res.headers.get("HX-Refresh") == "true"


def test_accept_without_htmx_redirects_to_detail(client, user):
    tag = GiftTagFactory(name="Tag")
    _share(user, tag)

    person = PersonFactory()
    person.interests.add(tag)
    _share(user, person)

    gift = GiftFactory(tags=[tag])
    _share(user, gift)

    accept_url = reverse("gift_manager:person_suggestion_accept", kwargs={"pk": person.person_id})
    res = client.post(accept_url, {"gift": str(gift.gift_id)})
    assert res.status_code == 302
    assert res.url == reverse("gift_manager:person_detail", kwargs={"pk": person.person_id})


def test_dismiss_removes_item_from_section(client, user):
    tag = GiftTagFactory(name="Tag")
    _share(user, tag)

    person = PersonFactory()
    person.interests.add(tag)
    _share(user, person)

    gift = GiftFactory(name="Dismissible", tags=[tag])
    _share(user, gift)

    dismiss_url = reverse("gift_manager:person_suggestion_dismiss", kwargs={"pk": person.person_id})
    res = client.post(
        dismiss_url,
        {"gift": str(gift.gift_id)},
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200
    assert "Dismissible" not in res.content.decode()


def test_post_with_malformed_uuid_is_404(client, user):
    person = PersonFactory()
    _share(user, person)

    accept_url = reverse("gift_manager:person_suggestion_accept", kwargs={"pk": person.person_id})
    res = client.post(accept_url, {"gift": "not-a-uuid"})
    assert res.status_code == 404


def test_section_is_translated_in_french(client, user):
    from django.conf import settings
    from django.utils import translation

    try:
        tag = GiftTagFactory(name="Tag")
        _share(user, tag)

        person = PersonFactory()
        person.interests.add(tag)
        _share(user, person)

        gift = GiftFactory(tags=[tag])
        _share(user, gift)

        url = f"/fr/persons/{person.person_id}/suggestions/"
        res = client.get(url)
        assert res.status_code == 200
        content = res.content.decode()
        assert "Ajouter comme idée" in content
        assert "Parmi vos cadeaux" in content
        assert "Ignorer" in content
    finally:
        translation.activate(settings.LANGUAGE_CODE)


def test_section_includes_ai_placeholder_only_when_enabled(client, user, monkeypatch):
    person = PersonFactory()
    _share(user, person)

    url = reverse("gift_manager:person_suggestions", kwargs={"pk": person.person_id})

    # 1. AI disabled -> no AI placeholder
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: None)
    res_disabled = client.get(url)
    assert res_disabled.status_code == 200
    assert "data-gift-suggestions-ai" not in res_disabled.content.decode()

    # 2. AI enabled -> AI placeholder with hx-get and loading
    fake = FakeAIClient()
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)
    res_enabled = client.get(url)
    assert res_enabled.status_code == 200
    content = res_enabled.content.decode()
    assert "data-gift-suggestions-ai" in content
    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})
    assert f'hx-get="{ideas_url}"' in content
    assert 'hx-trigger="load"' in content
    assert "Loading…" in content or "Chargement" in content


def test_ideas_get_does_not_generate_and_post_generates(client, user, monkeypatch):
    person = PersonFactory()
    _share(user, person)

    canned = {
        "ideas": [
            {
                "name": "Canned Idea",
                "description": "A wonderful thought",
                "reason": "Because they like it",
                "tags": [],
            }
        ]
    }
    fake = FakeAIClient(canned_responses=[canned])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})

    # First GET does not trigger generation; renders empty prompt and generate button
    res1 = client.get(ideas_url)
    assert res1.status_code == 200
    content1 = res1.content.decode()
    assert "data-gift-suggestions-ai" in content1
    assert "Ask for AI suggestions tailored to this recipient." in content1
    assert "Generate ideas" in content1
    assert "data-suggestion-more-ideas" in content1
    assert "data-no-button-loading" in content1
    assert "Generating ideas with AI…" in content1
    assert len(fake.calls) == 0

    # POST triggers generation
    res_post = client.post(ideas_url, data={"count": "1"})
    assert res_post.status_code == 200
    content_post = res_post.content.decode()
    assert "Canned Idea" in content_post
    assert 'data-suggestion-source="ai"' in content_post
    assert "Add ideas" in content_post
    assert len(fake.calls) == 1

    # Second GET renders generated ideas without triggering another call
    res2 = client.get(ideas_url)
    assert res2.status_code == 200
    content2 = res2.content.decode()
    assert "Canned Idea" in content2
    assert len(fake.calls) == 1


def test_ideas_steering_controls_rendered_and_submitted(client, user, monkeypatch):
    import datetime as dt

    today = dt.date.today()
    bday_date = today + dt.timedelta(days=20)
    person = PersonFactory(
        birthday_day=bday_date.day,
        birthday_month=bday_date.month,
        birthday_year=2000,
    )
    _share(user, person)

    canned = {
        "ideas": [
            {
                "name": "Santoku Knife",
                "description": "High quality kitchen knife",
                "reason": "Great for cooking",
                "tags": [],
            }
        ]
    }
    fake = FakeAIClient(canned_responses=[canned])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})

    # GET renders steering controls with Any occasion first and preselected by default
    res_get = client.get(ideas_url)
    assert res_get.status_code == 200
    content_get = res_get.content.decode()
    assert 'name="occasion"' in content_get
    assert 'value="Birthday"' in content_get
    any_occ_pos = content_get.index(f'id="ai_occ_{person.pk}_any"')
    first_occ_pos = content_get.index(f'id="ai_occ_{person.pk}_1"')
    assert any_occ_pos < first_occ_pos
    assert "checked>" in content_get[any_occ_pos:first_occ_pos]
    assert 'name="budget"' in content_get
    assert 'value="30_75"' in content_get
    assert 'name="hint"' in content_get

    # POST submits occasion, budget, and hint
    res_post = client.post(
        ideas_url,
        data={
            "count": "1",
            "occasion": "Birthday",
            "budget": "30_75",
            "hint": "loves Japanese cooking",
        },
    )
    assert res_post.status_code == 200
    content_post = res_post.content.decode()
    assert "Santoku Knife" in content_post
    assert 'value="30_75"' in content_post
    assert "loves Japanese cooking" in content_post
    assert len(fake.calls) == 1
    call_payload = fake.calls[0]["payload"]
    assert call_payload["occasion"] == "Birthday"
    assert call_payload["budget"] == {"currency": "EUR", "min": 30, "max": 75}
    assert call_payload["user_hint"] == "loves Japanese cooking"


def test_ideas_steering_invalid_occasion_and_long_hint_handled(client, user, monkeypatch):
    person = PersonFactory(birthday_day=None, birthday_month=None)
    _share(user, person)

    canned = {"ideas": [{"name": "Book", "description": "D", "reason": "R", "tags": []}]}
    fake = FakeAIClient(canned_responses=[canned])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})

    # Post with occasion not in upcoming occasions, invalid budget, and hint > 120 chars
    long_hint = "x" * 150
    res = client.post(
        ideas_url,
        data={
            "count": "1",
            "occasion": "Unshared Secret Event",
            "budget": "invalid_budget",
            "hint": long_hint,
        },
    )
    assert res.status_code == 200
    content = res.content.decode()
    assert f'id="ai_budget_{person.pk}_any"' in content
    assert len(fake.calls) == 1
    call_payload = fake.calls[0]["payload"]
    assert "occasion" not in call_payload
    assert "budget" not in call_payload
    assert len(call_payload["user_hint"]) == 120
    assert f'value="{"x" * 120}"' in content


def test_more_ideas_post_adds_batch(client, user, monkeypatch):
    person = PersonFactory()
    _share(user, person)

    batch1 = {"ideas": [{"name": "Idea One", "description": "D1", "reason": "R1", "tags": []}]}
    batch2 = {"ideas": [{"name": "Idea Two", "description": "D2", "reason": "R2", "tags": []}]}
    fake = FakeAIClient(canned_responses=[batch1, batch2])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})

    # Initial POST generates batch 1
    res1 = client.post(ideas_url, data={"count": "1"})
    assert res1.status_code == 200
    assert "Idea One" in res1.content.decode()

    # Second POST generates batch 2
    res2 = client.post(ideas_url, data={"count": "1"})
    assert res2.status_code == 200
    content2 = res2.content.decode()
    assert "Idea One" in content2
    assert "Idea Two" in content2
    assert len(fake.calls) == 2


def test_ai_failure_shows_notice_and_status_200(client, user, monkeypatch):
    from gift_manager.suggestions.ai.client import AICompletionError

    person = PersonFactory()
    _share(user, person)

    fake = FakeAIClient(error=AICompletionError("Provider unreachable"))
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})
    res = client.post(ideas_url, data={"budget": "30_75", "hint": "loves tea"})
    assert res.status_code == 200
    content = res.content.decode()
    assert "data-suggestion-notice" in content

    # The form is still there, with the choices made
    form = re.search(r"<form[^>]*data-ai-generate-form.*?</form>", content, re.DOTALL).group()
    assert re.search(r'value="30_75"[^>]*checked', form)
    assert 'value="loves tea"' in form


@pytest.mark.parametrize(
    ("notes", "shared_with_ai", "is_shown"),
    [("Allergic to wool", False, True), ("Allergic to wool", True, False), ("", False, False)],
)
def test_ideas_say_when_the_notes_are_not_used(
    client, user, monkeypatch, notes, shared_with_ai, is_shown
):
    person = PersonFactory(notes=notes)
    _share(user, person)
    user.profile.ai_share_person_notes = shared_with_ai
    user.profile.save()
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", FakeAIClient)

    content = client.get(
        reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})
    ).content.decode()

    assert ("data-unused-notes" in content) is is_shown


def test_the_unused_notes_are_not_revealed_to_the_person_they_describe(client, user, monkeypatch):
    person = PersonFactory(notes="Hard to please", account=user)
    _share(user, person)
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", FakeAIClient)

    response = client.get(
        reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})
    )

    assert "data-unused-notes" not in response.content.decode()


def _accept_an_idea_asked_for(client, user, person, monkeypatch, *, before_accepting=None, **asked):
    """Ask for an idea, accept it and return the new plan."""
    idea = {"name": "Santoku Knife", "description": "Sharp", "reason": "Cooks", "tags": []}
    fake = FakeAIClient(canned_responses=[{"ideas": [idea]}])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)
    urls = {"pk": person.person_id}
    client.post(reverse("gift_manager:person_suggestion_ideas", kwargs=urls), data=asked)
    if before_accepting:
        before_accepting()
    suggestion = GiftSuggestion.objects.get(user=user, name="Santoku Knife")
    client.post(
        reverse("gift_manager:person_suggestion_accept", kwargs=urls),
        data={"suggestion": suggestion.suggestion_id},
    )
    return Relation.objects.get(gift__name="Santoku Knife")


def test_an_accepted_idea_keeps_the_birthday_and_the_budget(client, user, monkeypatch):
    birthday = timezone.localdate() + timedelta(days=20)
    person = PersonFactory(birthday_day=birthday.day, birthday_month=birthday.month)
    _share(user, person)

    plan = _accept_an_idea_asked_for(
        client, user, person, monkeypatch, occasion="Birthday", budget="30_75"
    )

    assert plan.event.is_birthday
    assert (plan.occasion_date, plan.gift_date) == (birthday, birthday)
    assert plan.comment == "Budget: 30-75€"
    assert plan.price is None


def test_an_idea_asked_for_without_details_makes_a_bare_plan(client, user, monkeypatch):
    person = PersonFactory()
    _share(user, person)

    plan = _accept_an_idea_asked_for(client, user, person, monkeypatch)

    assert (plan.event, plan.gift_date, plan.comment) == (None, None, None)


def test_an_idea_accepted_after_its_event_does_not_take_it(client, user, monkeypatch):
    person = PersonFactory()
    _share(user, person)
    event = EventFactory(
        name="Housewarming",
        schedule_type=Event.ScheduleType.ONE_TIME,
        date=timezone.localdate() + timedelta(days=5),
    )
    _share(user, event)

    def let_the_event_pass():
        Event.objects.filter(pk=event.pk).update(date=timezone.localdate() - timedelta(days=1))

    plan = _accept_an_idea_asked_for(
        client,
        user,
        person,
        monkeypatch,
        before_accepting=let_the_event_pass,
        occasion="Housewarming",
    )

    assert GiftSuggestionGeneration.objects.get(user=user).event == event
    assert (plan.event, plan.gift_date) == (None, None)


def test_an_idea_accepted_after_the_birthday_is_not_for_the_next_one(client, user, monkeypatch):
    birthday = timezone.localdate() - timedelta(days=1)
    person = PersonFactory(birthday_day=birthday.day, birthday_month=birthday.month)
    _share(user, person)

    def let_the_birthday_pass():
        GiftSuggestionGeneration.objects.filter(user=user).update(
            event=Event.objects.get_birthday_event(),
            created_at=timezone.now() - timedelta(days=3),
        )

    plan = _accept_an_idea_asked_for(
        client,
        user,
        person,
        monkeypatch,
        before_accepting=let_the_birthday_pass,
    )

    assert (plan.event, plan.gift_date) == (None, None)


def test_an_idea_accepted_once_its_event_is_no_longer_shared_does_not_take_it(
    client, user, monkeypatch
):
    person = PersonFactory()
    _share(user, person)
    event = EventFactory(
        name="Housewarming",
        schedule_type=Event.ScheduleType.ONE_TIME,
        date=timezone.localdate() + timedelta(days=5),
    )
    _share(user, event)

    plan = _accept_an_idea_asked_for(
        client,
        user,
        person,
        monkeypatch,
        before_accepting=lambda: event.shared_with.remove(user),
        occasion="Housewarming",
    )

    assert GiftSuggestionGeneration.objects.get(user=user).event == event
    assert (plan.event, plan.gift_date) == (None, None)


@pytest.mark.parametrize(
    ("currency", "label"), [("EUR", "30-75€"), ("CAD", "30-75CA$"), ("CHF", "30-75\u00a0CHF")]
)
def test_the_budgets_are_in_the_currency_of_the_user(user, currency, label):
    user.profile.currency = currency

    assert budget_label(GiftSuggestionGeneration.Budget.FROM_30_TO_75, user) == label


def test_ai_idea_html_is_escaped(client, user, monkeypatch):
    person = PersonFactory()
    _share(user, person)

    canned = {
        "ideas": [
            {
                "name": "<script>alert('xss')</script>",
                "description": "<b>Safe Bold</b>",
                "reason": "<i>Italic</i>",
                "tags": [],
            }
        ]
    }
    fake = FakeAIClient(canned_responses=[canned])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})
    res = client.post(ideas_url)
    assert res.status_code == 200
    content = res.content.decode()
    assert "<script>alert('xss')</script>" not in content
    assert (
        "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in content
        or "&lt;script&gt;alert('xss')&lt;/script&gt;" in content
    )


def test_accept_ai_suggestion_creates_plan(client, user, monkeypatch):
    from gift_manager.models import Gift
    from gift_manager.models import GiftSuggestion
    from gift_manager.statuses import is_idea_status

    person = PersonFactory()
    _share(user, person)

    canned = {
        "ideas": [
            {
                "name": "Handmade Scarf",
                "description": "Warm winter scarf",
                "reason": "Loves winter clothing",
                "tags": [],
            }
        ]
    }
    fake = FakeAIClient(canned_responses=[canned])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})
    client.post(ideas_url)

    sugg = GiftSuggestion.objects.get(user=user, name="Handmade Scarf")
    accept_url = reverse("gift_manager:person_suggestion_accept", kwargs={"pk": person.person_id})

    # Accept via HTMX
    res = client.post(accept_url, {"suggestion": str(sugg.suggestion_id)}, HTTP_HX_REQUEST="true")
    assert res.status_code == 200

    sugg.refresh_from_db()
    assert sugg.state == GiftSuggestion.State.ACCEPTED
    assert sugg.gift is not None
    assert sugg.gift.name == "Handmade Scarf"

    from gift_manager.models import Relation

    gift = Gift.objects.get(name="Handmade Scarf")
    plan = Relation.objects.filter(gift=gift).first()
    assert plan is not None
    assert plan.person == person
    assert is_idea_status(plan.status)


def test_dismiss_ai_suggestion(client, user, monkeypatch):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory()
    _share(user, person)

    canned = {
        "ideas": [
            {
                "name": "Flying Kite",
                "description": "Outdoor toy",
                "reason": "Spring fun",
                "tags": [],
            }
        ]
    }
    fake = FakeAIClient(canned_responses=[canned])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})
    client.post(ideas_url)

    sugg = GiftSuggestion.objects.get(user=user, name="Flying Kite")
    dismiss_url = reverse("gift_manager:person_suggestion_dismiss", kwargs={"pk": person.person_id})

    res = client.post(dismiss_url, {"suggestion": str(sugg.suggestion_id)}, HTTP_HX_REQUEST="true")
    assert res.status_code == 200

    sugg.refresh_from_db()
    assert sugg.state == GiftSuggestion.State.DISMISSED


def _person_with_two_ai_ideas(client, user, monkeypatch):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory()
    _share(user, person)
    canned = {
        "ideas": [
            {"name": "Flying Kite", "description": "Outdoor toy", "reason": "Fun", "tags": []},
            {"name": "Star Atlas", "description": "A sky map", "reason": "Stars", "tags": []},
        ]
    }
    fake = FakeAIClient(canned_responses=[canned])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)
    client.post(reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id}))
    kite = GiftSuggestion.objects.get(user=user, name="Flying Kite")
    return person, kite


def _assert_ai_ideas_rendered_inline(content: str) -> None:
    # The ideas come with the section: loading them afterwards made the section below jump
    assert "data-gift-suggestions-ai" in content
    assert "Star Atlas" in content
    assert 'hx-trigger="load"' not in content
    assert "Loading…" not in content


def test_dismiss_renders_the_ai_ideas_with_the_section(client, user, monkeypatch):
    person, kite = _person_with_two_ai_ideas(client, user, monkeypatch)
    dismiss_url = reverse("gift_manager:person_suggestion_dismiss", kwargs={"pk": person.person_id})

    res = client.post(dismiss_url, {"suggestion": str(kite.suggestion_id)}, HTTP_HX_REQUEST="true")

    assert res.status_code == 200
    content = res.content.decode()
    _assert_ai_ideas_rendered_inline(content)
    assert "Flying Kite" not in content


def test_accept_renders_the_ai_ideas_with_the_section(client, user, monkeypatch):
    person, kite = _person_with_two_ai_ideas(client, user, monkeypatch)
    accept_url = reverse("gift_manager:person_suggestion_accept", kwargs={"pk": person.person_id})

    res = client.post(accept_url, {"suggestion": str(kite.suggestion_id)}, HTTP_HX_REQUEST="true")

    assert res.status_code == 200
    _assert_ai_ideas_rendered_inline(res.content.decode())


def test_section_refresh_renders_the_ai_ideas_with_the_section(client, user, monkeypatch):
    person, _kite = _person_with_two_ai_ideas(client, user, monkeypatch)
    url = reverse("gift_manager:person_suggestions", kwargs={"pk": person.person_id})

    # The first load keeps loading the ideas on their own; the section refreshes itself
    # (after a restore or a purge in the dismissed panel) with them
    first = client.get(url, HTTP_HX_REQUEST="true").content.decode()
    assert 'hx-trigger="load"' in first
    assert f'hx-get="{url}?refresh=1"' in first

    res = client.get(f"{url}?refresh=1", HTTP_HX_REQUEST="true")

    assert res.status_code == 200
    _assert_ai_ideas_rendered_inline(res.content.decode())


def test_dismiss_with_reason_and_comment(client, user, monkeypatch):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory()
    _share(user, person)

    canned = {
        "ideas": [
            {
                "name": "Paragliding Tandem",
                "description": "Flight experience",
                "reason": "Air sport",
                "tags": [],
            }
        ]
    }
    fake = FakeAIClient(canned_responses=[canned])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})
    client.post(ideas_url)

    sugg = GiftSuggestion.objects.get(user=user, name="Paragliding Tandem")
    dismiss_url = reverse("gift_manager:person_suggestion_dismiss", kwargs={"pk": person.person_id})

    res = client.post(
        dismiss_url,
        {
            "suggestion": str(sugg.suggestion_id),
            "reason": "already_owned_or_practiced",
            "comment": "Already a licensed solo pilot",
        },
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200

    sugg.refresh_from_db()
    assert sugg.state == GiftSuggestion.State.DISMISSED
    assert sugg.dismiss_reason == GiftSuggestion.DismissReason.ALREADY_OWNED_OR_PRACTICED
    assert sugg.dismiss_comment == "Already a licensed solo pilot"


def test_dismiss_with_invalid_reason_defaults_to_empty(client, user, monkeypatch):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory()
    _share(user, person)

    canned = {
        "ideas": [
            {
                "name": "Book",
                "description": "A novel",
                "reason": "Reading",
                "tags": [],
            }
        ]
    }
    fake = FakeAIClient(canned_responses=[canned])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})
    client.post(ideas_url)

    sugg = GiftSuggestion.objects.get(user=user, name="Book")
    dismiss_url = reverse("gift_manager:person_suggestion_dismiss", kwargs={"pk": person.person_id})

    res = client.post(
        dismiss_url,
        {
            "suggestion": str(sugg.suggestion_id),
            "reason": "completely_invalid_reason",
            "comment": "",
        },
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200

    sugg.refresh_from_db()
    assert sugg.state == GiftSuggestion.State.DISMISSED
    assert sugg.dismiss_reason == ""
    assert sugg.dismiss_comment == ""


def test_dismiss_with_comment_only_infers_custom_reason(client, user, monkeypatch):
    """Pressing Enter in the comment input submits comment with reason='', inferring custom."""
    from gift_manager.models import GiftSuggestion

    person = PersonFactory()
    _share(user, person)

    canned = {
        "ideas": [
            {
                "name": "Board Game",
                "description": "Fun game",
                "reason": "Social",
                "tags": [],
            }
        ]
    }
    fake = FakeAIClient(canned_responses=[canned])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})
    client.post(ideas_url)

    sugg = GiftSuggestion.objects.get(user=user, name="Board Game")
    dismiss_url = reverse("gift_manager:person_suggestion_dismiss", kwargs={"pk": person.person_id})

    res = client.post(
        dismiss_url,
        {
            "suggestion": str(sugg.suggestion_id),
            "reason": "",
            "comment": "Already plays this with friends",
        },
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200

    sugg.refresh_from_db()
    assert sugg.state == GiftSuggestion.State.DISMISSED
    assert sugg.dismiss_reason == GiftSuggestion.DismissReason.CUSTOM
    assert sugg.dismiss_comment == "Already plays this with friends"


def test_dismiss_with_custom_reason_and_empty_comment_resets_to_empty(client, user, monkeypatch):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory()
    _share(user, person)

    canned = {
        "ideas": [
            {
                "name": "Tea Set",
                "description": "Ceramic set",
                "reason": "Tea lover",
                "tags": [],
            }
        ]
    }
    fake = FakeAIClient(canned_responses=[canned])
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

    ideas_url = reverse("gift_manager:person_suggestion_ideas", kwargs={"pk": person.person_id})
    client.post(ideas_url)

    sugg = GiftSuggestion.objects.get(user=user, name="Tea Set")
    dismiss_url = reverse("gift_manager:person_suggestion_dismiss", kwargs={"pk": person.person_id})

    res = client.post(
        dismiss_url,
        {
            "suggestion": str(sugg.suggestion_id),
            "reason": "custom",
            "comment": "   ",
        },
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200

    sugg.refresh_from_db()
    assert sugg.state == GiftSuggestion.State.DISMISSED
    assert sugg.dismiss_reason == ""
    assert sugg.dismiss_comment == ""


def test_post_with_gift_and_suggestion_is_400(client, user):
    person = PersonFactory()
    _share(user, person)

    accept_url = reverse("gift_manager:person_suggestion_accept", kwargs={"pk": person.person_id})
    dismiss_url = reverse("gift_manager:person_suggestion_dismiss", kwargs={"pk": person.person_id})

    fake_id = str(uuid.uuid4())

    # Both provided -> 400
    res_both = client.post(accept_url, {"gift": fake_id, "suggestion": fake_id})
    assert res_both.status_code == 400

    # Neither provided -> 400
    res_neither = client.post(accept_url, {})
    assert res_neither.status_code == 400

    # Dismiss both -> 400
    res_both_dismiss = client.post(dismiss_url, {"gift": fake_id, "suggestion": fake_id})
    assert res_both_dismiss.status_code == 400

    # Dismiss neither -> 400
    res_neither_dismiss = client.post(dismiss_url, {})
    assert res_neither_dismiss.status_code == 400


def test_ai_block_translated_in_french(client, user, monkeypatch):
    from django.conf import settings
    from django.utils import translation

    try:
        person = PersonFactory()
        _share(user, person)

        canned = {
            "ideas": [
                {
                    "name": "Roman",
                    "description": "Livre captivant",
                    "reason": "Aime lire",
                    "tags": [],
                }
            ]
        }
        fake = FakeAIClient(canned_responses=[canned])
        monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", lambda: fake)

        url = f"/fr/persons/{person.person_id}/suggestions/ideas/"
        res_get = client.get(url)
        assert res_get.status_code == 200
        content_get = res_get.content.decode()
        assert "Nouvelles idées" in content_get
        assert "Générer des idées" in content_get
        assert "Génération des idées avec l'IA…" in content_get
        assert "Demandez des suggestions de l'IA adaptées à ce destinataire." in content_get

        res_post = client.post(url, data={"count": "1"})
        assert res_post.status_code == 200
        content_post = res_post.content.decode()
        assert "Roman" in content_post
        assert "Ajouter des idées" in content_post
    finally:
        translation.activate(settings.LANGUAGE_CODE)


def test_suggestions_section_renders_dismissed_button_and_count(client, user):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory()
    _share(user, person)

    # Initially 0 dismissed: button present, no badge count
    suggestions_url = reverse("gift_manager:person_suggestions", kwargs={"pk": person.person_id})
    res0 = client.get(suggestions_url)
    assert res0.status_code == 200
    c0 = res0.content.decode()
    assert "data-suggestions-review-dismissed" in c0
    assert "data-dismissed-count" not in c0

    # Dismiss a suggestion
    GiftSuggestion.objects.create(
        user=user,
        person=person,
        source=GiftSuggestion.Source.AI,
        state=GiftSuggestion.State.DISMISSED,
        name="Board Game",
        normalized_name="board game",
    )

    res1 = client.get(suggestions_url)
    assert res1.status_code == 200
    c1 = res1.content.decode()
    assert "data-suggestions-review-dismissed" in c1
    assert "data-dismissed-count" in c1
    assert '<span class="badge bg-secondary ms-1" data-dismissed-count>1</span>' in c1


def test_person_suggestions_dismissed_empty_state(client, user):
    person = PersonFactory()
    _share(user, person)

    url = reverse("gift_manager:person_suggestions_dismissed", kwargs={"pk": person.person_id})
    res = client.get(url)
    assert res.status_code == 200
    content = res.content.decode()
    assert "data-dismissed-suggestions-container" in content
    assert "data-dismissed-empty" in content
    assert "No dismissed suggestions for this recipient." in content


def test_person_suggestions_dismissed_lists_items(client, user):
    from gift_manager.models import GiftSuggestion

    tag = GiftTagFactory(name="Sci-Fi")
    _share(user, tag)

    person = PersonFactory()
    _share(user, person)

    # 1 catalogue dismissal
    gift = GiftFactory(name="Stellaris", tags=[tag])
    _share(user, gift)
    GiftSuggestion.objects.create(
        user=user,
        person=person,
        gift=gift,
        name=gift.name,
        normalized_name="stellaris",
        source=GiftSuggestion.Source.CATALOGUE,
        state=GiftSuggestion.State.DISMISSED,
        dismiss_reason=GiftSuggestion.DismissReason.ALREADY_OWNED_OR_PRACTICED,
        dismiss_comment="Already has one",
        reason="Matches tag Sci-Fi",
    )

    # 1 AI dismissal
    GiftSuggestion.objects.create(
        user=user,
        person=person,
        name="Solar Telescope",
        normalized_name="solar telescope",
        description="Great for daytime astronomy",
        reason="Loves space science",
        source=GiftSuggestion.Source.AI,
        state=GiftSuggestion.State.DISMISSED,
    )

    url = reverse("gift_manager:person_suggestions_dismissed", kwargs={"pk": person.person_id})
    res = client.get(url)
    assert res.status_code == 200
    content = res.content.decode()

    assert "data-dismissed-item" in content
    assert "Stellaris" in content
    assert "From your gifts" in content
    assert "Already owned or practiced" in content
    assert "Already has one" in content
    assert "Solar Telescope" in content
    assert "New idea" in content
    assert "Great for daytime astronomy" in content
    assert "Loves space science" in content
    assert "Sci-Fi" in content
    assert 'data-action="restore"' in content
    assert 'data-action="purge"' in content


def test_person_suggestion_restore_ai_idea(client, user):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory()
    _share(user, person)

    sugg = GiftSuggestion.objects.create(
        user=user,
        person=person,
        name="Astronomy Binoculars",
        normalized_name="astronomy binoculars",
        source=GiftSuggestion.Source.AI,
        state=GiftSuggestion.State.DISMISSED,
    )

    restore_url = reverse("gift_manager:person_suggestion_restore", kwargs={"pk": person.person_id})
    res = client.post(
        restore_url,
        {"suggestion": str(sugg.suggestion_id)},
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200
    assert "suggestions:refresh" in res.headers.get("HX-Trigger", "")

    sugg.refresh_from_db()
    assert sugg.state == GiftSuggestion.State.PENDING

    # Panel content re-rendered without the restored item
    content = res.content.decode()
    assert "Astronomy Binoculars" not in content
    assert "data-dismissed-empty" in content


def test_person_suggestion_restore_catalogue_idea(client, user):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory()
    _share(user, person)

    gift = GiftFactory(name="Vintage Camera")
    _share(user, gift)

    dismissal = GiftSuggestion.objects.create(
        user=user,
        person=person,
        gift=gift,
        name=gift.name,
        normalized_name="vintage camera",
        source=GiftSuggestion.Source.CATALOGUE,
        state=GiftSuggestion.State.DISMISSED,
    )

    restore_url = reverse("gift_manager:person_suggestion_restore", kwargs={"pk": person.person_id})
    res = client.post(
        restore_url,
        {"gift": str(gift.gift_id)},
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200
    assert "suggestions:refresh" in res.headers.get("HX-Trigger", "")

    # Dismissal record removed so catalogue scoring suggests it again
    assert not GiftSuggestion.objects.filter(pk=dismissal.pk).exists()

    content = res.content.decode()
    assert "Vintage Camera" not in content
    assert "data-dismissed-empty" in content


def test_person_suggestion_purge_ai_idea(client, user):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory()
    _share(user, person)

    sugg = GiftSuggestion.objects.create(
        user=user,
        person=person,
        name="Leather Journal",
        normalized_name="leather journal",
        source=GiftSuggestion.Source.AI,
        state=GiftSuggestion.State.DISMISSED,
    )

    purge_url = reverse("gift_manager:person_suggestion_purge", kwargs={"pk": person.person_id})
    res = client.post(
        purge_url,
        {"suggestion": str(sugg.suggestion_id)},
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200
    assert "suggestions:refresh" in res.headers.get("HX-Trigger", "")

    # Record wiped from DB
    assert not GiftSuggestion.objects.filter(pk=sugg.pk).exists()

    content = res.content.decode()
    assert "Leather Journal" not in content
    assert "data-dismissed-empty" in content


def test_person_suggestion_purge_catalogue_idea(client, user):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory()
    _share(user, person)

    gift = GiftFactory(name="Fountain Pen")
    _share(user, gift)

    dismissal = GiftSuggestion.objects.create(
        user=user,
        person=person,
        gift=gift,
        name=gift.name,
        normalized_name="fountain pen",
        source=GiftSuggestion.Source.CATALOGUE,
        state=GiftSuggestion.State.DISMISSED,
    )

    purge_url = reverse("gift_manager:person_suggestion_purge", kwargs={"pk": person.person_id})
    res = client.post(
        purge_url,
        {"gift": str(gift.gift_id)},
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200
    assert "suggestions:refresh" in res.headers.get("HX-Trigger", "")
    assert not GiftSuggestion.objects.filter(pk=dismissal.pk).exists()


def test_restore_and_purge_validation_errors(client, user):
    person = PersonFactory()
    _share(user, person)

    restore_url = reverse("gift_manager:person_suggestion_restore", kwargs={"pk": person.person_id})
    purge_url = reverse("gift_manager:person_suggestion_purge", kwargs={"pk": person.person_id})
    fake_id = str(uuid.uuid4())

    # Both gift and suggestion -> 400
    assert client.post(restore_url, {"gift": fake_id, "suggestion": fake_id}).status_code == 400
    assert client.post(purge_url, {"gift": fake_id, "suggestion": fake_id}).status_code == 400

    # Neither -> 400
    assert client.post(restore_url, {}).status_code == 400
    assert client.post(purge_url, {}).status_code == 400

    # Malformed UUID -> 404
    assert client.post(restore_url, {"gift": "bad-uuid"}).status_code == 404
    assert client.post(purge_url, {"suggestion": "bad-uuid"}).status_code == 404


def test_person_group_suggestions_dismissed_flow(client, user):
    from gift_manager.models import GiftSuggestion

    group = PersonGroupFactory()
    _share(user, group)

    sugg = GiftSuggestion.objects.create(
        user=user,
        group=group,
        name="Board Game Night",
        normalized_name="board game night",
        source=GiftSuggestion.Source.AI,
        state=GiftSuggestion.State.DISMISSED,
    )

    # GET dismissed panel
    dismissed_url = reverse(
        "gift_manager:person_group_suggestions_dismissed", kwargs={"pk": group.group_id}
    )
    res_list = client.get(dismissed_url)
    assert res_list.status_code == 200
    assert "Board Game Night" in res_list.content.decode()

    # Restore
    restore_url = reverse(
        "gift_manager:person_group_suggestion_restore", kwargs={"pk": group.group_id}
    )
    res_restore = client.post(
        restore_url,
        {"suggestion": str(sugg.suggestion_id)},
        HTTP_HX_REQUEST="true",
    )
    assert res_restore.status_code == 200
    assert "suggestions:refresh" in res_restore.headers.get("HX-Trigger", "")

    sugg.refresh_from_db()
    assert sugg.state == GiftSuggestion.State.PENDING

    # Purge another dismissed suggestion
    sugg_to_purge = GiftSuggestion.objects.create(
        user=user,
        group=group,
        name="Cooking Class",
        normalized_name="cooking class",
        source=GiftSuggestion.Source.AI,
        state=GiftSuggestion.State.DISMISSED,
    )
    purge_url = reverse("gift_manager:person_group_suggestion_purge", kwargs={"pk": group.group_id})
    res_purge = client.post(
        purge_url,
        {"suggestion": str(sugg_to_purge.suggestion_id)},
        HTTP_HX_REQUEST="true",
    )
    assert res_purge.status_code == 200
    assert not GiftSuggestion.objects.filter(pk=sugg_to_purge.pk).exists()


def test_dismissed_panel_translated_in_french(client, user):
    from django.conf import settings
    from django.utils import translation

    from gift_manager.models import GiftSuggestion

    try:
        person = PersonFactory()
        _share(user, person)

        GiftSuggestion.objects.create(
            user=user,
            person=person,
            name="Roman",
            normalized_name="roman",
            description="Livre",
            reason="Aime lire",
            source=GiftSuggestion.Source.AI,
            state=GiftSuggestion.State.DISMISSED,
        )

        url = f"/fr/persons/{person.person_id}/suggestions/dismissed/"
        res = client.get(url)
        assert res.status_code == 200
        content = res.content.decode()

        assert (
            "Passez en revue les suggestions précédemment refusées pour ce destinataire." in content
        )
        assert "Restaurer" in content
        assert "Supprimer définitivement" in content
        assert "Nouvelle idée" in content
    finally:
        translation.activate(settings.LANGUAGE_CODE)


def test_dismissed_panel_does_not_leak_unshared_tags_or_unshared_gifts(client, user):
    from gift_manager.models import GiftSuggestion

    other_user = UserFactory()
    person = PersonFactory()
    _share(user, person)

    public_tag = GiftTagFactory(name="Public Hobbies")
    secret_tag = GiftTagFactory(name="Secret Private Medical")
    _share(user, public_tag)
    _share(other_user, secret_tag)  # user has no access to secret_tag

    gift = GiftFactory(name="Shared Gift", tags=[public_tag, secret_tag])
    _share(user, gift)

    GiftSuggestion.objects.create(
        user=user,
        person=person,
        gift=gift,
        name=gift.name,
        normalized_name="shared gift",
        source=GiftSuggestion.Source.CATALOGUE,
        state=GiftSuggestion.State.DISMISSED,
    )

    # An unshared gift that was dismissed previously
    unshared_gift = GiftFactory(name="Unshared Secret Gift")
    _share(other_user, unshared_gift)  # not shared with user
    GiftSuggestion.objects.create(
        user=user,
        person=person,
        gift=unshared_gift,
        name=unshared_gift.name,
        normalized_name="unshared secret gift",
        source=GiftSuggestion.Source.CATALOGUE,
        state=GiftSuggestion.State.DISMISSED,
    )

    url = reverse("gift_manager:person_suggestions_dismissed", kwargs={"pk": person.person_id})
    res = client.get(url)
    assert res.status_code == 200
    content = res.content.decode()

    # Public tag is visible, secret tag is not leaked
    assert "Public Hobbies" in content
    assert "Secret Private Medical" not in content

    # Unshared gift is excluded
    assert "Shared Gift" in content
    assert "Unshared Secret Gift" not in content


def test_dismiss_already_accepted_suggestion_is_404(client, user):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory()
    _share(user, person)

    sugg = GiftSuggestion.objects.create(
        user=user,
        person=person,
        name="Already Accepted",
        normalized_name="already accepted",
        source=GiftSuggestion.Source.AI,
        state=GiftSuggestion.State.ACCEPTED,
    )

    dismiss_url = reverse("gift_manager:person_suggestion_dismiss", kwargs={"pk": person.person_id})
    res = client.post(dismiss_url, {"suggestion": str(sugg.suggestion_id)}, HTTP_HX_REQUEST="true")
    assert res.status_code == 404


def test_reaccept_accepted_suggestion_with_unshared_gift_is_404(client, user):
    from gift_manager.models import GiftSuggestion

    other_user = UserFactory()
    person = PersonFactory()
    _share(user, person)

    unshared_gift = GiftFactory(name="Unshared Revoked Gift")
    _share(other_user, unshared_gift)

    sugg = GiftSuggestion.objects.create(
        user=user,
        person=person,
        gift=unshared_gift,
        name=unshared_gift.name,
        normalized_name="unshared revoked gift",
        source=GiftSuggestion.Source.CATALOGUE,
        state=GiftSuggestion.State.ACCEPTED,
    )

    accept_url = reverse("gift_manager:person_suggestion_accept", kwargs={"pk": person.person_id})
    res = client.post(accept_url, {"suggestion": str(sugg.suggestion_id)}, HTTP_HX_REQUEST="true")
    assert res.status_code == 404


def test_dismiss_suggestion_with_promote_to_profile_appends_note_and_tags(client, user):
    import json

    from gift_manager.models import GiftSuggestion

    person = PersonFactory(notes="Prefers quiet evenings.")
    _share(user, person, level=PermissionLevel.EDITOR)

    tag = GiftTagFactory(name="Origami")
    _share(user, tag, level=PermissionLevel.VIEWER)

    gift = GiftFactory(name="Livre Origami Japonais")
    gift.tags.add(tag)
    _share(user, gift, level=PermissionLevel.VIEWER)

    dismiss_url = reverse("gift_manager:person_suggestion_dismiss", kwargs={"pk": person.person_id})
    res = client.post(
        dismiss_url,
        {
            "gift": str(gift.gift_id),
            "reason": GiftSuggestion.DismissReason.ALREADY_OWNED_OR_PRACTICED,
            "comment": "Pratique le pliage depuis longtemps",
            "promote_to_profile": "1",
        },
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200
    person.refresh_from_db()
    assert (
        "Suggestion: Livre Origami Japonais]: Pratique le pliage depuis longtemps" in person.notes
    )
    assert person.interests.filter(name="Origami").exists()

    hx_trigger = json.loads(res.headers.get("HX-Trigger", "{}"))
    assert "showNotification" in hx_trigger
    assert hx_trigger["showNotification"]["type"] == "info"


def test_dismiss_suggestion_with_promote_to_profile_when_already_owned_no_comment_appends_default_note(
    client, user
):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory(notes="")
    _share(user, person, level=PermissionLevel.EDITOR)

    tag = GiftTagFactory(name="Astronomy")
    _share(user, tag, level=PermissionLevel.VIEWER)

    gift = GiftFactory(name="Telescope 70mm")
    gift.tags.add(tag)
    _share(user, gift, level=PermissionLevel.VIEWER)

    dismiss_url = reverse("gift_manager:person_suggestion_dismiss", kwargs={"pk": person.person_id})
    res = client.post(
        dismiss_url,
        {
            "gift": str(gift.gift_id),
            "reason": GiftSuggestion.DismissReason.ALREADY_OWNED_OR_PRACTICED,
            "promote_to_profile": "1",
        },
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200
    person.refresh_from_db()
    assert "Suggestion: Telescope 70mm]: Already owned or practiced" in person.notes
    assert person.interests.filter(name="Astronomy").exists()


def test_dismiss_suggestion_with_promote_to_profile_ignored_when_read_only_viewer(client, user):
    from gift_manager.models import GiftSuggestion

    person = PersonFactory(notes="Initial")
    _share(user, person, level=PermissionLevel.VIEWER)  # read-only!

    gift = GiftFactory(name="Headphones")
    _share(user, gift, level=PermissionLevel.VIEWER)

    dismiss_url = reverse("gift_manager:person_suggestion_dismiss", kwargs={"pk": person.person_id})
    res = client.post(
        dismiss_url,
        {
            "gift": str(gift.gift_id),
            "reason": GiftSuggestion.DismissReason.DISLIKES,
            "comment": "Does not like in-ear style",
            "promote_to_profile": "1",
        },
        HTTP_HX_REQUEST="true",
    )
    assert res.status_code == 200
    person.refresh_from_db()
    # Notes must remain unchanged because viewer does not have EDITOR permissions
    assert person.notes == "Initial"


# --- The same rules on the person and the group routes ---

_READ_ACTIONS = ("suggestions", "suggestions_dismissed")
_WRITE_ACTIONS = (
    "suggestion_accept",
    "suggestion_dismiss",
    "suggestion_restore",
    "suggestion_purge",
)
_IDEAS_ACTION = "suggestion_ideas"
_ALL_ACTIONS = (*_READ_ACTIONS, _IDEAS_ACTION, *_WRITE_ACTIONS)

_both_recipient_types = pytest.mark.parametrize("prefix", ["person", "person_group"])


def _recipient(prefix):
    return PersonFactory() if prefix == "person" else PersonGroupFactory()


def _public_id(recipient):
    return getattr(recipient, "person_id", None) or recipient.group_id


def _route(prefix, action, public_id):
    return reverse(f"gift_manager:{prefix}_{action}", kwargs={"pk": public_id})


def _suggestion(user, recipient, source=GiftSuggestion.Source.AI, **fields):
    target = {"group" if hasattr(recipient, "group_id") else "person": recipient}
    return GiftSuggestion.objects.create(
        user=user,
        source=source,
        **{"name": "Kite", "normalized_name": "kite", **target, **fields},
    )


def _idea_for_action(user, recipient, action):
    """Return an idea in the state in which the action accepts it."""
    state = (
        GiftSuggestion.State.DISMISSED
        if action in {"suggestion_restore", "suggestion_purge"}
        else GiftSuggestion.State.PENDING
    )
    return _suggestion(user, recipient, state=state)


def _assert_refused_without_effect(client, url, action, idea, data=None):
    """Every request the action allows is a 404, spends no AI quota and leaves the idea alone."""
    data = data or {}
    if action in _WRITE_ACTIONS:
        responses = [client.post(url, {"suggestion": str(idea.suggestion_id), **data})]
    elif action == _IDEAS_ACTION:
        responses = [client.get(url, data), client.post(url, data)]
    else:
        responses = [client.get(url, data)]

    assert not GiftSuggestionGeneration.objects.exists()
    assert {response.status_code for response in responses} == {404}
    state = idea.state
    idea.refresh_from_db()
    assert idea.state == state


@pytest.mark.parametrize("action", _ALL_ACTIONS)
def test_routes_require_login(action):
    url = _route("person", action, PersonFactory().person_id)

    res = Client().post(url) if action in _WRITE_ACTIONS else Client().get(url)

    assert res.status_code == 302
    assert "login" in res.url


@pytest.mark.parametrize("action", _ALL_ACTIONS)
@_both_recipient_types
def test_routes_hide_a_recipient_the_user_cannot_access(client, user, monkeypatch, prefix, action):
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", FakeAIClient)
    recipient = _recipient(prefix)
    _share(UserFactory(), recipient, level=PermissionLevel.OWNER)
    idea = _idea_for_action(user, recipient, action)

    _assert_refused_without_effect(
        client, _route(prefix, action, _public_id(recipient)), action, idea
    )


@pytest.mark.parametrize("action", _ALL_ACTIONS)
@_both_recipient_types
def test_routes_refuse_the_id_of_the_other_recipient_type(
    client, user, monkeypatch, prefix, action
):
    """A person route never finds a group, even one the user owns, and the other way round.

    The type comes from the route alone: a request cannot choose it.
    """
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", FakeAIClient)
    other_prefix = "person_group" if prefix == "person" else "person"
    other = _recipient(other_prefix)
    _share(user, other, level=PermissionLevel.OWNER)
    idea = _idea_for_action(user, other, action)
    claimed_type = {"is_person": "1" if other_prefix == "person" else ""}

    _assert_refused_without_effect(
        client, _route(prefix, action, _public_id(other)), action, idea, claimed_type
    )


@pytest.mark.parametrize(
    ("action", "allowed"),
    [
        *((action, ["GET"]) for action in _READ_ACTIONS),
        (_IDEAS_ACTION, ["GET", "POST"]),
        *((action, ["POST"]) for action in _WRITE_ACTIONS),
    ],
)
def test_routes_refuse_other_http_methods(client, user, action, allowed):
    person = PersonFactory()
    _share(user, person)
    url = _route("person", action, person.person_id)

    for method in {"GET", "POST", "PUT", "DELETE"} - set(allowed):
        res = client.generic(method, url)
        assert res.status_code == 405, method
        assert res.headers["Allow"] == ", ".join(allowed)


@pytest.mark.parametrize("action", [*_READ_ACTIONS, _IDEAS_ACTION])
@_both_recipient_types
def test_read_routes_show_the_ideas_of_the_recipient_to_a_viewer(
    client, user, monkeypatch, prefix, action
):
    monkeypatch.setattr("gift_manager.suggestions.service.get_ai_client", FakeAIClient)
    recipient = _recipient(prefix)
    _share(user, recipient)
    dismissed = action == "suggestions_dismissed"
    _suggestion(
        user,
        recipient,
        state=GiftSuggestion.State.DISMISSED if dismissed else GiftSuggestion.State.PENDING,
    )

    res = client.get(_route(prefix, action, _public_id(recipient)), {"refresh": "1"})

    assert res.status_code == 200
    content = res.content.decode()
    assert "Kite" in content
    next_action = "suggestion_restore" if dismissed else "suggestion_ideas"
    assert _route(prefix, next_action, _public_id(recipient)) in content


@pytest.mark.parametrize("action", _WRITE_ACTIONS)
@_both_recipient_types
def test_write_routes_change_the_idea_and_redirect_to_the_recipient(client, user, prefix, action):
    recipient = _recipient(prefix)
    _share(user, recipient)
    idea = _idea_for_action(user, recipient, action)

    res = client.post(
        _route(prefix, action, _public_id(recipient)), {"suggestion": str(idea.suggestion_id)}
    )

    assert res.status_code == 302
    assert res.url == _route(prefix, "detail", _public_id(recipient))
    expected_state = {
        "suggestion_accept": GiftSuggestion.State.ACCEPTED,
        "suggestion_dismiss": GiftSuggestion.State.DISMISSED,
        "suggestion_restore": GiftSuggestion.State.PENDING,
        "suggestion_purge": None,
    }[action]
    assert (
        GiftSuggestion.objects.filter(pk=idea.pk).values_list("state", flat=True).first()
        == expected_state
    )
    plan = Relation.objects.filter(gift__name="Kite").first()
    if action == "suggestion_accept":
        target = plan.person if prefix == "person" else plan.group
        assert target == recipient
    else:
        assert plan is None


@pytest.mark.parametrize("action", _WRITE_ACTIONS)
@_both_recipient_types
def test_write_routes_refuse_an_idea_of_another_user_or_recipient(client, user, prefix, action):
    """An idea belongs to one user and one recipient, even when the user sees both recipients."""
    recipient, other_recipient = _recipient(prefix), _recipient(prefix)
    _share(user, recipient)
    _share(user, other_recipient)
    ideas = [
        _idea_for_action(UserFactory(), recipient, action),
        _idea_for_action(user, other_recipient, action),
    ]
    url = _route(prefix, action, _public_id(recipient))

    for idea in ideas:
        assert client.post(url, {"suggestion": str(idea.suggestion_id)}).status_code == 404
        state = idea.state
        idea.refresh_from_db()
        assert idea.state == state
    assert not Relation.objects.exists()


@pytest.mark.parametrize("action", ["suggestion_restore", "suggestion_purge"])
@_both_recipient_types
def test_restoring_or_purging_a_gift_that_is_not_dismissed_is_404(client, user, prefix, action):
    """A second click on a restored gift, or a gift already accepted, changes nothing."""
    recipient, other_recipient = _recipient(prefix), _recipient(prefix)
    _share(user, recipient)
    _share(user, other_recipient)
    dismissed_gift, accepted_gift = GiftFactory(name="Kite"), GiftFactory(name="Lamp")
    for gift in (dismissed_gift, accepted_gift):
        _share(user, gift)
    dismissed = {
        "source": GiftSuggestion.Source.CATALOGUE,
        "state": GiftSuggestion.State.DISMISSED,
        "gift": dismissed_gift,
    }
    accepted = {**dismissed, "state": GiftSuggestion.State.ACCEPTED, "gift": accepted_gift}
    _suggestion(user, recipient, **dismissed)
    _suggestion(user, recipient, **accepted)
    _suggestion(user, other_recipient, **dismissed)
    _suggestion(UserFactory(), recipient, **dismissed)
    url = _route(prefix, action, _public_id(recipient))
    client.raise_request_exception = False

    assert client.post(url, {"gift": str(dismissed_gift.gift_id)}).status_code == 302
    before = list(GiftSuggestion.objects.order_by("pk").values())
    assert len(before) == 3

    for gift in (dismissed_gift, accepted_gift):
        assert client.post(url, {"gift": str(gift.gift_id)}).status_code == 404
    assert list(GiftSuggestion.objects.order_by("pk").values()) == before
    assert not Relation.objects.exists()
