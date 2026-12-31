"""Private AI draft of the user's own tastes, and what friends get from it."""

import datetime as dt
import json
import logging

import pytest
from django.urls import reverse

from gift_manager.models import TASTES_MAX_LENGTH
from gift_manager.models import GiftSuggestionGeneration
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import Profile
from gift_manager.models import ReceivedGift
from gift_manager.suggestions import tastes
from gift_manager.suggestions.ai.client import AIStatusError
from gift_manager.suggestions.ai.prompt import build_ai_payload
from gift_manager.suggestions.history import build_recipient_history
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import UserFactory
from gift_manager.tests.suggestions.conftest import FakeAIClient

pytestmark = pytest.mark.django_db


@pytest.fixture
def user():
    return UserFactory(username="alice")


def receive(user, title, rating=None, **kwargs):
    return ReceivedGift.objects.create(
        recipient_user=user, title=title, reaction_rating=rating, **kwargs
    )


@pytest.fixture
def gifts(user):
    return [
        receive(user, f"Blacksad, volume {number}", 5, received_on=dt.date(2026, 12, 10 - number))
        for number in (1, 2, 3)
    ]


def line(text, *, field="likes_notes", replaces="", gifts=(1, 2)):
    return {"field": field, "text": text, "replaces": replaces, "gifts": list(gifts)}


def ai_answer(*lines):
    return FakeAIClient(canned_responses=[{"lines": list(lines)}])


@pytest.fixture
def use_ai(monkeypatch):
    def _use_ai(client):
        for module in ("gift_manager.views.profile", "gift_manager.suggestions.tastes"):
            monkeypatch.setattr(f"{module}.get_ai_client", lambda: client)
        return client

    return _use_ai


def saved(user) -> Profile:
    return Profile.objects.get(user=user)


def ticked(profile, *texts) -> dict:
    """Return the POST data that shares the draft lines with these texts."""
    lines = [draft for draft in profile.tastes_draft if draft["text"] in texts]
    return {"line": [draft["key"] for draft in lines]} | {
        f"text-{draft['key']}": draft["text"] for draft in lines
    }


# --- Writing the draft


def test_draft_reads_all_ratings_and_notes_without_names(user, gifts, share):
    person = PersonFactory(first_name="Bertrand", family_name="Delacroix")
    share(user, person, level=PermissionLevel.VIEWER)
    gift = receive(user, "Candle from Bertrand", 1, reaction_note="Delacroix knows I hate it")
    gift.giver_persons.add(person)
    receive(user, "Mug", giver_label="Tante Huguette", giver_note="From Huguette with love")
    client = ai_answer(line("Blacksad comics"))

    assert tastes.write_draft(user, client) == ""

    sent = json.dumps(client.payload)
    assert "Blacksad, volume 1" in sent
    assert {gift.get("rating") for gift in client.payload["gifts"]} == {None, 1, 5}
    assert "knows I hate it" in sent
    for name in ("Bertrand", "Delacroix", "Huguette", "alice"):
        assert name not in sent


def test_draft_changes_no_field_and_flags_lines_from_one_gift(user, gifts):
    client = ai_answer(
        line("Blacksad comics"), line("No scented candles", field="avoid_notes", gifts=[2])
    )

    tastes.write_draft(user, client)

    profile = saved(user)
    assert (profile.likes_notes, profile.owned_notes, profile.avoid_notes) == ("", "", "")
    assert [(draft["text"], draft["from_one_giver"]) for draft in profile.tastes_draft] == [
        ("Blacksad comics", False),
        ("No scented candles", True),
    ]


def test_draft_flags_lines_from_several_gifts_of_one_giver(user):
    """A contact and their linked account are the same giver."""
    account = UserFactory()
    aunt, uncle = PersonFactory(account=account), PersonFactory()
    candle, soap, mug, vase, pen = (
        receive(user, title, 1, received_on=dt.date(2026, 12, 20 - day))
        for day, title in enumerate(("Candle", "Soap", "Mug", "Vase", "Pen"))
    )
    candle.giver_accounts.add(account)
    soap.giver_persons.add(aunt, uncle)
    mug.giver_persons.add(uncle)
    ReceivedGift.objects.filter(pk__in=(vase.pk, pen.pk)).update(giver_label="Marie")

    tastes.write_draft(
        user,
        ai_answer(
            line("From the aunt", gifts=[1, 2]),
            line("From both", gifts=[1, 2, 3]),
            line("From Marie", gifts=[4, 5]),
            line("From Marie and the uncle", gifts=[3, 4]),
        ),
    )

    assert {draft["text"]: draft["from_one_giver"] for draft in saved(user).tastes_draft} == {
        "From the aunt": True,
        "From both": False,
        "From Marie": True,
        "From Marie and the uncle": False,
    }


