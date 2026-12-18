# Idea: Required Gift Plans For Events

## Status

Implemented

## Summary

Let a user choose, for any event (Christmas, a wedding, Mother's Day, ...), the people
who should get a gift for it: the event's "expected recipients". They act as a
checklist of required gift plans: for each person, the app shows whether a gift plan
already covers the event, and offers a one-click shortcut to create the missing ones.

On the event detail page, the current plan list becomes a per-recipient list showing
the status of everyone concerned by one occurrence of the event: each expected
recipient whose plan is still missing, and each recipient whose gift plan is already
registered (expected or not), with that plan's status. When a dated event comes up,
the dashboard lists the people still missing a gift plan, in the same way as the
"Upcoming birthdays" section. This brings the birthday workflow to any event, for a
list of people the user chooses. Each user keeps their own expected recipients.

## Motivation

The dashboard already warns about upcoming birthdays with no gift plan
(`gift_manager/birthdays.py`, idea `0002`). Other occasions get no such signal: a
user who knows they give Christmas gifts to ten people only learns who is still
missing by checking their plans one by one. An event has no notion of who it
concerns. And a gift plan (`Relation`) needs a gift, so the user cannot create an
empty placeholder plan for each person ahead of time.

The event detail page (`EventDetailView`) already lists the gift plans attached to
the event, but it does not answer "where am I with this event?": it lists plans, not
recipients (a person with two plans appears twice, a person with none does not
appear), and it mixes every occurrence of a recurring event (last year's Christmas
plans next to this year's).

## User Value

- Users who give gifts at the same events every year (Christmas, Mother's Day, a
  family reunion) write down once who needs a gift, and the app keeps track of who
  is still missing.
- When the event comes up, the dashboard answers "who do I still need a gift for?"
  without the user scanning the plans list.
- Starting each missing plan takes one click, with the recipient, the event and the
  due date already filled in.

## Possible Scope

- New models, private to each user. It is not a `Relation`, because a gift plan needs
  a gift:
  - a per-user set of expected recipients for an event (owner, event, unique on
    both), carrying the dashboard window in days, default 30, editable by its owner;
  - its entries, one per expected person (unique per set).
- On the event detail page (offcanvas and full page), the "Gift Plans" list is
  replaced by a single per-recipient status list for one occurrence of the event; there
  is no separate page. One row per recipient:
  - expected recipients with no covering plan, marked "Plan expected", with a
    "Create a gift plan" shortcut;
  - everyone with a covering plan, marked "Covered" whether they are expected or not,
    each plan shown in the row with its gift, status and due date and the existing
    view, edit and delete (or leave access) actions; a recipient with several plans
    has them all in one row;
  - on a recurring event, rows of people who are covered but not expected carry an
    "Always expect" link that adds them to the expected recipients for the following
    occurrences; one-time events have no next occurrence, so they do not show it
    (the label stays generic because events can repeat daily, weekly, monthly or
    yearly);
  - plans addressed to a group, as their own group row; they also cover the group's
    members (see coverage below);
  - a summary at the top ("6 of 8 recipients covered"), counting the expected
    recipients plus every other person with a covering plan.
- An "Other gift plans" group at the bottom of the list keeps the event's plans that
  fall under no occurrence (due outside every coverage window, or with no due date and
  already given or abandoned), with
  the same actions, so no plan that the event shows today disappears from it.
- Occurrences: a recurring event opens on its next occurrence and lets the user move
  to the previous and following ones, so past years remain visible. A one-time event
  shows its single date. An unscheduled event has no occurrence and shows all its
  plans at once.
- Managing the expected recipients: on the full page, the controls are always shown
  in a side column; in the offcanvas, they sit in a collapsed "Manage expected
  recipients" section under the summary, closed by default, so the status list stays
  visible. The controls: add one or more people, add all members of a person group at
  once (expanded to people when added, not kept as a live link to the
  group), remove a person, and change the dashboard window. Removing a person never
  changes or deletes a gift plan: they stay covered on the occurrences where they have
  a plan, and only stop being expected on the others.
- Coverage uses the event rule of the reminder email (`_plan_covers_event` in
  `gift_manager/reminders.py`) everywhere: a live (not abandoned) plan that the user can
  see, for that event, covers an occurrence when it is due up to 60 days
  (`PLAN_COVERAGE_DAYS`) before it or on it, and after the previous occurrence. For
  events repeating daily, weekly or monthly, the window is therefore shorter than 60
  days, so each dated plan belongs to exactly one occurrence; yearly and one-time
  events keep the full 60 days. A plan without a due date covers the
  event's next occurrence while it is still open (not given or abandoned); once given
  or abandoned, it moves to "Other gift plans". A plan addressed to a group covers
  every person in that group. Who chose the recipient does not matter: a
  plan created from anywhere covers its recipient for that occurrence. For a recurring
  event, the expected recipients apply to every occurrence, so a yearly Christmas list
  carries over to the next year without being entered again, while a one-off plan
  does not make its recipient expected next year.
- A dashboard section, next to "Upcoming birthdays", that lists dated events (one-time
  or recurring) whose next occurrence falls within the window and that still have
  uncovered expected recipients, with a "Create a gift plan" shortcut per person. Unscheduled
  events never appear there.
- A create-plan shortcut on `relation_create` that pre-fills the recipient, the event
  and the due date (the occurrence's date), following the `birthday_for` pattern
  (`BIRTHDAY_FOR_PARAM` in `gift_manager/birthdays.py`, handled in
  `gift_manager/views/relation.py`).
- From the person detail page, list the events where the person is an expected
  recipient (read only in the first slice).

## Out Of Scope

- The global Birthday event: birthdays are already covered by the "Upcoming
  birthdays" section.
- Groups as expected entries: expected recipients are people only; adding a group
  adds its current members. (Since added: a group can now be expected itself, and is
  covered only by a plan addressed to that group; adding a group's members stays
  available.)
- Sharing expected recipients: users the event is shared with never see or edit
  another user's expected recipients.
- Email digest and calendar feed entries (idea `0003`). They could follow once the
  dashboard section exists.
- Creating many gift plans at once: each missing plan is still created one at a time.
- Skipping an expected recipient for one occurrence only ("Skip this time"): removing
  the person and adding them back later is enough.

## Implementation Notes For AI Agent

- Reuse the shape of `gift_manager/birthdays.py`: `build_upcoming_birthdays`,
  `_covering_due_dates` and `PLAN_COVERAGE_DAYS` show how coverage and the dashboard
  items are computed with a single plan query. A sibling module (for example
  `gift_manager/expected_recipients.py`) keeps the business rules out of templates.
- Event occurrences: `Event.next_occurrence(today)` in `gift_manager/models.py`; the
  dashboard already ranks events by it in `_find_next_upcoming_item`
  (`gift_manager/views/common.py`). Moving to previous occurrences needs a helper
  that does not exist yet.
- Dashboard: context is built in `gift_manager/views/common.py` (`upcoming_birthdays`
  is set there); the birthdays section in `gift_manager/templates/gift_manager/home.html`
  is the visual pattern to follow. Each dashboard entry should link to the event's
  detail page.
- Event detail: `EventDetailView` in `gift_manager/views/event.py` already queries the
  event's plans with `Relation.objects.accessible_by(user)`, `with_edit_flag` and
  `PermissionService.with_delete_modes`; the status list reuses that query, then
  groups the plans by recipient and occurrence. The "Gift Plans" section of
  `gift_manager/templates/gift_manager/includes/event_detail_partial.html` (used by the
  offcanvas and by `gift_manager/templates/gift_manager/event_detail.html`) is the one
  to replace; keep its per-plan actions, including the `delete_mode` variants.
- Assigning a plan to an occurrence: plans have a `due_date`, not an occurrence.
  Start from `_plan_covers_event` and `build_unplanned_events` in
  `gift_manager/reminders.py`, which already decide whether a plan covers an event's
  next occurrence for the reminder email. Move that rule into one shared helper used by
  the email, the status list, its summary and the dashboard, so they always agree, and
  extend it to assign each plan to one occurrence (undated open plans go to the next
  one) and to group coverage. The email's behaviour must not change.
- Group coverage: a plan for a group covers its members. Person groups are
  hierarchical; resolve members with `hierarchy_subquery` rather than walking
  subgroups one by one (see `AGENTS.md`). The same applies when adding a group's
  members to the expected recipients. Note that birthday coverage does not count group plans; this
  idea does not change that.
- HTMX actions (add/remove, occurrence navigation) should return partials for HTMX
  requests and keep working without custom JavaScript. Check the layout on mobile and
  in the offcanvas with Playwright.
- Permissions: only people and events from `accessible_by(user)` can be added;
  expected recipients are only ever read or changed by their owner. They must never
  reveal a person or a plan the user cannot access, and a person who becomes
  inaccessible drops out of the display.
- Surprise flag and claims from idea `0007`: coverage counts plans the user can see,
  as birthday coverage does.
- Add a Help topic in `gift_manager/help_topics.py` instead of explaining the feature
  on the page, and keep French translations current.

Recommended starting context:

- `docs/ai/architecture.md`
- `docs/ai/testing.md`
- `docs/ideas/implemented/0002-person-birthdays-and-occasions.md`
- `gift_manager/birthdays.py`, `gift_manager/views/common.py`,
  `gift_manager/views/event.py`, `gift_manager/views/relation.py`

## Acceptance Criteria

- A user can add expected recipients to an event (one at a time and all members of
  a group), remove them, and change the dashboard window (30 days by default).
- Removing an expected recipient never changes or deletes a gift plan; the person
  stays "Covered" on the occurrences where they have a plan.
- The event detail page, in the offcanvas and as a full page, shows the status list
  in place of the former plan list, with exactly one row per recipient for the
  selected occurrence: expected recipients without a covering plan as "Plan
  expected", and everyone with a covering plan as "Covered" (expected or not), with the
  gift, status and due date of each plan. The coverage summary matches the rows.
- On a recurring event, a person covered by a plan but not expected gets an "Always
  expect" link that makes them expected on the following occurrences; without it,
  they are not expected on the next occurrence.
- Every plan of the event that the user can see is reachable from the event detail
  page, either in a recipient row of some occurrence or under "Other gift plans", and
  its view, edit and delete (or leave access) actions work as before.
- A plan addressed to a group marks every member of that group as covered.
- For a recurring event, a plan for last year's occurrence does not cover this year's,
  and moving to the previous occurrence shows that occurrence's plans.
- For a weekly or monthly event, a dated plan covers only the first occurrence on or
  after its due date, never several occurrences.
- An unscheduled event shows all its plans at once and never appears on the dashboard.
- An open plan with no due date covers the event's next occurrence; once given or
  abandoned, it shows under "Other gift plans". The reminder email and the event page
  agree on which events are covered.
- In the offcanvas, the "Manage expected recipients" section is closed by default and
  opens without leaving the panel; on the full page the controls are always shown.
- When a dated event's next occurrence falls within its window and some expected
  recipients have no covering plan, the dashboard lists them with a "Create a gift
  plan" shortcut. Once every expected recipient is covered, the event leaves the
  section.
- A dashboard event card shows at most 3 missing people at a time, with a pager inside
  the card when there are more; creating a plan from page 2 keeps the card on page 2
  unless that page is now empty, in which case it shows page 1.
- The shortcut opens the gift plan form with recipient, event and due date filled in.
- Another user the event is shared with does not see the user's expected recipients,
  and has their own.
- People and events the user cannot access never appear, and invalid or inaccessible
  values in the shortcut's query string are ignored.
- The "Upcoming birthdays" section and the birthday shortcut behave as before.
- Model, service, view and permission tests cover the new behaviour, an e2e test
  covers adding an expected recipient to an event and creating the missing plan from the
  dashboard, and `tox run -e lint` passes.

## Dependencies Or Related Ideas

- Extends the birthday workflow from `0002` to any event.
- A later slice could add the missing plans to the reminder digest and calendar feed
  from `0003`.
- "Plan again" from `0008` is close: it repeats an existing plan, while this idea
  tracks people who do not have a plan yet.

## Open Questions

None identified.

Mockups of the event detail page and of the offcanvas:
https://claude.ai/artifact/UJhABVQQpxaNN98sJiK5qJ

## Decisions

- **Models:** `ExpectedRecipientList` (one per owner and event, unique; carries
  `dashboard_window_days`, 30 by default, 1 to 365, enforced by a check constraint) and
  `ExpectedRecipient` (one row per person in a list, unique), in
  `gift_manager/expected_recipients/models.py`, migration `0053`. Lists are private: every
  read and write is scoped to the owner. The global Birthday event never gets a list (the
  service refuses it and the views answer 404). People and events are always read through
  `accessible_by`, so an entry for someone the user can no longer see drops out everywhere
  without being deleted, and comes back if access returns; such an entry cannot be removed
  while it is hidden.
- **One coverage rule:** `gift_manager/event_coverage.py` (`plan_occurrence`, `plan_covers`)
  is shared by the reminder email, the event page, its summary and the dashboard. Abandoned
  plans cover nothing. A dated plan belongs to `event.next_occurrence(due_date)` when that is
  at most 60 days (`PLAN_COVERAGE_DAYS`) after its due date, else to no occurrence. An undated
  open plan belongs to the next occurrence from today. On an unscheduled event, every plan
  that is not abandoned covers its single implicit period. The email's behaviour is unchanged.
- **Occurrences:** `Event.previous_occurrence(before)` is new. The event page shows
  `?occurrence=YYYY-MM-DD` when it is a real occurrence, else the next one from today (a
  one-time event: its date), with links to the previous and next occurrences; past
  occurrences use the same expected recipients.
- **Groups:** a plan for a group the user can see shows a group row and covers the members
  the user can see whose direct group is that group or one of its visible subgroups (one
  recursive `hierarchy_subquery` per group). A group the user cannot see reveals no
  membership. Members covered only through a group get their own "Covered" row ("by the
  plan for ..."); the summary counts people, not groups. Adding a group's members expands
  them once, the same way.
- **Rows and other plans:** one row per person: "Plan expected" (expected, no covering plan,
  with the create shortcut) or "Covered" (any covering plan, expected or not). A recipient of
  a visible plan whom the user cannot see gets a row with no link. Plans that fall under no
  occurrence, and abandoned plans on undated events, are listed under "Other gift plans".
  "Always expect" appears on covered people not yet expected, on recurring events only.
- **Managing:** on the full page, an "Expected recipients" card in the right column with plain
  forms (people, a group's members, removal, dashboard window; the window is hidden on undated
  events). In the panel, a closed "Manage expected recipients" section whose HTMX forms
  replace the recipients section (422 when input is refused) and keep it open. Adding someone
  already expected is harmless; removing someone never touches their plans.
- **Shortcut:** `relation_create?expected_for=<person>&for_event=<event>&occurrence=<date>`
  fills the recipient, the event and the occurrence's date as due date; each value is
  checked on its own and ignored when invalid or inaccessible (`expected_plan_initial`). A
  create link inside the detail overlay hides it while the form is open, then shows it
  again, reloaded, once the form closes (saved or not).
- **Dashboard:** "Upcoming events" after "Upcoming birthdays" lists dated events whose next
  occurrence is within the owner's window and that still miss plans, sorted by date, built
  with the event page's status builder (without plan actions) so both always agree. The
  person page lists, read only, the events where the user expects a plan for that person.
- **Dashboard event cards stay small:** an event card never grows with its number of missing
  people. It lists at most 3 of them, right under the event's details, and pages through the
  rest with its own small pager at the bottom of the card ("‹ 1 / 2 ›", labelled "Previous
  recipients" and "Next recipients"); a card with 3 people or fewer has no pager. The server
  still renders every row, and the script hides the extra ones, so the list stays complete
  without JavaScript. The card keeps the height of its tallest page, so the pager does not
  move when paging: the script measures the pages, and measures them again when the card's
  width changes or the dashboard refreshes. When a plan is created from a card, that person
  leaves the list and the people after them move up; the card stays on the page the user was
  on, or goes back one page if that page is now empty. Covered people are not listed: the "N
  of M recipients covered" line and the link to the event page give the rest. The row's
  "Create a gift plan" button is the small button of the dashboard's gift plan cards, not the
  larger birthday-card button. The sections themselves are unchanged ("Upcoming birthdays",
  then "Upcoming events"). Options compared before choosing this one:
  https://claude.ai/artifact/4d9qh1x28Nf9W3vbjoS8F1
- **Help:** topic "Who gets a gift at each event" (`event-recipients`) with the
  `event-recipients` screenshot, linked from the event page's intro line and from "How Gift
  Manager works".
- **Not done from the mockups:** the filter chips (All / Plan expected / Covered), and a
  per-row removal button on the full page: removal lives in the managing controls on both
  surfaces.
