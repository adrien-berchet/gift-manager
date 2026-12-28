"""Browser checks for the occasion and gift day of the gift plan forms."""

import re
import time
from contextlib import contextmanager
from datetime import date
from datetime import timedelta

import pytest
from django.utils import timezone
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.gift_plan_dates import YEARS_PER_PAGE
from gift_manager.models import Event
from gift_manager.models import Relation
from gift_manager.statuses import RelationStatus
from gift_manager.tests.e2e.test_new_gift_plan_e2e import name_new
from gift_manager.tests.e2e.test_new_gift_plan_e2e import open_new_plan
from gift_manager.tests.e2e.test_new_gift_plan_e2e import open_plan_over_page
from gift_manager.tests.e2e.test_new_gift_plan_e2e import wait_for_htmx

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.frontend, pytest.mark.e2e]


def _pick_day(page: Page, day: date):
    # The date input is replaced by a flatpickr widget: set the date through its API
    page.evaluate(
        "day => document.getElementById('id_gift_date')._flatpickr.setDate(day, true)",
        day.isoformat(),
    )


@contextmanager
def _wait_for_dates(page: Page):
    """Wait until the dates were answered and their fields are ready to be used again."""
    with page.expect_response(lambda response: "/relations/dates/" in response.url):
        yield
    wait_for_htmx(page)


def _login(page: Page, base_url: str):
    page.goto(f"{base_url}/accounts/login/")
    page.fill('input[name="login"]', "alice")
    page.fill('input[name="password"]', "alice_password")
    page.press('input[name="password"]', "Enter")
    page.wait_for_url(lambda url: "/login/" not in url)


def test_christmas_given_a_few_days_later(page: Page, live_server, seed_data_e2e):
    christmas = seed_data_e2e.events["christmas"]
    first = christmas.next_occurrence(timezone.localdate())
    second = christmas.next_occurrence(first + timedelta(days=1))
    late = second + timedelta(days=3)
    _login(page, live_server.url)
    page.goto(f"{live_server.url}/relations/create/", wait_until="networkidle")
    occasion = page.locator("#id_occasion_date")
    gift_day = page.locator("input[name='gift_date']")
    hint = page.locator("#gift-plan-dates")
    expect(page.get_by_label("Occasion")).to_have_count(0)

    with _wait_for_dates(page):
        page.locator("select[name='event']").select_option(str(christmas.pk), force=True)
    expect(occasion).to_have_value(first.isoformat())
    expect(gift_day).to_have_value(first.isoformat())

    # The day follows the occasion until another one is chosen
    with _wait_for_dates(page):
        occasion.select_option(second.isoformat())
    expect(gift_day).to_have_value(second.isoformat())
    with _wait_for_dates(page):
        _pick_day(page, late)
    expect(hint).to_contain_text(f"3 days after Christmas {second.year}.")
    with _wait_for_dates(page):
        occasion.select_option(first.isoformat())
    expect(gift_day).to_have_value(late.isoformat())

    with _wait_for_dates(page):
        page.get_by_role("button", name="Back to").click()
    expect(gift_day).to_have_value(first.isoformat())
    # The calendars of the replaced fields are gone: the gift day and the date of a new event remain
    expect(page.locator(".flatpickr-calendar")).to_have_count(2)


def test_a_plan_in_the_panel_and_one_in_the_page_do_not_mix(page: Page, live_server, seed_data_e2e):
    birthday = seed_data_e2e.events["mom_birthday"]
    birthday_day = birthday.next_occurrence(timezone.localdate()).isoformat()
    christmas = seed_data_e2e.events["christmas"]
    _login(page, live_server.url)
    page.goto(f"{live_server.url}/relations/create/", wait_until="networkidle")
    _pick_day(page, date(2030, 1, 2))
    page_form, panel = open_plan_over_page(page)
    page_day = page_form.locator("[name='gift_date']")
    panel_day = panel.locator("[name='gift_date']")

    with _wait_for_dates(page):
        panel.locator("#id_event").select_option(str(birthday.pk))
    expect(panel_day).to_have_value(birthday_day)
    expect(page_day).to_have_value("2030-01-02")
    with _wait_for_dates(page):
        _pick_day(page, date(2031, 5, 4))
    with _wait_for_dates(page):
        panel.get_by_role("button", name="Back to").click()
    expect(panel_day).to_have_value(birthday_day)

    # The form of the closed panel is still there, before the one of the page
    panel.locator(".btn-close").first.click()
    page.locator("#discard-changes-btn").click()
    expect(panel).to_be_hidden()
    expect(page_form.locator("#id_recipient_filter")).to_be_focused()
    name_new(page_form, "gift", "Red scarf")
    expect(page_form.locator("#plan-price-link")).to_have_attribute("disabled", "")
    with _wait_for_dates(page):
        page_form.locator("#id_event").select_option(str(christmas.pk))
    expect(page_day).to_have_value("2030-01-02")
    with _wait_for_dates(page):
        page_form.get_by_role("button", name="Back to").click()
    expect(page_day).to_have_value("2029-12-25")


