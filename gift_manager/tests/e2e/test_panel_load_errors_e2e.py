"""Browser checks: a panel that fails to load shows an error with a working Retry."""

import re
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from django.utils import translation
from playwright.sync_api import Locator
from playwright.sync_api import Page
from playwright.sync_api import Route
from playwright.sync_api import expect

from gift_manager.models import Event
from gift_manager.models import PermissionLevel
from gift_manager.models import Relation
from gift_manager.permissions import create_or_update_permission
from gift_manager.statuses import RelationStatus
from gift_manager.tests.e2e.test_qa_second_pass_e2e import _contrast
from gift_manager.tests.e2e.test_received_gift_e2e import login_as
from gift_manager.tests.e2e.test_received_gift_e2e import open_page
from gift_manager.tests.e2e.test_relation_reaction import make_plan
from gift_manager.tests.e2e.test_theme_contrast_e2e import COLORS_JS
from gift_manager.tests.e2e.test_theme_contrast_e2e import MIN_CONTRAST
from gift_manager.tests.e2e.test_theme_contrast_e2e import _wait_for_transitions
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import RelationFactory

pytestmark = [pytest.mark.frontend, pytest.mark.e2e]

FAILURES = pytest.mark.parametrize("failure", [500, 404, "network"])


@pytest.fixture
def plans(seed_data_e2e):
    """Two of Alice's plans for one gift: her sister's, then her best friend's."""
    gift = GiftFactory(name="Chess set")
    create_or_update_permission(seed_data_e2e.alice, gift, permission_level=PermissionLevel.OWNER)
    relations = []
    for person in ("sister", "best_friend"):
        relation = RelationFactory(
            person=seed_data_e2e.persons[person],
            gift=gift,
            event=None,
            status=RelationStatus.PLANNED,
        )
        create_or_update_permission(
            seed_data_e2e.alice, relation, permission_level=PermissionLevel.OWNER
        )
        relations.append(relation)
    return relations


def open_gift_page(page: Page, live_server, plan: Relation, language: str = "en") -> None:
    login_as(page, live_server.url, "alice")
    with translation.override(language):
        gift_url = reverse("gift_manager:gift_detail", kwargs={"pk": plan.gift.gift_id})
    open_page(page, f"{live_server.url}{gift_url}")


def plan_button(page: Page, plan: Relation, action: str) -> Locator:
    return page.locator(f'.relation-item [data-action="{action}"][href*="{plan.relation_id}"]')


def request_path(button: Locator) -> str:
    """The path that the panel requests for this button."""
    return button.evaluate(
        "el => new URL(el.dataset.detailUrl || el.getAttribute('href'), location.href).pathname"
    )


def fail(route: Route, failure) -> None:
    if failure == "network":
        route.abort()
    else:
        route.fulfill(status=failure, content_type="text/html", body="<h1>Broken</h1>")


def fail_requests(page: Page, path: str, failure, times: int, method: str = "GET") -> list:
    """Fail the first requests to a path, then let them through. Returns every request seen."""
    seen = []

    def handle(route: Route) -> None:
        if route.request.method != method:
            route.continue_()
            return
        seen.append(route.request)
        if len(seen) <= times:
            fail(route, failure)
        else:
            route.continue_()

    page.route(lambda url: url.split("?")[0].endswith(path), handle)
    return seen


def hold_requests(page: Page, path: str) -> list[Route]:
    """Keep the requests to a path pending until the test answers them."""
    held = []

    def hold(route: Route) -> None:
        held.append(route)

    page.route(lambda url: url.split("?")[0].endswith(path), hold)
    return held


def wait_for_held(page: Page, held: list[Route]) -> Route:
    for _ in range(100):
        if held:
            return held[0]
        page.wait_for_timeout(50)
    message = "The expected request was not sent"
    raise AssertionError(message)


def expect_error(panel: Locator, message: str) -> Locator:
    """Check the error of the panel, alone on screen, and return its Retry button."""
    alert = panel.get_by_role("alert")
    expect(alert).to_have_count(1)
    expect(alert).to_contain_text(message)
    expect(
        panel.get_by_role("status").filter(has=panel.page.locator(".loading-spinner"))
    ).to_have_count(0)
    expect(panel.locator(".loading-skeleton:visible")).to_have_count(0)
    retry = alert.get_by_role("button", name="Retry")
    expect(retry).to_be_in_viewport()
    return retry


def expect_no_error(panel: Locator) -> None:
    expect(panel.get_by_role("alert")).to_have_count(0)
    expect(panel.get_by_role("button", name="Retry")).to_have_count(0)


