# Idea: Name The Object On The Delete Page Without JavaScript

## Status

Implemented

## Summary

Without JavaScript, a Delete link opens a full page that asks "Are you sure you want to delete this
item?" and never says which item. With JavaScript, the confirmation dialog shows the type and name
of the object, and what else the deletion affects. Give the full page the same information.

## Motivation

A deletion cannot be undone, and the page gives no way to notice a click on the wrong link. This is
easy to do on an event or gift page, which lists several plans with a Delete link each. The page
that removes the user's own access to a shared object already names the object, as does the page that
deletes a received gift.

## User Value

People who browse without JavaScript, or whose scripts failed to load, or who open a Delete link in
a new tab, can check what they are about to delete before they confirm.

## Possible Scope

- Show the type and the name of the object in the question.
- Say that the action cannot be undone.
- List the related objects that the deletion affects, as the dialog does.

## Out Of Scope

- A new design of the dialog, or changes to what a deletion does.
- The page that removes the user's own access, which already names the object.
- The pages with their own confirmation, such as the one of received gifts.

## Implementation Notes For AI Agent

- Page: `gift_manager/templates/gift_manager/confirm_delete.html`. Dialog:
  `gift_manager/templates/gift_manager/includes/delete_confirmation_modal.html`.
- No view change should be needed: `get_context_data` of the base delete view in
  `gift_manager/views/base.py` already gives both templates `entity_type`, `entity_name`,
  `entity_details` and `related_objects`.
- Move the blocks that both templates need to one shared include rather than copying them. The
  form, and the `data-confirm-*` attributes that `app-shell.js` reads, stay in the dialog.
- The dialog's sentences are already translated in `locale/fr/LC_MESSAGES/django.po`. Remove the
  translation of "Are you sure you want to delete this item?" once nothing uses it.
- `test_delete_asks_first_then_deletes` in `gift_manager/tests/views/test_object_pages.py` covers
  the page and the dialog for every type of object. It checks the name only in the dialog: check it
  in both.

Recommended starting context:

- `docs/ai/architecture.md`
- `docs/ai/testing.md`

## Acceptance Criteria

- For a person, group, gift, tag, event and gift plan, the full page shows the type and the name of
  the object, with the name escaped.
- The full page lists the same related objects as the dialog, and counts only the gift plans that
  the user may see.
- The dialog, and the page that removes the user's own access, look and work as before.
- The page is fully translated in French.
- The view tests check the name on both versions.

## Dependencies Or Related Ideas

- `0018` Unify Delete Confirmation introduced the shared dialog.

## Open Questions

None identified.

## Implementation Notes

- The views did change: the dialog showed the type and the related objects partly in English to
  French users ("cet Person", "2 gifts"), and a tag as "Gift_Tag". The labels are now translated in
  the views, so the dialog is fixed too.
- The French question reads "cet élément (Personne)", which is correct for every gender.
- The gift plans that a deletion affects are called "gift plans". The dialog called them "gifts" for
  a gift, because the reverse name of `Relation.gift` is `gifts`, and "relations" for an event.
