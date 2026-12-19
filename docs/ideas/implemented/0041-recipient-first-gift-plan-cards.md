# Idea: Recipient-First Gift Plan Cards

## Status

Implemented

## Summary

Reorder the gift plan card so it answers "who is this for?" first. The recipient
(a person or a group) becomes the card title, and the gift name sits right below
it as a clearly visible subtitle. Today the gift name is the title and the
recipient is a small grey row in the meta block, so you have to read every card
to find one person's plans.

The same card template is used on the dashboard action groups and in every
section of the gift plans workspace, so one change updates both pages. A few
smaller changes come with it: every row's icon sits in one column, long names
are cut with a tooltip showing the full text, the due badge says how far away
the date is ("3 days late", "in 6 days"), and screen readers announce each card
by its recipient and gift.

Mockups (today vs proposed, close-ups, dark theme, phone):
https://claude.ai/artifact/BGX3kg6Vzmqo83Qk1XpAMa

## Motivation

People think of gift planning by recipient ("what am I getting Mum?") rather
than by object. On the dashboard and the workspace, cards are grouped by urgency,
not by recipient, so the recipient is the first thing the user needs to tell
cards apart. It is now shown at `0.8125rem` in the secondary text color next to
a small marker, which reads as metadata.

The gift name is still important but comes second. Some gift names are generic
("Book", "Gift card"), so they only make sense next to the recipient.

## User Value

- Users who plan for several people can scan a section and find one person's
  plans without reading each card.
- Plans for groups ("The Martins") are as easy to spot as plans for a person.
- The gift stays readable right under the recipient, so the card still says
  "who and what" at a glance.
- The due date says "in 6 days" or "3 days late", so users don't have to count
  days, and it explains why a card is marked overdue or due soon.
- Screen reader users hear "Claire Dubois, Merino wool scarf" when moving
  between cards, instead of the status badge.

## Possible Scope

Agreed (reviewed on the mockups on 2026-12-19):

- **Recipient title.** The card title (`h4.gift-plan-card-title`) shows the
  recipient name with the existing person or group marker
  (`recipient-type-marker`) in front of it. The name links to
  `relation.recipient_url` when there is one, or is plain text when there is
  none.
- **Gift subtitle.** The gift name moves just below the title as a prominent
  subtitle: primary text color, semibold, larger than the meta rows, led by the
  `fa-gift` icon in the `--field-tone-gift` color (the tone the advanced card
  view already uses). It still opens the plan details (`data-action="detail"`,
  `card.detail_url`), so the main click target does not change.
- **No duplicate recipient.** The recipient row is removed from
  `gift-plan-card-meta`, which then holds only the reaction and the event rows.
- **One icon column.** Every row under the topline starts with an icon slot of
  the same width (about 20px, icon centered), followed by the same gap, so the
  recipient marker, gift, event, tags, price and note icons line up vertically
  and all texts start at the same left edge. The recipient marker shrinks to
  the slot size. To get there:
  - The tag row gets one tag icon in the slot, and the tag chips no longer
    carry their own icon.
  - The price and link row starts with the price (coins) icon in the slot, as
    `link_price_display.html` already puts the price first. When there is no
    price, the link icon takes the slot.
  - The note's comment icon moves out of the text into the slot.
- **Tooltips for long names.** In the paginated grids
  (`.gift-plan-card-grid--paginated`) title and subtitle are cut to one line
  with an ellipsis, and the full text is in a `title` attribute. Elsewhere they
  wrap to at most two lines, as the title does today.
- **Relative due date.** For plans that are not given, the due badge puts a
  short relative label before the date: "3 days late · Dec. 15",
  "Today · Dec. 18", "in 6 days · Dec. 24". The unit depends on the distance,
  in either direction (rounded down):
  - up to 13 days: days ("in 13 days", "13 days late");
  - from 14 days to 8 weeks (14 to 62 days): weeks ("in 2 weeks",
    "in 8 weeks · Feb. 14, 2027" for 58 days);
  - from 63 days: months ("in 2 months", "3 months late").

  The year is shown only when it is not the current year. Given plans get no
  relative label and keep their "Given on ..." badge, and plans without a date
  keep "No date". The labels are translated ("dans 6 jours · 24 déc.").
- **Accessible card name.** The `article` gets an `aria-labelledby` pointing at
  the title and the subtitle, so screen readers announce "Claire Dubois, Merino
  wool scarf" instead of the first badge text.
- **No empty-note placeholder.** Render the note row only when
  `relation.comment` is set, instead of "No notes yet." on most cards. The freed
  line makes room for the new subtitle, so the fixed `--gift-plan-card-height`
  (17.5rem) can stay the same.

## Out Of Scope

- Putting the event and the due date on one line, with only the status left in
  the topline. Considered and dropped on 2026-12-19: the due date stays in the
  topline badge.
- Grouping or sorting cards by recipient. Sections stay grouped by urgency, and
  the existing per-section recipient filter stays as it is.
- Changing the quick actions or the utility buttons.
- The received gift card (`includes/received_gift_card.html`). It reuses the
  card CSS classes but shows a giver, not a recipient, and can be done as a
  follow-up idea if wanted. CSS changes must not break it.
- The advanced Grid.js card view of the relations list (`[data-view="card"]` in
  `theme.css`). It has its own title cell. Aligning it can be a follow-up.
- New data on the card, such as claimed-by or contribution totals.

## Implementation Notes For AI Agent

Recommended starting context:

- `docs/ai/architecture.md`
- `docs/ai/testing.md`
- The mockups linked in the summary. The "Suggestions up close" board shows the
  icon column, the tooltips, every due badge case and the screen reader name.