@FAILURES
def test_failed_details_can_be_retried(page: Page, live_server, plans, failure):
    plan = plans[0]
    open_gift_page(page, live_server, plan)
    button = plan_button(page, plan, "detail")
    requests = fail_requests(page, request_path(button), failure, times=2)

    button.click()
    panel = page.locator("#detailPanel")
    expect_error(panel, "Failed to load details. Please try again.").click()
    # The keyboard stays in the dialog although the button it was on is gone
    expect(panel).to_be_focused()

    # The second request fails too: the error comes back
    retry = expect_error(panel, "Failed to load details. Please try again.")
    assert len(requests) == 2
    retry.click()
    expect(panel.locator("#detailContent .detail-content")).to_contain_text(str(plan.person))
    expect_no_error(panel)
    assert len({request.url for request in requests}) == 1


@FAILURES
def test_failed_edit_form_can_be_retried(page: Page, live_server, plans, failure):
    plan = plans[0]
    open_gift_page(page, live_server, plan)
    button = plan_button(page, plan, "edit")
    requests = fail_requests(page, request_path(button), failure, times=2)

    button.click()
    panel = page.locator("#editPanel")
    message = "Error loading form. Please try again."
    expect_error(panel, message).click()
    expect(panel).to_be_focused()
    retry = expect_error(panel, message)
    expect(panel.locator(".offcanvas-title-text")).to_have_text("Edit")
    assert len(requests) == 2

    retry.click()
    form = panel.locator("form.relation-form")
    expect(form).to_be_visible()
    expect(form.locator('[name="recipient"]')).to_have_value(f"person:{plan.person.person_id}")
    expect_no_error(panel)
    assert len({request.url for request in requests}) == 1

    # The form that Retry brought is a working one
    form.get_by_role("button", name="Save").click()
    expect(panel).to_be_hidden()


def test_details_of_another_plan_show_no_leftover_error(page: Page, live_server, plans):
    failing, other = plans
    open_gift_page(page, live_server, failing)
    fail_requests(page, request_path(plan_button(page, failing, "detail")), 500, times=1)
    held = hold_requests(page, request_path(plan_button(page, other, "detail")))
    panel = page.locator("#detailPanel")

    plan_button(page, failing, "detail").click()
    expect_error(panel, "Failed to load details.")
    panel.get_by_role("button", name="Close").click()
    expect(panel).to_be_hidden()

    plan_button(page, other, "detail").click()
    route = wait_for_held(page, held)
    expect(panel.locator("#detailLoading")).to_be_in_viewport()
    expect_no_error(panel)
    route.continue_()
    expect(panel.locator(".detail-content")).to_contain_text(str(other.person))
    expect_no_error(panel)


def test_form_of_another_plan_shows_no_leftover_error(page: Page, live_server, plans):
    failing, other = plans
    open_gift_page(page, live_server, failing)
    fail_requests(page, request_path(plan_button(page, failing, "edit")), 500, times=1)
    held = hold_requests(page, request_path(plan_button(page, other, "edit")))
    panel = page.locator("#editPanel")

    plan_button(page, failing, "edit").click()
    expect_error(panel, "Error loading form.")
    panel.get_by_role("button", name="Close").click()
    expect(panel).to_be_hidden()

    plan_button(page, other, "edit").click()
    route = wait_for_held(page, held)
    expect(panel.locator("#offcanvasLoading")).to_be_in_viewport()
    expect_no_error(panel)
    route.continue_()
    expect(panel.locator('form.relation-form [name="recipient"]')).to_have_value(
        f"person:{other.person.person_id}"
    )
    expect_no_error(panel)


@pytest.mark.parametrize(
    ("action", "panel_id"), [("detail", "#detailPanel"), ("edit", "#editPanel")]
)
def test_late_failure_does_not_hide_a_newer_plan(page: Page, live_server, plans, action, panel_id):
    """The first plan's request fails after the user has already opened another plan."""
    slow, other = plans
    open_gift_page(page, live_server, slow)
    held = hold_requests(page, request_path(plan_button(page, slow, action)))
    held_other = hold_requests(page, request_path(plan_button(page, other, action)))
    panel = page.locator(panel_id)

    plan_button(page, slow, action).click()
    route = wait_for_held(page, held)
    expect(panel).to_have_class(re.compile(r"\bshow\b(?!ing)"))
    panel.get_by_role("button", name="Close").click()
    expect(panel).to_be_hidden()
    plan_button(page, other, action).click()
    expect(panel).to_be_visible()

    with page.expect_event("requestfinished", lambda r: r.url == route.request.url):
        fail(route, 500)
    other_route = wait_for_held(page, held_other)
    page.wait_for_timeout(100)
    expect_no_error(panel)
    other_route.continue_()
    expect(panel.locator(".detail-content, form.relation-form").first).to_be_visible()
    expect_no_error(panel)


