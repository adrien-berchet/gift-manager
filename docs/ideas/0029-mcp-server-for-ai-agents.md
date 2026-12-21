# Idea: MCP Server So AI Agents Can Use Gift Manager

## Status

Proposed

## Summary

Expose a Model Context Protocol (MCP) server that lets AI agents (Claude Code,
Claude Desktop, Cursor, or any MCP client that can send a custom header) work with
a user's Gift Manager data: listing recipients, gift plans, upcoming occasions and
gift history, and later creating or updating plans. The server would run inside the
existing Django project as a plain, stateless Django view that speaks MCP's
Streamable HTTP transport (JSON-RPC over `POST`), authenticated with per-client
bearer tokens. It would reuse the existing service layer and permission rules
rather than adding a parallel data path.

The first slice is read-only. Write tools, if any, come later and only after the
read path and the privacy and authorization rules are proven by tests.

## Motivation

Gift Manager's data is structured (people, relations, gifts, events, tags,
sharing) and most useful questions about it are cross-cutting: "who has no gift
idea for June?", "what did I give Sam last year?", "which plans are still
unclaimed?". Today those questions need the HTML UI. An MCP server gives agents a
typed, discoverable interface to the same data without scraping pages or giving
them database access.

Alternatives considered:

- Driving the web UI with a browser agent breaks easily on HTMX partials and
  Grid.js. It needs a session cookie with full account power, and every question
  costs many page loads.
- A public REST API would still need an adapter before agents could use it as
  tools, and it would be a second interface to maintain. It stays a possible later
  integration for scripts or mobile clients.
- Direct database access skips `accessible_by` and surprise-plan hiding, so a
  recipient's agent could see their own surprise gifts. It is ruled out.

The app has no JSON API today, so this idea also forces a clean boundary between
the domain layer and the views, which benefits other future integrations (mobile
clients, scripts, the calendar feed).

## User Value

- Users who already use an AI assistant can ask about their gift planning in
  natural language and get answers grounded in their real data.
- Agents can prepare work for the user (for example, a list of unclaimed plans
  before a birthday) without the user opening the app.
- Sharing rules keep working: an agent only sees what the token's owner can see,
  and surprise plans stay hidden from their recipients.
- Each connected client has its own token, so the user can revoke one agent without
  disconnecting the others.
- Self-hosters get a way to automate their own instance without exposing the
  database.

## Possible Scope

First slice (read-only, stateless Streamable HTTP):

- A new `gift_manager/mcp/` package holding the endpoint view, the JSON-RPC
  dispatch and the tool registry, mounted under a path such as `/mcp/`. The first
  slice speaks the handshake-era protocol revisions (`2025-03-26` to `2025-11-25`):
  `initialize`, `notifications/initialized`, `ping`, `tools/list` and `tools/call`.
  It answers unknown methods, including the newer `server/discover`, with JSON-RPC
  `-32601 Method not found`, so clients that auto-negotiate fall back to the
  `initialize` handshake. The endpoint answers `POST` with a single JSON response,
  keeps no server-side session, and returns 405 for `GET` (no server-sent event
  stream).
- Per-client API tokens: the user creates, names, lists and revokes them, and can
  give each one an optional expiry, from their account settings. Only a hash is
  stored; the raw token is shown once. The token page warns that a connected agent
  sends the data it reads to the model provider the user chose.
- Bearer-token authentication on every MCP request, through an
  `Authorization: Bearer <token>` header only. Session cookies are not accepted on
  the MCP endpoint, and the endpoint is the only view exempted from CSRF.
- Read-only tools shaped around tasks rather than mirroring models. Each tool is a
  thin wrapper over existing querysets or services. The first slice has four:
  - `search_people`: list and search the people (recipients) the user can access, with
    birthday, visible groups and visible interests;
  - `list_gift_plans`: gift plans with recipient, event, status and claim state, soonest
    due first, filterable by status, recipient and `unclaimed_only`; finished plans only
    on request;
  - `upcoming_occasions`: upcoming birthdays (each telling whether a plan covers it, with
    `only_unplanned` for "who has no gift idea yet") and events without a plan, reusing
    `build_upcoming_birthdays` and `build_unplanned_events`;
  - `gift_history`: a recipient's given gifts by year, reusing `build_gift_history`.
