# Idea: Remove The Leftover Settings Backup And Unused Button Styles

## Status

Implemented

## Summary

Remove two leftovers: `GiftManager/settings_legacy.py.bak`, a backup of the settings from before
they were split into the `GiftManager/settings/` package, and the `btn-outline-info` styles, which
no page uses.

## Motivation

The backup is not loaded by anything and does not follow the current settings, so it can mislead
someone who searches for a setting. The styles have to be maintained and tested in both themes
although no template or script uses them.

## User Value

Maintainers have less code to read, and searches give fewer false results. Users see no change.

## Possible Scope

- Delete `GiftManager/settings_legacy.py.bak`.
- Remove the `.btn-outline-info` rules from `gift_manager/static/gift_manager/css/theme.css`.
- Remove the matching part of the outline button test.

## Out Of Scope

- Other button styles.
- A new search for unused code in the whole project (done in #109).

## Implementation Notes For AI Agent

Before deleting the backup, check that it holds no setting that is still needed and missing from
`GiftManager/settings/`. The file stays available in the git history.

Before removing the styles, search templates, scripts and Python code for `btn-outline-info`, and
for class names built from a variable, such as `btn-outline-` followed by a value. The only known
use is a button that `gift_manager/tests/e2e/test_theme_contrast_e2e.py` adds to a page to
measure it.

Recommended starting context:

- `docs/ai/architecture.md`
- `docs/ai/testing.md`
- `GiftManager/settings/`

## Acceptance Criteria

- Neither the backup file nor `btn-outline-info` is left in the repository, except in documentation.
- The contrast test still covers the other outline buttons.
- The test suite passes and no page looks different.

## Dependencies Or Related Ideas

Follow-up of #109.

## Open Questions

None identified.

## Implementation Notes

- The current settings cover everything that the backup held. Its `EMAIL_*` settings are now the
  `MAILERS` setting of each environment, and `USE_L10N` no longer exists in Django.
- The `--color-info*` variables stay: other styles use them.