def test_refused_page_refresh_keeps_the_tooltips(page: Page, live_server, plans):
    """A failed refresh leaves the page as it was, so its tooltips must stay."""
    person = plans[0].person
    login_as(page, live_server.url, "alice")
    person_url = reverse("gift_manager:person_detail", kwargs={"pk": person.person_id})
    open_page(page, f"{live_server.url}{person_url}")
    button = page.locator('.detail-page-shell [data-bs-toggle="tooltip"]').first
    has_tooltip = "el => Boolean(bootstrap.Tooltip.getInstance(el))"
    assert button.evaluate(has_tooltip)
    requests = fail_requests(page, person_url, 500, times=1)

    with page.expect_console_message(lambda m: "Response Status Error" in m.text):
        page.evaluate("document.body.dispatchEvent(new CustomEvent('list:update'))")

    assert len(requests) == 1
    assert button.evaluate(has_tooltip)


@pytest.fixture
def parties(seed_data_e2e):
    """Two of Alice's yearly events."""
    events = [
        EventFactory(name=name, date=timezone.localdate() + timedelta(days=30), recurrence="yearly")
        for name in ("Alpha party", "Beta party")
    ]
    for event in events:
        create_or_update_permission(
            seed_data_e2e.alice, event, permission_level=PermissionLevel.OWNER
        )
    return events


def open_event_details(page: Page, event: Event) -> Locator:
    """Open the details of an event from the list and return the panel's content."""
    page.locator(
        f'[data-action="detail"][data-detail-url*="{event.event_id}"]:visible'
    ).first.click()
    details = page.locator("#detailContent")
    expect(details).to_contain_text(event.name)
    return details


def hold_occurrence(page: Page, year: int) -> list[Route]:
    """Keep the requests for one year of an event pending until the test answers them."""
    held = []

    def hold(route: Route) -> None:
        held.append(route)

    page.route(lambda url: f"occurrence={year}-" in url, hold)
    return held


def answer_late(page: Page, route: Route) -> None:
    """Let a held details request through, and wait until htmx has handled its answer."""
    page.evaluate(
        """() => {
            window.lateAnswerHandled = false;
            document.getElementById('detailContent').addEventListener(
                'htmx:beforeSwap', () => setTimeout(() => { window.lateAnswerHandled = true; }),
                { once: true });
        }"""
    )
    route.continue_()
    page.wait_for_function("window.lateAnswerHandled")


def test_late_date_of_an_event_does_not_replace_a_newer_event(
    page: Page, live_server, seed_data_e2e, parties
):
    """The date links send their own request, which overlaps with the next opening."""
    alpha, beta = parties
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:events')}")
    held = hold_occurrence(page, alpha.date.year + 1)
    panel = page.locator("#detailPanel")

    open_event_details(page, alpha).locator('[data-occurrence-nav="next"]').click()
    route = wait_for_held(page, held)
    panel.get_by_role("button", name="Close").click()
    expect(panel).to_be_hidden()
    details = open_event_details(page, beta)

    answer_late(page, route)
    expect(details).to_contain_text(beta.name)
    expect(details).not_to_contain_text(alpha.name)
    expect(details).to_be_visible()


def test_dates_of_an_event_follow_the_last_link_used(
    page: Page, live_server, seed_data_e2e, parties
):
    event = parties[0]
    year = event.date.year
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:events')}")
    details = open_event_details(page, event)
    current = details.locator(".event-occurrence-current strong")
    following = details.locator('[data-occurrence-nav="next"]')
    previous = details.locator('[data-occurrence-nav="previous"]')

    # From one date to the next, and back
    following.click()
    expect(current).to_contain_text(str(year + 1))
    following.click()
    expect(current).to_contain_text(str(year + 2))
    previous.click()
    expect(current).to_contain_text(str(year + 1))

    # The other link is used before the first one has answered
    held = hold_occurrence(page, year)
    previous.click()
    route = wait_for_held(page, held)
    following.click()
    expect(current).to_contain_text(str(year + 2))
    answer_late(page, route)
    expect(current).to_contain_text(str(year + 2))


