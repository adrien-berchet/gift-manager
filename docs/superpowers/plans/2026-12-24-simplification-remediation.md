# Simplification Review Remediation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Fix the bugs still open from the simplification review, then delete the dead code it found, then merge the duplicated code with the best value.

**Architecture:** No redesign. Bugs come first (Tasks 1-7), then low-risk deletions (Tasks 8-11), then the no-JavaScript leftovers, JavaScript, CSS and the old permission path (Tasks 12-16), then merges (Tasks 17-19) and a final cleanup (Task 20). Every task leaves the application working and the tests green.

**Tech Stack:** Django 6, Python 3.12, PostgreSQL 16, HTMX 1.9, Grid.js 6, Bootstrap 5.3, django-allauth, pytest, Playwright, Ruff.

**Spec:** the review report and its CSS list, made at commit `0499aaa`. The working copies are `report.md` and `dead-selectors.md` in this plan's git-ignored workspace, `.superpowers/sdd/2026-12-24-simplification-remediation/`. Section numbers such as 2.4 refer to that report. Bugs 1.1 to 1.5 are already fixed by #108.

## Global Constraints

- **Line numbers are hints.** They come from `0499aaa` and have moved. Find code by name.
- **Evidence before deletion.** Before deleting a symbol, search the whole repository for its name (Python, templates, JavaScript, CSS, tests, docs, `GiftManager/`), including names built from parts (`'prefix-' + x`, `f"{type}_..."`, `getattr`, `{% include var %}`). If anything live uses it, keep it and say so in the report.
- **No behaviour change** in Tasks 8 to 19, except where a task says so. Bug fixes change only the described behaviour.
- **Every bug fix gets a regression test** that fails before the fix and passes after it. Put it next to the existing tests of that surface.
- **Do not delete a test that protects live behaviour.** When a test exercises deleted code but checks a rule that still matters (permissions, surprise plans, last owner, locking), first move that check to the live path. Only then delete the old test. List each moved or deleted test in the report.
- Keep business rules in services or model helpers, not templates. Use `PermissionService`; never duplicate access logic.
- Code, comments and docstrings are in English. Do not mention this plan, the report or task numbers in code.
- Every new or changed user-facing string is translated in `locale/fr/LC_MESSAGES/django.po` (hand-edited; do not run `makemessages` before Task 20; watch for duplicate msgids), then compiled with `compilemessages -l fr`. Strings used by JavaScript follow the existing `i18n(key, fallback)` pattern.
- Do not add keyboard-shortcut documentation to the UI. Do not add dependencies.
- **Forbidden by the project settings:** the shell commands `rm`, `git reset`, `git checkout` and `git clean`, and any access to `.env`, `.env_prod`, `*.pem`, `certs/` or `.git/`. Do not reach the same result another way, for example with a script. If a command is refused, stop that action and report it.
- **Removing whole files:** follow the "Whole-file removal" rule given in your dispatch.
- Commit messages follow `commitlint.config.js`: `Type: Sentence-case subject` with no full stop, at most 100 characters per line, types such as `Fix`, `Refactor`, `Perf`, `Test`, `Chore`, `Docs`. **No AI attribution of any kind**: no co-author trailer, no session link, no "Generated with". Do not bypass git hooks. Do not push.
- One logical change per commit. A task may have several commits.

**Test tools** (in `/tmp/claude-0/s/170672844911/scratchpad/tools/`, call them by absolute path):

- `t [pytest args]`: non-browser tests, for example `t gift_manager/tests/test_x.py -k word`. Full suite: `t -n 3` (about 2 minutes).
- `e [pytest args]`: browser tests in Chromium, for example `e gift_manager/tests/e2e/test_x.py`. Run only the files that matter for the task.
- `m <command>`: `manage.py`, for example `m compilemessages -l fr` or `m makemigrations --check --dry-run`.
- `lint`: Ruff check and format check. `/tmp/claude-0/s/170672844911/scratchpad/venv/bin/ruff format <file>` formats.

Each task ends with `t -n 3` and `lint` passing, and with a clean `git status`.

---

### Task 1: Delete private tags with the account

`UserAccountDeleteView.post` in `GiftManager/views.py` deletes the objects shared only with the leaving user, but its class list lacks `GiftTag`, so private tags stay with no owner.

- [ ] Write a failing test: user A has a private tag and a tag shared with user B. After A deletes the account, the private tag is gone and the shared tag still exists for B.
- [ ] Add `GiftTag` to the class list. Check whether any other model with `shared_with` is also missing (list all such models in the report) and add it only if it has the same problem.
- [ ] Commit.