def test_draft_shows_the_line_it_updates(user, gifts):
    Profile.objects.filter(user=user).update(owned_notes="Blacksad, volumes 1 to 2")
    client = ai_answer(
        line("Blacksad, volumes 1 to 3", field="owned_notes", replaces="L1", gifts=[3])
    )

    tastes.write_draft(user, client)

    assert client.payload["current_lines"] == [
        {"id": "L1", "field": "owned_notes", "text": "Blacksad, volumes 1 to 2"}
    ]
    (draft,) = saved(user).tastes_draft
    assert draft["replaces"] == "Blacksad, volumes 1 to 2"
    assert draft["from_one_giver"] is False


def test_draft_skips_unusable_lines(user, gifts):
    Profile.objects.filter(user=user).update(likes_notes="Board games")
    client = ai_answer(
        line("board games"),
        line("Photos of [name]"),
        line("Invented taste", gifts=[]),
        line("Unknown gift", gifts=[99]),
        line("  "),
        line("Bad field", field="ai_share_self_profile"),
    )

    assert tastes.write_draft(user, client) == "up_to_date"
    assert saved(user).tastes_draft is None


@pytest.mark.parametrize(
    "client",
    [
        FakeAIClient(error=AIStatusError(500)),
        FakeAIClient(canned_responses=['{"lines": [{"text": "Hates candles"}]}']),
        FakeAIClient(canned_responses=["Hates candles"]),
    ],
)
def test_failed_draft_is_reported_and_never_logged(user, gifts, client, caplog):
    logging.getLogger("gift_manager").addHandler(caplog.handler)

    assert tastes.write_draft(user, client) == "unavailable"

    assert "AI draft of tastes failed" in caplog.text
    assert "candles" not in caplog.text
    assert "Blacksad" not in caplog.text


def test_drafts_and_ideas_share_the_daily_limit(user, gifts, settings):
    settings.GIFT_SUGGESTIONS_AI_DAILY_LIMIT = 2
    GiftSuggestionGeneration.objects.create(user=user, person=PersonFactory(), succeeded=True)

    assert tastes.write_draft(user, ai_answer(line("Blacksad comics"))) == ""
    client = ai_answer(line("Cooking"))
    assert tastes.write_draft(user, client) == "limit"
    assert client.calls == []


# --- Sharing it


def test_only_ticked_lines_are_shared_as_edited(client, user, gifts, use_ai):
    use_ai(ai_answer(line("Blacksad comics"), line("No candles", field="avoid_notes")))
    Profile.objects.filter(user=user).update(likes_notes="Board games")
    client.post(reverse("gift_manager:tastes_draft_write"))
    data = ticked(saved(user), "Blacksad comics")
    data[f"text-{data['line'][0]}"] = "Follows the\nBlacksad comics"

    response = client.post(reverse("gift_manager:tastes_draft_share"), data)

    assert response.status_code == 302
    profile = saved(user)
    assert profile.likes_notes == "Board games\nFollows the Blacksad comics"
    assert profile.avoid_notes == ""
    assert profile.tastes_draft is None


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        ("Comics\nVolumes 1 to 2\nMugs", "Comics\nVolumes 1 to 3\nMugs"),
        ("Comics\nVolumes 1 and 2, signed", "Comics\nVolumes 1 and 2, signed\nVolumes 1 to 3"),
        ("Comics\n\nMugs", "Comics\n\nMugs\nVolumes 1 to 3"),
    ],
)
def test_update_never_replaces_a_line_edited_since_the_draft(user, gifts, current, expected):
    Profile.objects.filter(user=user).update(owned_notes="Volumes 1 to 2")
    tastes.write_draft(
        user, ai_answer(line("Volumes 1 to 3", field="owned_notes", replaces="L1", gifts=[3]))
    )
    profile = saved(user)
    profile.owned_notes = current

    tastes.share_draft_lines(profile, {profile.tastes_draft[0]["key"]: "Volumes 1 to 3"})

    assert saved(user).owned_notes == expected