- `gift_manager/templates/gift_manager/includes/gift_plan_card.html`: the
  single card template. The title is the `h4.gift-plan-card-title` block. The
  recipient is the first `gift-plan-card-meta-row` (marker plus link or span).
- `gift_manager/gift_plan_cards.py`: `build_gift_plan_card` builds the card
  context. Add the relative due label there, so the template stays free of date
  logic. It needs today's date: the callers already compute `today` for
  `gift_plan_urgency_key`.
- `gift_manager/models.py`: `Relation.recipient_name`, `recipient_url` and
  `recipient_type_label` (around line 1862). They already cover person and group
  plans.
- `gift_manager/templates/gift_manager/includes/link_price_display.html` is
  shared with other pages. Do not change its other uses: either add an option
  for the card's icon-slot layout or render the card's price and link row in the
  card template.
- Where cards are shown:
  - Dashboard: `includes/dashboard_action_group.html`, built by
    `build_gift_plan_action_groups` in `gift_plan_cards.py`.
  - Gift plans workspace: `relation_list.html`, built by
    `RelationListView.get_workspace_card` in `views/relation.py`.
- Styles: `gift_manager/static/gift_manager/css/gift-plan-workspace.css`
  (`.gift-plan-card-title`, `.gift-plan-card-meta-row`,
  `.gift-plan-card-grid--paginated` overrides, `.gift-plan-note--empty`).
  `theme.css` comments say the advanced card view title uses "the same
  typography as `.gift-plan-card-title`". Keep the shared `--card-title-size` /
  `--card-title-weight` tokens and add a subtitle style instead of changing them.
  A shared custom property for the icon slot width keeps the column consistent.
- Tests that read the current structure and will need updating:
  - `gift_manager/tests/e2e/test_dashboard_layout.py` (title and meta-row
    selectors, text overflow checks)
  - `gift_manager/tests/e2e/test_relation_workspace_pagination.py`
  - `gift_manager/tests/e2e/test_list_templates.py`
  - `gift_manager/tests/views/test_common.py`
  - `gift_manager/tests/views/test_gift_details_display.py` (renders a card
    with `build_gift_plan_card`)
  - `gift_manager/tests/test_grid_xss_safety.py` (escaping of hostile names,
    so it must cover the recipient title and the gift subtitle)
- `gift-plan-group-pagination.js` filters cards by `data-recipient-key` on the
  `article`. Keep that attribute.
- New strings ("in %(n)s days", "%(n)s days late", "Today", ...) need plural
  forms with `ngettext` and French translations: run plain `makemessages -l fr`
  (not `--no-location`), then the locale coverage test.
- Check with Playwright at desktop and mobile widths, in light and dark themes,
  with long recipient and gift names, on the dashboard and the workspace.

## Acceptance Criteria

- On the dashboard and the gift plans workspace, every gift plan card shows the
  recipient name as its title, led by the person or group marker, and the gift
  name directly below it.
- The gift name is visibly more prominent than the meta rows: primary text
  color, bolder, and larger than `0.8125rem`.
- Clicking the gift name opens the plan details as before. Clicking the
  recipient name opens the person or group page when the user can see it.
- Group-targeted plans show the group name as the title with the group marker.
- The icons of the recipient, gift, event, tag, price and note rows share one
  vertical column: their horizontal centers match within 1px, and the texts
  after them start at the same left edge (checked in an e2e test with
  `getBoundingClientRect`).
- Long recipient and gift names are cut with an ellipsis in paginated grids and
  do not change the card height or overlap the actions. The full text is in a
  `title` attribute.
- The recipient no longer appears a second time in the meta block.
- The due badge of a plan that is not given shows a relative label before the
  date, in English and French, with the right plural forms: "Today",
  "Tomorrow", "1 day late", then days up to 13 days, weeks from 14
  to 62 days and months from 63 days, early or late. Tests cover the edges
  (13, 14, 62 and 63 days, both directions). Given plans show no relative label
  and keep "Given on ...", and plans without a date keep "No date".
- Screen readers name each card by its recipient and gift (`aria-labelledby` on
  the `article`).
- A plan without a comment shows no note row and no "No notes yet." text, and
  a plan with one shows it clamped to two lines as today.
- The per-section recipient filter, pagination, quick actions, undo toasts and
  the received gift cards behave as before.
- Recipient and gift names are HTML-escaped (XSS test updated).
- Existing view and e2e tests are updated to the new structure and pass, and
  new tests cover the title and subtitle order for a person plan and a group
  plan, and the relative due label for each case.

## Dependencies Or Related Ideas

- `0021` Unify Card Appearance Across Pages and `0024` Polish The Advanced List
  Card View (implemented): set the shared card tokens this change should keep.
- `0022` Complete Gift Plan Visibility And Bounded Sections (implemented):
  introduced the fixed-height paginated grid that the new layout must fit.
- `0040` Required Gift Plans For Events (implemented): its dashboard section
  is about recipients too, so the card wording should match it.
- Follow-ups: the same layout for the advanced Grid.js card view of gift plans,
  and a giver-first layout for received gift cards.

## Implementation Notes

Decisions made while implementing (2026-12-19):

- Abandoned plans, like given plans, show no relative label: their due badge keeps only
  the date, since "3 days late" means nothing for a plan that is over.
- The short date uses translatable Django date formats (`N j` and `N j, Y`, French
  `j N` and `j N Y`). Months are calendar months rounded down (`relativedelta`).
- Title and subtitle sit in one `.gift-plan-card-heading` block with a small gap, and
  the paginated card is 17.5rem high on phones too (the phone-only 17rem override was
  removed), so a card with every row keeps a two-line note on a phone. The gift plan
  note is clamped to two lines on every width; received gift cards keep three on phones.
- In the dark theme the title and subtitle use the primary text color instead of the
  theme's link color.

## Open Questions

None identified.
