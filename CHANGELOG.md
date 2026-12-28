# Changelog

## 3.2.0 · 28 December 2026

API key reveal endpoint, carried over from `Portkey-AI/openapi` #176.

- **`POST /api-keys/{id}/reveal`.** Added under `API Keys` on the control plane (`/ai_gw/v2`). It returns an `ApiKeyObject` with the raw key value; `403` when the caller is not allowed to reveal the key. Descriptions are left empty, pending KB support under the grounding gate.
- **`API_VERSION` 3.1.0 → 3.2.0.** The contract gained an operation; nothing was removed or changed.

## 3.1.1 · 21 December 2026

The API contract and this document now have separate version numbers (`OAS-40`).

- **`info.version` is the API contract version**, read from the new `API_VERSION` file, which engineering owns. It starts at 3.1.0, the value already published, so the docs site shows no change. From now on it moves only when the contract does.
- **`info.x-document-revision` is the document revision**, read from `VERSION`. CHANGELOG.md headings, `v<VERSION>` tags and GitHub Releases follow it, and any published change raises it, prose included. This entry is 3.1.1 because the document changed. The API did not.
- **A breaking change now needs a decision.** On a pull request, `scripts/changelog.py contract` fails on any oasdiff error-level change unless the major version in `API_VERSION` goes up, or the top CHANGELOG.md section has a `Breaking (accepted): <reason>` bullet. Release notes now state the API contract version.

## 3.1.0 · 18 December 2026

SCM analytics in the spec, kept off the docs site until Gateway engineering confirms them as a public contract (`OAS-34`, `OAS-30`).

- **SCM analytics routes.** Added 27 `GET` operations under the new `Logs > Analytics` tag on the control plane (`/ai_gw/v2`), read from albus `3cbaad1c1`: 19 charts under `/logs/charts/*`, 7 groupings under `/logs/groups/*` and `/analytics/filter-boundaries`. These are the analytics routes albus actually serves on SCM, with its camelCase query parameters (`timeOfGenerationMin`, `timeOfGenerationMax`) and its `{success, data}` response envelope (`/logs/groups/{groupBy}` returns a bare list object). The inherited `/analytics/graphs/*`, `/analytics/groups/*` and `/analytics/summary/cache` operations return 404 on SCM and are unchanged here.
- **`docs: false` tags.** A tag marked `docs: false` in `tags-map.yaml` keeps its operations in `openapi.yaml` but off the docs site: the build stamps them `x-excluded: true`, which Mintlify renders no page for, and leaves them out of `docs-navigation.json`. `Logs > Analytics` is the first such tag. Deleting the line publishes it.

## 3.0.1 · 14 December 2026

Proposed Gateway engineering sign-off bundle (OAS-26) resolving the six open spec confirmation items:

- **API key create path collision (`OAS-16`).** Merged `POST /api-keys/{sub-type}` into `/api-keys/{id}` (retaining `enum: [user, service]` on the path parameter) so OpenAPI path templates no longer collide and Spectral `path-params` passes.
- **Model pricing authentication (`OAS-12`).** Removed the inherited `security: []` override on `GET /model-configs/pricing/{provider}/{model}` so it uses the root `Authorization: Bearer` scheme alongside its required `workspace_id` parameter.
- **Request-body `organisation_id` cleanup (`OAS-14`).** Removed optional `organisation_id` from the 7 create request-body schemas (`CreateApiKeyObject`, `CreateDeploymentRequest`, `CreateGuardrailRequest`, `CreateMcpIntegration`, `CreateRateLimitsPolicyRequest`, `CreateSecretReferenceRequest`, `CreateUsageLimitsPolicyRequest`); response schemas remain unchanged pending engineering confirmation.
- **Engineering sign-off checklist (`OAS-01`, `OAS-13`, `OAS-17`).** Added `_project/gw-engineering-signoff.md` with explicit yes/no questions covering Deployments schemas, `Agent Integrations > Workspaces`, and the 2026-11-02 Portkey sync surfaces.

## 3.0.0 · 4 December 2026

Baseline versioned release of the Prisma AIRS AI Gateway OpenAPI specification (`openapi.yaml`), establishing `VERSION` as the single source of truth for `info.version` and summarizing the specification changes shipped on `3.0.0`.

- **MCP integration and server tags (PR #9, 4 December 2026).** Added nullable string-map `tags` to MCP integration and MCP server create, update, detail, and list schemas (`CreateMcpIntegration`, `UpdateMcpIntegration`, `McpIntegration`, `McpIntegrationListItem`, `CreateMcpServer`, `UpdateMcpServer`, `McpServer`, `McpServerListItem`), `tags` query filters on `GET /mcp-integrations` and `GET /mcp-servers`, and `tags` on `IntegrationList`.
- **Workspace Service API (PR #7, 3 November 2026).** Published `/workspaces` and `/workspaces/{id}` under the `Workspaces` tag on the dedicated `workspace` plane (`https://api.sase.paloaltonetworks.com/airs/workspace/v1`) so callers can list, create, retrieve, and update workspaces and obtain workspace UUIDs.
- **Portkey upstream sync and required `workspace_id` (PR #6, 3 November 2026).** Ported the Anthropic Messages API (`POST /messages`, `POST /messages/count_tokens`), Access Policies API (`/policies/access`), Egress Allowlist API (`/egress-allowlist`), Anthropic integration with OAuth/WIF auth and integration tags, deployment and workspace analytics filters (`deployment_id`, `include_all_workspaces`, `exclude_workspace_slugs`), analytics groups (`/analytics/groups/a2a`, `/mcp`, `/workspaces`), `createThreadMessage` operation rename, and mandatory UUID `workspace_id` across workspace-scoped operations.
- **Decisions endpoint (PR #4, 29 September 2026).** Added `POST /decisions` on the gateway plane under the `Decisions` tag.
- **API key create path cleanup (PR #3, 18 September 2026).** Dropped the redundant `{type}` scope segment from `POST /api-keys/{sub-type}`.
- **Initial Prisma AIRS AI Gateway 3.0.0 specification (7–15 September 2026).** Replaced inherited multi-scheme auth with a single `Authorization` bearer scheme, separated gateway, control, and admin server planes, stripped inherited prose and code samples into `overlays/docs-prose.yaml`, and established `info.version: 3.0.0`.
