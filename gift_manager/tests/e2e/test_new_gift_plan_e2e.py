"""Browser tests of the form of a new gift plan, which creates what it needs while typing."""

import re
from datetime import date

import pytest
from django.urls import reverse
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import Relation
from gift_manager.statuses import RelationStatus
from gift_manager.tests.e2e.test_dashboard_layout import login

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.frontend,
    pytest.mark.e2e,
]


def open_new_plan(page: Page, live_server):
    """Open the form in the side panel from the gift plan list."""
    login(page, live_server.url)
    page.goto(f"{live_server.url}/relations/", wait_until="networkidle")
    page.wait_for_function("typeof window.htmx?.process === 'function'")
    page.locator("a[href$='/relations/create/']:visible").first.click()
    panel = page.locator("#editPanel")
    expect(panel.locator("#id_recipient_filter")).to_be_visible()
    return panel


def name_new(form, chooser: str, name: str) -> None:
    """Type a name that is not in the list of a chooser, and create it."""
    field = form.locator(f"#id_{chooser}_filter")
    field.click()
    field.press_sequentially(name)
    form.page.locator(".type-filter-option--create").click()
    expect(field).to_have_value(name)


def pick_date(page: Page, field_id: str, day: date) -> None:
    page.evaluate(
        "([id, day]) => document.getElementById(id)._flatpickr.setDate(day, true)",
        [field_id, day.isoformat()],
    )


def test_a_selector_used_while_the_panel_slides_in_keeps_its_text_and_place(
    page: Page, live_server, seed_data_e2e
):
    login(page, live_server.url)
    page.goto(f"{live_server.url}/relations/", wait_until="networkidle")
    # Long enough to type before the panel has opened, as on a slow device
    page.add_style_tag(content="#editPanel { transition-duration: 3s !important; }")
    page.locator("a[href$='/relations/create/']:visible").first.click()
    panel = page.locator("#editPanel")
    field = panel.locator("#id_gift_filter")

    field.focus()
    page.keyboard.type("Wool h")
    expect(panel).to_have_class(re.compile(r"\bshowing\b"))
    expect(panel).to_have_css("transform", "none")
    page.wait_for_function(
        """() => {
            const left = selector => document.querySelector(selector).getBoundingClientRect().left;
            return Math.abs(left(".type-filter-popup") - left("#editPanel #id_gift_filter")) < 2;
        }""",
        timeout=5_000,
    )
    page.keyboard.type("at")

    expect(field).to_have_value("Wool hat")
    expect(page.locator(".type-filter-option--create")).to_be_visible()


def test_everything_is_created_from_one_form(page: Page, live_server, seed_data_e2e):
    panel = open_new_plan(page, live_server)

    name_new(panel, "recipient", "Anna Maria Martin")
    expect(panel.locator("#id_new_person-first_name")).to_have_value("Anna")
    expect(panel.locator("#id_new_person-family_name")).to_have_value("Maria Martin")
    panel.locator("#id_new_person-first_name").fill("Anna Maria")
    panel.locator("#id_new_person-family_name").fill("Martin")
    expect(panel.locator("#id_recipient_filter")).to_have_value("Anna Maria Martin")
    panel.get_by_text("Complete this person").click()
    panel.locator("#id_new_person-notes").fill("Likes tea")
    panel.locator("#id_new_person-groups").select_option(label="Friends")

    name_new(panel, "gift", "Blue scarf")
    panel.get_by_text("Complete this gift").click()
    panel.locator("#id_new_gift-price").fill("19.90")

    name_new(panel, "event", "Housewarming")
    pick_date(page, "id_new_event-date", date(2031, 5, 4))
    gift_day = panel.locator("#gift-plan-dates [name='gift_date']")
    expect(gift_day).to_have_value("2031-05-04")
    panel.get_by_text("Complete this event").click()
    expect(panel.locator("#id_new_event-recurrence")).to_be_hidden()
    panel.get_by_label("Repeating").check()
    panel.locator("#id_new_event-recurrence").select_option("yearly")
    expect(panel.locator("#id_occasion_date")).to_have_value("2031-05-04")

    panel.locator("#id_comment").fill("Size M")
    panel.get_by_text("More details").click()
    # The price and the link of a new gift are not asked twice
    expect(panel.locator("#id_price")).to_be_hidden()
    panel.locator("#id_status").select_option(label="To prepare")
    panel.get_by_role("button", name="Save").click()

    expect(panel).to_be_hidden()
    plan = Relation.objects.get(gift__name="Blue scarf")
    assert (plan.person.first_name, plan.person.notes) == ("Anna Maria", "Likes tea")
    assert list(plan.person.groups.values_list("name", flat=True)) == ["Friends"]
    assert (str(plan.effective_price), plan.price) == ("19.90", None)
    assert plan.event.schedule_type == Event.ScheduleType.RECURRING
    assert plan.occasion_date == plan.gift_date == date(2031, 5, 4)
    assert (plan.comment, plan.status) == ("Size M", RelationStatus.PLANNED)