### Task 2: Count only what the user can see in the group tree and the tag explorer

**Group tree** (`_build_person_group_tree_data` in `gift_manager/views/person_group.py`): it recurses into `group.child_groups.all()`, whose instances lack the `accessible_members` prefetch, so `_get_prefetched_group_members` falls back to every member. A nested group shared without its persons shows 3 members where the flat list shows 0.

**Tag explorer** (`gift_manager/templates/gift_manager/gift_tag_explorer.html`): `tag.gifts.count` counts gifts the user cannot access and runs one query per tag.

- [ ] Write failing tests. A user sees a nested group whose persons are not shared with them: the tree count equals the flat list count (0). A user sees a tag used by gifts they cannot access: the explorer counts only accessible gifts. Cover a root tag and a nested tag, and a singular and a plural count.
- [ ] Write query tests: the number of queries does not grow with the members of nested groups (tree), or with the number of tags (explorer).
- [ ] Fix both. Compute the counts in Python (view, query helper or service), not in the template. Reuse the existing accessible-object query helpers.
- [ ] Two commits, one per page.

### Task 3: Return to the requested page after login

`gift_manager/views/base.py` sets `redirect_field_name = "redirect_to"` in two places. allauth reads `next`, so a visitor who opens the gift list and logs in lands on `/`.

- [ ] Write a failing test: an anonymous request to the gift list, followed by a login through the real login page with the query string that was given, ends on the gift list. Do the same for one create page. Also test that an external `next` URL is not followed.
- [ ] Use Django's default field name (remove the overrides). Check that nothing else reads `redirect_to` as a query parameter.
- [ ] Commit.

### Task 4: Show an error, with a working Retry, when a panel fails to load

Facts, measured in a browser:

- `includes/offcanvas_base.html` defines `window.showOffcanvasError`, which reveals the static error blocks (`offcanvasError`, `detailError`) that hold a Retry button. `static/gift_manager/js/loading-states.js` replaces that function (and `showOffcanvasLoading`, `hideOffcanvasLoading`), so the static blocks and Retry never appear.
- Retry only dispatches `offcanvas:retry`, and nothing listens to it.
- `detail-views.js` uses `htmx.ajax(...).then().catch()`. HTMX does not reject on an HTTP error, so a failed details request leaves a blank dialog.
- A failed edit form shows "Error loading form. Please try again." with no Retry.

Required behaviour:

- [ ] When a details request or an edit-form request fails (HTTP 500, HTTP 404, or network failure), the panel shows a translated error message and a Retry button, and the spinner is hidden. The error is announced to screen readers (`role="alert"`).
- [ ] Retry sends the same request again. When it succeeds, the content replaces the error. When it fails, the error shows again.
- [ ] Opening another object after a failure shows no leftover error.
- [ ] One implementation of the three functions remains; delete the other one.
- [ ] Write browser tests for: details failure then successful Retry; edit-form failure then successful Retry; no leftover error. Use Playwright `page.route` to fail the first request.
- [ ] Run the existing browser tests that open details and edit panels. Commit.

### Task 5: Remove the queries per row on the event and group lists

Measured with 2 and then 12 objects: event list 9 then 19 queries; group list 16 then 56 (the effective permission twice, and the delete state, for every group). The gift, person and gift plan lists stay constant.

- [ ] Write failing tests that compare the query count for 2 and 12 objects on the event list and on the group list (also the group tree if it shares the code), and require the same number.
- [ ] Fix with bulk lookups. Look first at how the gift, person and gift plan lists do it and reuse that. `PermissionService` stays the only place that holds access rules; if a bulk method is missing, add it there with unit tests that compare its results with the per-object method for viewer, editor, owner, superuser, and no access.
- [ ] Permissions shown on the page (edit and delete buttons and their disabled reasons) must not change. Test that for viewer, editor and owner.
- [ ] Two commits, events and groups.

### Task 6: Fix the small server-side bugs

One commit for each, with a regression test for each:

- [ ] **Duplicate errors.** An invalid event shows "Choose a date." twice, and "Choose a recurrence." twice (`EventForm` in `forms.py` and `Event.clean` in `models.py`). Show each once. Model validation must still reject the data outside the form.
- [ ] **Repeated toast.** Creating a wish through HTMX (`WishCreateView.form_valid` in `views/wishlist.py`) shows its toast, and the next page shows it again, because the view also stores a Django message. Send it once. A normal, non-HTMX request must still show the message. Check the sibling wish views for the same defect.
- [ ] **Untranslated messages.** "Please correct the errors below." in `views/base.py` and the error messages of `views/inline_editing.py` appear in English under `/fr/`. Mark them for translation and translate them. Test under French.
- [ ] **Profile overwritten.** The `save_user_profile` signal in `models.py` rewrites the whole profile on every `User.save()`, login included, so a concurrent profile change can be lost. Write only `self_deactivated_at`, and only when it changes. First check that no code or form relies on `user.save()` to save changed profile fields; if one does, make it save the profile itself. Test: a profile changed in the database after the user instance was loaded survives `user.save()`.
- [ ] **Undo of "abandoned".** In `gift_plan_actions.py`, `is_abandoned_status(previous["status"])` receives a status id, so it is always false. Read the surrounding rule, decide what the check should do, and make it work, or remove it if another check already covers it. Explain the choice in the report.

### Task 7: Fix the small interface bugs

One commit for each, with a test for each:

- [ ] **Double magnifier.** The search dialog shows two overlapping magnifiers on list pages, because of `.search-input-wrapper::before` in `real-time-search.css`. Show one, as on the home page.
- [ ] **System dark mode.** `dynamic-filters.css` and `real-time-search.css` have `prefers-color-scheme` blocks that ignore the theme chosen in the application. Delete the blocks if the application dark theme already styles those elements, otherwise turn them into rules for the application theme selector. Test with a dark system and the light application theme.
- [ ] **Browser detection.** `mixins/fallback_mode.py` matches `firefox/3` as a prefix, so Firefox 30-39 and 300 and later count as Firefox 3. Match whole major versions. Check the other browser patterns for the same mistake.
- [ ] **No-JavaScript search.** The search form of `fallback/list_fallback.html` sends `?search=`, which no view reads. Make it filter the list on every list page that uses the template: case-insensitive, on the object's displayed name, restricted to objects the user can access. Keep the "no results" text working. Test each list, including an object the user cannot access.

### Task 8: Delete the unused endpoints and the mixins that only cost queries (2.2, 2.3)

- [ ] `views/search.py` with its six `/api/search/<type>/` routes, and `BulkOperationProgressView` with its route. `global_search` is a different, live view: keep it. The tests that protect surprise plans through these routes move to live pages first.
- [ ] `QueryOptimizationMixin` (`mixins/performance.py`) and `SingleObjectPermissionMixin` (`mixins/permissions.py`). The rendered HTML and the permission checks must stay identical. Measured effect: event edit 18 to 12 queries, gift edit 23 to 18, person edit 23 to 18.
- [ ] Two commits.

### Task 9: Delete the unused templates and template tags (2.6)

- [ ] `create_{person,group,gift}_relation_form.html`, `event_create_form.html`, `includes/delete_confirmation.html`, `includes/status_select_partial.html`, `includes/README_offcanvas.md`.
- [ ] `allauth/layouts/base.html`, `{mfa,socialaccount,usersessions}/base_manage.html`, and the allauth elements `img`, `panel`, `provider`, `provider_list`, `table`. **Keep `badge`**: allauth's `account/email.html` uses it when `ACCOUNT_CHANGE_EMAIL` is off. Check each file against the templates of the installed allauth version, for the allauth apps in `INSTALLED_APPS`.
- [ ] `templatetags/grid_tags.py` and its test, `templatetags/permission_tags.py`, and the filters of `custom_filters.py` that no template uses. Remove the `{% load %}` lines that become useless.
- [ ] Load every remaining template once in a check (`get_template`), and report the result.

### Task 10: Delete the test-only and unreachable Python (2.7)

- [ ] **Models:** `with_groups_annotated`, `with_complete_name`, `with_tags_annotated`, `root_*_for_user`, `children_for_user`, `with_prefetched_relations`, `Profile.set_user_email`, `mark_paid`, `mark_unpaid`, and `for_list_display` everywhere except on events.
- [ ] **Views:** `GiftTagListView`, `GiftRelationDeleteView`, `_populate_group_info_fallback`, context keys that no template or script reads, and delete-view hooks that nobody overrides.
- [ ] **Forms:** options that restate model defaults, error messages that cannot appear, and the unused `hide_person` and `hide_group` options. **Keep** the access checks that the report lists at `forms.py:1853-1871` and `forms.py:1599-1605`: they are a second barrier. **Keep** the cycle checks of `PersonGroupForm`.
- [ ] **Services:** `set_surprise`, `can_comment`, `_require_level`, `is_encoded_email`, `confirm_login_allowed`.
- [ ] `m makemigrations --check --dry-run` reports no change. One commit per layer.

