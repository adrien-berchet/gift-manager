# Idea: Warn When A Restarted Plan's Wish Is Already Reserved

## Status

Implemented

## Summary

When an abandoned gift plan linked to a wish is restarted, another friend may have reserved
that wish in the meantime. Restarting it from the edit form, the status menu in the plans list
or a bulk status update then succeeds without a word. Undo refuses in the same case.

Keep the restart, but tell the user that the wish is already reserved by someone else.

## Motivation

Reserving a wish exists to stop two people from buying the same gift. Abandoning a plan frees
its wish, so another friend can reserve it. If the first plan is then restarted silently, both
friends believe that the gift is theirs to buy.

#110 added the opposite warning: the restarted plan's wish could not be reserved for anyone.
This idea covers the case that is left.

## User Value

Friends who plan a gift from a wishlist learn at once that someone else is already giving it,
and can choose another gift or get in touch.

## Possible Scope

- Show a warning after a restart from the edit form, the list status menu or a bulk status update when the wish is reserved by someone who does not own the plan.
- Name the gifts concerned, and say that someone else reserved the wish without naming them.
- Add the French translation.

## Out Of Scope

- Refusing the restart, or taking the reservation from the other friend.
- Changing Undo, which already refuses this case.
- Changing who gets the reservation when the wish is free (done in #110).

## Implementation Notes For AI Agent

`unreserved_wish_warning` in `gift_manager/wishlist.py` is the model to follow, and the three
places already call it: `RelationUpdateView.form_valid` and `update_relation_status` in
`gift_manager/views/relation.py`, and the bulk status update in
`gift_manager/views/bulk_operations.py`. `report_warning` in `gift_manager/views/base.py` shows
the message, and the scripts of the list and of the bulk update already display it. Extending
the existing helper is probably simpler than adding a second one next to it.

`restore_relation_from_undo` in `gift_manager/gift_plan_actions.py` holds the condition that
Undo uses: the wish is reserved, and not by an owner of the plan.

The person who made the wish must never get this warning, even when they can edit the plan,
because it would reveal that their wish is reserved.

Recommended starting context:

- `docs/ai/architecture.md`
- `docs/ai/testing.md`
- `gift_manager/wishlist.py`
- `gift_manager/tests/views/test_unreserved_wish_warnings.py`
- `gift_manager/tests/test_wishlist_service.py`

## Acceptance Criteria

- Restarting a plan whose wish is reserved by a friend who does not own the plan succeeds and shows the warning, in each of the three places, with and without HTMX for the edit form.
- No warning is shown when the wish is reserved by an owner of the plan.
- The person who made the wish never gets the warning, and the message never says who reserved it.
- The reservation itself does not change.
- The existing warning about a wish that nobody has reserved still works.
- The message is translated into French.

## Dependencies Or Related Ideas

Follow-up of #110. Related to `0028` (wishlists) and `0011` (Undo).

## Open Questions

None identified.

## Implementation Notes

- `unreserved_wish_warning` became `wish_reservation_warning` in `gift_manager/wishlist.py` and
  returns both warnings, so every place that showed the first one shows the second one too.
- The warning appears on any change to a status that keeps the plan active, not only on a restart,
  like the one added in #110.
- It says "someone who does not own the gift plan", not "someone else": an editor of the plan may be
  the one who reserved the wish.
