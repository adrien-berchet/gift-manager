# Idea: Type-To-Filter Selectors

## Status

Implemented for the gift plan forms and the received gift form (givers, event and wish). The
later slices listed under Possible Scope are not started: they reuse `type_filter_select()`
(`gift_manager/forms.py`).

## Summary

Let the user type part of a name to narrow the choices in single-choice
selectors, then pick the entry from the shortened list. The main targets are the
recipient, gift and event selectors used when creating or editing a gift plan.

The app already has two partial answers: a search box above multi-select fields
and a searchable popover for the recipient filter of the gift plan workspace.
This idea brings the same comfort to the ordinary single-choice selectors with
one shared, accessible component.

## Motivation

The recipient, gift and event selectors are native `<select>` elements that list
every object the user can access. As the address book and the gift catalogue
grow, finding an entry means scrolling through a long list. Native selectors
only offer type-ahead on the start of the label, so typing a family name does
not find "Marie Dupont", and typing "book" does not find "Cooking book".

These three selectors are used for every new gift plan, so the cost is paid in
the core workflow, and most of all on phones.

## User Value

- Users with many people, gifts or events find the right one in a few
  keystrokes.
- Any part of the name works, so users do not need to remember how an entry is
  sorted or how its label starts.
- Selectors behave the same way across the app.

## Possible Scope

First slice, the gift plan forms:

- Recipient, gift and event in the guided creation flow.
- Recipient, gift and event in the full gift plan form (create and edit), and
  the variants opened from a person, a group or a gift.
- A text field that filters the list as the user types, not a button that opens a
  separate search box.
- The same control whatever the number of entries. Only fixed lists keep the plain
  selector (see Out Of Scope).
- On touch devices, the first tap opens the full list without the on-screen
  keyboard, leaving more room to scroll. Tapping the text field again opens the
  keyboard to filter. A search icon in the field shows that it can be typed in.
  With a mouse or a physical keyboard, the user can type at once.
- While the list is open on a phone, it may cover the form's action buttons to use
  as much height as possible, and it shrinks to stay above the on-screen keyboard.
  The rest of the form is slightly dimmed, and tapping there closes the list.
- When a field that already has a value is reopened, that entry is highlighted in
  the list. Starting to type begins from an empty search, with the current choice
  shown in grey as the placeholder.
- The matching letters are highlighted in the results.
- Matching on any part of the label, ignoring case and accents ("helene" finds
  "Hélène").
- The "People" and "Groups" headings of the recipient list stay visible while
  one of their entries matches.
- A clear message when nothing matches, and a way to clear an optional choice
  such as the event.

Later slices, reusing the same component:

- The giver filter of the received gifts page.
- Group selectors in the expected recipients, contact import and Secret Santa
  forms.
- The recipient filter of the gift plan workspace, so that only one
  implementation remains.

## Out Of Scope

- Fixed lists such as status, priority, language, currency or permission level,
  which keep the plain native selector.
- Redesigning the multi-selects that already have a search box.
- Creating a new person, gift or event from the text typed in the selector. The
  guided flow already offers creation in each step.
- Server-side search endpoints, unless measurements show that rendering all the
  options is too slow.
- Changing which objects are offered, their order or the access rules.

## Implementation Notes For AI Agent

Prefer progressive enhancement: keep the native `<select>` as the submitted
field and the source of the options, and let JavaScript add the filtering
control. Server-side validation, access rules and the no-JavaScript path then
stay unchanged.

Existing code to start from:

- `gift_manager/static/gift_manager/js/gift-plan-recipient-filter.js` already
  enhances a `<select>` with a button and a searchable popover. Its filtering and
  positioning code is a useful base, but the button must become a text field, and it
  drops option group headings, matches accents literally and has no arrow-key
  navigation.
- `gift_manager/static/gift_manager/js/form-initializer.js` holds the
  `searchableSelect` initializer for multi-select fields. Register the new
  behaviour the same way so that it also runs on forms loaded into the offcanvas
  panel. Hiding `<option>` elements with CSS, as that initializer does, is not
  reliable for single-choice dropdowns in every browser.
- `gift_manager/forms.py`: `build_recipient_choices`, `person_group_choices`,
  `BaseRelationScopedForm`, `RelationForm`, `GiftRelationForm` and
  `ReceivedGiftForm`.
