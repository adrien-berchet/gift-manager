# Idea: Complete The Actions Of Detail Pages

## Status

Proposed

## Summary

Some detail pages and side panels show a piece of information but not the button to act on it,
although the action already exists elsewhere in the app. Add the missing buttons where the user
already is: quick status actions on a gift plan, sharing on every shareable object, the
thank-you toggle on a received gift, and a new gift from a tag.

Fix two related gaps at the same time: the "Share" action of a list row opens the Share page with
nothing selected, and the group page shows buttons to people who may not use them.

## Motivation

A review of the pages in December 2026 found these detours:

- A gift plan's details offer Edit, Duplicate and Delete, but changing its status (for example
  marking it as given) means opening the edit form or going back to the plan's card.
- The detail pages list who an object is shared with, but sharing it with someone else goes
  through its edit form or through the Share page, where the object must be found again.
- A received gift's details show the thank-you status, which can only be changed from the list.
- A tag's page lists its gifts but offers no way to add one.

The buttons to create a plan from a gift, an event, a group panel or another plan were added
first; this idea covers what was left out.

## User Value

Users act on what they are looking at, with fewer page changes and no object to find twice.
People with view access no longer see group buttons that lead to a refusal.

## Possible Scope

Each item can ship on its own, in this suggested order:

1. **Share button** for owners on the gift, person, group, event and gift plan details (page and
   panel), opening the Share page with the object selected.
2. **Share action of list rows** opening the Share page with that row selected, like the bulk
   share action.
3. **Quick status actions** on the gift plan details, with the same rules, Undo toast and
   reaction prompt as on the cards.
4. **Thank-you toggle** on the received gift details.
5. **Group page buttons** ("Add persons", "Add child groups", "New Gift Plan for this group")
   shown to editors only, like "Create new person" next to them.
6. **"New gift with this tag"** on the tag details, opening the gift form with the tag selected.

## Out Of Scope

- New sharing rules or a redesign of the Share page.
- The date and event pickers of the plan cards ("Choose date", planning actions): the plan's
  edit form already covers them.
- New buttons on the dashboard, recipients list, wishlist and gift plan workspace, which already
  offer their main actions.
- A "New Gift Plan" button on the shared Birthday event: its date depends on the recipient.

## Implementation Notes For AI Agent

Recommended starting context:

- `docs/ai/architecture.md` and `docs/ai/testing.md`.
- `gift_manager/templates/gift_manager/includes/detail_partial.html` holds the panel's buttons
  (block `extra_actions` for more of them); `includes/action_buttons.html` renders the
  `action_buttons` list each detail view builds for the full page. The two are separate, so a
  button for both surfaces is added in both, or inside the shared detail partial.
- Share: `ShareObjectsView.PRESELECTION_TARGETS` in `gift_manager/views/sharing.py` already
  reads `?entity_type=gift&ids=<uuid>`, and `handle_bulk_share` in
  `gift_manager/views/bulk_operations.py` builds such a URL. Sharing needs
  `PermissionLevel.OWNER`. Tags are not a preselection target, and global events (Birthday)
  cannot be shared one by one.
- List rows: `share: () => "{% url 'gift_manager:share_objects' %}"` in `gift_list.html`,
  `event_list.html`, `relation_list.html`, `includes/person_management_grid_script.html` and
  `includes/person_group_management_grid_script.html`, plus the tree view's
  `includes/person_group_action_buttons.html` and the swipe actions in
  `static/gift_manager/js/grid-touch-gestures.js`.
- Quick actions: `build_gift_plan_quick_actions` in `gift_manager/gift_plan_actions.py` decides
  which actions apply, `relation_quick_action` in `gift_manager/views/relation.py` runs them and
  answers with `list:update`, which already refreshes the detail page and panel. The buttons are
  rendered in `includes/gift_plan_card.html`; keep the `status` kind for the details and extract
  a shared partial rather than copying the form.
- Thank-you: the form of `includes/received_gift_card.html`, posting to
  `received_gift_toggle_thank_you`.
- Group page: `person_group_detail.html`, using the `is_editor` context value.
- Tag: `GiftCreateView.prefill_fields` in `gift_manager/views/gift.py` only covers single text
  values. A tag from the query string must be limited to the tags the user can access, and bad
  values ignored, as `expected_plan_initial` does in `gift_manager/expected_recipients/service.py`.
- Check the panel's button row on a 375px screen in French: long labels overflow there first.

## Acceptance Criteria

- An owner sees "Share" on the page and panel of a gift, person, group, event and gift plan, and
  the Share page opens with that object selected; editors and viewers do not see the button.
- "Share" on a list row opens the Share page with that row's object selected.
- An editor marks a plan as given from its details: the status updates without a reload, Undo is
  offered, and the reaction prompt opens as it does from a card. A viewer sees no such button.
- The thank-you status changes from the received gift details and both the details and the list
  show the new value.
- A viewer of a group sees none of the group's add and create buttons; an editor still sees all.
- "New gift with this tag" opens the gift form with the tag selected; an unknown or inaccessible
  tag in the address is ignored.
- New buttons fit a 375px wide screen in French and are covered by view tests; the plan quick
  actions and the sharing link also have a browser test.

## Dependencies Or Related Ideas

- `0011` Undo Toasts For Low-Risk Actions and `0024` Polish The Advanced List Card View
  (implemented) define the quick actions and row actions reused here.
- `0030` Received Gifts Log (implemented) introduced the thank-you status.

## Open Questions

- Viewers can currently submit a gift plan for a group or a gift they only have view access to,
  while most buttons are limited to editors. Should creating a plan need edit access at all, or
  should every viewer get the button?
- Should tags get a "Share" button too, which first needs tag support on the Share page?
