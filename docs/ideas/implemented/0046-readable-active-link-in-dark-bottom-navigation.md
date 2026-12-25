# Idea: Readable Active Link In The Dark Bottom Navigation

## Status

Implemented

## Summary

In the dark theme, the active link of the mobile bottom navigation is shown in the primary blue
on a dark background, with a contrast of about 3.97:1. The WCAG AA level for small text is
4.5:1. Use a lighter blue there.

## Motivation

The labels of the bottom navigation are small (0.7rem), so low contrast makes them hard to read,
and this one tells users which page they are on.

## User Value

People who use the app on a phone in the dark theme can read which section they are in.

## Possible Scope

- Give the active link a color with a contrast of at least 4.5:1 in the dark theme.
- Check the hover color of the links in the same place: a general dark theme rule turns them, the active one included, light blue.
- Add a contrast check for the bottom navigation in both themes.

## Out Of Scope

- Changing the primary color of the dark theme.
- Changing the light theme or the layout of the bottom navigation.

## Implementation Notes For AI Agent

The rule is `[data-theme="dark"] .bottom-nav-item.active` in
`gift_manager/static/gift_manager/css/mobile-responsive.css`, which uses `var(--bs-primary)`. The
general link rules `[data-theme="dark"] a:not(.btn)` and its `:hover` variant in
`gift_manager/static/gift_manager/css/theme.css` have their own light blues, which could be
reused. Look for an existing theme variable before adding a new color.

`gift_manager/tests/e2e/test_theme_contrast_e2e.py` has the contrast helpers
(`_contrast`, `MIN_CONTRAST`).

Recommended starting context:

- `docs/ai/testing.md`
- `gift_manager/static/gift_manager/css/mobile-responsive.css`
- `gift_manager/tests/e2e/test_theme_contrast_e2e.py`
- `gift_manager/tests/e2e/test_phone_layout.py`

## Acceptance Criteria

- The active link of the bottom navigation has a contrast of at least 4.5:1 in both themes.
- It still stands out from the other links.
- A browser test at phone width measures it and fails with the current color.

## Dependencies Or Related Ideas

Related to `0015` (mobile bottom navigation).

## Open Questions

None identified.

## Implementation Notes

- The active link uses `var(--color-info)`, the light blue of the other dark theme links, with a
  contrast of about 9.9:1.
- The links keep their color on hover, as in the light theme: a tapped link stays hovered on touch
  screens and would look like the active one.