def test_a_new_name_can_be_corrected_or_undone(page: Page, live_server, seed_data_e2e):
    panel = open_new_plan(page, live_server)
    gift = panel.locator("#id_gift_filter")
    tag = panel.locator("#id_gift_new")
    expect(panel.locator("#new_gift")).to_be_hidden()

    name_new(panel, "gift", "Blue scarff")
    expect(tag).to_be_visible()
    expect(panel.locator("#new_gift")).to_be_visible()

    # Opened again, the field holds the name to correct
    gift.click()
    expect(gift).to_have_value("Blue scarff")
    gift.press("End")
    gift.press("Backspace")
    gift.press("Enter")
    expect(gift).to_have_value("Blue scarf")
    expect(panel.locator("#id_new_gift-name")).to_have_value("Blue scarf")

    panel.locator("#id_gift_clear").click()
    expect(tag).to_be_hidden()
    expect(gift).to_have_value("")
    expect(panel.locator("#new_gift")).to_be_hidden()

    # An existing gift replaces a new one
    name_new(panel, "gift", "Another scarf")
    existing = seed_data_e2e.gifts["novel"]
    panel.locator("#id_gift").select_option(str(existing.pk))
    expect(tag).to_be_hidden()
    mom = seed_data_e2e.persons["mom"]
    panel.locator("#id_recipient").select_option(f"person:{mom.person_id}")
    before = Gift.objects.count()
    panel.get_by_role("button", name="Save").click()
    expect(panel).to_be_hidden()
    assert Gift.objects.count() == before


def test_a_corrected_name_stays_when_its_field_is_opened_again(
    page: Page, live_server, seed_data_e2e
):
    panel = open_new_plan(page, live_server)
    recipient = panel.locator("#id_recipient_filter")
    first_name = panel.locator("#id_new_person-first_name")
    family_name = panel.locator("#id_new_person-family_name")
    name_new(panel, "recipient", "Jean Marc Dupont")
    first_name.fill("Jean Marc")
    family_name.fill("Dupont")

    recipient.click()
    panel.locator("#id_comment").click()

    expect(recipient).to_have_value("Jean Marc Dupont")
    expect(first_name).to_have_value("Jean Marc")
    expect(family_name).to_have_value("Dupont")


