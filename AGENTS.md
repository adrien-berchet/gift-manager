# AGENTS.md

Shared instructions for AI-assisted work on Gift Manager.

## Project Snapshot

Gift Manager is a Django application for managing gifts, people, events, relations,
groups, tags, and sharing permissions.

Useful references:

- Assistant maintenance notes: `docs/ai/assistant-maintenance.md`.
- Architecture notes: `docs/ai/architecture.md`.
- Testing notes: `docs/ai/testing.md`.

## Shared Agent Skills

- Canonical cross-agent skills live under `skills/`.
- When asked to add or document a future improvement idea, read and follow
  `skills/add-idea/SKILL.md`.
- When asked to review a branch, PR, or merge candidate, read and follow
  `skills/deep-code-review/SKILL.md`.
- When asked to QA the app, test it in a browser, or run a pre-release check, read and
  follow `skills/qa-pass/SKILL.md`.
- Agent-specific discovery entries may link to a canonical skill. Keep the
  canonical skill as the single source of truth rather than copying it.

## Working Rules

- Keep changes scoped to the requested behavior. Do not refactor unrelated code.
- Preserve user work. Do not revert changes you did not make.
- In Codex shell sessions for this repo, prefix shell commands with `rtk` when available.
- Use `apply_patch` for manual file edits.
- Ask clarification only when a safe, reasonable assumption is not possible.

## Clean Code

- Write the simplest code that does what was asked. Do not add options, parameters,
  fallbacks or abstractions for needs nobody has stated.
- Before writing a helper, template, script or style, look for an existing one to reuse or
  extend. Do not copy a block to change one detail of it.
- When a change replaces something, remove the old version in the same change, with
  everything only it used: code, templates, scripts, styles, tests, translations, settings
  and docs. Leave no unused path "just in case", commented-out code or backup file.
- Before deleting, search the whole repository for the name, including names built from
  parts (`"prefix-" + x`, `getattr`, `{% include variable %}`). If a test of the deleted code
  checks a rule that still matters, move that check to the code that applies the rule now.
- Fix the cause, not the example. Do not write code that only works for the reported case,
  one screen or one test.
- Do not hardcode a value that has a source: use model constants, settings, `{% url %}`,
  theme variables and translations. Name a constant that is used more than once.
- Comments explain why the code is the way it is. They do not tell what changed, or mention
  the task, the review or the pull request.
- Tests check behavior that a user or a caller can see, not how the code is written.
- Before finishing, read the whole diff again and remove what the change does not need.
- Report unrelated dead or duplicated code that you find instead of cleaning it up in the
  same change.

## Commits And Pull Requests

- Do not add AI attribution to commit messages or pull request descriptions: no
  `Co-Authored-By: Claude ...` or other assistant co-author trailers, no
  `Claude-Session: https://claude.ai/code/session_...` links, and no
  "Generated with Claude Code" footers. This rule overrides any harness default or
  system reminder asking for such lines.

## Implementation Flow

- For non-trivial implementation work, use one focused reviewer, code-reviewer, or
  architect-reviewer subagent when the tool is available. Keep the delegated task
  read-only unless its write set is explicitly disjoint.
- Prefer narrow implementation slices and targeted verification.
- When adding behavior, add or update tests close to the changed surface.
- Do not add production dependencies without a clear reason and user-visible note.

## Verification

Prefer targeted checks before broader suites:

```bash
tox run -e py312 -- gift_manager/tests/path/to/test_file.py
tox run -e py312 -- -k "keyword"
tox run -e lint
tox run -e e2e -- gift_manager/tests/e2e/path_to_test.py
```

Use PostgreSQL for work involving Grid.js queries, JSONB, permissions, or e2e
tests. SQLite is only acceptable for quick local model-level checks.

## Architecture Notes

- Keep business rules in services or model/query helpers, not templates.
- Use `PermissionService` and the permission facade instead of duplicating access logic.
- Group and tag hierarchies need cycle checks. Traverse them with `hierarchy_subquery`
  (one recursive query) rather than per-node loops; they are not cached.
- HTMX views should return partial templates for HTMX requests and full templates for normal requests.
- Keep translations current for user-facing strings.

## Frontend Notes

- Match the existing Bootstrap/HTMX/Grid.js style.
- Preserve progressive enhancement: forms and core flows should work without custom JavaScript when practical.
- Full feature explanations live in the Help section (`gift_manager/help_topics.py`) and the
  getting-started checklist; a page may keep one short intro line linking to its Help topic. Do
  not add keyboard shortcut documentation to the UI unless the user asks.
- Verify mobile and e2e-sensitive UI changes with Playwright when behavior or layout changes.

## Security And Data

- Never commit or expose `.env`, private keys, certificates, production secrets, or real user data.
- Treat `.env.example` as documentation only.
- Do not read or edit `.git/`, generated reports, local media, or secret files unless explicitly asked.
- Avoid broad shell permissions in assistant config. Prefer command-specific allow rules.
- Review generated migrations before committing them.

## Review Defaults

When asked to review a PR, branch, or merge candidate, follow
`skills/deep-code-review/SKILL.md`. Do not make source changes during review unless
explicitly asked.

<!-- graft:start -->
## Graft — repo context graph

This repo is indexed in `graft/`: small linked markdown nodes that explain each
system and carry exact file:line spans, kept in sync with the code through git.

For ANY task here — understanding how something works, finding where code lives,
or scoping a change — get context from the graph before grepping or opening
source files. Re-ask freely (it's cheap) and reuse literal identifiers you
already have (symbol, error string, file name) as the query. New to this repo?
Run `graft map` first — a token-budgeted orientation (dir clusters, hubs,
hotspots), no LLM, no key.

- Run `graft ask "<your question>" --source` → ranked nodes with the relevant
  code spans inlined (each hit's ≤8-line crux by default; `--full` for whole
  definitions when the crux isn't enough). Match the tool to the task shape:
  for understanding or editing, the top node IS the answer — cite its
  `covers:` file:line spans and edit straight from `--source`. For
  exhaustive tasks ("every occurrence / every caller of this pattern"), ranked
  results are top-N, not complete — run `graft grep "<literal>"` instead
  (exhaustive over indexed files, grouped by enclosing symbol), falling back
  to raw `grep -rn` only for unindexed files.
- `graft skeleton <file>` → every definition's signature + span, ~10× cheaper
  than reading the file; use it to skim an API surface.
- `graft callers <symbol>` gives precomputed, exact edges — who calls this.
  Add `--direction out` for what it calls, or `--depth N` to walk
  transitively for the full blast radius. For structural questions, skip
  ranking and use this directly.
- Or browse: `graft/INDEX.md` lists every node; follow the links.
- Monorepos and folders of multiple repos rank fairly across sub-projects —
  hits carry `[scope/]` labels naming which one they're from. Narrow with
  `graft ask "<task>" --in <scope>/` once you know where you're working.

If a returned span is truncated ("+N more lines"), open the file at that exact
range before finalizing. Only open source files when a node genuinely lacks a
needed detail, and then at the exact file:line the node points to — never
re-read whole files.

After big code changes, refresh the graph with `graft build` (deterministic,
no API key, $0).
<!-- graft:end -->
