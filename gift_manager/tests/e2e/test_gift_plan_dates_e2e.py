"""Browser checks for the occasion and gift day of the gift plan forms."""

from contextlib import contextmanager
from datetime import date
from datetime import timedelta

import pytest
from django.utils import timezone
from playwright.sync_api import Page
from playwright.sync_api import expect

from gift_manager.models import Event
from gift_manager.models import Relation
from gift_manager.tests.e2e.test_guided_plan import choose_mode
from gift_manager.tests.e2e.test_guided_plan import click_next
from gift_manager.tests.e2e.test_guided_plan import open_guided_flow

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
    page.wait_for_function(
        "!document.querySelector('.htmx-request, .htmx-swapping, .htmx-settling')"
    )


def _login(page: Page, base_url: str):
    page.goto(f"{base_url}/accounts/login/")
    page.fill('input[name="login"]', "alice")
    page.fill('input[name="password"]', "alice_password")
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")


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


def test_guided_flow_saves_the_occasion_and_the_chosen_day(page: Page, live_server, seed_data_e2e):
    christmas = seed_data_e2e.events["christmas"]
    occasion = christmas.next_occurrence(timezone.localdate())
    late = occasion + timedelta(days=3)
    known = set(Relation.objects.values_list("pk", flat=True))
    panel = open_guided_flow(page, live_server)
    panel.locator("select[name='recipient']").select_option(
        f"person:{seed_data_e2e.persons['dad'].person_id}", force=True
    )
    click_next(panel)
    choose_mode(panel, "New gift")
    panel.locator("input[name='new_gift-name']").fill("Late Christmas gift")
    click_next(panel)
    choose_mode(panel, "Existing event")
    with _wait_for_dates(page):
        panel.locator("select[name='event']").select_option(str(christmas.pk), force=True)
    expect(panel.locator("input[name='gift_date']")).to_have_value(occasion.isoformat())
    with _wait_for_dates(page):
        _pick_day(page, late)
    panel.get_by_role("button", name="Create gift plan").click()
    page.wait_for_function("!document.querySelector('.offcanvas.show')")

    plan = Relation.objects.exclude(pk__in=known).get()
    assert (plan.occasion_date, plan.gift_date) == (occasion, late)