@pytest.mark.parametrize("undone_by", ["clear button", "listed object"])
def test_an_undone_object_leaves_nothing_to_the_next_one(
    page: Page, live_server, seed_data_e2e, undone_by
):
    panel = open_new_plan(page, live_server)
    name_new(panel, "recipient", "Zoe")
    panel.get_by_text("Complete this person").click()
    panel.locator("#id_new_person-notes").fill("Allergic to nuts")
    panel.locator("#id_new_person-birthday_day").select_option("4")
    panel.locator("#id_new_person-groups").select_option(label="Friends")
    name_new(panel, "event", "Housewarming")
    pick_date(page, "id_new_event-date", date(2031, 5, 4))
    panel.get_by_text("Complete this event").click()
    panel.get_by_label("Repeating").check()
    panel.locator("#id_new_event-recurrence").select_option("yearly")

    if undone_by == "clear button":
        panel.locator("#id_recipient_clear").click()
        panel.locator("#id_event_clear").click()
    else:
        mom = seed_data_e2e.persons["mom"]
        christmas = seed_data_e2e.events["christmas"]
        panel.locator("#id_recipient").select_option(f"person:{mom.person_id}")
        panel.locator("#id_event").select_option(str(christmas.pk))
    name_new(panel, "recipient", "Max")
    name_new(panel, "event", "Party")

    expect(panel.locator("#id_new_person-first_name")).to_have_value("Max")
    expect(panel.locator("#id_new_person-notes")).to_have_value("")
    expect(panel.locator("#id_new_person-birthday_day")).to_have_value("")
    expect(panel.locator("#id_new_person-groups")).to_have_values([])
    expect(panel.locator("#id_new_event-date")).to_have_value("")
    expect(panel.locator("#id_new_event-date_shown")).to_have_value("")
    expect(panel.get_by_label("One-time")).to_be_checked()
    expect(panel.locator("#id_new_event-recurrence")).to_be_hidden()


def test_the_errors_of_an_undone_object_go_with_it(page: Page, live_server, seed_data_e2e):
    panel = open_new_plan(page, live_server)
    name_new(panel, "recipient", "Zoe")
    panel.get_by_text("Complete this person").click()
    panel.locator("#id_new_person-birthday_day").select_option("4")
    name_new(panel, "gift", "Blue scarf")
    name_new(panel, "event", "Housewarming")
    panel.get_by_role("button", name="Save").click()
    summary = panel.locator(".form-error-summary")
    expect(summary.get_by_role("listitem")).to_have_count(2)

    panel.locator("#id_event_clear").click()
    expect(summary.get_by_role("listitem")).to_have_text(["Day: Enter both the day and the month."])
    name_new(panel, "event", "Party")
    expect(panel.locator("#new_event .invalid-feedback")).to_have_count(0)
    expect(panel.locator("#id_new_event-date_shown")).not_to_have_attribute("aria-invalid", "true")
    expect(panel.locator("#new_person .invalid-feedback")).to_be_visible()

    panel.locator("#id_recipient_clear").click()
    expect(summary).to_have_count(0)


def test_a_listed_name_is_not_offered_again(page: Page, live_server, seed_data_e2e):
    panel = open_new_plan(page, live_server)
    name = seed_data_e2e.gifts["novel"].name
    create = page.locator(".type-filter-option--create")

    panel.locator("#id_gift_filter").click()
    page.keyboard.type(name[:-1])
    expect(create).to_be_visible()
    page.keyboard.type(name[-1].upper())
    expect(create).to_have_count(0)
    page.keyboard.type(" zzz")
    expect(panel.get_by_text("No gift with this name")).to_be_visible()
    expect(create).to_have_attribute("aria-selected", "true")


def test_the_gift_day_moves_with_the_event(page: Page, live_server, seed_data_e2e):
    panel = open_new_plan(page, live_server)
    folded = panel.locator("#gift-day-without-event [name='gift_date']")
    shown = panel.locator("#gift-plan-dates [name='gift_date']")
    expect(folded).to_have_count(1)

    panel.locator("#id_event").select_option(str(seed_data_e2e.events["christmas"].pk))
    expect(shown).to_have_count(1)
    expect(folded).to_have_count(0)

    panel.locator("#id_event_clear").click()
    expect(folded).to_have_count(1)
    expect(shown).to_have_count(0)