def test_new_line_does_not_take_the_place_of_a_blank_one(user, gifts):
    Profile.objects.filter(user=user).update(likes_notes="Cooking\n\nHiking")
    tastes.write_draft(user, ai_answer(line("Blacksad comics")))
    profile = saved(user)

    tastes.share_draft_lines(profile, {profile.tastes_draft[0]["key"]: "Blacksad comics"})

    assert saved(user).likes_notes == "Cooking\n\nHiking\nBlacksad comics"


def test_sharing_keeps_the_edits_not_saved_yet(client, user, gifts, use_ai):
    use_ai(ai_answer(line("Blacksad comics")))
    client.post(reverse("gift_manager:tastes_draft_write"))
    data = ticked(saved(user), "Blacksad comics") | {
        "likes_notes": "Typed but not saved",
        "avoid_notes": "Peanuts",
    }

    response = client.post(
        reverse("gift_manager:tastes_draft_share"), data, headers={"HX-Request": "true"}
    )

    assert response.status_code == 200
    profile = saved(user)
    assert profile.likes_notes == "Typed but not saved\nBlacksad comics"
    assert profile.avoid_notes == "Peanuts"
    assert "1 line shared." in response.content.decode()


def test_too_long_field_shares_nothing_and_keeps_the_draft(client, user, gifts, use_ai):
    use_ai(ai_answer(line("Blacksad comics")))
    Profile.objects.filter(user=user).update(likes_notes="x" * TASTES_MAX_LENGTH)
    client.post(reverse("gift_manager:tastes_draft_write"))

    response = client.post(
        reverse("gift_manager:tastes_draft_share"),
        ticked(saved(user), "Blacksad comics")
        | {"likes_notes": "x" * TASTES_MAX_LENGTH, "avoid_notes": "Peanuts"}
        | {"initial-likes_notes": "x" * TASTES_MAX_LENGTH},
        headers={"HX-Request": "true"},
    )

    assert response.status_code == 422
    assert response["HX-Reswap"] == "none"
    profile = saved(user)
    assert profile.tastes_draft
    assert profile.avoid_notes == ""


def test_sharing_without_a_ticked_line_keeps_the_draft(client, user, gifts, use_ai):
    use_ai(ai_answer(line("Blacksad comics")))
    client.post(reverse("gift_manager:tastes_draft_write"))

    response = client.post(
        reverse("gift_manager:tastes_draft_share"), {}, headers={"HX-Request": "true"}
    )

    assert response.status_code == 422
    assert saved(user).tastes_draft


def test_page_of_an_older_draft_changes_nothing(client, user, gifts, use_ai):
    use_ai(ai_answer(line("Blacksad comics")))
    client.post(reverse("gift_manager:tastes_draft_write"))
    old_page = ticked(saved(user), "Blacksad comics") | {"likes_notes": "Old page"}
    use_ai(ai_answer(line("Board games")))
    client.post(reverse("gift_manager:tastes_draft_write"))

    response = client.post(
        reverse("gift_manager:tastes_draft_share"), old_page, headers={"HX-Request": "true"}
    )

    assert response.status_code == 422
    profile = saved(user)
    assert profile.likes_notes == ""
    assert [draft["text"] for draft in profile.tastes_draft] == ["Board games"]


@pytest.mark.parametrize(
    "changed_elsewhere", [{"avoid_notes": "Peanut allergy"}, {"ai_share_self_profile": False}]
)
def test_sharing_from_an_old_page_keeps_the_newer_changes(
    client, user, gifts, use_ai, changed_elsewhere
):
    use_ai(ai_answer(line("Blacksad comics")))
    Profile.objects.filter(user=user).update(ai_share_self_profile=True)
    client.post(reverse("gift_manager:tastes_draft_write"))
    opened_with = {"initial-avoid_notes": "", "initial-ai_share_self_profile": "True"}
    page = {"likes_notes": "", "avoid_notes": "", "ai_share_self_profile": "on"} | opened_with
    Profile.objects.filter(user=user).update(**changed_elsewhere)

    response = client.post(
        reverse("gift_manager:tastes_draft_share"),
        ticked(saved(user), "Blacksad comics") | page,
        follow=True,
    )

    assert "Newer changes from another page were kept" in response.content.decode()
    profile = saved(user)
    for field, value in changed_elsewhere.items():
        assert getattr(profile, field) == value
    assert profile.likes_notes == "Blacksad comics"


