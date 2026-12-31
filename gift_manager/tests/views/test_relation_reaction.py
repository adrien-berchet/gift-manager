"""Tests for the gift plan reaction prompt, endpoint and edit form section."""

import json
import re
from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from gift_manager.forms import RelationForm
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import GroupRelationFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory


def _reaction_url(relation) -> str:
    return reverse("gift_manager:relation_reaction", kwargs={"pk": relation.relation_id})


@pytest.mark.django_db
class TestRelationReactionView:
    @pytest.fixture(autouse=True)
    def setup(self, settings):
        settings.USE_I18N = False
        self.user = UserFactory()
        self.client = Client()
        self.client.force_login(self.user)

    def make_relation(self, status_name="Given", *, level=PermissionLevel.EDITOR, **kwargs):
        relation = RelationFactory(status=RelationStatus[status_name.upper()], **kwargs)
        if level is not None:
            create_or_update_permission(self.user, relation, permission_level=level)
        return relation

    def test_get_given_relation_renders_form(self):
        relation = self.make_relation("Given")

        response = self.client.get(_reaction_url(relation), HTTP_HX_REQUEST="true")

        assert response.status_code == 200
        content = response.content.decode()
        assert "Their reaction" in content
        assert 'name="reaction_rating"' in content
        assert 'name="reaction_note"' in content
        assert 'data-form-type="relation-reaction"' in content

    def test_htmx_get_returns_a_fragment(self):
        relation = self.make_relation("Given")

        response = self.client.get(_reaction_url(relation), HTTP_HX_REQUEST="true")

        content = response.content.decode()
        assert "<html" not in content
        assert 'id="relation-reaction-form"' in content

    def test_plain_get_returns_a_full_page(self):
        relation = self.make_relation("Given", reaction_rating=4, reaction_note="Nice")

        response = self.client.get(_reaction_url(relation))

        assert response.status_code == 200
        content = response.content.decode()
        assert "<html" in content
        assert 'id="relation-reaction-form"' in content
        assert "Their reaction" in content
        assert "Nice" in content
        # The form has no offcanvas-only controls: a cancel link back to the plan instead.
        form_html = content.split('id="relation-reaction-form"', 1)[1].split("</form>")[0]
        assert "Skip" not in form_html
        assert "hx-post" not in form_html
        assert f'href="{relation.get_absolute_url()}"' in form_html

    def test_plain_post_saves_and_redirects_to_the_plan(self):
        relation = self.make_relation("Given")

        response = self.client.post(
            _reaction_url(relation), {"reaction_rating": "5", "reaction_note": "Great"}
        )

        assert response.status_code == 302
        assert response["Location"] == relation.get_absolute_url()
        relation.refresh_from_db()
        assert relation.reaction_rating == 5

    def test_plain_post_with_invalid_rating_rerenders_the_full_page(self):
        relation = self.make_relation("Given")

        response = self.client.post(_reaction_url(relation), {"reaction_rating": "9"})

        assert response.status_code == 422
        assert "<html" in response.content.decode()
        relation.refresh_from_db()
        assert relation.reaction_rating is None

    def test_get_abandoned_relation_uses_estimate_wording(self):
        relation = self.make_relation("Abandoned")

        response = self.client.get(_reaction_url(relation), HTTP_HX_REQUEST="true")

        assert response.status_code == 200
        assert "How much would they have liked it?" in response.content.decode()

    def test_get_group_relation_works(self):
        relation = GroupRelationFactory(status=RelationStatus.GIVEN)
        create_or_update_permission(self.user, relation, permission_level=PermissionLevel.EDITOR)

        response = self.client.get(_reaction_url(relation), HTTP_HX_REQUEST="true")

        assert response.status_code == 200

    @pytest.mark.parametrize("status_name", ["Idea", "Planned", "Purchased"])
    def test_non_rateable_relation_is_rejected(self, status_name):
        relation = self.make_relation(status_name)

        get_response = self.client.get(_reaction_url(relation), HTTP_HX_REQUEST="true")
        post_response = self.client.post(
            _reaction_url(relation), {"reaction_rating": "4"}, HTTP_HX_REQUEST="true"
        )

        assert get_response.status_code == 400
        assert post_response.status_code == 400
        relation.refresh_from_db()
        assert relation.reaction_rating is None

    def test_viewer_cannot_open_or_save(self):
        relation = self.make_relation("Given", level=PermissionLevel.VIEWER)

        get_response = self.client.get(_reaction_url(relation), HTTP_HX_REQUEST="true")
        post_response = self.client.post(
            _reaction_url(relation), {"reaction_rating": "4"}, HTTP_HX_REQUEST="true"
        )

        assert get_response.status_code == 403
        assert post_response.status_code == 403
        relation.refresh_from_db()
        assert relation.reaction_rating is None

    def test_inaccessible_relation_is_not_found(self):
        relation = self.make_relation("Given", level=None)

        response = self.client.get(_reaction_url(relation), HTTP_HX_REQUEST="true")

        assert response.status_code == 404

    def test_login_is_required(self):
        relation = self.make_relation("Given")

        response = Client().get(_reaction_url(relation))

        assert response.status_code == 302

    def test_post_saves_rating_and_note_and_refreshes(self):
        relation = self.make_relation("Given")

        response = self.client.post(
            _reaction_url(relation),
            {"reaction_rating": "5", "reaction_note": "  Loved it  "},
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 200
        assert response["HX-Reswap"] == "none"
        triggers = json.loads(response["HX-Trigger"])
        assert "list:update" in triggers
        assert "offcanvas:close" in triggers
        assert triggers["showNotification"]["type"] == "success"
        relation.refresh_from_db()
        assert relation.reaction_rating == 5
        assert relation.reaction_note == "Loved it"

    def test_post_abandoned_relation_saves_estimate(self):
        relation = self.make_relation("Abandoned")

        response = self.client.post(
            _reaction_url(relation),
            {"reaction_rating": "1", "reaction_note": "Too expensive"},
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 200
        relation.refresh_from_db()
        assert relation.reaction_rating == 1
        assert relation.reaction_note == "Too expensive"

    def test_post_empty_rating_clears_existing_reaction(self):
        relation = self.make_relation("Given", reaction_rating=3, reaction_note="ok")

        response = self.client.post(
            _reaction_url(relation),
            {"reaction_rating": "", "reaction_note": ""},
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 200
        relation.refresh_from_db()
        assert relation.reaction_rating is None
        assert not relation.reaction_note

    @pytest.mark.parametrize("rating", ["0", "6", "abc"])
    def test_post_invalid_rating_returns_form_errors(self, rating):
        relation = self.make_relation("Given")

        response = self.client.post(
            _reaction_url(relation), {"reaction_rating": rating}, HTTP_HX_REQUEST="true"
        )

        assert response.status_code == 422
        relation.refresh_from_db()
        assert relation.reaction_rating is None

    def test_inline_post_saves_without_closing_panels_and_keeps_note(self):
        relation = self.make_relation("Given", reaction_note="Keep me")

        response = self.client.post(
            _reaction_url(relation),
            {"reaction_rating": "4", "inline": "1"},
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 200
        triggers = json.loads(response["HX-Trigger"])
        assert "list:update" in triggers
        assert "offcanvas:close" not in triggers
        relation.refresh_from_db()
        assert relation.reaction_rating == 4
        assert relation.reaction_note == "Keep me"

    def test_inline_post_never_overwrites_existing_rating(self):
        relation = self.make_relation("Given", reaction_rating=5, reaction_note="Loved")

        response = self.client.post(
            _reaction_url(relation),
            {"reaction_rating": "1", "inline": "1"},
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 409
        relation.refresh_from_db()
        assert relation.reaction_rating == 5
        assert relation.reaction_note == "Loved"

    def test_panel_post_overwrites_existing_rating(self):
        relation = self.make_relation("Given", reaction_rating=5)

        response = self.client.post(
            _reaction_url(relation), {"reaction_rating": "2"}, HTTP_HX_REQUEST="true"
        )

        assert response.status_code == 200
        relation.refresh_from_db()
        assert relation.reaction_rating == 2

    def test_post_omitting_note_keeps_stored_note(self):
        relation = self.make_relation("Given", reaction_note="Keep me")

        self.client.post(_reaction_url(relation), {"reaction_rating": "3"}, HTTP_HX_REQUEST="true")

        relation.refresh_from_db()
        assert relation.reaction_note == "Keep me"

    def test_inline_post_requires_edit_permission(self):
        relation = self.make_relation("Given", level=PermissionLevel.VIEWER)

        response = self.client.post(
            _reaction_url(relation),
            {"reaction_rating": "4", "inline": "1"},
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 403
        relation.refresh_from_db()
        assert relation.reaction_rating is None

    def test_post_too_long_note_is_rejected(self):
        relation = self.make_relation("Given")

        response = self.client.post(
            _reaction_url(relation),
            {"reaction_rating": "3", "reaction_note": "x" * 10_001},
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 422
        relation.refresh_from_db()
        assert relation.reaction_rating is None

    def test_get_is_prefilled_with_existing_reaction(self):
        relation = self.make_relation("Given", reaction_rating=4, reaction_note="Nice")

        response = self.client.get(_reaction_url(relation), HTTP_HX_REQUEST="true")

        content = response.content.decode()
        assert "Nice" in content
        assert 'value="4" checked' in content or 'checked value="4"' in content


@pytest.mark.django_db
class TestGivenDayInReactionPanel:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.today = timezone.localdate()
        self.user = UserFactory()
        self.client = Client()
        self.client.force_login(self.user)

    def _make(self, status=RelationStatus.GIVEN):
        relation = RelationFactory(status=status, gift_date=self.today - timedelta(days=3))
        create_or_update_permission(self.user, relation, permission_level=PermissionLevel.EDITOR)
        return relation

    def _post(self, relation, **data):
        response = self.client.post(_reaction_url(relation), data, HTTP_HX_REQUEST="true")
        relation.refresh_from_db()
        return response

    def test_the_day_can_be_corrected_without_a_rating(self):
        relation = self._make()
        assert "Given on" in self.client.get(_reaction_url(relation)).content.decode()

        self._post(relation, gift_date=self.today - timedelta(days=1))

        assert relation.given_on == self.today - timedelta(days=1)

    def test_a_day_to_come_is_refused(self):
        relation = self._make()

        response = self._post(relation, gift_date=self.today + timedelta(days=1))

        assert "cannot have a day to come" in response.content.decode()
        assert "rating" not in response["HX-Trigger"]
        assert relation.given_on == self.today - timedelta(days=3)

    def test_a_known_day_cannot_be_removed(self):
        relation = self._make()

        response = self._post(relation, gift_date="", reaction_rating=4)

        assert "Enter the day this gift was given." in response.content.decode()
        assert relation.given_on == self.today - timedelta(days=3)

    def test_an_unknown_day_does_not_prevent_rating(self):
        relation = self._make()
        Relation.objects.filter(pk=relation.pk).update(gift_date=None)

        self._post(relation, gift_date="", reaction_rating=4)

        assert relation.reaction_rating == 4
        assert relation.given_on is None

    def test_rating_on_a_card_keeps_the_day(self):
        relation = self._make()

        self._post(relation, reaction_rating=4, inline="1")

        assert relation.reaction_rating == 4
        assert relation.given_on == self.today - timedelta(days=3)

    def test_an_abandoned_plan_has_no_given_day(self):
        relation = self._make(RelationStatus.ABANDONED)
        assert "gift_date" not in self.client.get(_reaction_url(relation)).content.decode()

        self._post(relation, gift_date=self.today, reaction_rating=2)

        assert relation.gift_date == self.today - timedelta(days=3)


@pytest.mark.django_db
class TestReactionPromptAfterQuickAction:
    @pytest.fixture(autouse=True)
    def setup(self, settings):
        settings.USE_I18N = False
        self.user = UserFactory()
        self.client = Client()
        self.client.force_login(self.user)

    def _post_action(self, relation, action):
        return self.client.post(
            reverse("gift_manager:relation_quick_action", kwargs={"pk": relation.relation_id}),
            {"action": action},
            HTTP_HX_REQUEST="true",
        )

    def _make(self, status_name, **kwargs):
        relation = RelationFactory(status=RelationStatus[status_name.upper()], **kwargs)
        create_or_update_permission(self.user, relation, permission_level=PermissionLevel.EDITOR)
        return relation

    def test_given_action_asks_for_a_reaction(self):
        from datetime import timedelta

        from django.utils import timezone

        relation = self._make("Planned", gift_date=timezone.localdate() + timedelta(days=2))

        response = self._post_action(relation, "given")

        triggers = json.loads(response["HX-Trigger"])
        assert triggers["reaction:prompt"]["url"] == _reaction_url(relation)
        assert "list:update" in triggers

    def test_abandon_action_asks_for_a_reaction(self):
        relation = self._make("Idea", gift_date=None, event=None)

        response = self._post_action(relation, "abandoned")

        triggers = json.loads(response["HX-Trigger"])
        assert triggers["reaction:prompt"]["url"] == _reaction_url(relation)

    def test_purchased_action_does_not_prompt(self):
        from datetime import timedelta

        from django.utils import timezone

        relation = self._make("Planned", gift_date=timezone.localdate() + timedelta(days=2))

        response = self._post_action(relation, "purchased")

        assert "reaction:prompt" not in json.loads(response["HX-Trigger"])


@pytest.mark.django_db
class TestRelationFormReactionSection:
    def _form(self, relation, user, **data):
        payload = {
            "recipient": relation.recipient_key,
            "gift": relation.gift_id,
            "comment": "c",
            "event": relation.event_id or "",
            "status": relation.status,
            "gift_date": relation.gift_date or "",
            **data,
        }
        return RelationForm(data=payload, instance=relation, user=user)

    @pytest.fixture
    def owner(self):
        return UserFactory()

    def _make(self, owner, status_name, **kwargs):
        relation = RelationFactory(status=RelationStatus[status_name.upper()], **kwargs)
        create_or_update_permission(owner, relation, permission_level=PermissionLevel.OWNER)
        for related in (relation.person, relation.gift, relation.event):
            if related is not None:
                create_or_update_permission(owner, related, permission_level=PermissionLevel.OWNER)
        return relation

    @pytest.mark.parametrize("status_name", ["Given", "Abandoned"])
    def test_rating_saved_for_terminal_status(self, owner, status_name):
        relation = self._make(owner, status_name)
        form = self._form(relation, owner, reaction_rating="4", reaction_note="Nice")

        assert form.is_valid(), form.errors
        saved = form.save()

        saved.refresh_from_db()
        assert saved.reaction_rating == 4
        assert saved.reaction_note == "Nice"

    def test_rating_is_ignored_for_non_terminal_status(self, owner):
        relation = self._make(owner, "Planned")
        form = self._form(relation, owner, reaction_rating="4", reaction_note="Nice")

        assert form.is_valid(), form.errors
        saved = form.save()

        saved.refresh_from_db()
        assert saved.reaction_rating is None
        assert not saved.reaction_note

    def test_stored_rating_survives_edit_while_status_is_not_terminal(self, owner):
        relation = self._make(owner, "Planned", reaction_rating=4, reaction_note="Nice")
        form = self._form(relation, owner)

        assert form.is_valid(), form.errors
        saved = form.save()

        saved.refresh_from_db()
        assert saved.reaction_rating == 4
        assert saved.reaction_note == "Nice"

    def test_changing_status_to_given_and_rating_in_one_edit(self, owner):
        relation = self._make(owner, "Planned")
        form = self._form(
            relation, owner, status=RelationStatus.GIVEN, reaction_rating="5", reaction_note=""
        )

        assert form.is_valid(), form.errors
        saved = form.save()

        saved.refresh_from_db()
        assert saved.reaction_rating == 5

    def test_out_of_range_rating_is_invalid(self, owner):
        relation = self._make(owner, "Given")
        form = self._form(relation, owner, reaction_rating="9")

        assert not form.is_valid()
        assert "reaction_rating" in form.errors


@pytest.mark.django_db
class TestReactionDashboardGroup:
    @pytest.fixture(autouse=True)
    def setup(self, settings):
        settings.USE_I18N = False
        self.user = UserFactory()
        self.client = Client()
        self.client.force_login(self.user)

    def _make(self, status_name="Given", *, level=PermissionLevel.OWNER, **kwargs):
        relation = RelationFactory(status=RelationStatus[status_name.upper()], **kwargs)
        create_or_update_permission(self.user, relation, permission_level=level)
        return relation

    def _group(self):
        response = self.client.get(reverse("gift_manager:home"))
        assert response.status_code == 200
        return response.context["dashboard_reaction_group"], response

    def test_recently_given_unrated_plan_is_listed(self):
        relation = self._make()

        group, response = self._group()

        assert group is not None
        assert [card["relation"].pk for card in group["items"]] == [relation.pk]
        assert group["label"] == "Awaiting reaction"
        assert _reaction_url(relation) in response.content.decode()

    def _workspace_groups(self):
        """Return the plans of each group of the gift plans page."""
        response = self.client.get(reverse("gift_manager:relations"))
        return {
            group["key"]: [card["relation"] for card in group["cards"]]
            for group in response.context["workspace_groups"]
        }

    def test_the_latest_given_plan_comes_first_on_both_pages(self):
        today = timezone.localdate()
        middle = self._make(gift_date=today - timedelta(days=5))
        oldest = self._make(gift_date=today - timedelta(days=20))
        latest = self._make(gift_date=today - timedelta(days=1))

        group, _ = self._group()

        assert [card["relation"] for card in group["items"]] == [latest, middle, oldest]
        assert self._workspace_groups()["reaction"] == [latest, middle, oldest]

    def test_plans_of_the_same_day_are_in_alphabetical_order_on_both_pages(self):
        """By recipient, person or group, then by gift, whatever the order they were created in."""
        zoe = self._make(person=PersonFactory(first_name="Zoe"))
        emile_puzzle, emile_book = (
            self._make(person=PersonFactory(first_name="Émile", family_name="Roy"), gift=gift)
            for gift in (GiftFactory(name="Puzzle"), GiftFactory(name="book"))
        )
        family = self._make(person=None, group=PersonGroupFactory(name="family"))
        expected = [emile_book, emile_puzzle, family, zoe]

        group, _ = self._group()

        assert [card["relation"] for card in group["items"]] == expected
        assert self._workspace_groups()["reaction"] == expected

    def test_a_rated_plan_moves_to_the_completed_ones(self):
        relation = self._make()
        assert self._workspace_groups() == {"reaction": [relation]}

        self.client.post(_reaction_url(relation), {"reaction_rating": "4", "reaction_note": ""})

        assert self._workspace_groups() == {"completed": [relation]}
        assert self._group()[0] is None

    def test_a_superuser_has_the_same_plans_on_both_pages(self):
        """A superuser may edit every plan they see, whatever the level it is shared at."""
        self.user.is_superuser = True
        self.user.save(update_fields=["is_superuser"])
        relation = self._make(level=PermissionLevel.VIEWER)

        group, _ = self._group()

        assert [card["relation"] for card in group["items"]] == [relation]
        assert self._workspace_groups() == {"reaction": [relation]}

    def test_plans_after_the_first_page_have_a_card(self):
        for _ in range(6):
            self._make()

        group, _ = self._group()

        assert len(group["display_items"]) == len(group["items"]) == 6

    def test_section_links_to_the_plans_awaiting_a_reaction(self):
        """The gift plans page has the same plans in a group of their own."""
        relation = self._make()
        self._make(reaction_rating=4)
        self._make("Abandoned")
        self._make(level=PermissionLevel.VIEWER)

        _, response = self._group()

        content = response.content.decode()
        section = content[content.index('id="dashboard-reaction-heading"') :].split("</section>")[0]
        url = f"{reverse('gift_manager:relations')}?focus=reaction"
        assert f'href="{url}"' in section
        listed = self.client.get(url)
        (group,) = listed.context["workspace_groups"]
        assert group["key"] == "reaction"
        assert [card["relation"] for card in group["cards"]] == [relation]
        assert _reaction_url(relation) in listed.content.decode()

    def test_only_the_sections_of_the_page_have_a_shortcut(self):
        self._make()

        _, response = self._group()

        content = response.content.decode()
        shortcuts = content[content.index('class="dashboard-shortcuts') :].split("</nav>")[0]
        assert re.findall(r'href="(.*?)"', shortcuts) == ["#dashboard-reaction-heading"]

    def test_card_has_inline_stars_and_no_rate_button(self):
        relation = self._make()

        group, response = self._group()

        assert group["items"][0]["quick_actions"] == []
        assert group["items"][0]["can_rate_inline"] is True
        html = response.content.decode()
        assert "data-rating-inline" in html
        assert f'hx-post="{_reaction_url(relation)}"' in html
        assert 'name="inline"' in html
        assert 'data-action="quick-rate"' not in html

    def test_rated_plan_is_not_listed(self):
        self._make(reaction_rating=3)

        group, _ = self._group()

        assert group is None

    def test_abandoned_plan_is_never_listed(self):
        self._make("Abandoned")

        group, _ = self._group()

        assert group is None

    def test_viewer_does_not_see_plan(self):
        self._make(level=PermissionLevel.VIEWER)

        group, _ = self._group()

        assert group is None

    def test_only_recently_given_plans_are_listed(self):
        from datetime import timedelta

        from django.utils import timezone

        recent = self._make(gift_date=timezone.localdate() - timedelta(days=3))
        self._make(gift_date=timezone.localdate() - timedelta(days=90))
        no_date = self._make()
        no_date.gift_date = None
        no_date.save()

        group, _ = self._group()

        assert [card["relation"].pk for card in group["items"]] == [recent.pk]

    def test_reaction_group_does_not_count_as_needing_attention(self):
        self._make()

        _, response = self._group()

        assert response.context["dashboard_attention_groups"] == []


@pytest.mark.django_db
class TestReactionDisplay:
    @pytest.fixture(autouse=True)
    def setup(self, settings):
        settings.USE_I18N = False
        self.user = UserFactory()
        self.client = Client()
        self.client.force_login(self.user)

    def _make(self, status_name, **kwargs):
        relation = RelationFactory(status=RelationStatus[status_name.upper()], **kwargs)
        create_or_update_permission(self.user, relation, permission_level=PermissionLevel.OWNER)
        return relation

    def test_detail_shows_reaction_with_status_wording(self):
        given = self._make("Given", reaction_rating=4, reaction_note="Big smile")
        abandoned = self._make("Abandoned", reaction_rating=2, reaction_note="Too pricey")

        given_html = self.client.get(
            reverse("gift_manager:relation_detail", kwargs={"pk": given.relation_id}),
            HTTP_HX_REQUEST="true",
        ).content.decode()
        abandoned_html = self.client.get(
            reverse("gift_manager:relation_detail", kwargs={"pk": abandoned.relation_id}),
            HTTP_HX_REQUEST="true",
        ).content.decode()

        assert "Their reaction" in given_html
        assert "Big smile" in given_html
        assert "4 out of 5" in given_html
        assert "How much they would have liked it" in abandoned_html
        assert "Too pricey" in abandoned_html

    def test_detail_hides_reaction_when_status_is_not_terminal(self):
        relation = self._make("Planned", reaction_rating=4, reaction_note="Hidden note")

        html = self.client.get(
            reverse("gift_manager:relation_detail", kwargs={"pk": relation.relation_id}),
            HTTP_HX_REQUEST="true",
        ).content.decode()

        assert "Hidden note" not in html

    def test_person_detail_lists_abandoned_ideas_with_estimated_reactions(self):
        from gift_manager.tests.factories import PersonFactory

        person = PersonFactory()
        create_or_update_permission(self.user, person, permission_level=PermissionLevel.OWNER)
        abandoned = self._make("Abandoned", person=person, reaction_rating=1, reaction_note="Nope")
        unrated = self._make("Abandoned", person=person)
        self._make("Given", person=person, reaction_rating=5)

        response = self.client.get(
            reverse("gift_manager:person_detail", kwargs={"pk": person.person_id}),
            HTTP_HX_REQUEST="true",
        )

        assert response.status_code == 200
        assert {r.pk for r in response.context["abandoned_relations"]} == {
            abandoned.pk,
            unrated.pk,
        }
        html = response.content.decode()
        assert "data-abandoned-ideas" in html
        assert "<details" in html
        assert "Nope" in html
        assert "Estimated" in html

    def test_person_detail_shows_comments_of_abandoned_and_in_progress_plans(self):
        from gift_manager.tests.factories import PersonFactory

        person = PersonFactory()
        create_or_update_permission(self.user, person, permission_level=PermissionLevel.OWNER)
        self._make("Abandoned", person=person, comment="Too expensive in the end")
        self._make("Planned", person=person, comment="Check the colour first")

        html = self.client.get(
            reverse("gift_manager:person_detail", kwargs={"pk": person.person_id}),
            HTTP_HX_REQUEST="true",
        ).content.decode()

        assert "Too expensive in the end" in html
        assert "Check the colour first" in html

    def test_person_detail_shows_each_plan_once(self):
        from gift_manager.tests.factories import PersonFactory

        person = PersonFactory()
        create_or_update_permission(self.user, person, permission_level=PermissionLevel.OWNER)
        in_progress = self._make("Planned", person=person)
        given = self._make("Given", person=person, reaction_rating=4)
        abandoned = self._make("Abandoned", person=person)

        response = self.client.get(
            reverse("gift_manager:person_detail", kwargs={"pk": person.person_id}),
            HTTP_HX_REQUEST="true",
        )

        assert [r.pk for r in response.context["relations"]] == [in_progress.pk]
        assert [r.pk for r in response.context["abandoned_relations"]] == [abandoned.pk]
        assert response.context["given_count"] == 1
        html = response.content.decode()
        assert given.gift.name not in html  # given plans are lazy-loaded in the history
        assert abandoned.gift.name in html

    def test_person_detail_includes_abandoned_group_plans_flagged_as_group(self):
        from gift_manager.tests.factories import PersonFactory
        from gift_manager.tests.factories import PersonGroupFactory

        person = PersonFactory()
        group = PersonGroupFactory()
        person.groups.add(group)
        create_or_update_permission(self.user, person, permission_level=PermissionLevel.OWNER)
        create_or_update_permission(self.user, group, permission_level=PermissionLevel.OWNER)
        relation = GroupRelationFactory(group=group, status=RelationStatus.ABANDONED)
        create_or_update_permission(self.user, relation, permission_level=PermissionLevel.OWNER)

        response = self.client.get(
            reverse("gift_manager:person_detail", kwargs={"pk": person.person_id}),
            HTTP_HX_REQUEST="true",
        )

        assert [r.pk for r in response.context["abandoned_relations"]] == [relation.pk]
        assert group.name in response.content.decode()

    def test_person_detail_without_abandoned_plans_has_no_abandoned_section(self):
        from gift_manager.tests.factories import PersonFactory

        person = PersonFactory()
        create_or_update_permission(self.user, person, permission_level=PermissionLevel.OWNER)
        self._make("Given", person=person)

        response = self.client.get(
            reverse("gift_manager:person_detail", kwargs={"pk": person.person_id}),
            HTTP_HX_REQUEST="true",
        )

        assert "data-abandoned-ideas" not in response.content.decode()

    def test_edit_form_shows_reaction_section_for_given_only(self):
        given = self._make("Given", reaction_rating=3)
        planned = self._make("Planned")

        given_html = self.client.get(
            reverse("gift_manager:relation_edit", kwargs={"pk": given.relation_id}),
            HTTP_HX_REQUEST="true",
        ).content.decode()
        planned_html = self.client.get(
            reverse("gift_manager:relation_edit", kwargs={"pk": planned.relation_id}),
            HTTP_HX_REQUEST="true",
        ).content.decode()

        assert "data-reaction-fields hidden" not in given_html
        assert "data-reaction-fields" in given_html
        assert "data-reaction-fields hidden" in planned_html
        assert "data-rateable-statuses" in given_html


@pytest.mark.django_db
class TestReactionOnCards:
    """Inline stars on unrated cards, read-only stars plus edit link on rated ones."""

    @pytest.fixture(autouse=True)
    def setup(self, settings):
        settings.USE_I18N = False
        self.user = UserFactory()
        self.client = Client()
        self.client.force_login(self.user)

    def _make(self, status_name, *, level=PermissionLevel.OWNER, **kwargs):
        relation = RelationFactory(status=RelationStatus[status_name.upper()], **kwargs)
        create_or_update_permission(self.user, relation, permission_level=level)
        return relation

    def _workspace_html(self):
        response = self.client.get(reverse("gift_manager:relations"))
        assert response.status_code == 200
        return response.content.decode()

    @pytest.mark.parametrize("status_name", ["Given", "Abandoned"])
    def test_unrated_terminal_card_has_inline_stars(self, status_name):
        relation = self._make(status_name)

        html = self._workspace_html()

        assert "data-rating-inline" in html
        assert f'hx-post="{_reaction_url(relation)}"' in html
        # Outlined stars keep unrated cards visibly different from rated (solid) ones.
        assert 'class="far fa-star"' in html

    def test_abandoned_inline_stars_use_estimate_wording(self):
        self._make("Abandoned")

        assert "How much would they have liked it?" in self._workspace_html()

    def test_rated_card_is_read_only_with_edit_link(self):
        relation = self._make("Given", reaction_rating=4)

        html = self._workspace_html()

        assert "data-rating-inline" not in html
        assert "4 out of 5" in html
        assert 'aria-label="Edit reaction"' in html
        assert f'data-edit-url="{_reaction_url(relation)}"' in html

    def test_viewer_sees_stars_without_controls(self):
        self._make("Given", level=PermissionLevel.VIEWER, reaction_rating=4)
        self._make("Given", level=PermissionLevel.VIEWER)

        html = self._workspace_html()

        assert "4 out of 5" in html
        assert "data-rating-inline" not in html
        assert 'aria-label="Edit reaction"' not in html

    @pytest.mark.parametrize("status_name", ["Idea", "Planned", "Purchased"])
    def test_non_terminal_card_has_no_rating_controls(self, status_name):
        self._make(status_name)

        html = self._workspace_html()

        assert "data-rating-inline" not in html
        assert 'aria-label="Edit reaction"' not in html


@pytest.mark.django_db
class TestRelationReactionProfilePromotion:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.user = UserFactory()
        self.client = Client()
        self.client.force_login(self.user)

    def test_reaction_get_includes_promote_checkbox_when_editor_and_not_surprise(self):
        person = PersonFactory()
        create_or_update_permission(self.user, person, permission_level=PermissionLevel.EDITOR)
        gift = GiftFactory()
        create_or_update_permission(self.user, gift, permission_level=PermissionLevel.EDITOR)
        relation = RelationFactory(
            person=person, gift=gift, status=RelationStatus.GIVEN, is_surprise=False
        )
        create_or_update_permission(self.user, relation, permission_level=PermissionLevel.EDITOR)

        res = self.client.get(_reaction_url(relation), HTTP_HX_REQUEST="true")
        assert res.status_code == 200
        assert 'name="promote_to_profile"' in res.content.decode()

    def test_reaction_get_omits_promote_checkbox_when_surprise(self):
        person = PersonFactory()
        create_or_update_permission(self.user, person, permission_level=PermissionLevel.EDITOR)
        gift = GiftFactory()
        create_or_update_permission(self.user, gift, permission_level=PermissionLevel.EDITOR)
        relation = RelationFactory(
            person=person, gift=gift, status=RelationStatus.GIVEN, is_surprise=True
        )
        create_or_update_permission(self.user, relation, permission_level=PermissionLevel.EDITOR)

        res = self.client.get(_reaction_url(relation), HTTP_HX_REQUEST="true")
        assert res.status_code == 200
        assert 'name="promote_to_profile"' not in res.content.decode()

    def test_reaction_get_omits_promote_checkbox_when_group_relation(self):
        relation = GroupRelationFactory(status=RelationStatus.GIVEN)
        create_or_update_permission(self.user, relation, permission_level=PermissionLevel.EDITOR)

        res = self.client.get(_reaction_url(relation), HTTP_HX_REQUEST="true")
        assert res.status_code == 200
        assert 'name="promote_to_profile"' not in res.content.decode()

    def test_reaction_post_with_promote_appends_note_and_promotes_tags_for_rating_4_plus(self):
        tag = GiftTagFactory(name="Ceramics")
        create_or_update_permission(self.user, tag, permission_level=PermissionLevel.VIEWER)

        person = PersonFactory(notes="")
        create_or_update_permission(self.user, person, permission_level=PermissionLevel.EDITOR)

        gift = GiftFactory(name="Pottery Wheel")
        gift.tags.add(tag)
        create_or_update_permission(self.user, gift, permission_level=PermissionLevel.EDITOR)

        relation = RelationFactory(
            person=person, gift=gift, status=RelationStatus.GIVEN, is_surprise=False
        )
        create_or_update_permission(self.user, relation, permission_level=PermissionLevel.EDITOR)

        res = self.client.post(
            _reaction_url(relation),
            {
                "reaction_rating": 5,
                "reaction_note": "A adoré tourner des bols",
                "promote_to_profile": "1",
            },
            HTTP_HX_REQUEST="true",
        )
        assert res.status_code == 200
        person.refresh_from_db()
        assert "Gift plan: Pottery Wheel]: A adoré tourner des bols" in person.notes
        assert person.interests.filter(name="Ceramics").exists()

    def test_reaction_post_with_promote_skips_tags_when_abandoned_plan(self):
        tag = GiftTagFactory(name="Expensive Watch")
        create_or_update_permission(self.user, tag, permission_level=PermissionLevel.VIEWER)

        person = PersonFactory(notes="")
        create_or_update_permission(self.user, person, permission_level=PermissionLevel.EDITOR)

        gift = GiftFactory(name="Chronograph")
        gift.tags.add(tag)
        create_or_update_permission(self.user, gift, permission_level=PermissionLevel.EDITOR)

        relation = RelationFactory(
            person=person, gift=gift, status=RelationStatus.ABANDONED, is_surprise=False
        )
        create_or_update_permission(self.user, relation, permission_level=PermissionLevel.EDITOR)

        res = self.client.post(
            _reaction_url(relation),
            {
                "reaction_rating": 4,
                "reaction_note": "Budget trop élevé pour le moment",
                "promote_to_profile": "1",
            },
            HTTP_HX_REQUEST="true",
        )
        assert res.status_code == 200
        person.refresh_from_db()
        assert "Abandoned gift plan: Chronograph]: Budget trop élevé pour le moment" in person.notes
        # Abandoned plans must NOT promote tags to interests
        assert not person.interests.filter(name="Expensive Watch").exists()

    def test_relation_form_promotes_notes_and_tags_on_save(self):
        tag = GiftTagFactory(name="Gardening")
        create_or_update_permission(self.user, tag, permission_level=PermissionLevel.VIEWER)

        person = PersonFactory(notes="")
        create_or_update_permission(self.user, person, permission_level=PermissionLevel.EDITOR)

        gift = GiftFactory(name="Pruning Shears")
        gift.tags.add(tag)
        create_or_update_permission(self.user, gift, permission_level=PermissionLevel.EDITOR)

        relation = RelationFactory(
            person=person, gift=gift, status=RelationStatus.GIVEN, is_surprise=False
        )
        create_or_update_permission(self.user, relation, permission_level=PermissionLevel.EDITOR)

        form = RelationForm(
            data={
                "recipient": relation.recipient_key,
                "gift": gift.pk,
                "status": relation.status,
                "gift_date": relation.gift_date,
                "reaction_rating": 5,
                "reaction_note": "Parfait pour tailler les rosiers",
                "promote_notes_to_profile": True,
                "promote_tags_to_profile": True,
            },
            instance=relation,
            user=self.user,
        )
        assert form.is_valid(), form.errors
        form.save()

        person.refresh_from_db()
        assert "Gift plan: Pruning Shears]: Parfait pour tailler les rosiers" in person.notes
        assert person.interests.filter(name="Gardening").exists()