def test_the_summary_follows_the_folded_details(page: Page, live_server, seed_data_e2e):
    panel = open_new_plan(page, live_server)
    details = panel.locator("[data-plan-details]")
    summary = details.locator("summary")
    expect(summary).to_contain_text("Idea")
    expect(details.locator("[data-summary-private]")).to_be_visible()

    summary.click()
    panel.locator("#id_status").select_option(label="To give")
    panel.locator(".sharing-permission-select").first.select_option(index=1)
    panel.locator("#id_is_surprise").check()
    summary.click()

    expect(summary).to_contain_text("To give")
    expect(details.locator("[data-summary-private]")).to_be_hidden()
    expect(details.locator("[data-summary-shared]")).to_be_visible()
    expect(details.locator("[data-summary-surprise]")).to_be_visible()


def test_an_error_opens_what_holds_it_and_keeps_the_input(page: Page, live_server, seed_data_e2e):
    panel = open_new_plan(page, live_server)
    name_new(panel, "recipient", "Anna")
    panel.get_by_text("Complete this person").click()
    panel.locator("#id_new_person-birthday_day").select_option("31")
    panel.locator("#id_new_person-birthday_month").select_option("2")
    name_new(panel, "gift", "Blue scarf")

    panel.get_by_role("button", name="Save").click()

    summary = panel.locator(".form-error-summary")
    expect(summary).to_be_focused()
    expect(summary).to_contain_text("Enter a valid date.")
    expect(panel.locator("#new_person details")).to_have_attribute("open", "")
    expect(panel.locator("#id_recipient_filter")).to_have_value("Anna")
    expect(panel.locator("#id_gift_filter")).to_have_value("Blue scarf")
    panel.get_by_role("button", name="Cancel").click()
    expect(page.locator("#unsaved-changes-modal")).to_be_visible()


def test_a_name_that_matches_nothing_is_kept_when_leaving_the_field(
    page: Page, live_server, seed_data_e2e
):
    panel = open_new_plan(page, live_server)
    event = panel.locator("#id_event_filter")

    event.click()
    page.keyboard.type("Housewarming")
    panel.locator("#id_comment").click()

    expect(event).to_have_value("Housewarming")
    expect(panel.locator("#id_event_new")).to_be_visible()
    expect(panel.locator("#new_event")).to_be_visible()

    # A part of a listed name is only a search
    gift = panel.locator("#id_gift_filter")
    gift.click()
    page.keyboard.type(seed_data_e2e.gifts["novel"].name[:-1])
    page.keyboard.press("Tab")
    expect(gift).to_have_value("")
    expect(panel.locator("#new_gift")).to_be_hidden()


def test_a_link_without_a_name_asks_for_the_name(page: Page, live_server, seed_data_e2e):
    """A shop page without a title is captured with its address only."""
    login(page, live_server.url)
    page.goto(f"{live_server.url}/relations/create/?new_gift-url=https://example.com/scarf")

    name = page.locator("#id_new_gift-name")
    expect(name).to_be_visible()
    name.fill("Blue scarf")
    expect(page.locator("#id_gift_filter")).to_have_value("Blue scarf")


def test_a_value_refused_by_the_browser_is_shown(page: Page, live_server, seed_data_e2e):
    panel = open_new_plan(page, live_server)
    name_new(panel, "gift", "Blue scarf")
    panel.get_by_text("Complete this gift").click()
    link = panel.locator("#id_new_gift-url")
    link.fill("not a link")
    panel.get_by_text("Complete this gift").click()
    expect(link).to_be_hidden()

    panel.get_by_role("button", name="Save").click()

    expect(link).to_be_visible()
    expect(link).to_be_focused()


def test_fields_refreshed_by_a_choice_do_not_forget_the_input(
    page: Page, live_server, seed_data_e2e
):
    panel = open_new_plan(page, live_server)
    with page.expect_response(lambda response: "dates" in response.url):
        panel.locator("#id_event").select_option(str(seed_data_e2e.events["christmas"].pk))
    expect(panel.locator("#gift-plan-dates [name='gift_date']")).to_have_count(1)
    page.wait_for_load_state("networkidle")

    panel.get_by_role("button", name="Cancel").click()

    expect(page.locator("#unsaved-changes-modal")).to_be_visible()