def test_a_late_distance_does_not_break_the_dates_that_replaced_it(
    page: Page, live_server, seed_data_e2e
):
    christmas = seed_data_e2e.events["christmas"]
    panel = open_new_plan(page, live_server)
    with _wait_for_dates(page):
        panel.locator("#id_event").select_option(str(christmas.pk))
    with _wait_for_dates(page):
        _pick_day(page, date(2031, 5, 4))
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def answer_the_distance_last(route):
        if route.request.headers.get("hx-target") == "gift-day-distance":
            time.sleep(0.5)
        route.continue_()

    page.route("**/relations/dates/**", answer_the_distance_last)

    # The event and the gift day are both put back at once
    panel.locator(".btn-close").first.click()
    with _wait_for_dates(page):
        page.locator("#discard-changes-btn").click()

    assert errors == []


def test_any_date_of_the_event_can_be_chosen(page: Page, live_server, seed_data_e2e):
    christmas = seed_data_e2e.events["christmas"]
    first = christmas.next_occurrence(timezone.localdate())
    _login(page, live_server.url)
    page.goto(f"{live_server.url}/relations/create/", wait_until="networkidle")
    occasion = page.locator("#id_occasion_date")
    other_dates = page.get_by_role("group", name="Other dates")
    with _wait_for_dates(page):
        page.locator("select[name='event']").select_option(str(christmas.pk), force=True)

    with _wait_for_dates(page):
        occasion.select_option(label="Other date…")
    expect(occasion).to_have_value(first.isoformat())
    expect(other_dates.get_by_role("status")).to_be_in_viewport()
    expect(other_dates.locator("[aria-current='date']")).to_have_text(str(first.year))
    with _wait_for_dates(page):
        page.get_by_role("button", name="Later dates").click()
    expect(page.get_by_role("button", name="Later dates")).to_be_focused()
    chosen = other_dates.locator(".occasion-page-date").last
    year = int(chosen.inner_text())
    assert year > first.year + YEARS_PER_PAGE
    with _wait_for_dates(page):
        chosen.press("Enter")

    expect(other_dates).to_have_count(0)
    expect(occasion).to_be_focused()
    expect(occasion).to_have_value(first.replace(year=year).isoformat())
    expect(page.locator("input[name='gift_date']")).to_have_value(
        first.replace(year=year).isoformat()
    )


def test_any_date_can_be_typed_without_javascript(
    browser, browser_context_args, live_server, seed_data_e2e
):
    christmas = seed_data_e2e.events["christmas"]
    plan = seed_data_e2e.relations[0]
    plan.event = christmas
    plan.save()
    chosen = christmas.date.replace(year=timezone.localdate().year + 10)
    context = browser.new_context(**browser_context_args, java_script_enabled=False)
    page = context.new_page()
    _login(page, live_server.url)
    page.goto(f"{live_server.url}/relations/{plan.relation_id}/edit/")

    page.get_by_label("Occasion").select_option(label="Other date…")
    page.get_by_label("Other date").fill((chosen - timedelta(days=2)).isoformat())
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("The closest date is").first).to_be_visible()
    expect(page.get_by_label("Occasion")).to_have_value("other")
    page.get_by_label("Other date").fill(chosen.isoformat())
    page.get_by_role("button", name="Save").click()
    page.wait_for_url(lambda url: "/edit/" not in url)
    context.close()

    plan.refresh_from_db()
    assert plan.occasion_date == chosen


