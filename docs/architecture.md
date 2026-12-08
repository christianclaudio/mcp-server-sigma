# Architecture

## Client/Server Layering

```
┌─────────────────────────────────────────────┐
│  MCP Host (Claude, Cursor, etc.)            │
└─────────────┬───────────────────────────────┘
              │ MCP Protocol (stdio/http)
┌─────────────▼───────────────────────────────┐
│  server.py — MCP tool registration layer    │
│  - @mcp.tool() decorators                   │
│  - @sigma_tool error handling decorator     │
│  - JSON serialization                       │
└─────────────┬───────────────────────────────┘
              │ async method calls
┌─────────────▼───────────────────────────────┐
│  client.py — SigmaClient (async httpx)      │
│  - OAuth token lifecycle                    │
│  - Exponential backoff on 429               │
│  - Multi-tenant token exchange (RFC 8693)   │
│  - Pagination helpers                       │
└─────────────┬───────────────────────────────┘
              │ HTTPS
┌─────────────▼───────────────────────────────┐
│  Sigma Computing REST API v2                │
│  (region-specific base URL)                 │
└─────────────────────────────────────────────┘
```

## Why Async

The client uses `httpx.AsyncClient` because:

1. MCP servers run an async event loop
2. Token refresh, pagination, and polling are I/O-bound
3. Enables concurrent operations in examples (e.g., multi-tenant sync)

## Retry and Backoff Design

On receiving a `429 Too Many Requests`:

Only GET, HEAD, and OPTIONS are retried. A 429 on any other method raises `SigmaAPIError(429)`
on the first response, with no sleep.

1. Read the `Retry-After` header if present (delta-seconds or an HTTP-date) and wait exactly that
   long, with no jitter, up to `max_retry_after` (default 120s). If the server asks for longer,
   or the header cannot be parsed, raise `SigmaAPIError(429)` at once, without sleeping or
   retrying
   (an HTTP-date in the past waits 0s)
2. Otherwise (no header) compute delay:
   `base_delay * 2**attempt` (default: 1s, 2s, 4s) with 0.5-1.5x jitter, capped at `max_retry_delay` (default 60s; it does not apply to a `Retry-After` wait)
3. Sleep and retry up to `max_retries` (default 3)
4. On exhaustion, raise `SigmaAPIError(429)` with context

The server's client takes these limits from `SIGMA_MAX_RETRIES`, `SIGMA_BASE_DELAY`,
`SIGMA_MAX_RETRY_DELAY` and `SIGMA_MAX_RETRY_AFTER` (defaults 3, 1.0, 60.0 and 120.0).

All other 4xx/5xx errors are raised immediately (no retry).

## Pagination Models

Each list endpoint pages the way Sigma's spec names, and the client follows it to the last
page. The output keys are unchanged: each list tool returns the keys of Sigma's page
(`SigmaClient.paged_list` / `paged_list_token`), with `entries` from every page, `total`
passed through as the first page sent it (never computed, absent when Sigma omits it), and
`nextPage` / `nextPageToken` null and `hasMore` false, because every page is read.

### Token-based (`pageSize` / `pageToken`, `nextPageToken`)

Used by: `/v2/tenants`, `/v2/deploymentPolicies`, `/v2/api-connectors`,
`/v2/api-credentials`, `/v2/accountTypes`, `/v2/workbookAgents` (100 per page at most),
`/v3alpha/allowedIps`, the report lists (`/v2/reports/{id}/elements`, `queries`, `lineage`,
`pages`, `columns`, `controls`, `tags`, `version-history`), data model sources and
materialization schedules, and warehouse table columns.

```python
entries = await client.auto_paginate_token(path)  # pageSize=200, then pageToken=<nextPageToken>
result = await client.paged_list_token(path)  # {"entries": [...every page], "nextPageToken": None}
```

### Page-based (`limit` / `page`, `nextPage`)

Used by: `/v2/workbooks`, `/v2/members`, `/v2/teams`, `/v2/connections`, `/v2/files`,
`/v2/grants`, `/v2/dataModels`, `/v2/templates`, `/v2/tags`, `/v2/workspaces`,
`/v2/user-attributes`, the workbook and data model sub-lists, and most other v2 lists.

