# Architecture Notes For Assistants

## Boundaries

- Django project settings live in `GiftManager/settings/`.
- Application code lives in `gift_manager/`.
- Domain views are split under `gift_manager/views/`.
- Reusable view behavior lives in `gift_manager/views/base.py` and `gift_manager/mixins/`.
- Template partials live in `gift_manager/templates/gift_manager/includes/`.
- Static JavaScript lives in `gift_manager/static/gift_manager/`.
- Tests live in `gift_manager/tests/`, with browser tests under `gift_manager/tests/e2e/`.

## Patterns

- Use `PermissionService` and the permission facade for object access decisions.
- Change the access of a user to an existing object with `SharingService.grant` or
  `PermissionService.change_access`: they write the sharing log (logger `gift_manager.sharing`, one
  line per change once it is saved, ids only). `create_or_update_permission` logs nothing; it is
  for the ownership of new objects, seed data and tests.
- Keep permission inheritance logic centralized.
- Preserve group and tag hierarchy cycle protection.
- Prefer model/query helpers for reusable data access.
- Keep HTMX responses partial-aware and normal requests full-page-aware.
- Keep form validation in forms or services, not templates or ad hoc JavaScript.
- Keep UI changes compatible with existing Bootstrap, HTMX, and Grid.js conventions.
- Occasions derived from data (person birthdays) are computed, never stored as `Event` rows; see
  `gift_manager/birthdays.py` and `Person.next_birthday`.
- `Event.is_global` events (the Birthday event) are visible to every user with a VIEWER floor
  (`EventQuerySet.accessible_by`, `PermissionService.get_effective_permission`). Sharing code that
  cascades a plan's access to its event must go through `SharingService.needs_cascade_grant`.
  Its stored name is English; reading `Event.name` translates it (`EventNameField`), so read it from
  the instances rather than straight from the database (`values()`).
- Reminders: `gift_manager/reminders.py` builds the digest email content (reusing the dashboard
  buckets and `build_upcoming_birthdays`) and `gift_manager/calendar_feed.py` serializes the private
  `.ics` feed. Both read through `accessible_by(user)` and render in `Profile.language`. The digest is
  sent by `gift_manager/digest_sending.py`, run by `manage.py send_gift_digest` from a plain scheduler or
  by the Vercel Schedules endpoint `/cron/send-gift-digest/`; see `docs/operations/reminders.md`.
  A view that saves a birthday, an event date or a gift day calls `reminders.offer_reminders`, which
  opens the one-time offer of these emails.
- HTML emails extend `email/base.html` (logo, card, footer), whose values come from
  `email_layout.layout_context`. They use inline styles and emoji: mail programs ignore CSS
  variables and icon fonts. The emails of django-allauth that the settings turn on have their own
  versions in `templates/account/email/`.
- Wishlist share link: `Profile.wishlist_share_token` is the secret of a read-only page
  (`views.wishlist.wishlist_guest`) open to anyone, like the calendar feed. The owner can open
  their own link, so the page must show nothing their wishlist page hides: read wishes through
  `wishlist.guest_wishes`, which never loads the claim or fulfillment columns, and render every
  wish the same way. `wishlist_guest.html` is standalone (no `base.html`, no app scripts).
- Bookmarklet: `gift_manager/capture.py` builds the `javascript:` link shown in the profile preferences and
  cleans what it sends to the capture page (`views.capture.CaptureView`). The server never
  fetches the product page. Captured values are untrusted and only prefill unbound forms
  (`QueryStringPrefillMixin`); each form validates them when submitted.
- A gift plan stores which date of its event it is for (`Relation.occasion_date`) apart from the
  day the gift is given (`gift_date`). `Relation.save` keeps both consistent, and saving an event
  or a birthday moves the plans: `QuerySet.update` on these fields bypasses it. Once a plan is
  given, `gift_date` is the day it was given, never a day to come. "To confirm" (ready to give,
  gift day past) is an urgency bucket of `gift_plan_urgency_key`, not a status.
- Duplicating a plan and "Plan again" (recreating a repeating event's last occurrence as `Idea`
  plans, Birthday event included) live in `gift_manager/plan_repeat.py`; copies are owned by the
  creating user only and never carry reactions or sharing.
- Persons and accounts: `Person.account` states which user account the record represents. The link
  never grants access or ownership; ownership is determined solely by `PersonPermission` rows
  through `PermissionService`, and `Person.objects.accessible_by(user)` follows `shared_with=user`
  like every other permission-governed model. Being a recipient (a person linked to a user, or a
  group containing such a person) only removes visibility of surprise gift plans via
  `RelationQuerySet.hidden_surprises_for` and `accessible_by`.
- What a recipient may see of a plan shared with them: `price_hidden_from` (`RelationQuerySet` and
  `GiftQuerySet`) and `metadata_visibility.py` decide it for prices and for the notes of a person.
  Read them before showing a price or notes somewhere new. `account_links.link` turns the open plans
  of the person and of their groups into surprises (not the plans for a group that a member already
  sees), and `plan_coordination.recipients_shown_by_sharing` finds the recipients that a share must
  be confirmed for.
