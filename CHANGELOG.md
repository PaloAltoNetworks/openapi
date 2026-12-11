# Changelog

## 3.0.0 · 4 December 2026

Baseline versioned release of the Prisma AIRS AI Gateway OpenAPI specification (`openapi.yaml`), establishing `VERSION` as the single source of truth for `info.version` and summarizing the specification changes shipped on `3.0.0`.

- **MCP integration and server tags (PR #9, 4 December 2026).** Added nullable string-map `tags` to MCP integration and MCP server create, update, detail, and list schemas (`CreateMcpIntegration`, `UpdateMcpIntegration`, `McpIntegration`, `McpIntegrationListItem`, `CreateMcpServer`, `UpdateMcpServer`, `McpServer`, `McpServerListItem`), `tags` query filters on `GET /mcp-integrations` and `GET /mcp-servers`, and `tags` on `IntegrationList`.
- **Workspace Service API (PR #7, 3 November 2026).** Published `/workspaces` and `/workspaces/{id}` under the `Workspaces` tag on the dedicated `workspace` plane (`https://api.sase.paloaltonetworks.com/airs/workspace/v1`) so callers can list, create, retrieve, and update workspaces and obtain workspace UUIDs.
- **Portkey upstream sync and required `workspace_id` (PR #6, 3 November 2026).** Ported the Anthropic Messages API (`POST /messages`, `POST /messages/count_tokens`), Access Policies API (`/policies/access`), Egress Allowlist API (`/egress-allowlist`), Anthropic integration with OAuth/WIF auth and integration tags, deployment and workspace analytics filters (`deployment_id`, `include_all_workspaces`, `exclude_workspace_slugs`), analytics groups (`/analytics/groups/a2a`, `/mcp`, `/workspaces`), `createThreadMessage` operation rename, and mandatory UUID `workspace_id` across workspace-scoped operations.
- **Decisions endpoint (PR #4, 29 September 2026).** Added `POST /decisions` on the gateway plane under the `Decisions` tag.
- **API key create path cleanup (PR #3, 18 September 2026).** Dropped the redundant `{type}` scope segment from `POST /api-keys/{sub-type}`.
- **Initial Prisma AIRS AI Gateway 3.0.0 specification (7–15 September 2026).** Replaced inherited multi-scheme auth with a single `Authorization` bearer scheme, separated gateway, control, and admin server planes, stripped inherited prose and code samples into `overlays/docs-prose.yaml`, and established `info.version: 3.0.0`.
