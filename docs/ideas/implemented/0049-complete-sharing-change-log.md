# Idea: Complete The Log Of Sharing Changes

## Status

Implemented

## Summary

Each sharing change chosen in an edit form writes one line to the server log, with ids only
(#113). Other changes of access are not logged: the access that sharing a plan also gives to its
gift, recipient and event, and changes made elsewhere, such as on the share page or while
creating an item. Log those too, so that the log answers "who got access to this item, and
when?".

## Motivation

The log helps to find out later who changed whose access. As long as it covers only one of the
ways to share, a missing line proves nothing: a friend may have got access to a person through a
shared plan, with no trace of it.

## User Value

The person who runs the application can answer a question such as "why can Bob see this
person?". Users see no change.

## Possible Scope

- Log the access given to the gift, recipient and event of a shared plan, and when a shared plan gets another gift, recipient or event.
- Log the changes made on the share page and in the creation forms.
- Log the access lost when someone leaves an item, hands it over or ends a friendship.
- Keep the current format, logger and rules: ids only, one line per change, written once the change is saved.

## Out Of Scope

- Showing the history in the application.
- Storing it in the database.
- Logging the ownership that a user gets by creating an item.

## Implementation Notes For AI Agent

The current line is written by `EditPermissionMixin._log_sharing_change` in
`gift_manager/views/base.py`, with the logger `gift_manager.sharing`, which
`GiftManager/settings/production.py` always keeps at the INFO level.

Every change ends in `PermissionService.create_or_update_permission` or
`PermissionService.delete_permission` in `gift_manager/services.py`, but these methods do not know
who makes the change, and are also used when an item is created and by the seed data. The callers
that know it are `SharingService.grant` and `SharingService.cascade_relation_reassignment` in
`gift_manager/sharing_service.py`, `_share_object_with_friend` in
`gift_manager/views/sharing.py`, `PermissionService.delete_or_leave`, and the friend removal in
`gift_manager/views/profile.py`. Move the logging to one shared place instead of repeating it in
each view, and make sure that a change is not logged twice.

Recommended starting context:

- `docs/ai/architecture.md`
- `docs/ai/testing.md`
- `gift_manager/sharing_service.py`
- `gift_manager/tests/views/test_sharing_form_permissions.py`
- `gift_manager/tests/test_production_settings.py`

## Acceptance Criteria

- Sharing a plan with a friend who had no access logs one line for the plan and one for each related item that the friend can now see.
- The same change gives the same line from the edit form, the share page and a creation form.
- A change that is refused, or that leaves the access as it was, logs nothing.
- No line contains a name or an email address.
- No change is logged twice.

## Dependencies Or Related Ideas

Follow-up of #113.

## Open Questions

- Is a complete record needed? If the current log is enough in practice, archive this idea.
- Should changes made by an AI suggestion that the user accepts, or by a copied plan, be logged too?

## Implementation Notes

- The log covers every way to share in the application. Accepted AI suggestions and copied plans
  need nothing: they only give the user who creates the plan its ownership.
- The logged levels are those of the direct permission. The access to a group that comes from its
  parent group is not logged, nor is a permission edited in the Django admin, which keeps its own
  history.