- Plan coordination: `gift_manager/plan_coordination.py` holds the claim, release, comment and
  surprise-flag rules on top of `PermissionService`; views in `views/plan_coordination.py` look plans
  up through `accessible_by` (404, never 403, for users who cannot see a plan). A surprise plan
  (`Relation.is_surprise`) is hidden from its recipient, and from every member of a targeted group
  (nested groups included), inside `RelationQuerySet.accessible_by`; users who own the plan are never
  hidden. Code that reads plans outside `accessible_by` (prefetches, reverse accessors, counts) must
  use `Relation.objects.hidden_surprises_for(user)` or go through `accessible_by`;
  `tests/test_surprise_surfaces.py` pins every surface. Losing access to a plan (the
  `RelationPermission` row is deleted) releases the claim the user held.
  The claimer may also change the status to purchased, then given, whatever their permission
  (`build_gift_plan_quick_actions`).
- News: `gift_manager/news.py` derives what other people did (shared, claimed or commented a plan,
  shared a reaction, accepted an invitation) from the rows themselves, through `accessible_by`;
  there is no activity table. The home page shows them until `Profile.news_seen_at`, and the digest
  adds those of the days since the previous one.
- Sharing: `views/share_panel.py` shares one object from a short form (`object_share_url`) and
  `views/sharing.py` shares several at once; the first reuses the rules of the second.
- Gift plan creation (`gift_manager/gift_plan_creation.py`): `GiftPlanCreateForm` extends
  `RelationForm` and can create the recipient, the gift and the event in the same transaction as the
  plan. Each one embeds the real `PersonForm`/`GiftForm`/`EventForm` as a prefixed sub-form
  (`new_person`, `new_gift`, `new_event`), validated only when something is typed in it, so the full
  validation rules apply. Choosing an object and naming a new one is an error. Every "new gift plan"
  entry point (person, group, gift, Secret Santa, capture) opens this form with initial values.
- Lists of names: sort with `gift_manager/name_ordering.py`, `order_by(by_name("name"))` in a query
  and `name_sort_key` for loaded objects. A plain `order_by("name")` follows the collation of the
  database, and some hosts put lowercase and accented names after "Z" (a test rejects it).
- Tables drawn by Grid.js are empty without JavaScript. Include `includes/grid_noscript.html` above
  the container of each one, so that the page says so; `includes/advanced_list_tools.html` already
  does. Forms and other core flows must keep working without JavaScript.
- Type-to-filter selectors: a single choice among the user's own objects (the recipient, gift and
  event of a gift plan) uses the `forms.type_filter_select()` widget; fixed lists keep a plain
  select. `js/type-filter-select.js` puts a combobox text field over each
  `select[data-type-filter]` (run by `form-initializer.js`), and `js/text-match.js` holds the
  matching rules. The native select keeps its id and name, invisible under the field: scripts,
  `hx-trigger="change from:..."` and Playwright's `select_option` go on using it, and a script that
  sets its value must dispatch `change` for the field to follow. The label and the required
  constraint move to the text field.
- Flash messages (`django.contrib.messages`) are shown as toasts over every full page: `base.html`
  emits them as JSON (`#flash-messages`, plus a `<noscript>` alert) and `app-shell.js` passes them to
  `showNotification`, which hides them after 5 seconds. They come from the lazy `flash_messages`
  variable of the `display_messages` context processor (`gift_manager/context_processors.py`), from
  `MESSAGES_DISPLAY_LEVEL` up (env var, default `info`,
  see `.env.example`). HTMX responses must not queue messages: they carry their feedback in
  `HX-Trigger` events (`showNotification`, `showWarning`) so nothing is left to show on a later page.
- Toast rule: do not confirm success when the result is already visible, i.e. the response
  re-renders the affected content (row, cell, badge, list) or redirects to a page that shows it.
  Keep toasts for errors, warnings, Undo, deletions and removals (the row disappears), and results
  with no visible change. Intentionally kept success toasts: deletions and bulk deletions, removing
  a person from a group, removing a friend, cancelling an invitation, a friendship accepted (the
  next page may not be the friends page, which does not show which friend is new), Undo and its result,
  settings saved without a page change (profile sections), calendar feed link
  regeneration, and a completed sharing wizard.
  Removed because visible: create and update confirmations, inline edits, bulk status updates
  (unless items were skipped), invitations sent, gift plans repeated for an event and a
  disabled calendar feed.
- A new item: the create forms (`BaseCreateView`) answer a panel with an `item:created` event
  holding its URL and a message naming it. Once the lists are refreshed, `js/created-item.js`
  highlights the item if it is on screen, or else shows the message with a "View" button that
  opens its details. A script that refreshes a list with its own `fetch` must mark it `aria-busy`
  meanwhile, or the item is looked for too early.