@pytest.mark.parametrize("failure", [500, 404, 403, "network"])
def test_failed_save_keeps_what_was_typed(page: Page, live_server, plans, failure):
    plan = plans[0]
    open_gift_page(page, live_server, plan)
    button = plan_button(page, plan, "edit")
    path = request_path(button)
    button.click()
    panel = page.locator("#editPanel")
    comment = panel.locator('form.relation-form [name="comment"]')
    comment.fill("Wrap it in blue paper")
    requests = fail_requests(page, path, failure, times=1, method="POST")

    panel.get_by_role("button", name="Save").click()
    # Said once, in a toast, next to the form
    toast = page.locator("#toastContainer .toast")
    expect(toast).to_have_count(1)
    expect(toast).to_be_visible()
    expect(comment).to_be_visible()
    expect(comment).to_have_value("Wrap it in blue paper")
    expect_no_error(panel)

    panel.get_by_role("button", name="Save").click()
    expect(panel).to_be_hidden()
    assert len(requests) == 2
    plan.refresh_from_db()
    assert plan.comment == "Wrap it in blue paper"


def test_failed_hint_keeps_the_form(page: Page, live_server, plans):
    """A request that the form sends on its own is not the load of the panel."""
    open_gift_page(page, live_server, plans[0])
    fail_requests(page, "/repeat-gift-hint/", 500, times=1)

    with page.expect_response(lambda r: "repeat-gift-hint" in r.url):
        plan_button(page, plans[0], "edit").click()
    panel = page.locator("#editPanel")
    expect(page.locator("#toastContainer .toast")).to_have_count(1)
    expect(panel.locator("form.relation-form")).to_be_visible()
    expect_no_error(panel)


def test_errors_are_translated_and_fit_a_phone(page: Page, live_server, plans):
    page.set_viewport_size({"width": 375, "height": 800})
    open_gift_page(page, live_server, plans[0], language="fr")
    for action, panel_id, message, label in (
        (
            "detail",
            "#detailPanel",
            "Le chargement des détails a échoué.",
            "Réessayer de charger les détails",
        ),
        (
            "edit",
            "#editPanel",
            "Erreur lors du chargement du formulaire.",
            "Réessayer de charger le contenu",
        ),
    ):
        button = plan_button(page, plans[0], action)
        fail_requests(page, request_path(button), 500, times=1)
        button.click()
        panel = page.locator(panel_id)
        expect(panel.get_by_role("alert")).to_contain_text(message)
        retry = panel.get_by_role("button", name=label)
        expect(retry).to_have_text("Réessayer")
        expect(retry).to_be_in_viewport(ratio=1)
        box = retry.bounding_box()
        assert box["x"] >= 0
        assert box["x"] + box["width"] <= 375
        panel.get_by_role("button", name="Fermer").click()
        expect(panel).to_be_hidden()


def test_retry_of_the_reaction_prompt_keeps_its_undo(page: Page, live_server, seed_data_e2e):
    plan = make_plan(seed_data_e2e, gift_name="Kite", status="planned", due_in_days=1)
    login_as(page, live_server.url, "alice")
    open_page(page, f"{live_server.url}{reverse('gift_manager:home')}")
    fail_requests(page, f"/relations/{plan.relation_id}/reaction/", 500, times=1)
    page.locator(".dashboard-action-group--upcoming .gift-plan-card", has_text="Kite").locator(
        "[data-action='quick-given']"
    ).click()

    panel = page.locator("#editPanel")
    expect_error(panel, "Error loading form.").click()
    expect(panel.locator("#relation-reaction-form")).to_be_visible()
    expect(panel.locator("#editPanelUndo").get_by_role("button", name="Undo")).to_be_visible()


def test_error_is_readable_in_both_themes(page: Page, live_server, plans):
    open_gift_page(page, live_server, plans[0])
    button = plan_button(page, plans[0], "detail")
    fail_requests(page, request_path(button), 500, times=1)
    button.click()
    expect_error(page.locator("#detailPanel"), "Failed to load details.")

    selector = "#detailErrorMessage, #detailError button"
    for theme in ("light", "dark"):
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        _wait_for_transitions(page, selector)
        colors = page.evaluate(COLORS_JS, selector)
        assert len(colors) == 2
        unreadable = [row for row in colors if _contrast(row[1], row[2]) < MIN_CONTRAST]
        assert not unreadable, (theme, unreadable)


RECORD_ANNOUNCEMENTS_JS = """() => {
    window.announcements = [];
    const region = document.getElementById('sr-live-region');
    new MutationObserver(() => {
        if (region.textContent) window.announcements.push(region.textContent.trim());
    }).observe(region, { childList: true });
}"""


