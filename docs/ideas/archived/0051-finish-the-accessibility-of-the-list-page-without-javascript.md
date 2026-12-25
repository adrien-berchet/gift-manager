# Idea: Finish The Accessibility Of The List Page Without JavaScript

## Status

Archived

The page no longer exists: no page led to it. Lists drawn by Grid.js now tell visitors without
JavaScript that they need it.

## Summary

Fix three accessibility gaps of the simple list page shown for gifts, people and events in
compatibility mode: many texts are unreadable in the dark theme, the page has no main heading of
level 1, and two decorative icons are not hidden from screen readers.

## Motivation

- The page has its own light colors, which do not follow the theme. In the dark theme, light text
  ends up on light backgrounds. WCAG AA asks for a contrast of at least 4.5:1, but the section
  titles and every second table row have about 1.01:1, the column titles 1.13:1 and the navigation
  links 2.5:1. The light theme has no such problem.
- The name of the list is an `<h2>`, while the standard list pages use an `<h1>`. People who use a
  screen reader often jump to the `<h1>` to find the content of a page.
- The icons of the "Compatibility Mode" title and of the note at the bottom of the page can add
  noise for screen readers.

## User Value

People who use this page can read it in both themes, and screen reader users find its content as
on the other list pages.

The dark theme is applied by a script, so people without JavaScript always get the light theme.
The unreadable texts affect those who open the page with JavaScript on: from a link with
`?no_js=1`, or with a very old browser that is sent to this page.

## Possible Scope

- Make every text of the page readable in the dark theme.
- Make the name of the list the `<h1>` of the page, keeping its appearance and heading levels without gaps.
- Hide the two remaining decorative icons from screen readers.

## Out Of Scope

- A new design of the page, or changes to its light theme.
- The create, edit and delete pages of the compatibility mode.
- Applying the dark theme without JavaScript.

## Implementation Notes For AI Agent

- Colors: the `<style>` blocks of `gift_manager/templates/gift_manager/fallback/base_fallback.html`
  and `list_fallback.html`, in the same folder, and
  `gift_manager/static/gift_manager/css/fallback-mode.css` have fixed colors. Use the theme
  variables of `gift_manager/static/gift_manager/css/theme.css` instead, which the dark theme
  redefines. Check the hover colors of the table too.
- Heading: `list_fallback.html`. The `h2` class of Bootstrap is larger than the `<h2>` of the
  theme, so it does not keep the current size. "Compatibility Mode" and "Navigation" come before
  the name of the list, and "Search" after it.
- Icons: `fa-info-circle` and `fa-universal-access` in `base_fallback.html`.
- `test_no_js_list_headings_have_no_gap_between_levels` in
  `gift_manager/tests/views/test_fallback_mode.py` covers the heading levels, and
  `_assert_readable` in `gift_manager/tests/e2e/test_theme_contrast_e2e.py` checks the contrast in
  both themes.

Recommended starting context:

- `docs/ai/testing.md`
- `gift_manager/templates/gift_manager/fallback/`
- `gift_manager/tests/views/test_fallback_mode.py`
- `gift_manager/tests/e2e/test_theme_contrast_e2e.py`

## Acceptance Criteria

- In both themes, every text of the page has a contrast of at least 4.5:1, including the links, the buttons and all table rows, also on hover.
- The page has exactly one `<h1>`, the name of the list, and no gap between its heading levels.
- All decorative icons of the page have `aria-hidden="true"`.
- The light theme looks the same as before.
- A browser test covers the contrast in both themes.

## Dependencies Or Related Ideas

Follow-up of `0047`, which fixed the other icons and the gaps between heading levels.

## Open Questions

None identified.