def test_the_day_of_a_given_plan_stays_when_browsing_dates(page: Page, live_server, seed_data_e2e):
    """Browse from the form of a plan, up to the first dates of its event."""
    christmas = seed_data_e2e.events["christmas"]
    given_on = christmas.date + timedelta(days=2)
    plan = seed_data_e2e.relations[0]
    plan.event = christmas
    plan.occasion_date = christmas.date
    plan.gift_date = given_on
    plan.status = RelationStatus.GIVEN
    plan.save()
    _login(page, live_server.url)
    page.goto(f"{live_server.url}/relations/{plan.relation_id}/edit/", wait_until="networkidle")
    other_dates = page.get_by_role("group", name="Other dates")
    earlier = page.get_by_role("button", name="Earlier dates")

    with _wait_for_dates(page):
        page.locator("#id_occasion_date").select_option(label="Other date…")
    while earlier.get_attribute("aria-disabled") is None:
        with _wait_for_dates(page):
            earlier.press("Enter")
        expect(earlier).to_be_focused()
    chosen = other_dates.locator(".occasion-page-date").nth(1)
    year = int(chosen.inner_text())
    with _wait_for_dates(page):
        chosen.click()

    expect(page.locator("#id_occasion_date")).to_have_value(
        christmas.date.replace(year=year).isoformat()
    )
    expect(page.locator("input[name='gift_date']")).to_have_value(given_on.isoformat())


def test_a_birthday_follows_the_recipient(page: Page, live_server, seed_data_e2e):
    days = {}
    for key, day in (("dad", 3), ("mom", 17)):
        person = seed_data_e2e.persons[key]
        person.birthday_day, person.birthday_month = day, 4
        person.save()
        days[f"person:{person.person_id}"] = person.next_birthday(timezone.localdate())
    _login(page, live_server.url)
    page.goto(f"{live_server.url}/relations/create/", wait_until="networkidle")
    with _wait_for_dates(page):
        page.locator("select[name='event']").select_option(
            str(Event.objects.get_birthday_event().pk), force=True
        )

    for recipient, birthday in days.items():
        with _wait_for_dates(page):
            page.locator("select[name='recipient']").select_option(recipient, force=True)
        expect(page.locator("#id_occasion_date")).to_have_value(birthday.isoformat())
        expect(page.locator("input[name='gift_date']")).to_have_value(birthday.isoformat())


def test_new_plan_saves_the_occasion_and_the_chosen_day(page: Page, live_server, seed_data_e2e):
    christmas = seed_data_e2e.events["christmas"]
    occasion = christmas.next_occurrence(timezone.localdate())
    late = occasion + timedelta(days=3)
    known = set(Relation.objects.values_list("pk", flat=True))
    panel = open_new_plan(page, live_server)
    panel.locator("select[name='recipient']").select_option(
        f"person:{seed_data_e2e.persons['dad'].person_id}", force=True
    )
    name_new(panel, "gift", "Late Christmas gift")
    with _wait_for_dates(page):
        panel.locator("select[name='event']").select_option(str(christmas.pk), force=True)
    expect(panel.locator("input[name='gift_date']")).to_have_value(occasion.isoformat())
    with _wait_for_dates(page):
        _pick_day(page, late)
    panel.get_by_role("button", name="Save").click()
    page.wait_for_function("!document.querySelector('.offcanvas.show')")

    plan = Relation.objects.exclude(pk__in=known).get()
    assert (plan.occasion_date, plan.gift_date) == (occasion, late)


def test_french_dates_in_the_page_and_the_panel(page: Page, live_server, seed_data_e2e):
    plan = seed_data_e2e.relations[0]
    plan.gift_date = date(2030, 12, 28)
    plan.save()
    _login(page, live_server.url)
    link = f"/fr/relations/{plan.relation_id}/edit/"

    page.goto(live_server.url + link, wait_until="networkidle")
    expect(page.get_by_label("Jour du cadeau")).to_have_value("28 décembre 2030")
    page.goto(f"{live_server.url}/fr/relations/", wait_until="networkidle")
    page.locator(f"a[href$='{link}']:visible").first.click()
    gift_day = page.locator("#editPanel").get_by_label("Jour du cadeau")
    expect(gift_day).to_have_value("28 décembre 2030")
    # Closing an untouched form asks nothing
    page.locator("#editPanel").get_by_role("button", name="Fermer").first.click()
    expect(page.locator("#editPanel")).to_be_hidden()
    page.locator(f"a[href$='{link}']:visible").first.click()
    with _wait_for_dates(page):
        gift_day.fill("2 mars 2031")
        gift_day.press("Tab")
    expect(page.locator("#editPanel input[name='gift_date']")).to_have_value("2031-03-02")


