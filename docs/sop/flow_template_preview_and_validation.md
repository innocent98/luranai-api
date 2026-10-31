# SOP: Flow template preview, action-call validation, execution detail, 2026-10-31

## What shipped
Branch `fix/flow-template-preview-and-validation` -> `develop` (PR number in the PR; **not merged** by the author). It is the reviewed, re-based, tested version of the unpushed WIP commit `53d8adf` (`wip/flow-template-preview`, 2026-10-28, based on a `develop` 278 commits older). Four changes, all in the flows API:

| # | Change | Verdict on the WIP hunk |
|---|---|---|
| a | `GET /flows/templates/{id}` also returns `template_nodes` (same object as `nodes`) and `preview` | **Kept** (and `nodes` is unchanged) |
| b1 | `PUT /flows/{id}` validates `action_call` nodes and maps `ValueError` through `_status_for_flow_value_error` | **Kept** |
| b2 | `POST /flows/{id}/activate` validates flows | **Narrowed**: only the action-call check is kept. The WIP's full `_validate_nodes` + webhook-plan check + rewriting `flow.nodes` were **dropped** |
| c | `GET /flows/{id}/executions/{execution_id}` | **Kept** (the dashboard calls it) |

FE contract: `docs/fe-integration-guide-flow-templates.md`; captures `docs/fe-integration-captures/flow-templates/` (script `scripts/capture_flow_templates.py`).

## Why
* **(a)** The dashboard's template detail page reads `template.template_nodes?.nodes` for the "Flow structure" panel and `template.preview.*` for the trigger/node tiles. The detail endpoint returned neither (the structure was only under `nodes`; `preview` existed only on the list), so the panel was empty and the tiles read "Not specified" / 0.
* **(b1)** `create_flow` and the service-layer `update_flow` already check that every `action_call` node references an action of the same tenant. The **endpoint** `PUT /flows/{id}` (the one the dashboard uses) did not, so a flow could be saved pointing at a deleted or another tenant's action and fail later for the end customer ("Configured action not found", `flow_engine._exec_action_call`). Its validation errors were also wrapped as `Failed to update flow: ...` with a 400 even for plan limits, unlike create (402).
* **(c)** `luran-dashboard` has an execution detail page (`app/(dashboard)/dashboard/flows/[flowId]/executions/[executionId]/page.tsx`, hook `useFlowExecution`, `app/hooks/useFlows.ts:179`) that calls this route. It did not exist, so the page 404ed.

## How (decisions and what each costs if wrong)
| Decision | Why / rejected alternative | Cost if wrong |
|---|---|---|
| **Activate: action-call check only** | The activate endpoint validated **nothing** before. Flows created **from a template** (`POST /flows/templates/{id}/use`) are never run through `_validate_nodes` at creation, and `_validate_nodes` demands `next_node_id` on every linear node; the WIP's full validation could therefore refuse to activate template flows, and `_validate_webhook_usage` could refuse tenants who downgraded below the number of webhook nodes they already run. A dangling `action_id`, by contrast, *always* breaks at runtime. Rejected: full validation (regression risk, found by reading the validators); no validation (leaves the runtime failure). The WIP also rewrote `flow.nodes` on activate (edge normalisation); dropped, activation must not mutate a flow. | A flow that has a dangling action and is *already running* can no longer be re-activated (e.g. after pause) until the node is fixed. Its message names the node and action. To revert: remove the 3-line block in `activate_flow`; the test `test_activate_refuses_*` then fails by design. |
| **Update: ValueError -> `_status_for_flow_value_error`** (400, or 402 for plan wording) with the bare message | Same mapping `create_flow` uses; one less place the FE has to special-case. | Clients that matched `Failed to update flow:` or expected 400 for a plan limit see a changed string/status. No dashboard code matches on that string (grepped `luran-dashboard/app`). |
| **`_validate_action_call_usage` now binds a `UUID`** (`app/services/flow_service.py`) | Found while testing: the JSON `action_id` is a string and was bound straight to the UUID column. Postgres (native uuid) accepts that, but SQLite (the test DB) raised `AttributeError`, and a malformed id on Postgres would raise a `DataError` instead of a validation message. It is the validator the two endpoint paths now rely on. | None for valid ids on Postgres (identical SQL). Malformed ids now give "references unknown action_id". |
| **Execution endpoint** mirrors `get_flow_executions`: `get_current_tenant_admin`, flow lookup 404, `verify_tenant_access`, execution scoped to `flow_id` (cross-flow id = 404) | Same dependency and tenant check as every sibling flow route. | None. |
| **Shared `_template_preview` helper**; `node_types` sorted | List and detail now compute `preview` in one place so they cannot drift. The list previously returned `node_types` in set order (nondeterministic); sorting it changes order only. | A client that depended on the arbitrary order (none found). |

## What's involved
| Path | Change |
|---|---|
| `app/api/v1/endpoints/flows.py` | `_template_preview`; `get_flow_template`; `update_flow`; `activate_flow`; new `get_flow_execution`; list-templates now uses the helper |
| `app/services/flow_service.py` | `_validate_action_call_usage` coerces `action_id` to `UUID` |
| `tests/api/v1/test_flow_template_preview_and_validation.py` | 20 new tests |
| `scripts/capture_flow_templates.py`, `docs/fe-integration-captures/flow-templates/` | live captures for the FE guide |
| `docs/fe-integration-guide-flow-templates.md` | FE guide |
No migration, no config, no new env vars, no new dependency. Error shape on these routes stays FastAPI's `{"detail": "..."}`.

## Verification
* **Two-sided:** the new test file was written first. Against unchanged `develop` code: **14 failed, 6 passed** (the 6 are guards for behaviour that must not change: valid update, valid activate, legacy loose-structure activate, already-active re-activate, node-less flow activate, unknown template 404). With the change: all 20 pass.
* `tests/api/v1/test_chat_flow_router.py` + `tests/api/v1/test_flow_action_call_regressions.py` (the CI `automation-flow-regression` job): 14 pass, unchanged.
* `poetry run ruff check app/` and `poetry run black --check app/` (ruff 0.8.6, black 24.10.0, the CI pins, on a Python 3.11 venv): clean.
* Captures (18 requests) against the real app, section 7 of the FE guide lists what is not live (Postgres, real JWT).
* Not run locally by design: the full suite, e2e (CI does).

Run the area: `poetry run pytest tests/api/v1/test_flow_template_preview_and_validation.py -q --no-cov` with the CI env block from `.github/workflows/ci.yml`.

## Operate / roll back
Pure code, no data change. Roll back by reverting the merge commit; nothing to migrate. Behaviour to watch after deploy: `POST /flows/{id}/activate` 400s with `references unknown action_id` (a flow whose action was deleted), and `PUT /flows/{id}` 400/402 rates.

## Follow-ups
* The WIP's other idea, full structural validation on activate, is deliberately not shipped. If wanted, first run `_validate_nodes` over every existing flow row (read-only report) to see how many would be refused.
* `POST /flows/templates/{id}/use` still creates flows without validating nodes; templates are curated, so left alone.
* `FlowTemplate` in `luran-dashboard/app/types/flows.ts` declares `created_at`/`updated_at` as required but the API never returns them (FE guide trap T3); a one-line FE type fix.
* `_validate_action_call_usage` does not check the action is active or `allow_in_flows`; the engine decides that at run time.