### Task 11: Delete the settings without effect, the obsolete tooling and the unused dependencies (2.8, 2.10)

One commit per point:

- [ ] **Settings:** `USE_L10N`, `STATICFILES_IGNORE_PATTERNS`, `SECURE_BROWSER_XSS_FILTER`, `RATELIMIT_ENABLE`, `CELERY_*`, `DEFAULT_FILE_STORAGE`, `STATICFILES_STORAGE`, `get_required_csv_env`; `DATABASES` in `base.py`, and `LOGGING` where every settings module that uses it replaces it. Keep the explicit security settings of production even when they equal the default. Compare the resolved settings (`diffsettings --all`) of each settings module before and after, and explain every difference. Update `.env.example` only if it documents a removed variable.
- [ ] **Test tooling:** `tests/test_pbt_runner.py`, `test_pbt_config.py`, `test_data_generators.py`, `pytest_pbt.ini`, `PBT_IMPLEMENTATION_SUMMARY.md`. Check first that nothing imports them and that the Hypothesis profiles are not registered there.
- [ ] **`tests/test_property_based_suite.py`:** 14 tests, of which 2 can never fail. For each one, name the test that covers the same rule elsewhere. Move the rules that nothing else covers to the matching test file, then delete the suite.
- [ ] **Self-skipping tests:** `test_keyboard_accessibility_property.py` and `test_mobile_responsiveness_property.py` return silently when a page fails. Turn their useful checks into plain tests that fail when the page fails, and delete the rest.
- [ ] **Scripts and documents:** `scripts/*.sql`, `scripts/fix_duplicate_uuids.py`, `IMPLEMENTATION_REVIEW.md`, `REFACTORING_SUMMARY.md`. Keep `scripts/bump_bsl_change_date.py`, which CI uses.
- [ ] **Dependencies:** remove `django-grappelli`, `werkzeug`, `mock` and `uvicorn` from `pyproject.toml` after checking that nothing uses them (deployment files included), and update `uv.lock` with `uv lock` so that only those packages, and packages needed by them alone, disappear. Keep `click`, `sqlparse` and `urllib3`: they are minimum security versions.
- [ ] **Broken link:** `AGENTS.md` and `CLAUDE.md` name `docs/ai/legacy-claude-guide.md`, which does not exist. Remove the references.
- [ ] Do not change the pre-commit hooks.

### Task 12: Delete the no-JavaScript leftovers (2.5)

- [ ] Make sure tests cover `?no_js=1` on the create and edit pages of gift, person and event, and on each list. Add what is missing before deleting.
- [ ] Delete `AccessibleErrorMixin`, unread context keys in `mixins/fallback_mode.py`, every tag except `lookup` in `templatetags/fallback_tags.py`, `fallback/includes/*`, and the pagination and "no data" branches of `fallback/list_fallback.html` that can never render. The search form and the "no results" text fixed by Task 7 are live: keep them.

### Task 13: Delete the unused JavaScript, part 1: grid and loading states (2.4)

- [ ] `grid-state-manager.js` (whole file, loaded by no page).
- [ ] `grid-utils.js`: dropdown and column filters, expandable rows, the unused formatter and unused parameters.
- [ ] `loading-states.js`: overlay, progress bar, the skeletons no page uses, unused public API. **Keep** `window.LoadingStates.manager` and whatever the panel error and Retry of Task 4 use.
- [ ] Update the tests that only check script names or literal text of deleted code.
- [ ] Record in the report the CSS classes that only the deleted code used. Do not delete CSS here.
- [ ] Run the browser tests for lists, filters, sorting, card view, bulk operations, forms and panels. One commit per file.

### Task 14: Delete the unused JavaScript, part 2: the other scripts (2.4)

- [ ] `ui-enhancements.js`: old view toggle (`.grid-container` occurs in no template; `FilterPanel` owns `data-view`), skeletons, shortcuts that can never match, and the `?` shortcut help, which cannot open on usual keyboards. **Keep** `UIEnhancements.enhanceMobileTables` and `window.showNotification`.
- [ ] `permission-utils.js`: everything but the action formatter.
- [ ] `detail-views.js`: expandable rows.
- [ ] Small leftovers in `bulk-operations`, `touch-gestures`, `grid-touch-gestures`, `app-shell`, `mobile-responsive`, `accessibility`, `unsaved-changes`, `core-utils` and `filter-panel`: only functions, options and exports with no caller. The old permission path (permission code of `form-initializer.js` and `app-shell.js`) belongs to Task 16.
- [ ] Record in the report the CSS classes that only the deleted code used. Do not delete CSS here.
- [ ] Run the browser tests that cover the changed scripts. One commit per file, or one for the small leftovers.