```python
entries = await client.auto_paginate(path, params)  # limit=200, then page=<nextPage>
result = await client.paged_list(path, params)  # Sigma's keys; nextPage None, total as sent
```

Both stop when the response has no next cursor, repeats one, or after `max_pages`.
`auto_paginate` also keeps a legacy bare-array response, and `paged_list` returns one as
Sigma sent it. Neither model has an `offset`
parameter: the cursor is the opaque `nextPage` or `nextPageToken` string. Tools that take a
cursor (`page` or `page_token`) resume from it and follow to the last page;
`workbooks_list_workbook_agents` returns Sigma's single response, because the spec documents
no request parameter for its `nextPageToken`.

## Profiles and Build Order

`create_server()` builds a fresh root gateway per call and never mutates the shared
domain sub-servers. Build order:

1. **Domain mounts** — `workbooks`, `datasets`, `elements`, `workspace`, `admin`, each
   mounted with its namespace (wire names are `<domain>_<tool>`).
2. **Job allowlist** — job profiles hide every tool, then re-enable their allowlist
   (`root.disable(components={"tool"})` then `root.enable(names=..., components={"tool"})`).
   Prompts and resources are untouched. An allowlisted name missing from the catalog
   raises `ValueError` at build.
3. **Read-only filter** — under `profile=readonly` or `SIGMA_MCP_READONLY=1`, only tools
   annotated `readOnlyHint=True` stay listed. A missing hint counts as a write.
4. **Discovery** — Tool Search (`search_tools` + `call_tool`, regex or BM25) or
   experimental Code Mode, on `full` only and never both. Other profiles log a warning
   and stay flat. Code Mode needs the `fastmcp[code-mode]` extra (its `pydantic-monty`
   sandbox); without it, attach is skipped with a warning and the list stays flat.

| Profile | Job | Tools | Read-only |
|---------|-----|------:|----------:|
| `full` (default) | Every tool, including the 27 in `FULL_ONLY_TOOLS` | 336 | 148 |
| `readonly` | Every `readOnlyHint=True` tool | 148 | 148 |
| `analyst` | Consume workbooks and reports | 60 | 39 |
| `author` | Build workbooks and reports | 59 | 39 |
| `modeler` | Build data models and manage connections | 64 | 34 |
| `embed` | Embedded analytics and multi-tenant | 76 | 33 |
| `access_admin` | Users, teams, grants, and access | 73 | 28 |
| `platform_admin` | Platform setup: SAML, JWK, storage, SMTP, AI, IPs, plugins, custom functions | 41 | 15 |

The authoritative lists live in `src/sigma_mcp/profiles.py`; the expected counts live
in `scripts/check_tool_contract.py`.

Call-time gates (root and admin middleware):

- **`ReadOnlyGateMiddleware`** — in read-only mode refuses any real tool not annotated
  `readOnlyHint=True`, looking the tool up with the public `get_tool`. It unwraps the
  Tool Search `call_tool` proxy and judges the proxied tool, so reads through search work
  and writes through search are refused. Unknown names pass through to FastMCP's
  `Unknown tool` error. With no server context the call is refused (fail closed).
- **`AdminDomainGuardMiddleware`** — `admin_bulk_deactivate_members` and
  `admin_bulk_remove_team_members` are listed in `full` and refused at call time unless
  `SIGMA_MCP_ALLOW_BULK_DESTRUCTIVE=1`.

Refusals raise `SafetyViolationError`, a FastMCP `ToolError`, so clients receive a
`tools/call` result with `isError: true`.

All tools are registered via `@mcp.tool()` decorators. The `@sigma_tool`
decorator provides:

- Automatic `SigmaAPIError` catching → structured JSON error response
- Consistent return type (always `str` — JSON-serialized)

## OpenAPI Drift-Check Safety Net

The `scripts/` directory contains tooling to compare the registered MCP tools
against the official Sigma OpenAPI specification. This catches:

- New API endpoints not yet exposed as tools
- Removed endpoints still registered
- Parameter signature mismatches