def test_sharing_works_after_saving_from_the_same_page(client, user, gifts, use_ai):
    """The page can still hold the values from before the save, when its answer got lost."""
    use_ai(ai_answer(line("Blacksad comics")))
    client.post(reverse("gift_manager:tastes_draft_write"))
    page = {"initial-avoid_notes": "", "avoid_notes": "Peanuts\r\nNuts"}
    client.post(reverse("gift_manager:update_profile_preferences"), page)

    client.post(
        reverse("gift_manager:tastes_draft_share"),
        ticked(saved(user), "Blacksad comics") | page | {"likes_notes": ""},
    )

    profile = saved(user)
    assert profile.likes_notes == "Blacksad comics"
    assert profile.avoid_notes == "Peanuts\nNuts"


def test_line_breaks_count_once_in_the_longest_text(client, user):
    text = "\n".join(["x" * 99] * (TASTES_MAX_LENGTH // 100))

    client.post(
        reverse("gift_manager:update_profile_preferences"),
        {"likes_notes": text.replace("\n", "\r\n")},
    )

    assert saved(user).likes_notes == text


def test_short_names_friends_and_listed_givers_are_removed(user, share):
    share(user, PersonFactory(first_name="Jo"), level=PermissionLevel.VIEWER)
    user.profile.friends.add(UserFactory(username="zoe_k", first_name="Zoé").profile)
    receive(user, "Mug", 4, giver_label="Marie, Paul", reaction_note="Marie, Jo and Zoé chose it")
    client = ai_answer()

    tastes.write_draft(user, client)

    note = client.payload["gifts"][0]["note"]
    assert note == "[name], [name] and [name] chose it"


def test_common_words_of_the_givers_stay_in_the_gifts(user, share):
    share(user, PersonFactory(first_name="Ana", family_name="De"), level=PermissionLevel.VIEWER)
    for label in ("Aunt Marie and Uncle Jo", "Les amis du club"):
        gift = receive(user, "Dungeons and Dragons", giver_label=label)
    gift.giver_persons.add(PersonFactory(first_name="An", family_name="La"))
    gift.giver_accounts.add(UserFactory(first_name="Son", last_name="Le"))
    receive(
        user, "Les Cités obscures", reaction_note="Un jeu de cartes de Jo, marie, An, Son et Ana"
    )
    client = ai_answer()

    tastes.write_draft(user, client)

    gifts = client.payload["gifts"]
    assert {gift["title"] for gift in gifts} == {"Dungeons and Dragons", "Les Cités obscures"}
    assert [gift["note"] for gift in gifts if "note" in gift] == [
        "Un jeu de cartes de [name], [name], [name], [name] et [name]"
    ]


def test_names_of_group_members_and_their_accounts_are_removed(user, share):
    """The user can name a member of a group without having access to that member."""
    family, giver_group = PersonGroupFactory(), PersonGroupFactory()
    share(user, family, level=PermissionLevel.VIEWER)
    subgroup = PersonGroupFactory()
    subgroup.parent_groups.add(giver_group)
    for group, name, username in (
        (family, "Bertrand", "bebert75"),
        (giver_group, "Huguette", "tatahug"),
        (subgroup, "Raymond", "momond"),
    ):
        PersonFactory(first_name=name, account=UserFactory(username=username)).groups.add(group)
    names = ("Bertrand", "bebert75", "Huguette", "tatahug", "Raymond", "momond")
    gift = receive(user, "Mug", 4, reaction_note=" ".join(names))
    gift.giver_groups.add(giver_group)
    client = ai_answer()

    tastes.write_draft(user, client)

    assert client.payload["gifts"][0]["note"] == " ".join(["[name]"] * len(names))


def test_deleting_the_draft_shares_nothing(client, user, gifts, use_ai):
    use_ai(ai_answer(line("Blacksad comics")))
    client.post(reverse("gift_manager:tastes_draft_write"))

    client.post(reverse("gift_manager:tastes_draft_delete"))

    profile = saved(user)
    assert profile.tastes_draft is None
    assert profile.likes_notes == ""


def test_page_without_ai_offers_no_draft(client, user, gifts, use_ai):
    use_ai(None)

    page = client.get(reverse("gift_manager:profile_tastes")).content.decode()

    assert reverse("gift_manager:tastes_draft_write") not in page
    assert client.post(reverse("gift_manager:tastes_draft_write")).status_code == 404


# --- What a friend gets


@pytest.fixture
def friend(user, share):
    """A friend of the user, with a contact linked to the user's account."""
    friend = UserFactory(username="bob")
    friend.profile.friends.add(user.profile)
    person = PersonFactory(first_name="Alice", account=user)
    share(friend, person, level=PermissionLevel.VIEWER)
    friend.contact = person
    return friend


def friend_payload(friend) -> dict:
    return build_ai_payload(
        # A new instance: the cached account of the contact would keep the old profile
        build_recipient_history(friend, Person.objects.get(pk=friend.contact.pk)),
        viewer=friend,
        available_tag_names=[],
        avoid_names=[],
        count=1,
        language="en",
    )


def test_draft_and_private_ratings_never_reach_a_friend(client, user, gifts, friend, use_ai):
    use_ai(ai_answer(line("Secret draft line")))
    Profile.objects.filter(user=user).update(ai_share_self_profile=True)
    before = friend_payload(friend)
    receive(user, "Scented candle", 1, reaction_note="Awful smell")
    client.post(reverse("gift_manager:tastes_draft_write"))
    assert saved(user).tastes_draft

    assert friend_payload(friend) == before
    client.force_login(friend)
    page = client.get(
        reverse("gift_manager:person_detail", kwargs={"pk": friend.contact.person_id})
    ).content.decode()
    assert "Secret draft line" not in page
    assert "Awful smell" not in page


def test_shared_tastes_reach_a_friend_in_full(client, user, friend):
    likes = "\n".join(f"Series number {number}" for number in range(60))
    avoid = "\n".join(f"No thing {number}" for number in range(30))
    Profile.objects.filter(user=user).update(
        ai_share_self_profile=True,
        likes_notes=likes,
        owned_notes="Blacksad, volumes 1 to 6",
        avoid_notes=avoid,
    )

    payload = friend_payload(friend)

    assert payload["recipient"]["likes"] == likes
    assert payload["recipient"]["already_has"] == "Blacksad, volumes 1 to 6"
    assert payload["avoid"] == avoid.splitlines()
    client.force_login(friend)
    page = client.get(
        reverse("gift_manager:person_detail", kwargs={"pk": friend.contact.person_id})
    ).content.decode()
    assert "Blacksad, volumes 1 to 6" in page
    assert "Series number 59" in page


def test_shared_tastes_stay_out_of_the_ai_without_consent(user, friend):
    Profile.objects.filter(user=user).update(
        likes_notes="Blacksad comics", owned_notes="A telescope", ai_share_self_profile=False
    )

    sent = json.dumps(friend_payload(friend))

    assert "Blacksad" not in sent
    assert "telescope" not in sent


# --- Reminder


def reminder_shown(client) -> bool:
    page = client.get(reverse("gift_manager:received_gift_list")).content.decode()
    return "tastes-reminder" in page


def test_reminder_comes_back_after_three_new_ratings(client, user, use_ai):
    use_ai(ai_answer(line("Cooking", gifts=[1])))
    receive(user, "Unrated")
    receive(user, "Pan", 4)
    receive(user, "Knife", 2)
    assert not reminder_shown(client)
    receive(user, "Bowl", 5)
    assert reminder_shown(client)

    client.post(reverse("gift_manager:tastes_reminder_hide"))
    assert not reminder_shown(client)

    for title in ("Cup", "Plate", "Fork"):
        receive(user, title, 3)
    assert reminder_shown(client)
    client.post(reverse("gift_manager:tastes_draft_write"))
    assert not reminder_shown(client)


def test_no_reminder_without_ai(client, user, gifts, use_ai):
    use_ai(None)

    assert not reminder_shown(client)
