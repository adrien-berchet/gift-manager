# Future Improvement Ideas

This folder stores independent ideas for future Gift Manager improvements.
Each idea lives in its own Markdown file so it can be discussed, refined,
implemented, archived, or ignored without changing the meaning of other ideas.

The main audience is a future human or AI agent implementing one idea at a
time. A good idea file should be self-contained enough that an agent can start
from that file, then inspect only the referenced code and documentation.

## Folder Structure

```text
docs/ideas/
  README.md
  template.md
  0001-example-idea.md
  archived/
  implemented/
```

- Active ideas stay directly in `docs/ideas/`.
- Implemented ideas move to `docs/ideas/implemented/`.
- Ideas that are no longer wanted move to `docs/ideas/archived/`.
- `template.md` is copied when creating a new idea.

## Naming

Use this format:

```text
NNNN-short-kebab-case-title.md
```

Keep IDs stable. Do not renumber files when ideas move, merge, or get archived.
When creating a new idea, scan active, implemented, and archived idea files,
then use the next unused number.

## Status Values

- `Proposed`: captured, but not yet evaluated.
- `Considering`: interesting, but needs product or technical shaping.
- `Ready`: detailed enough for an implementation agent to start.
- `Implemented`: shipped or otherwise completed.
- `Archived`: intentionally deferred or no longer relevant.

## Index

This index is the stable registry for all idea IDs, including active,
implemented, and archived ideas. Keep rows when moving idea files, and update the
status and notes to reflect the move.

