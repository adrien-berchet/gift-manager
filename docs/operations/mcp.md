# MCP Endpoint For AI Agents

Gift Manager can expose a read-only MCP (Model Context Protocol) endpoint at `/mcp/`.
AI agents (Claude Code, Claude Desktop, Cursor, or any MCP client that can send a
custom HTTP header) use it to read the data of the user who owns the agent token.
It is off by default.

## Enabling It

Set `MCP_ENABLED=true` in the environment and restart the app. While it is off,
`/mcp/` and the token page answer 404, and the profile has no AI agents section.

The endpoint is a plain Django view: it runs on the gunicorn (Docker) and Vercel
deployments without a change to how the app is served, and needs no extra package.

## What Users Do

1. Profile, AI agents section, **Manage agent tokens** (`/profile/agent-tokens/`).
2. Create a token per agent, with a name and an expiry (30 days, 90 days, 1 year or never).
   The raw token is shown once, in the response to that form, and never again.
3. Configure the agent with the server address shown on that page and the header
   `Authorization: Bearer <token>`. For example:

   ```bash
   claude mcp add --transport http gift-manager https://gifts.example.com/mcp/ --header "Authorization: Bearer <token>"
   ```

A user holds at most 20 usable (neither revoked nor expired) tokens and can revoke any of them
at once.

## Security Model

- Tokens look like `gmcp_<prefix>_<secret>`. Only the prefix (to look the token up) and a
  SHA-256 hash of the whole token are stored (`AgentToken`); a database leak gives no
  usable token. Revoked tokens, expired tokens and tokens of inactive users are refused.
- Only the bearer header authenticates: a session cookie alone gets 401. The view is
  exempt from CSRF for that reason, and only this view is.
- Requests with an `Origin` header from another host get 403 (DNS rebinding protection);
  MCP clients that are not browsers send no `Origin`.
- Responses are `Cache-Control: no-store`.
- Every tool is read-only and reads through `accessible_by(user)`, like the web views:
  an agent sees exactly what its user sees, and surprise plans meant for the user stay
  hidden. Free-text notes and comments are returned only when the agent asks for them,
  and a claim shows who claimed only when it is the user.
- The server never calls an LLM itself. What an agent reads goes to the AI provider of
  the agent, which the token page warns about.

## Protocol Scope

- Stateless Streamable HTTP, `POST` only (`GET` answers 405, no server-sent events).
- Handshake-era protocol revisions `2025-03-26` to `2025-11-25`: `initialize`, `ping`,
  `tools/list`, `tools/call`. Other methods, including the `server/discover` probe of the
  `2026-07-28` revision, answer `-32601 Method not found`, and an unsupported
  `MCP-Protocol-Version` header answers 400, so clients that auto-negotiate fall back to
  the handshake. Clients pinned to `2026-07-28` cannot connect yet.
- Tools: `search_people`, `list_gift_plans`, `upcoming_occasions`, `gift_history`.

The conformance tests in `gift_manager/tests/mcp/test_sdk_conformance.py` drive the
endpoint with the official `mcp` SDK client (a test-only dependency) in `legacy` and `auto`
modes. Design notes and the options that were compared: `docs/ideas/0029-mcp-server-for-ai-agents.md`.