def test_screen_reader_announcements_are_translated(page: Page, live_server, plans):
    plan = plans[0]
    open_gift_page(page, live_server, plan, language="fr")
    page.evaluate(RECORD_ANNOUNCEMENTS_JS)
    failed = "Une erreur s'est produite. Veuillez réessayer."
    button = plan_button(page, plan, "detail")
    fail_requests(page, request_path(button), 500, times=1)

    button.click()
    panel = page.locator("#detailPanel")
    expect(panel.get_by_role("alert")).to_contain_text("Le chargement des détails a échoué.")
    page.wait_for_function("window.announcements.some(text => text.endsWith(' : ouvert'))")
    # The panel's own alert already says that the load failed
    assert failed not in page.evaluate("window.announcements")
    panel.get_by_role("button", name="Fermer").click()
    expect(panel).to_be_hidden()

    # Any other failed request is still announced: by the toast, when it comes from the edit panel
    fail_requests(page, "/repeat-gift-hint/", 500, times=1)
    plan_button(page, plan, "edit").click()
    expect(page.locator(".toast[role='alert']")).to_contain_text(failed)
    assert failed not in page.evaluate("window.announcements")


def test_an_announcement_is_not_cleared_by_the_one_before(page: Page, live_server, plans):
    open_gift_page(page, live_server, plans[0])

    # Each message stays for one second: read the second one after the time of the first is over
    announced = page.evaluate("""async () => {
        const wait = (delay) => new Promise(resolve => setTimeout(resolve, delay));
        const manager = window.accessibilityManager;
        manager.announceToScreenReader('First');
        await wait(600);
        manager.announceToScreenReader('Second');
        await wait(600);
        return document.getElementById('sr-live-region').textContent;
    }""")

    assert announced == "Second"


def test_a_panel_without_a_title_yet_is_announced_by_its_kind(page: Page, live_server, plans):
    open_gift_page(page, live_server, plans[0])
    page.evaluate(RECORD_ANNOUNCEMENTS_JS)
    button = plan_button(page, plans[0], "edit")
    hold_requests(page, request_path(button))

    button.click()
    page.wait_for_function("window.announcements.some(text => text.endsWith('opened'))")

    assert "Panel opened" in page.evaluate("window.announcements")


@pytest.mark.parametrize(
    ("outcome", "region", "alerts"),
    [
        ("saved", ["Form submitted successfully"], set()),
        # The error summary of the form and the toast say the same thing
        (422, [], {"Please correct the errors below."}),
        (500, [], {"A server error occurred. Please try again."}),
        ("network", [], {"An error occurred. Please try again."}),
    ],
)
def test_a_save_is_announced_once_with_its_outcome(
    page: Page, live_server, plans, outcome, region, alerts
):
    open_gift_page(page, live_server, plans[0])
    edit_url = reverse("gift_manager:gift_edit", kwargs={"pk": plans[0].gift.gift_id})
    page.evaluate(RECORD_ANNOUNCEMENTS_JS)
    page.locator("#detail-page-more-actions").click()
    page.locator(f'[data-action="edit"][href="{edit_url}"]').first.click()
    form = page.locator("#editPanel form[hx-post]")
    expect(form).to_be_visible()
    page.wait_for_function("window.announcements.some(text => text.endsWith(' opened'))")
    page.evaluate("window.announcements = []")
    if outcome == 422:
        # Only the server refuses the empty name
        form.evaluate("f => { f.noValidate = true; f.querySelector('[name=name]').value = ''; }")
    elif outcome != "saved":
        fail_requests(page, edit_url, outcome, times=1, method="POST")

    with page.expect_request(lambda request: request.method == "POST"):
        form.locator("[type=submit]").first.click()

    toasts = page.locator(".toast[role='alert']")
    if alerts:
        expect(toasts).to_have_count(1)
    # Both the request and its announcements are over once htmx has nothing left in flight
    expect(page.locator("#editPanel .htmx-request")).to_have_count(0)
    page.wait_for_load_state("networkidle")
    if region:
        page.wait_for_function("window.announcements.some(text => text !== 'Loading...')")
    heard = [text for text in page.evaluate("window.announcements") if text != "Loading..."]
    assert heard == region
    shown = page.locator(".toast[role='alert'] .toast-body, .form-error-summary > div")
    assert {text.strip() for text in shown.all_inner_texts()} == alerts


def test_icon_button_labels_are_translated(page: Page, live_server, plans):
    open_gift_page(page, live_server, plans[0], language="fr")

    page.evaluate(
        """() => document.body.insertAdjacentHTML('beforeend',
            '<div><button id="icon-only"><i class="fas fa-trash"></i></button></div>')"""
    )

    expect(page.locator("#icon-only")).to_have_attribute("aria-label", "Supprimer")