### Task 15: Delete the dead CSS (2.9)

- [ ] Apply groups A, B, C and D of `dead-selectors.md`, plus its keyframes, variables and vendor prefixes. Since that list was made, only Task 7 changed the CSS; check each range against the selector it names before deleting. **Keep** the duplicate animations `shimmer` (`theme.css`) and `spin` (`bulk-operations.css`): they override another version.
- [ ] Group B depends on the JavaScript of Tasks 13 and 14 being gone: confirm each class has no user left. The `.permission-select` rules belong to Task 16.
- [ ] Remove `custom-dropdowns.css` and its `<link>` tags. Merge the two rules that `forms.css` adds into `main.css` and remove its `<link>` tags, keeping the resulting cascade order.
- [ ] Prove that nothing visible changed: compare computed styles before and after on the main pages, in light and dark, at widths 1400 and 390. `/tmp/claude-0/s/170672844911/scratchpad/css_check.py` did this for groups A to D; adapt a copy of it. Also compare animations and transitions of elements that use the touched keyframes. Report the number of snapshots and differences.
- [ ] Run the browser tests about layout, theme and mobile. One commit per group.

### Task 16: Delete the old immediate-permission path (2.1)

This is security code, so this task contains nothing else.

- [ ] List every test that goes through the old path (`EditPermissionMixin.post` branches and `_handle_*` in `views/base.py`; `PermissionUpdateMixin` in `mixins/permissions.py`) and the rule each one protects: locking, last owner, surprise plans, who may change permissions.
- [ ] First commit: tests for each of these rules through the live form (`permission_<id>` and `share_with_<id>` fields). They pass before anything is deleted. If the live form breaks a rule, stop and report BLOCKED with the evidence.
- [ ] Second commit: delete the path, `includes/permission_row_partial.html`, the matching code of `form-initializer.js` and `app-shell.js`, the `.permission-select` CSS, and the old tests.
- [ ] Test that a request with the old parameters no longer changes any permission.

### Task 17: Merge the duplicated templates (3.1)

One commit per point. The rendered HTML must stay the same, except for whitespace; compare it before and after for each page.

- [ ] Six form partials (`includes/{person,gift,event,relation,person_group,gift_tag}_form_partial.html`) become `form_partial.html` with an optional `form_id`. They also differ in hard-coded URLs and CSS classes, but the views already give `form_action_url`.
- [ ] `create_form.html` and `edit_form.html` are identical: keep one.
- [ ] The repeated stylesheets and scripts of the grid pages move to `includes/grid_styles.html` and `includes/grid_scripts.html`, in the same order.
- [ ] The "Shared with" block of four detail partials becomes one include. Events and gift plans differ: leave them.

### Task 18: Merge the duplicated suggestion code (3.1)

- [ ] The 14 mirrored suggestion views for persons and groups in `views/suggestions.py` become 7 views with an `is_person` URL argument, plus shared parsing and redirect helpers. URL names and paths stay the same.
- [ ] The repeated blocks of `suggestions/service.py`, `catalogue.py` and `history.py` become `_locked_ai_suggestion`, `_excluded_gift_ids` and `_existing_plans`. Locking and access rules stay the same.
- [ ] Two commits.

### Task 19: Merge the duplicated form and permission helpers (3.1)

- [ ] The same `get_form` in five gift plan views and once in `views/gift.py`: put the name ordering in `BaseRelationScopedForm`, then delete the overrides. Test first that the choices keep their order and content in each view.
- [ ] The "owner ids of an object" query is written about 8 times (`account_links`, `wishlist`, `plan_coordination`, `received_gifts`, `group_gifts`, `gift_plan_actions`, `forms`): one public `PermissionService.owner_user_ids`. Keep the snapshot check in `wishlist`. Leave any copy that differs in meaning, and say why.
- [ ] Two commits.

### Task 20: Clean the translations and the documentation

- [ ] Run `makemessages -l fr` the way the repository does it (keep the locations). Every translation still used is kept, and no used string is left empty or fuzzy. Remove the obsolete entries that this branch created, not the older ones. Compile.
- [ ] Update `docs/ai/*.md`, `AGENTS.md`, `README.md` and `skills/` where they name code that this branch removed.
- [ ] Search the repository for names removed by this branch and clean what is left.