| ID | Idea | Status | Area | Notes |
| --- | --- | --- | --- | --- |
| 0001 | Gift Plan Suggestions For A Recipient | Implemented | Gift Plans | Catalogue scoring plus AI new-gift ideas per recipient, with persisted dismissals. Moved to `implemented/`. |
| 0002 | Person Birthdays And Personal Occasions | Implemented | Recipients | Birthday on people, dashboard section and one-click plan creation. Moved to `implemented/`. |
| 0003 | Reminders And Calendar Feed | Implemented | Notifications | Opt-in digest email via management command plus private .ics feed. Moved to `implemented/`. |
| 0004 | Richer Gift Details (Link, Price, Image) | Implemented | Gifts | Optional URL and price on gifts and plans, with budget totals; image upload deferred. Moved to `implemented/`. |
| 0005 | Recipient Gift History And Repeat-Gift Warning | Implemented | Recipients | Yearly timeline with reactions and duplicate-gift warning in the plan form. Moved to `implemented/`. |
| 0006 | Recipient Notes And Interests | Implemented | Recipients | Notes and interest tags on people, matched against gift tags. Moved to `implemented/`. |
| 0007 | Coordination On Shared Gift Plans | Implemented | Sharing | Claimed-by marker, plan comments and surprise flag hidden from the recipient. Moved to `implemented/`. |
| 0008 | Duplicate And Repeat Gift Plans | Implemented | Gift Plans | Duplicate action and "plan again" for recurring and birthday events. Moved to `implemented/`. |
| 0009 | Close Translation And Locale Gaps | Implemented | i18n | Locale-aware dates, lang attribute, JS labels; moved to `implemented/`. |
| 0010 | Consistent Login, Invitation And Friends Pages | Implemented | Accounts | Shared-component login, invitation page with cancellable pending invites, confirmed friend removal; moved to `implemented/`. |
| 0011 | Undo Toasts For Low-Risk Actions | Implemented | Interaction | Undo toast on card quick actions; moved to `implemented/`. |
| 0012 | Global Search Improvements | Implemented | Search | Gift plans in results, recent items, create-on-no-result. Moved to `implemented/`. |
| 0013 | Dashboard Polish | Implemented | Dashboard | Next-upcoming empty state and unused data cleanup. Moved to `implemented/`. |
| 0014 | Installable PWA Or Removal Of Dead Offline Code | Implemented | Platform | Dead offline scripts removed; moved to `implemented/`. A real PWA would be a new idea. |
| 0015 | Mobile Bottom Navigation Bar | Implemented | Navigation | Bottom tab bar with quick-create action on small screens. Moved to `implemented/`. |
| 0016 | Guided Gift Plan Creation | Implemented | Gift Plans | Three-step creation flow with inline gift and event creation; status defaults to Idea. Moved to `implemented/`. Since replaced by the single gift plan form (`gift_plan_creation.py`). |
| 0017 | Extract Inline Scripts And Styles From The Base Template | Implemented | Frontend | base.html inline code moved to static files; moved to `implemented/`. |
| 0018 | Unify Delete Confirmation | Implemented | Frontend | Single shared delete flow; moved to `implemented/`. |
| 0019 | Scope Form Loading State To Form Submissions | Implemented | Frontend | Only form submissions lock a form, and controls unlock when the request ends; moved to `implemented/`. |
| 0020 | Remove Redundant Toasts | Implemented | Frontend | Drop toasts and flash messages that repeat a visible result or a page navigation; moved to `implemented/`. |
| 0021 | Unify Card Appearance Across Pages | Implemented | Frontend | Shared card tokens make advanced-page card views match gift plan cards. Moved to `implemented/`. |
| 0022 | Complete Gift Plan Visibility And Bounded Sections | Implemented | Gift Plans | No plan was missing; workspace sections now page two rows of cards each so the last section is reachable. Moved to `implemented/`. |
| 0023 | Verify The Remember Me Login Checkbox | Implemented | Accounts | Test that the checkbox controls session persistence, with tests for both cases. Moved to `implemented/`. |
| 0024 | Polish The Advanced List Card View | Implemented | Frontend | Per-field card icons, dashboard-consistent action buttons in card and list views, overflow menu for delete and share. Moved to `implemented/`. |
| 0025 | Measure And Reduce Static Asset Load Cost | Proposed | Frontend | Move-only cleanup of the static asset folders, then measured fixes (vendor assets, `defer`, per-page assets) instead of bundling. |
| 0026 | Dismiss Reasons For Gift Suggestions | Implemented | Gift Plans | Optional structured dismissal reasons (e.g. already owns/practices, dislikes, too expensive) to steer future AI and catalogue suggestions. Moved to `implemented/`. |
| 0027 | Recipient Preference Profiles And Feedback Persistence | Implemented | Gift Plans | Aggregate all-time recipient preference profiles to avoid history truncation in suggestions, with opt-in feedback promotion to profile notes and interests. Moved to `implemented/`. |
| 0028 | Wishlists And Collaborative Gift Giving | Implemented | Sharing | Person-account link (project A), own profile and wishlist (B), group gifts with a contribution tally (C). Moved to `implemented/`. |
| 0029 | MCP Server For AI Agents | Proposed | Platform | Read-only MCP server inside the Django app with per-user bearer tokens, reusing `accessible_by` and `PermissionService`; writes deferred. |
| 0030 | Received Gifts Log | Implemented | Gift Plans | Private log of received gifts (manual or revealed by friends), with thank-you tracking, wish fulfillment, re-gifting warnings and AI context when giving back. Moved to `implemented/`. |
| 0031 | Browser Bookmarklet For Quick Gift And Wish Entry | Implemented | Interaction | Bookmarklet on the profile page reads the product metadata in the browser and opens a capture page that pre-fills a wish, a gift plan or a gift. Moved to `implemented/`. |
| 0032 | Managed Wishlists For Children And Dependents | Proposed | Sharing | Wishlists anchored to owned Person records with query isolation in WishQuerySet and parent-coordination claim visibility rules. |
| 0033 | Read-Only Guest Wishlist Links | Implemented | Sharing | Secret read-only link to a personal wishlist, with no claim state shown; links for dependents wait for `0032`. Moved to `implemented/`. |
| 0034 | Secret Santa Draws For Groups | Implemented | Gift Plans | Draw with exclusions and personal links, wishes and accounts, repairs, closing and copies; see `docs/superpowers/specs/2026-11-14-secret-santa-design.md`. Moved to `implemented/`. |
| 0035 | Search Received Gifts And Wishes | Implemented | Search | Global search returns the user's own received gifts and wishes, scoped with `for_user` / `for_wisher`. From the 2026-11-12 QA pass. Moved to `implemented/`. |
| 0036 | Filter Received Gifts By Free-Text Giver | Implemented | Gift Plans | Giver filter also matches free-text givers and the revealed givers shown by name, not only address-book people and groups. From the 2026-11-12 QA pass. Moved to `implemented/`. |
| 0037 | Consistent Price Formatting | Implemented | i18n | One locale-aware price format on the gifts grid and server-rendered pages ("€24.50" in English, "24,50 €" in French). From the 2026-11-12 QA pass. Moved to `implemented/`. |
| 0038 | Delete For Everyone With Copies For Dependent Plans | Proposed | Sharing | The only owner of a shared object deletes it for everyone; owners of dependent plans keep a copy, so no plan is lost and no surprise is revealed. |
| 0039 | Import Contacts From A File | Implemented | Recipients | Upload a vCard (parsed with `vobject`, chosen by a spike) or CSV export up to 2 MB / 1,000 contacts; preview with a duplicate check against owned and shared people. Phone contact picker is a follow-up. Moved to `implemented/`. |
| 0040 | Required Gift Plans For Events | Implemented | Gift Plans | Private per-user expected recipients for an event, a per-recipient status list by occurrence on the event detail page, and a dashboard section like upcoming birthdays. Moved to `implemented/`. |
| 0041 | Recipient-First Gift Plan Cards | Implemented | Gift Plans | Recipient as card title and gift name as a clear subtitle on dashboard and workspace cards, one icon column, tooltips for long names, relative due dates and a recipient-and-gift name for screen readers. Moved to `implemented/`. |
| 0042 | Type-To-Filter Selectors | Implemented | Frontend | Type part of a name to narrow the recipient, gift and event selectors of the gift plan forms, and the givers, event and wish of the received gift form; one shared accessible component over the native `<select>`. The other selectors are later slices. Moved to `implemented/`. |
| 0043 | Complete The Actions Of Detail Pages | Implemented | Interaction | Share, plan status actions, thank-you toggle and new gift from a tag on the detail pages and panels; sharing a list row selects it, also from a swipe; viewers of a group see "New gift plan" but not the buttons that change the group. Moved to `implemented/`. |
| 0044 | Align The Group And Tag Detail Pages | Implemented | Interaction | Both pages have the header, back link, buttons and in-place refresh of the other detail pages, above the tabs of a group and with the gifts table of a tag. Moved to `implemented/`. |
| 0045 | Warn When A Restarted Plan's Wish Is Already Reserved | Implemented | Gift Plans | Restarting an abandoned plan from the form, the list or a bulk update warns when someone who does not own the plan has reserved its wish meanwhile. Follow-up of #110. Moved to `implemented/`. |
| 0046 | Readable Active Link In The Dark Bottom Navigation | Implemented | Navigation | The active link is light blue in the dark theme, with a contrast of about 9.9:1 instead of 3.97:1, and links keep their color on hover. Moved to `implemented/`. |
| 0047 | Small Accessibility Fixes For Labels, Icons And Headings | Implemented | Frontend | French name of the Retry buttons, decorative icons and heading levels of the list page without JavaScript. Moved to `implemented/`. |
| 0048 | Remove The Leftover Settings Backup And Unused Button Styles | Implemented | Platform | `settings_legacy.py.bak` and the `btn-outline-info` styles. Follow-up of #109. Moved to `implemented/`. |
| 0049 | Complete The Log Of Sharing Changes | Implemented | Sharing | Every way to share, leave or hand over an item writes one line per change, with ids only, including the items shown by a shared plan. Follow-up of #113. Moved to `implemented/`. |
| 0050 | Detect Unused Templates And Static Files | Implemented | Platform | A test that fails when nothing mentions a template, script or stylesheet any more. Follow-up of #109 and #116. Moved to `implemented/`. |
| 0051 | Finish The Accessibility Of The List Page Without JavaScript | Archived | Frontend | The page no longer exists. Moved to `archived/`. |
| 0052 | Name The Object On The Delete Page Without JavaScript | Implemented | Frontend | The full page shows the type, name and related objects as the dialog does, and both are fully translated in French. Follow-up of #126. Moved to `implemented/`. |
| 0053 | Share Tags From The Share Page | Proposed | Sharing | List tags on the Share page, then give the tag details the "Share" button of the other objects. Follow-up of `0043`. |


## Working With Ideas

When adding a new idea:

1. Pick the next unused ID across active, implemented, and archived ideas.
2. Copy `template.md` to a new `NNNN-short-kebab-case-title.md` file.
3. Fill in enough context for the idea to stand alone.
4. Add a row to the index above.
5. Keep acceptance criteria concrete and testable where possible.

When preparing an idea for AI implementation:

1. Move the status to `Ready`.
2. Add code areas and project docs the agent should inspect.
3. Make out-of-scope items explicit.
4. Add open questions only if they do not block the first implementation slice.