- `gift_manager/guided_plan.py`: `GuidedRecipientForm`, `GuidedGiftForm` and
  `GuidedOccasionForm`.
- Templates under `gift_manager/templates/gift_manager/includes/forms/`:
  `field.html` (its `searchable` option targets multi-selects),
  `relation_fields.html` and `guided_choice.html`.

Points that need care:

- The repeat-gift warning and the surprise default in `relation_fields.html`
  listen for `change` on the native selectors through HTMX. Picking an entry must
  set the value and dispatch a bubbling `change` event.
- The search text must not be submitted, and typing without picking an entry must
  not mark the form as changed in `unsaved-changes.js`.
- Labels, required state, help text and validation errors must stay linked to
  the control that receives focus.
- A popover attached to `document.body` can conflict with the focus trap of the
  offcanvas panel, so check typing and focus there.
- Escape should close the list without closing the panel, and Enter should pick
  an entry without submitting the form.
- Tapping a text field normally focuses it and opens the on-screen keyboard. To
  avoid that on the first tap, consider keeping the field `readonly` or with
  `inputmode="none"` until the second tap. Browsers differ when these change on a
  focused field, so check on real iOS and Android devices; emulation does not show
  the keyboard. Detect touch from the pointer used, not from the screen width.
- Many e2e tests call `select_option` on native selectors, which needs a visible
  element. Plan a shared test helper if the native selector is hidden.
- New user-facing strings need French translations.
- Follow the ARIA combobox pattern. A third-party library is a new production
  dependency and needs a clear justification.

Recommended starting context:

- `docs/ai/architecture.md`
- `docs/ai/testing.md`
- `docs/ideas/implemented/0016-guided-gift-plan-creation.md`

## Acceptance Criteria

- In the guided flow and in the full gift plan form, typing part of a name in the
  recipient, gift or event selector shows only the matching entries.
- Matching works in the middle of a label and ignores case and accents.
- Recipient results keep their "People" and "Groups" headings, and headings
  without a match are hidden.
- A message is shown when nothing matches, and clearing the text restores the
  full list.
- Entries can be reached and picked with the keyboard alone, and the control
  exposes its label, expanded state and active entry to assistive technology.
- Picking an entry still refreshes the repeat-gift warning and the surprise
  default, and an existing or prefilled value is shown when the form opens.
- Text that matches no picked entry is never submitted as a value.
- The selectors work in the offcanvas panel, on a full page, in both themes and
  on a phone-sized screen.
- On a phone, the first tap shows the full list without the on-screen keyboard, a
  second tap on the field or its search icon opens it, and the list stays usable
  while it is open.
- On a phone, the open list never extends behind the on-screen keyboard, and tapping
  the dimmed form closes the list without changing the current choice.
- Reopening a field with a value highlights that entry, and typing starts from an
  empty search. Closing without picking an entry keeps the previous value.
- The matching part of each result is highlighted, including when only the accents
  or the case differ.
- Without JavaScript, the native selectors still work and the forms can be
  submitted.
- Unit tests cover the matching rules, and Playwright tests cover picking an
  entry with the mouse and with the keyboard in both gift plan forms.

## Dependencies Or Related Ideas

No prerequisite. Related ideas:

- `0016` (implemented) introduced the guided flow that contains three of these
  selectors.
- `0025` covers static asset cost, which matters if a library is considered.

## Open Questions

None identified.

## Implementation Notes

Decisions made while implementing the first slice (2026-12-23):

- The native select is kept invisible under the text field rather than hidden, so HTMX triggers,
  page scripts, links of the error summary and Playwright's `select_option` still reach it. No
  shared e2e helper was needed.
- The keyboard is held back with `inputmode="none"`, not `readonly`: a physical keyboard types at
  once. The second tap removes it and focuses the field again.
- A clear button is shown only for optional choices. The blank option is not listed.
- The entries are sorted ignoring case and accents, like every list of names of the app since then
  (`gift_manager/name_ordering.py`): the default order of a query depends on the database
  collation, and `C.UTF-8` puts "anna" and "Élodie" after "Zoé".
- The help text and errors of a field now have the ids that Django's `aria-describedby` refers to.
- The on-screen keyboard was checked by hand on a smartphone, since emulation does not show it.
- The givers of a received gift are a multiple choice: the same selector shows each choice as a
  button under the field, which removes it, and no longer offers it in the list.
