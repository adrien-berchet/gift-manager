# Idea: Align The Group And Tag Detail Pages

## Status

Implemented

## Summary

The full pages of a group and of a gift tag still use the first layout of the app: a plain title,
loose paragraphs, and the Edit and Delete buttons halfway down the page. Give them the layout of
the gift, event, person, gift plan and received gift pages: a header with a back link, the action
buttons right below it, and the same details as the side panel.

## Motivation

A review of the buttons in December 2026 made the colours, icons, labels and behaviour of the
actions the same everywhere. These two pages kept their position problem: on a group with a
hierarchy and several shares, Edit and Delete are below the fold, and nothing leads back to the
list. Both pages also reload entirely after an edit, while the others refresh in place.

## User Value

Users find the same actions at the same place on every detail page, and can go back to the list
they came from.

## Possible Scope

- A page header with the title and a back link: to the groups for a group, to the tag explorer for
  a tag.
- The action buttons directly under the header.
- The content of the side panel (breadcrumb, badges, statistics, sharing) on the full page.
- For the group, keep the member and gift plan tabs with their grids below the details.
- Refresh the details in place after an edit, instead of reloading the page.

## Out Of Scope

- Changes to the group and tag explorers.
- New actions on these pages: see idea `0043`.
- A redesign of the member and gift plan tabs of the group page.

## Implementation Notes For AI Agent

Recommended starting context:

- `docs/ai/architecture.md` and `docs/ai/testing.md`.
- `gift_manager/templates/gift_manager/gift_detail.html` is the layout to follow: `page-header`,
  `includes/action_buttons.html`, then a `.detail-page-shell` that includes the panel partial with
  `full_page_detail=True` and reloads it on `list:update`.
- `person_group_detail.html` and `gift_tag_detail.html` are the pages to change; their partials
  are `includes/person_group_detail_partial.html` and `includes/gift_tag_detail_partial.html`.
- Both pages pass `reload_after_save=True` to `includes/action_buttons.html`, handled in
  `static/gift_manager/js/app-shell.js`. Remove the option once no page needs it.
- The group page refreshes its tabs with `static/gift_manager/js/person-group-detail.js`, which
  swaps `[data-group-detail-section]`; a details shell must not fight with it.
- The grids are initialised by inline scripts of the two pages, including the "Shared with" grid
  that the panel partials already show as a plain list.

## Acceptance Criteria

- Group and tag pages show a back link and their action buttons at the top, like a gift page.
- Editing a group or a tag from its page updates the details without a page reload.
- The group tabs keep their active tab and scroll position after a change, as today.
- Both pages fit a 375px wide screen in French, in the light and dark themes.
- View tests cover the header and buttons, and a browser test covers the refresh after an edit.

## Dependencies Or Related Ideas

- `0043` Complete The Actions Of Detail Pages adds buttons to the same pages.

## Open Questions

None identified.

## Implementation Notes

- The back link of a group leads to the groups list, where deleting the group also leads.
- The details of the group page leave out the members, gift plans, abandoned ideas and gift history
  of the side panel: the tabs below already list them. The suggestions stay below the tabs.
- The tag page keeps its searchable table of gifts, in place of the plain list of the side panel. It
  is part of the refreshed details, so a gift created from the page appears in it at once.
- The "Shared with" tables gave way to the list of the side panel. A public tag shows its "Public"
  badge instead of a sentence.
- As on the other detail pages, a section with nothing to show is left out: the pages no longer say
  that nobody shares the object, that a group has no child group or that a tag has no gift.
- `reload_after_save` is gone with its script.
- The "Back" link that detail pages take from the address (`?back=`) now has to point into the site.