- Tool results that are compact, paginated, and labelled as user data. Free-text
  fields (notes, comments, descriptions) are left out unless the tool call asks for
  them explicitly.
- A settings flag to enable or disable the MCP endpoint per deployment, disabled by
  default.
- Conformance tests that call the endpoint with the official `mcp` SDK client, added
  as a test-only dependency, in its `legacy` and `auto` negotiation modes.

Later slices (separate decisions):

- Support for the stateless `2026-07-28` protocol revision (`server/discover`, the
  per-request `params._meta` envelope with
  `io.modelcontextprotocol/protocolVersion` and
  `io.modelcontextprotocol/clientCapabilities`, and the `Mcp-Method` header that
  must match the body's method), once clients that only speak that revision need to
  connect.

- Write tools (create a gift plan, change status, add a comment), each behind
  explicit confirmation on the client side and recorded in an audit log.
- OAuth 2.1 authorization following the MCP specification, so web-hosted connector
  clients that do not accept a static bearer header (for example, connectors added
  in a web chat app) can connect.
- A local stdio transport (`manage.py mcp_stdio`) for self-hosters who run the
  agent on the same machine as their database.
- Per-token scopes (read-only versus read-write) and per-tool allow lists.

## Out Of Scope

- Any tool that deletes records, changes permissions or sharing, or changes
  account and token settings. Agents must not manage access.
- Direct database or SQL access for agents.
- OAuth or an MCP authorization flow in the first slice. Personal bearer tokens are
  enough to start.
- Server-sent event streams, resumable sessions or server-initiated requests. The
  first slice is stateless request and response only.
- Sending personal data to a model provider on the server side. The MCP server
  returns data to the client the user chose; it does not call an LLM itself.
- Changes to the existing web UI pages, templates, or the AI suggestion pipeline,
  apart from the token management page in account settings.
- A separate hosted service that duplicates the permission logic.

## Implementation Notes For AI Agent

The permission rules are the highest-risk part. Every tool must go through the
same paths the web views use, never through `Model.objects.all()`:

- `gift_manager/services.py` (`PermissionService`) is the single source of object
  access decisions, and `gift_manager/permissions.py` is the facade on top of it.
  Use them instead of adding new access checks.
- Querysets must come from `accessible_by(user)` (`gift_manager/models.py`).
  Surprise plans are hidden inside `RelationQuerySet.accessible_by` and
  `Relation.objects.hidden_surprises_for(user)`. Follow the rules in
  `docs/ai/architecture.md`, especially the surprise-plan and persons-and-accounts
  notes. Hidden surprise plans must not leak through counts or aggregates either.
- `Event.is_global` (the Birthday event) is visible to every user; read event names
  with `EventNameField` (`gift_manager/models.py`) or `event_display_name`
  (`gift_manager/templatetags/custom_filters.py`) so labels are translated.
- Birthdays and other computed occasions come from `gift_manager/birthdays.py`
  (`Person.next_birthday`), not stored `Event` rows.
- Reminders and calendar feed code (`gift_manager/reminders.py`,
  `gift_manager/calendar_feed.py`, `build_calendar`) already read through
  `accessible_by` for a token-authenticated, private feed. Reuse their reading
  helpers where they fit.

Transport and hosting:

- Both deployments run Django as WSGI: `vercel.json` routes every path to
  `GiftManager/wsgi.py`, and `Dockerfile` and `docker-compose.prod.yml` start
  `gunicorn` with `gthread` WSGI workers. The official `mcp` Python SDK (2.x) serves
  its Streamable HTTP transport only as an ASGI (Starlette) app, and its
  `StreamableHTTPSessionManager` refuses every request, stateless or not, until
  `session_manager.run()` has started its task group, normally from the ASGI
  lifespan.
- Three ways to serve the endpoint were compared (findings checked against `mcp`
  2.4.0 and `a2wsgi` 1.10.11 under gunicorn `gthread` workers, with the SDK client in
  `auto`, `legacy` and `2026-07-28` modes):
  1. Hand-rolled Django view (recommended for the first slice). A plain view
     implements the handshake-era subset listed in Possible Scope. A prototype of
     about 50 lines served SDK clients in `auto` mode (fallback to `2025-11-25`) and
     `legacy` mode; clients pinned to `2026-07-28` fail until that revision is added.
     It runs on Vercel and gunicorn unchanged, adds no production dependency, and
     keeps Django middleware, `csrf_exempt`, the ORM's per-request connection
     handling and the Django test client. The cost is owning protocol compliance and
     writing tool input schemas by hand; the SDK-client conformance tests guard
     against drift.
  2. SDK through an ASGI-to-WSGI adapter (`a2wsgi.ASGIMiddleware`). This works: the
     prototype answered all three client modes. But the adapter never sends lifespan
     events, so `session_manager.run()` must be started by hand on the adapter's
     per-process background event loop, which is not a documented SDK pattern. The
     wrapped app is a WSGI app, not a Django view, so it is routed by path in
     `GiftManager/wsgi.py` in front of Django: Django middleware does not run, the
     bearer token is checked in the ASGI layer, and the user reaches tools through
     the request scope or a context variable. Sync tools run in `anyio` worker
     threads, so the ORM works there but each tool must call
     `close_old_connections()`. It adds about ten production packages (Starlette,
     anyio, pydantic, httpx2, jsonschema, sse-starlette, pyjwt, python-multipart,
     opentelemetry-api, `mcp-types`), and its behaviour inside a Vercel function
     (a background thread across freeze and thaw) is untested. In return it gives both
     protocol eras, schemas from type hints, and the SDK's resource-server auth
     helpers.
  3. Serve the whole site as ASGI and mount the SDK app with a real lifespan
     (`GiftManager/asgi.py` exists and `uvicorn` is already a dependency). This is
     the cleanest way to use the SDK, but it changes how every page is served: all
     views are sync, so Django would run each of them through a thread executor,
     and every page would need re-checking on both hosts. Only worth it if the site
     moves to ASGI for its own reasons, or a later slice needs streaming or
     server-initiated messages.
- Move from option 1 to option 2 or 3 when keeping up with the protocol by hand
  costs more than the integration work: for example, when header-capable clients
  stop falling back to the handshake, or when OAuth resource-server support is
  needed.
- Validate the `Origin` header when present, and return the protocol version the
  client asked for when supported, as the MCP specification requires for HTTP
  servers.

Authentication:

- Add a dedicated token model (owner, name, hashed secret, created, last used,
  optional expiry, revoked). Do not reuse `Profile.calendar_token`: it is stored in
  plain text and there is a single one per user.
- `_has_valid_cron_secret` in `gift_manager/views/reminders.py` shows the existing
  `Authorization: Bearer` parsing and constant-time comparison. Look tokens up by a
  non-secret prefix or by the hash, then compare with `hmac.compare_digest`.
- Apply `csrf_exempt` to the MCP view only, as `gift_manager/views/reminders.py`
  and `gift_manager/views/secret_santa.py` already do for their machine endpoints.
- Token model, hashing and the account token page belong in `gift_manager/`, with
  migrations reviewed before commit (AGENTS.md).

Untrusted content in results:

- Notes, comments and names can be written by other users who share data with the
  token's owner, and they reach the agent's context as-is. Treat them as untrusted
  input that may contain injected instructions: return them only when asked, inside
  clearly delimited fields, and say in each tool description that field values are
  user data, not instructions.
- `gift_manager/suggestions/ai/prompt.py` (`scrub_text`, `window_person_notes`)
  shows the existing handling of names, emails, database keys and note size. Tool
  results may need similar care: return what the client needs, not everything in the
  model.

Other notes:

- Settings: `GiftManager/settings/base.py`. Add the endpoint toggle there, with the
  default off. Mount the URL in `gift_manager/urls.py` (or `GiftManager/urls.py`).
- Tests: add permission-matrix tests (owner, editor, viewer, no access) for each
  tool, plus surprise-plan hiding (including counts), token auth failure, revoked and
  expired tokens, session-cookie-only requests, CSRF exemption scope and
  disabled-endpoint behaviour. Add protocol tests for `initialize`, `tools/list`,
  unknown methods (including `server/discover`) and malformed JSON-RPC, plus
  conformance tests that drive the endpoint with the SDK client (`mcp.Client`) in
  `legacy` and `auto` modes. Add `mcp` to the `test` extra only; keep it out of
  production dependencies. Use PostgreSQL for query-heavy tests
  (AGENTS.md). Follow `docs/ai/testing.md` and run
  `tox run -e py312 -- -k mcp`.

Recommended starting context:

- `docs/ai/architecture.md`
- `docs/ai/testing.md`
- `gift_manager/services.py`
- `gift_manager/permissions.py`
- `gift_manager/birthdays.py`
- `gift_manager/calendar_feed.py`
- `gift_manager/reminders.py`
- `gift_manager/views/reminders.py`
- `gift_manager/suggestions/ai/prompt.py`

## Acceptance Criteria

- With the endpoint enabled and a valid token, an MCP client using the Streamable
  HTTP transport can initialize, list the tools, and call each read-only tool,
  against both the gunicorn (Docker) and the Vercel deployment. This holds for
  clients that use the `initialize` handshake and for clients that auto-negotiate
  and fall back to it, as checked by the SDK-client conformance tests.
- Each tool returns only records that `accessible_by(user)` returns for the token's
  owner. Hidden surprise plans never appear, including through counts or
  aggregates.
- Requests without a token, with an unknown token, with a revoked or expired token,
  or with a session cookie only are rejected with 401, and nothing is returned.
- Tokens are stored hashed. The raw token is shown once at creation and cannot be
  retrieved afterwards.
- Users can create, name, list, revoke and set an expiry on their own tokens, can
  hold several tokens at once, and cannot see or revoke other users' tokens.
- The token page shows a warning that connected agents send the data they read to
  their model provider.
- Free-text fields are absent from tool results unless the call requests them.
- With the endpoint disabled (default), the MCP path returns 404 and no tool
  logic runs.
- Only the MCP view is exempted from CSRF; other views keep CSRF protection.
- No production dependency is added for the first slice; the `mcp` SDK is only a
  test dependency.
- No new tool deletes records or changes permissions or sharing.
- Existing web UI behaviour, permission tests and e2e tests are unchanged.
- Each read tool has a test in the permission matrix (owner, editor, viewer, no
  access), and the suite passes under PostgreSQL.
- Any user-facing string (token page, settings, errors) is translated per AGENTS.md.

## Dependencies Or Related Ideas

- Builds on the existing permission model and the reminders and calendar-feed
  token pattern (idea 0003).
- Benefits from the birthday and occasion helpers (idea 0002) and gift history
  (idea 0005).
- Follow-up candidates, each a separate idea: write tools with audit logging; OAuth
  authorization for web-hosted connector clients; stdio transport for self-hosters;
  per-token scopes.

## Open Questions

- Which read tools matter most for a first release? The list in Possible Scope is a
  proposal.
- Should each tool cap its page size server-side, and at what size, to keep results
  small for the client's context window?
- When should the `2026-07-28` revision be supported? It depends on how long the
  clients users actually connect keep falling back to the `initialize` handshake.
- How soon is OAuth needed? It decides whether web-hosted connector clients can be
  supported in the first public release, or only header-capable clients.
- Should a token record which client it was created for (a free-text label is
  proposed), and should the token page show its last-used time?
