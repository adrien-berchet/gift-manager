# Idea: Small Accessibility Fixes For Labels, Icons And Headings

## Status

Implemented

## Summary

Fix three small accessibility gaps left from a review: the Retry buttons of the side panels have
an accessible name in French that does not match their visible text, some decorative icons are
not hidden from screen readers, and the list page without JavaScript skips heading levels.

## Motivation

- In French, the Retry buttons show "Réessayer" but are named "Recharger le contenu" and
  "Recharger les détails". WCAG 2.5.3 (Label in Name) asks that the name contain the visible
  text, so that people using voice control can say what they see.
- Decorative icons without `aria-hidden="true"` can add noise for screen readers.
- The list page without JavaScript goes from its main heading to an `<h5>`, which makes the page
  harder to navigate by headings.

## User Value

People who use voice control or a screen reader get names, icons and headings that behave as
expected.

## Possible Scope

- Make the accessible name of both Retry buttons contain their visible text, in French as in English.
- Hide the decorative icons of the "Shared With" section and of the search form of the list page without JavaScript.
- Use heading levels without gaps on that page, keeping its appearance.

## Out Of Scope

- A review of every icon and heading of the application.
- Changing the visible texts.

## Implementation Notes For AI Agent

- Retry buttons: `gift_manager/templates/gift_manager/includes/offcanvas_base.html`, messages
  "Retry loading content" and "Retry loading details". Changing the two French translations to
  start with "Réessayer" may be enough.
- Icons: `gift_manager/templates/gift_manager/includes/shared_with_section.html`, used by the
  person, group, gift, tag and event pages, and
  `gift_manager/templates/gift_manager/fallback/list_fallback.html`.
- Headings: `gift_manager/templates/gift_manager/fallback/list_fallback.html`. Bootstrap classes
  such as `h5` keep the size when the level changes.

Recompile `django.mo` after changing `locale/fr/LC_MESSAGES/django.po`.

Recommended starting context:

- `docs/ai/testing.md`
- `gift_manager/templates/gift_manager/includes/offcanvas_base.html`
- `gift_manager/tests/e2e/test_panel_load_errors_e2e.py`

## Acceptance Criteria

- In English and French, the accessible name of each Retry button contains its visible text.
- The icons of the two templates have `aria-hidden="true"`.
- The headings of the list page without JavaScript have no gap between levels.
- Nothing changes on screen.

## Dependencies Or Related Ideas

None identified.

## Open Questions

None identified.

## Implementation Notes

- Only the two French translations change: "Réessayer de charger le contenu" and "Réessayer de
  charger les détails".
- The "Compatibility Mode" and "Navigation" titles, in `fallback/base_fallback.html`, come before
  the main heading and are now `<h2>` like it. "Search" is an `<h3>`.
