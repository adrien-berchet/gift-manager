# Gift Plan Occasions, Slice 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Store the occasion of each gift plan apart from its gift day and use it for coverage.

**Architecture:** `Event` answers which occasions exist for a recipient. `Relation.save` keeps the
occasion and the gift day consistent, so every way of saving a plan follows one rule.
Coverage compares stored occasions instead of guessing from the date.

**Tech Stack:** Django, HTMX, PostgreSQL.

**Spec:** `docs/superpowers/specs/2026-12-27-gift-plan-occasions-design.md`

## Global Constraints

- `due_date` becomes `gift_date` everywhere, in its own commit; "Due date" reads "Gift day"
  ("Jour du cadeau").
- Look-back after an occasion: 30 days, half a period at most.
- Forms work without JavaScript; French translations stay complete.

## Review Focus

- An event changed without JavaScript posts the previous event's occasion: it is computed again.
- A 29 February birthday keeps one occasion per year.
- Editing a plan for an old occasion keeps that occasion.
- An event moved by its owner also moves the plans of other users.
- A plan without an event keeps an optional gift day.

### Task 1: Rename the field

- [ ] Rename `due_date` to `gift_date` in code, templates, scripts, styles and tests; add the
  `RenameField` migration `0058`; run the whole suite.

### Task 2: Occasions of an event

**Files:** `gift_manager/models.py`, `gift_manager/tests/models/test_event_occasions.py`

**Produces:** on `Event`: `next_occasion(person, today) -> date | None`,
`previous_occasion(person, before) -> date | None`, `is_occasion(person, day) -> bool`,
`occasion_for_gift_day(person, day) -> date | None`, `nearest_occasion(person, day) -> date | None`,
`occasion_label(day) -> str`.

- [ ] Test: Christmas and 28 Dec 2026 gives 25 Dec 2026; 1 Nov 2026 gives 25 Dec 2026; 25 Jan 2027
  gives 25 Dec 2027; a weekly event 5 days after gives the next one; a one-time event always gives
  its date; a birthday uses the person; a group has none; 29 February.

### Task 3: Consistent dates on save

**Files:** `gift_manager/models.py`, `gift_manager/tests/models/test_relation_occasion.py`

**Produces:** `Relation.occasion_date`, `Relation.occasion_label`,
`Relation.objects.follow_event_dates(*, was_one_time: bool)` called by `Event.save` and
`Person.save` when their dates change.

- [ ] Test each rule of "Rules on save".

### Task 4: Convert existing plans

**Files:** `gift_manager/migrations/0059_relation_occasion_date.py`, `gift_manager/tests/test_migrations.py`

- [ ] Test each row of "Converting existing plans" except the given day, which belongs to slice 2.

### Task 5: Coverage

**Files:** `event_coverage.py`, `birthdays.py`, `plan_repeat.py`, `expected_recipients/`, help topic

- [ ] Test: a plan for 28 December covers Christmas 2026 on the event page, in the reminder and in
  "Plan again"; a past plan never slides to the next year.

### Task 6: Forms

**Files:** `forms.py`, `guided_plan.py`, `views/relation.py`, `urls.py`,
`includes/forms/gift_plan_dates.html`

**Produces:** view `plan_dates_fields`, the dates fragment for the chosen event and recipient.

- [ ] Test: choosing Christmas fills both dates; changing the occasion moves an untouched day; a
  one-time event shows no occasion; a birthday page prefills its occasion; a browser test plans
  Christmas on the 28th and finds the recipient covered.

### Task 7: Labels, translations, review, pull request