@pytest.mark.parametrize("page_name", ["new plan", "plan", "new event"])
def test_an_untouched_page_is_left_without_a_warning(
    page: Page, live_server, seed_data_e2e, page_name
):
    paths = {
        "new plan": reverse("gift_manager:relation_create"),
        "plan": reverse(
            "gift_manager:relation_edit",
            kwargs={"pk": seed_data_e2e.relations[0].relation_id},
        ),
        "new event": reverse("gift_manager:event_create"),
    }
    login(page, live_server.url)
    page.goto(f"{live_server.url}{paths[page_name]}", wait_until="networkidle")
    form_url = page.url

    page.locator("#main-form").get_by_role("link", name="Cancel").click()

    expect(page).not_to_have_url(form_url)


@pytest.mark.parametrize(
    ("url_name", "field_id"),
    [("relation_create", "id_gift_date"), ("event_create", "id_date")],
)
def test_a_page_where_only_a_date_changed_is_left_with_a_warning(
    page: Page, live_server, seed_data_e2e, url_name, field_id
):
    login(page, live_server.url)
    page.goto(f"{live_server.url}{reverse(f'gift_manager:{url_name}')}", wait_until="networkidle")
    pick_date(page, field_id, date(2031, 5, 4))

    page.locator("#main-form").get_by_role("link", name="Cancel").click()

    expect(page.locator("#unsaved-changes-modal")).to_be_visible()


def wait_for_htmx(page: Page) -> None:
    """Wait until the answers are in the page and what they brought reacts to the user."""
    page.wait_for_function(
        "!document.querySelector('.htmx-request, .htmx-swapping, .htmx-settling')"
    )


def open_plan_over_page(page: Page) -> tuple:
    """Open the form of a second plan in the side panel, from a gift created over the page."""
    page.keyboard.press("Control+k")
    page.locator("a[href$='/gifts/create/']:visible").click()
    panel = page.locator("#editPanel")
    panel.locator("#id_name").fill("Blue scarf")
    panel.locator("[name='after_save']").click()
    expect(panel.locator("#id_recipient_filter")).to_be_visible()
    wait_for_htmx(page)
    return page.locator("#main-form"), panel


def test_the_hints_of_a_plan_in_the_panel_are_not_those_of_the_page(
    page: Page, live_server, seed_data_e2e
):
    plan = seed_data_e2e.relations[0]
    login(page, live_server.url)
    page.goto(f"{live_server.url}/relations/{plan.relation_id}/edit/", wait_until="networkidle")
    with page.expect_response("**/relations/repeat-gift-hint/**") as gift_hint:
        _, panel = open_plan_over_page(page)
    assert gift_hint.value.url.count("recipient=") == gift_hint.value.url.count("gift=") == 1

    with page.expect_response("**/relations/surprise-default/**") as surprise:
        panel.locator("#id_recipient").select_option(index=1)
    assert surprise.value.url.count("recipient=") == 1


def test_without_javascript(browser, live_server, seed_data_e2e):
    context = browser.new_context(java_script_enabled=False)
    try:
        page = context.new_page()
        page.goto(f"{live_server.url}/accounts/login/")
        page.locator("[name=login]").fill("alice")
        page.locator("[name=password]").fill("alice_password")
        page.locator("[name=password]").press("Enter")
        page.goto(f"{live_server.url}/relations/create/")
        mom = seed_data_e2e.persons["mom"]

        page.locator("#id_recipient").select_option(f"person:{mom.person_id}")
        page.get_by_role("group", name="Or a new gift").locator("[name='new_gift-name']").fill(
            "Blue scarf"
        )
        page.locator("[name='new_event-name']").fill("Housewarming")
        page.locator("[name='new_event-date']").fill("2031-05-04")
        page.get_by_role("button", name="Save").click()

        plan = Relation.objects.get(gift__name="Blue scarf")
        assert plan.person == mom
        assert (plan.event.name, plan.gift_date) == ("Housewarming", date(2031, 5, 4))
    finally:
        context.close()
