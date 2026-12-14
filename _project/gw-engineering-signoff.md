# Gateway Engineering Sign-off Bundle (OAS-26)

This document bundles all six unconfirmed Prisma AIRS AI Gateway OpenAPI specification questions (`OAS-01`, `OAS-12`, `OAS-13`, `OAS-14`, `OAS-16`, `OAS-17`) so Gateway engineering can verify and clear them in one pass.

Three items (`OAS-12`, `OAS-14` request bodies, `OAS-16`) carry proposed diffs directly in `openapi.yaml` in this PR. The remaining items (`OAS-01`, `OAS-13`, `OAS-14` response schemas, `OAS-17`) are kept at their current spec shape until engineering confirms each yes/no question below.

---

## 1. OAS-16 — API key create URL collision (`path-params` lint)

**Problem:** `POST /api-keys/{sub-type}` (from PR #3, which dropped the `{type}` scope segment) and `/api-keys/{id}` (`GET`, `PUT`, `DELETE`) are equivalent path templates in OpenAPI 3.0. Spectral has failed `path-params` on `main` since 2026-09-18.

**Proposed diff in this PR:** Merged `POST /api-keys/{sub-type}` into `/api-keys/{id}` with the path parameter named `id` and `enum: [user, service]` preserved on `POST`. Docs URL moves from `/aigw/api-reference/api-keys/post-api-keys-by-sub-type` to `/aigw/api-reference/api-keys/post-api-keys-by-id`. Spectral `path-params` now passes (0 violations).

- **Q1 (Yes/No):** Does the live control plane serve API key creation at `POST /ai_gw/v2/api-keys/{user|service}` (making the merged `/api-keys/{id}` path item accurate)?
  - **If Yes:** Approve the diff as-is.
  - **If No:** Reply with the actual create URL (for example `POST /api-keys` with `sub_type` in the body, or a distinct path prefix) and we will update the path item before merge.

---

## 2. OAS-12 — Authentication on model pricing endpoint

**Problem:** `GET /model-configs/pricing/{provider}/{model}` (control plane, `/ai_gw/v2`) inherited `security: []` (unauthenticated) from the Portkey base, but PR #6 also made `workspace_id` a required query parameter on it. Requiring a workspace UUID conflicts with being unauthenticated.

**Proposed diff in this PR:** Removed `security: []` so `GET /model-configs/pricing/{provider}/{model}` inherits the root `Authorization: Bearer` requirement.

- **Q2 (Yes/No):** Does `GET /ai_gw/v2/model-configs/pricing/{provider}/{model}` require `Authorization: Bearer` authentication?
  - **If Yes:** Approve the diff as-is.
  - **If No (truly public):** Reply `No` and clarify whether `workspace_id` should also be removed or made optional on this endpoint.

---

## 3. OAS-14 — `organisation_id` on component and inline schemas

**Problem:** On 2026-09-15 engineering confirmed `organisation_id` is not needed as a parameter anywhere (dropped via `_project/drops.yaml`). However, `organisation_id` still appears as a property on **20 component schemas** (7 create request bodies, 13 response schemas — 3 of which mark it `required`) plus **2 inline response objects** (`GET /configs`, `GET /configs/{slug}/versions`).

**Proposed diff in this PR:** Removed optional `organisation_id` from the **7 create request-body schemas** (since the org comes from the calling token):
- `CreateApiKeyObject` (`POST /api-keys/{id}`)
- `CreateDeploymentRequest` (`POST /deployments`)
- `CreateGuardrailRequest` (`POST /guardrails`, `POST /admin/v2/guardrails`)
- `CreateMcpIntegration` (`POST /mcp-integrations`)
- `CreateRateLimitsPolicyRequest` (`POST /policies/rate-limits`)
- `CreateSecretReferenceRequest` (`POST /secret-references`)
- `CreateUsageLimitsPolicyRequest` (`POST /policies/usage-limits`)

Left untouched pending Q3b: the **13 response schemas** (`AccessPolicy`, `AccessPolicyListItem`, `AnalyticsMetrics`, `ApiKeyObject`, `DeploymentCreateResponse`, `EgressAllowlistEntry`, `GuardrailSummary`, `IntegrationList`, `LogObject` [required], `McpServerListItem`, `RateLimitsPolicy` [required], `SecretReferenceDetailResponse`, `UsageLimitsPolicy` [required]) and **2 inline response items** (`GET /configs`, `GET /configs/{slug}/versions`).

- **Q3a (Yes/No):** Does "not needed as a parameter anywhere" also apply to the `organisation_id` request-body field on those 7 create calls?
  - **If Yes:** Approve the diff as-is.
  - **If No:** Name which create endpoints still require or read `organisation_id` in the body.
- **Q3b (Yes/No):** Does the API still return `organisation_id` in responses (especially `LogObject`, `RateLimitsPolicy`, `UsageLimitsPolicy` where it is marked `required`)?
  - **If Yes:** Keep the 13 response schemas and 2 inline response fields as-is.
  - **If No:** We will drop or deprecate those response fields in a follow-up breaking-change diff.

---

## 4. OAS-01 — Recovered Deployments admin API shape

**Problem:** Deployments (`/deployments`, `/deployments/{deploymentId}`, `/deployments/{deploymentId}/ping` — 6 operations on `admin` plane `/ai_gw/admin/v2`) was dropped in Phase 1 and recovered from pre-drop history (`d9d380b`) in Phase 2. Its 10 schemas (`CreateDeploymentRequest`, `UpdateDeploymentRequest`, `DeploymentListItem`, `DeploymentDetailResponse`, `DeploymentCreateResponse`, `DeploymentPingResponse`, `DeploymentAuthSettings`, `DeploymentAuthSettingsInput`, `DeploymentCredentials`, `DeploymentTags`) are unverified inherited Portkey shapes (including Portkey-specific fields like `disable_portkey_gateway`, `is_dataservice_hosted`, `is_playground_proxy_allowed`, `private_link_endpoint`).

- **Q4a (Yes/No):** Are all 6 operations (`listDeployments`, `createDeployment`, `getDeployment`, `updateDeployment`, `deleteDeployment`, `pingDeployment`) exposed at `/ai_gw/admin/v2/deployments*`?
- **Q4b (Yes/No):** Do the request/response schemas match the live admin API, or should Portkey-specific fields (`disable_portkey_gateway`, `is_dataservice_hosted`, `is_playground_proxy_allowed`, `private_link_endpoint`, `client_auth`, `credentials`) be removed or reshaped?
  - **If No:** Reply with the diff or a sample `GET /deployments/{deploymentId}` + `POST /deployments` payload.

---

## 5. OAS-13 — `Agent Integrations > Workspaces` tag

**Problem:** In the 2026-09-15 drop review, engineering listed `Agent Integrations > Workspaces` as staying. No tag or path in `openapi.yaml` mentions `Agent`; the spec currently has `Integrations > Workspaces` (`/integrations/{slug}/workspaces`) and `MCP Integrations > Workspaces` (`/mcp-integrations/{mcpIntegrationId}/workspaces`).

- **Q5 (Yes/No):** Is `Agent Integrations > Workspaces` simply `MCP Integrations > Workspaces` under another name?
  - **If Yes:** We will close `OAS-13` with no spec change.
  - **If No:** Confirm whether `Agent Integrations` is a separate admin-plane API not yet in `openapi.yaml` (which pairs with `OAS-02`: Agent Integrations and Plugins).

---

## 6. OAS-17 — Portkey shapes ported on 2026-11-02 (PR #6)

**Problem:** PR #6 ported six Portkey upstream areas (through `adfd74b`) onto Prisma AIRS planes chosen by product without live verification:

| Area | Paths / Schemas | Assigned Plane |
|---|---|---|
| **Egress Allowlist** | `/egress-allowlist`, `/egress-allowlist/{egressAllowlistId}` (`GET`, `POST`, `PUT`, `DELETE`) | `admin` (`/ai_gw/admin/v2`) |
| **Access Policies** | `/policies/access`, `/policies/access/{accessPolicyId}` (`GET`, `POST`, `PUT`, `DELETE`) | `control-plane` (`/ai_gw/v2`) |
| **Anthropic Messages API** | `POST /messages`, `POST /messages/count_tokens` | `gateway` (`/v1`) |
| **Analytics groups + filters** | `GET /analytics/groups/a2a`, `/mcp`, `/workspaces`; `deployment_id`, `include_all_workspaces`, `exclude_workspace_slugs` on all 22 analytics ops | `control-plane` (`/ai_gw/v2`) |
| **Anthropic integration + WIF/OAuth** | `AnthropicConfiguration`; `provider_auth_type` (`apiKey`, `oauthClientCredentials`, `wif`) + OAuth/WIF fields on `OpenAIConfiguration` | `admin` (Integrations schemas) |
| **Integration tags** | `tags` (nullable string map) on integration create/update/list + `tags` filter on `GET /integrations` | `admin` |

- **Q6a (Yes/No):** Are all six ported areas shipped in Prisma AIRS AI Gateway? (If any are not shipped, list which ones to add to `_project/drops.yaml`.)
- **Q6b (Yes/No):** Are the assigned planes above (`Egress Allowlist` on `admin`, `Access Policies` + `Analytics` on `control-plane`, `Anthropic Messages` on `gateway`) correct?
