# Idea: Share Tags From The Share Page

## Status

Proposed

## Summary

A gift tag can be shared with friends from its creation and edit forms, but the Share page does not
list tags. So a tag is the only shareable object whose details have no "Share" button, and several
tags cannot be shared at once. List tags on the Share page, then add the button to the tag details.

## Motivation

The other detail pages got a "Share" button for owners with idea `0043`. Tags were left out because
the button opens the Share page, which only knows people, groups, gifts, events and gift plans.

Sharing a gift does not share its tags: the friend sees the gift without the tags they cannot
access. Sharing the tags as well takes one edit form per tag.

It is not known yet whether users want to share tags often enough: decide this first.

## User Value

Friends who prepare gifts together can use the same tags, and an owner shares a tag the same way as
any other object.

## Possible Scope

- A "Tags" section on the Share page, with the tags the user can access.
- The preselection of a tag from the address, as for the other types.
- The "Share" button on the tag details, page and panel, for owners.

## Out Of Scope

- Sharing the tags of a gift automatically with the gift.
- Sharing the gifts or the child tags of a tag along with it.
- Making a tag public from the app.

## Implementation Notes For AI Agent

Recommended starting context:

- `docs/ai/architecture.md` and `docs/ai/testing.md`.
- `gift_manager/views/sharing.py`: `ShareObjectsView` lists the objects, reads the selection and
  shares it. `_share_events` with `_share_simple_entities` is the closest example for tags.
- `ShareObjectsView.PRESELECTION_TARGETS` maps an entity type to its list. `object_share_url` uses it
  to decide whether an object has a "Share" button, so once `gifttag` is there, the panel shows the
  button. The full page also needs `share_action_buttons` in `GiftTagDetailView`
  (`gift_manager/views/gift_tag.py`), as in the other detail views.
- `gift_manager/templates/gift_manager/share_objects.html` renders one section per type.
- Public tags are visible to everyone: leave them out of the list, as the shared Birthday event is.
- `gift_manager/tests/views/test_detail_page_actions.py` checks today that a tag has no "Share"
  button; that check must change.

## Acceptance Criteria

- An owner shares one or several tags with friends from the Share page, with the chosen access level.
- A user cannot share a tag they do not own, even with a forged request.
- An owner sees "Share" on the page and panel of a tag, and the Share page opens with that tag
  selected; editors and viewers do not see the button.
- A public tag is not listed and has no "Share" button.
- Sharing the other types works as before.
- View tests cover the points above, and the new texts are translated in French.

## Dependencies Or Related Ideas

- `0043` Complete The Actions Of Detail Pages (implemented) added the button to the other objects.
- `0044` Align The Group And Tag Detail Pages (implemented) changed the layout of the tag page.

## Open Questions

- Do users share tags often enough to add a section to the Share page?
- Should sharing a tag warn that its gifts and child tags are not shared with it?