- Secret Santa: `gift_manager/secret_santa/` holds its own models (`Exchange`,
  `ExchangeParticipant`, `ExclusionSet`), a pure draw engine (`draw.py`, no Django), the business
  rules (`service.py`) and the emails (`emails.py`). An exchange belongs to its organizer only and
  bypasses `PermissionService` on purpose: organizer views look exchanges up through
  `service.organized_by(request.user)` (404 otherwise). Participants are not `Person` rows; each
  has a secret token that opens a standalone personal page (`views.secret_santa`, no
  `base.html`, no-store, no-referrer, noindex). Secrecy: organizer pages never load
  `ExchangeParticipant.gives_to` except in the two reveal actions (POST with `confirm=1`, not
  cached); a personal page reads only its own `gives_to` and nothing of a linked account. Emails
  are sent after the draw commits, with a signed stop link and a per-organizer quota. A change of
  wishes or note after the draw, also of a shared wish in the wishlist, sets `santa_to_tell`; the
  daily run of `send_gift_digest` tells the Santa (`emails.send_wish_updates`), and nothing of it
  shows to the organizer.
  `access.py` is the only place deciding what a Santa sees of their recipient (exchange wishes,
  note, and the real wishes the recipient shared, read through `wishlist.guest_wishes`). A
  personal page shows anything of a linked account only to a visitor logged in as that account
  (`access.viewer_is_linked`). Linking an account goes through the session (participant pk and
  a hash of the token) and a login-protected confirmation; no login or confirmation URL carries
  the token. Pages with forms use `Referrer-Policy: strict-origin`, not `no-referrer`: with
  `no-referrer` browsers post `Origin: null` and the CSRF check refuses the form.
  After the draw, repairs (`draw.repair_removal`, `draw.repair_insertion`) change one or two
  pairings and are checked against the same rules as a draw (`service.draw_rules`: exclusion
  sets, previous-exchange pairs, mutual draws); only participants whose recipient changed are
  emailed. A closed exchange keeps its pairings for the next exchange's "no repeat" rule; its
  personal pages show other pairings only when the organizer revealed them at closing.
- Public gift lists: `gift_manager/public_lists/` holds its own models, the business rules
  (`service.py`) and the emails (`emails.py`). A list is managed by its
  organizer and optionally one friend (`co_organizer`): views look it up through
  `service.managed_by(request.user)` (404 otherwise). Receiving a reservation creates a
  `ReceivedGift` for the organizer who says so, where the thank-you is followed. Guests have
  no account; two kinds of secret links open standalone pages (`views.public_lists`): the list,
  which says what is taken but never by whom, and the personal page of a guest. What is left of an
  item is computed from its reservations (`PublicListReservation.objects.holding()`: confirmed, or
  held for 24 hours), never stored, and every reservation change locks the item row. A contribution
  is a reservation with an `amount` and a quantity of 0; an item is bought or funded, never both.
  The payment details of the organizer are stored encoded and only shown on the personal page of a
  guest who contributes; the application never handles the money. Only a POST
  confirms, since mail scanners open links. A browser is trusted for a list once it used the
  personal link of a confirmed guest, never because someone typed an address there. With the
  surprise on (`PublicList.hides_reservations`), no organizer page or message may tell that a gift
  is reserved. Emails hold nothing the visitor typed and are limited per list, address and visitor
  with rows of `PublicListEmail`, not with the cache, which may be local to each process.
- Gift suggestions: `gift_manager/suggestions/` holds catalogue scoring and LLM ideation.
  Candidates, history, ratings and tags are strictly scoped to the viewing user via `accessible_by`
  and `metadata_visibility.VisibleMetadata`; hidden surprise plans are never read. AI payloads are
  minimised, scrubbed of the names and usernames of the viewer, the recipient and the group
  members, emails, and database keys, and exclude free-text coordination comments in `gift_manager/suggestions/ai/prompt.py`. The provider adapter is chosen
  via settings (`GIFT_SUGGESTIONS_AI_PROVIDER=anthropic|openai`), with optional
  `GIFT_SUGGESTIONS_AI_BASE_URL` and `GIFT_SUGGESTIONS_AI_MODEL` in `.env`. Suggestions are private
  to the generating user; accepted suggestions become user-owned `Idea` plans.
- Private tastes draft: `gift_manager/suggestions/tastes.py` has the AI read all the received gifts
  of a user, with their private ratings and notes, to draft lines for "My tastes". Friends, and the
  AI suggestions made for them, must never read `Profile.tastes_draft` or `ReceivedGift` reactions:
  they only read the profile fields, which get a line once its user shares it. All AI runs of a
  user count in the same daily limit (`gift_manager/suggestions/quota.py`).

## Risk Areas

- Permission changes can create privacy regressions. Test owner, editor, viewer, and no-access paths.
- Hierarchy changes can create cycles. Hierarchies are read with recursive queries, never
  cached; avoid per-node loops over `get_ancestors()` / `get_descendants()`.
- Grid.js and JSONB-related queries need PostgreSQL.
- E2E tests depend on live-server behavior, static assets, and Playwright browser setup.
- User-facing strings need translation updates.