def test_french_dates_in_the_panel_of_an_event(page: Page, live_server, seed_data_e2e):
    _login(page, live_server.url)
    page.goto(f"{live_server.url}/fr/events/", wait_until="networkidle")
    page.locator("a[href$='/events/create/']:visible").first.click()
    panel = page.locator("#editPanel")
    panel.locator("input[name='schedule_type'][value='one_time']").check()
    day = panel.get_by_role("textbox", name=re.compile("^Date"))
    day.fill("2 mars 2031")
    day.press("Tab")
    expect(panel.locator("input[name='date']")).to_have_value("2031-03-02")


def test_a_phone_keeps_a_single_date_field(browser, playwright, live_server, seed_data_e2e):
    christmas = seed_data_e2e.events["christmas"]
    context = browser.new_context(**playwright.devices["Pixel 7"])
    page = context.new_page()
    _login(page, live_server.url)
    page.goto(f"{live_server.url}/relations/create/", wait_until="networkidle")
    with _wait_for_dates(page):
        page.locator("select[name='event']").select_option(str(christmas.pk), force=True)

    with _wait_for_dates(page):
        page.get_by_label("Gift day").fill("2031-12-28")

    expect(page.locator("#gift-plan-dates input[type='date']")).to_have_count(1)
    expect(page.locator("input[name='gift_date']")).to_have_value("2031-12-28")
    context.close()


def _select_plans(page: Page, plans):
    page.locator(".advanced-list-tools-summary").first.click()
    page.locator("#toggle-selection-relation-grid").click()
    for plan in plans:
        page.locator(f"#relation-grid .bulk-select-item[value='{plan.relation_id}']").check()


def test_several_plans_change_their_occasion_then_their_day(page: Page, live_server, seed_data_e2e):
    christmas = seed_data_e2e.events["christmas"]
    first = christmas.next_occurrence(timezone.localdate())
    second = christmas.next_occurrence(first + timedelta(days=1))
    plans = seed_data_e2e.relations[:2]
    _login(page, live_server.url)
    page.goto(f"{live_server.url}/relations/advanced/", wait_until="networkidle")
    toolbar = page.locator(".bulk-actions-toolbar")
    panel = page.locator("#editPanel")

    _select_plans(page, plans)
    toolbar.get_by_role("button", name="Change the occasion").click()
    expect(panel).to_contain_text("2 gift plans will be changed.")
    expect(panel.locator(".offcanvas-title-text")).to_have_text("Change the occasion")
    with _wait_for_dates(page):
        panel.locator("select[name='event']").select_option(str(christmas.pk), force=True)
    # The dates that are not in the list are found page by page, as for a single plan
    with _wait_for_dates(page):
        panel.locator("#id_occasion_date").select_option("other")
    with _wait_for_dates(page):
        panel.locator(".occasion-page-date", has_text=str(second.year)).click()
    expect(panel.locator("#id_occasion_date")).to_have_value(second.isoformat())
    expect(panel.locator("input[name='gift_date']")).to_have_count(0)
    panel.get_by_role("button", name="Save").click()

    expect(panel).not_to_be_visible()
    expect(page.locator(".toast", has_text="2 gift plans updated")).to_be_visible()
    expect(toolbar.locator(".selected-count")).to_have_text("0")
    for plan in plans:
        plan.refresh_from_db()
        assert (plan.event, plan.occasion_date, plan.gift_date) == (christmas, second, second)

    day = second + timedelta(days=3)
    for plan in plans:
        page.locator(f"#relation-grid .bulk-select-item[value='{plan.relation_id}']").check()
    toolbar.get_by_role("button", name="Change the gift day").click()
    expect(panel.locator("input[name='gift_date']")).to_have_value(second.isoformat())
    _pick_day(page, day)
    panel.get_by_role("button", name="Save").click()

    expect(panel).not_to_be_visible()
    for plan in plans:
        plan.refresh_from_db()
        assert (plan.occasion_date, plan.gift_date) == (second, day)
