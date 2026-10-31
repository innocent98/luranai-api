# FE integration guide - Flow templates, flow update/activate errors, execution detail

Backend: branch `fix/flow-template-preview-and-validation` (PR to `develop`). SOP: `docs/sop/flow_template_preview_and_validation.md`.

**Provenance.** Every JSON body below is pasted by script from `docs/fe-integration-captures/flow-templates/` (`NN-name.json`, cited next to each block; re-run `scripts/capture_flow_templates.py` to re-derive). They were captured on 2026-10-31 by driving the **real FastAPI app in-process** (Starlette `TestClient`, real routers and services) against a throwaway **in-memory SQLite** database, **not** uvicorn + Postgres. The tenant-admin auth dependency is overridden with a throwaway tenant, except the "no auth" capture, which goes through the real auth dependency. The template is a throwaway fixture (name `tpl-...`), not a production template, and all UUIDs, emails and timestamps are throwaway placeholders. Nothing is retyped. Anything not exercised live is marked **NOT LIVE** inline and in section 7.

## 1. What changed, in FE terms

| Screen | Before | Now |
|---|---|---|
| Template detail page (`/dashboard/flows/templates/[templateId]`): the "Flow structure" panel and the trigger / node-count / node-types tiles | Panel empty and tiles showed "Not specified" / 0, because the detail response had neither `template_nodes` nor `preview` | `template_nodes` and `preview` are returned |
| Flow execution detail page (`/dashboard/flows/[flowId]/executions/[executionId]`, hook `useFlowExecution`) | `GET /flows/{id}/executions/{executionId}` did not exist (404) | Endpoint exists |
| Saving a flow that contains an action node (`PUT /flows/{id}`) | A node pointing at a missing or foreign action was **saved** and failed later at runtime | Rejected with a 400 and a readable message |
| Activating a flow (`POST /flows/{id}/activate`) | Always succeeded | Refused with a 400 if an action node points at a missing action; everything else still activates |

## 2. Template detail (`GET /api/v1/flows/templates/{template_id}`)

Auth: tenant admin. Additive change: `nodes` is unchanged; `template_nodes` and `preview` are new.

*Capture:* `docs/fe-integration-captures/flow-templates/01-template-detail.json`

`GET /api/v1/flows/templates/804d036d-31eb-474a-a006-45a71547add9`  (auth: tenant admin (dependency override))

Response **200**:
```json
{
  "id": "804d036d-31eb-474a-a006-45a71547add9",
  "name": "tpl-81db0713",
  "description": "Greets then ends",
  "category": "support",
  "min_tier": "trial",
  "trigger_config": {
    "trigger_type": "manual",
    "keywords": [],
    "match_mode": "word",
    "menu_label": "tpl-81db0713",
    "menu_description": "Greets then ends",
    "exclude_from_router": false
  },
  "preview": {
    "trigger_type": "manual",
    "node_count": 3,
    "node_types": [
      "end",
      "message",
      "text_input"
    ]
  },
  "nodes": {
    "start_node_id": "hello",
    "nodes": [
      {
        "id": "hello",
        "type": "message",
        "config": {
          "message": "Hi",
          "next_node_id": "q"
        }
      },
      {
        "id": "q",
        "type": "text_input",
        "config": {
          "prompt": "Name?",
          "save_to": "name",
          "next_node_id": "end"
        }
      },
      {
        "id": "end",
        "type": "end",
        "config": {
          "message": "Bye"
        }
      }
    ],
    "edges": [
      {
        "source": "hello",
        "target": "q"
      },
      {
        "source": "q",
        "target": "end"
      }
    ]
  },
  "template_nodes": {
    "start_node_id": "hello",
    "nodes": [
      {
        "id": "hello",
        "type": "message",
        "config": {
          "message": "Hi",
          "next_node_id": "q"
        }
      },
      {
        "id": "q",
        "type": "text_input",
        "config": {
          "prompt": "Name?",
          "save_to": "name",
          "next_node_id": "end"
        }
      },
      {
        "id": "end",
        "type": "end",
        "config": {
          "message": "Bye"
        }
      }
    ],
    "edges": [
      {
        "source": "hello",
        "target": "q"
      },
      {
        "source": "q",
        "target": "end"
      }
    ]
  },
  "usage_instructions": {
    "steps": [
      "Click 'Use Template' to create a flow from this template",
      "Customize the messages and node configurations",
      "Set your trigger keywords or conditions",
      "Activate the flow when ready"
    ],
    "tips": [
      "Test your flow before activating it",
      "You can modify the template to fit your needs",
      "Webhook nodes require valid API endpoints"
    ]
  }
}
```

### Field-nesting traps

* **T1 - `nodes` and `template_nodes` are the same object** (`{start_node_id, nodes[], edges[]}`). The structure is *inside* both: read `template_nodes.nodes` (that is what the page does), not `nodes` as an array. Edges are always `{source, target}` (stored legacy `from`/`to` are converted).
* **T2 - `preview` is also on the list rows.** `GET /flows/templates` rows carry the same `preview` object (capture `02-template-list.json`, same template: `preview` equal). `preview.node_types` is **sorted alphabetically** (it was unordered on the list before).
* **T3 - the template payloads carry no `created_at` / `updated_at`.** Neither the detail nor the list returns them, although `app/types/flows.ts` declares `FlowTemplate.created_at` and `updated_at` as required strings. Do not render them; make them optional in the type.
* **T4 - `trigger_config` is the normalised config** (keywords, `match_mode`, menu fields filled in), not the raw stored JSON; `preview.trigger_type` is derived from it.

Unknown or inactive template:

*Capture:* `docs/fe-integration-captures/flow-templates/03-template-detail-unknown.json`

`GET /api/v1/flows/templates/83f3f5c5-cabe-473e-886f-4dc87fe9dd93`  (auth: tenant admin (dependency override))

Response **404**:
```json
{
  "detail": "Template not found"
}
```

## 3. Saving a flow (`PUT /api/v1/flows/{flow_id}`)

Only requests that include `nodes` are validated. The new rule: every `action_call` node must carry an `action_id` that exists **for this tenant**.

*Capture:* `docs/fe-integration-captures/flow-templates/04-update-unknown-action.json` (action does not exist)

`PUT /api/v1/flows/61cc51bb-9e50-4d2e-ba73-56456217d2be`  (auth: tenant admin (dependency override))

Request body:
```json
{
  "nodes": {
    "start_node_id": "act",
    "nodes": [
      {
        "id": "act",
        "type": "action_call",
        "config": {
          "next_node_id": "end",
          "action_id": "37839fe8-f57e-4c50-ab61-3f589a33c131"
        }
      },
      {
        "id": "end",
        "type": "end",
        "config": {
          "message": "Done"
        }
      }
    ],
    "edges": []
  }
}
```

Response **400**:
```json
{
  "detail": "ACTION_CALL node 'act' references unknown action_id: 37839fe8-f57e-4c50-ab61-3f589a33c131"
}
```

*Capture:* `docs/fe-integration-captures/flow-templates/05-update-malformed-action-id.json` (malformed id is reported the same way, not as a server error)

`PUT /api/v1/flows/61cc51bb-9e50-4d2e-ba73-56456217d2be`  (auth: tenant admin (dependency override))

Request body:
```json
{
  "nodes": {
    "start_node_id": "act",
    "nodes": [
      {
        "id": "act",
        "type": "action_call",
        "config": {
          "next_node_id": "end",
          "action_id": "not-a-uuid"
        }
      },
      {
        "id": "end",
        "type": "end",
        "config": {
          "message": "Done"
        }
      }
    ],
    "edges": []
  }
}
```

Response **400**:
```json
{
  "detail": "ACTION_CALL node 'act' references unknown action_id: not-a-uuid"
}
```

*Capture:* `docs/fe-integration-captures/flow-templates/06-update-other-tenants-action.json` (another tenant's action looks exactly like an unknown one)

`PUT /api/v1/flows/61cc51bb-9e50-4d2e-ba73-56456217d2be`  (auth: tenant admin (dependency override))

Request body:
```json
{
  "nodes": {
    "start_node_id": "act",
    "nodes": [
      {
        "id": "act",
        "type": "action_call",
        "config": {
          "next_node_id": "end",
          "action_id": "42288f26-5a6f-4ab6-949a-e0026ec215ec"
        }
      },
      {
        "id": "end",
        "type": "end",
        "config": {
          "message": "Done"
        }
      }
    ],
    "edges": []
  }
}
```

Response **400**:
```json
{
  "detail": "ACTION_CALL node 'act' references unknown action_id: 42288f26-5a6f-4ab6-949a-e0026ec215ec"
}
```

Success is unchanged:

*Capture:* `docs/fe-integration-captures/flow-templates/07-update-valid-action.json` (valid own action)

`PUT /api/v1/flows/61cc51bb-9e50-4d2e-ba73-56456217d2be`  (auth: tenant admin (dependency override))

Request body:
```json
{
  "nodes": {
    "start_node_id": "act",
    "nodes": [
      {
        "id": "act",
        "type": "action_call",
        "config": {
          "next_node_id": "end",
          "action_id": "80557182-66dd-4379-9286-4b61c383e9a8"
        }
      },
      {
        "id": "end",
        "type": "end",
        "config": {
          "message": "Done"
        }
      }
    ],
    "edges": []
  }
}
```

Response **200**:
```json
{
  "name": "Flow 6c1c1c",
  "description": "Regression flow",
  "trigger_type": "manual",
  "trigger_config": {
    "menu_label": "Flow 6c1c1c",
    "exclude_from_router": false
  },
  "nodes": {
    "start_node_id": "act",
    "nodes": [
      {
        "id": "act",
        "type": "action_call",
        "config": {
          "next_node_id": "end",
          "action_id": "80557182-66dd-4379-9286-4b61c383e9a8"
        }
      },
      {
        "id": "end",
        "type": "end",
        "config": {
          "message": "Done"
        }
      }
    ],
    "edges": []
  },
  "priority": 100,
  "id": "61cc51bb-9e50-4d2e-ba73-56456217d2be",
  "tenant_id": "738b933c-8f1e-49aa-8b45-e9a256ede9e6",
  "status": "draft",
  "is_active": false,
  "version": 1,
  "created_by": null,
  "created_at": "2026-10-31T21:42:40",
  "updated_at": "2026-10-31T21:42:40"
}
```

Structural errors and plan-limit errors now arrive as the **bare message** (they used to be wrapped as `Failed to update flow: ...`), and plan-limit errors are **402** (they were 400), exactly like create:

*Capture:* `docs/fe-integration-captures/flow-templates/08-update-structure-error.json`

`PUT /api/v1/flows/61cc51bb-9e50-4d2e-ba73-56456217d2be`  (auth: tenant admin (dependency override))

Request body:
```json
{
  "nodes": {
    "start_node_id": "nope",
    "nodes": [
      {
        "id": "hello",
        "type": "message",
        "config": {
          "message": "Hi",
          "next_node_id": "end"
        }
      },
      {
        "id": "end",
        "type": "end",
        "config": {
          "message": "Bye"
        }
      }
    ],
    "edges": []
  }
}
```

Response **400**:
```json
{
  "detail": "Start node 'nope' not found in nodes"
}
```

*Capture:* `docs/fe-integration-captures/flow-templates/09-update-webhook-not-on-plan.json` (tenant on a plan without webhooks)

`PUT /api/v1/flows/61cc51bb-9e50-4d2e-ba73-56456217d2be`  (auth: tenant admin (dependency override))

Request body:
```json
{
  "nodes": {
    "start_node_id": "wh",
    "nodes": [
      {
        "id": "wh",
        "type": "webhook",
        "config": {
          "url": "https://example.test/hook",
          "method": "POST",
          "next_node_id": "end"
        }
      },
      {
        "id": "end",
        "type": "end",
        "config": {
          "message": "Done"
        }
      }
    ],
    "edges": []
  }
}
```

Response **402**:
```json
{
  "detail": "Webhook nodes are not available on your current plan. Please upgrade to use webhook integrations."
}
```

**UX instructions.** Show `detail` verbatim in the editor's save error. On **402** show the upgrade prompt (same handling as the create-flow 402), not a generic error. Do not match on the old `Failed to update flow:` prefix.

## 4. Activating a flow (`POST /api/v1/flows/{flow_id}/activate`)

Only one new check: action nodes are verified. Nothing else about activation changed (no structural or webhook-plan validation is run on activate; flows built from templates activate as before).

*Capture:* `docs/fe-integration-captures/flow-templates/10-activate-valid.json` (valid flow with a valid action)

`POST /api/v1/flows/55e26b27-a2af-41e9-bb1f-e3fd3c7f848a/activate`  (auth: tenant admin (dependency override))

Response **200**:
```json
{
  "name": "Flow 624c29",
  "description": "Regression flow",
  "trigger_type": "manual",
  "trigger_config": {
    "menu_label": "Flow 624c29",
    "exclude_from_router": false
  },
  "nodes": {
    "start_node_id": "act",
    "nodes": [
      {
        "id": "act",
        "type": "action_call",
        "config": {
          "next_node_id": "end",
          "action_id": "a248cb8e-9e4c-4deb-b962-806a05aba008"
        }
      },
      {
        "id": "end",
        "type": "end",
        "config": {
          "message": "Done"
        }
      }
    ],
    "edges": []
  },
  "priority": 100,
  "id": "55e26b27-a2af-41e9-bb1f-e3fd3c7f848a",
  "tenant_id": "738b933c-8f1e-49aa-8b45-e9a256ede9e6",
  "status": "active",
  "is_active": true,
  "version": 1,
  "created_by": null,
  "created_at": "2026-10-31T21:42:40",
  "updated_at": "2026-10-31T21:42:40"
}
```

*Capture:* `docs/fe-integration-captures/flow-templates/11-activate-dangling-action.json` (the action was deleted after the flow was built)

`POST /api/v1/flows/3a043e5a-c8a9-419e-8df9-043c97da093b/activate`  (auth: tenant admin (dependency override))

Response **400**:
```json
{
  "detail": "ACTION_CALL node 'act' references unknown action_id: cffd5996-e2ef-4ca8-bc01-2a7d4e905ee8"
}
```

*Capture:* `docs/fe-integration-captures/flow-templates/12-activate-action-call-without-action-id.json` (action node saved without any action_id)

`POST /api/v1/flows/816a109c-9cfe-4d3c-a43e-7d80a75bfb21/activate`  (auth: tenant admin (dependency override))

Response **400**:
```json
{
  "detail": "ACTION_CALL node 'act' must include 'action_id'."
}
```

Flows with a loose legacy structure still activate (no `next_node_id`, `from`/`to` edges), and activation does not rewrite `nodes`:

*Capture:* `docs/fe-integration-captures/flow-templates/13-activate-legacy-loose-structure.json`

`POST /api/v1/flows/0c609e4f-55ea-4f30-acb8-32d2eae76c78/activate`  (auth: tenant admin (dependency override))

Response **200**:
```json
{
  "name": "Flow d5c98f",
  "description": "Regression flow",
  "trigger_type": "manual",
  "trigger_config": {
    "menu_label": "Flow d5c98f",
    "exclude_from_router": false
  },
  "nodes": {
    "start_node_id": "hello",
    "nodes": [
      {
        "id": "hello",
        "type": "message",
        "config": {
          "message": "Hi"
        }
      },
      {
        "id": "end",
        "type": "end",
        "config": {
          "message": "Bye"
        }
      }
    ],
    "edges": [
      {
        "from": "hello",
        "to": "end"
      }
    ]
  },
  "priority": 100,
  "id": "0c609e4f-55ea-4f30-acb8-32d2eae76c78",
  "tenant_id": "738b933c-8f1e-49aa-8b45-e9a256ede9e6",
  "status": "active",
  "is_active": true,
  "version": 1,
  "created_by": null,
  "created_at": "2026-10-31T21:42:40",
  "updated_at": "2026-10-31T21:42:40"
}
```

**UX instructions.** `ActivateFlowModal` already renders `response.data.detail`; keep that. For the dangling-action message, link the user to the flow editor so they can pick an existing action (or delete the node). The message names the node id (`act`), not its label.

## 5. Single execution (`GET /api/v1/flows/{flow_id}/executions/{execution_id}`)

Auth: tenant admin, and the flow must belong to the caller's tenant. The execution must belong to **that flow** (an execution id from another flow is a 404, not a leak).

*Capture:* `docs/fe-integration-captures/flow-templates/14-execution-detail.json` (fixture execution; real runs also fill started_at / completed_at / result_data)

`GET /api/v1/flows/52508586-1afc-4001-a266-af3e66487ecf/executions/e5322ef6-fc29-46cb-ac84-b5471c102074`  (auth: tenant admin (dependency override))

Response **200**:
```json
{
  "id": "e5322ef6-fc29-46cb-ac84-b5471c102074",
  "flow_id": "52508586-1afc-4001-a266-af3e66487ecf",
  "session_id": "3c1501b8-d3f7-4dc6-8e34-ba628f062284",
  "current_node_id": "hello",
  "collected_data": {
    "name": "Ada"
  },
  "status": "running",
  "result_data": null,
  "error_message": null,
  "started_at": null,
  "completed_at": null,
  "created_at": "2026-10-31T21:42:40",
  "updated_at": "2026-10-31T21:42:40"
}
```

Errors:

*Capture:* `docs/fe-integration-captures/flow-templates/15-execution-not-in-this-flow.json`

`GET /api/v1/flows/0f866306-3105-4775-b428-1ebca606de6c/executions/e5322ef6-fc29-46cb-ac84-b5471c102074`  (auth: tenant admin (dependency override))

Response **404**:
```json
{
  "detail": "Execution not found"
}
```

*Capture:* `docs/fe-integration-captures/flow-templates/16-execution-flow-unknown.json`

`GET /api/v1/flows/2bf07d37-a18d-426a-8812-f201839d1f5c/executions/e5322ef6-fc29-46cb-ac84-b5471c102074`  (auth: tenant admin (dependency override))

Response **404**:
```json
{
  "detail": "Flow not found"
}
```

*Capture:* `docs/fe-integration-captures/flow-templates/17-execution-other-tenant.json`

`GET /api/v1/flows/52508586-1afc-4001-a266-af3e66487ecf/executions/e5322ef6-fc29-46cb-ac84-b5471c102074`  (auth: tenant admin of a DIFFERENT tenant (dependency override))

Response **403**:
```json
{
  "detail": "Access denied. You don't have permission to access this tenant."
}
```

*Capture:* `docs/fe-integration-captures/flow-templates/18-execution-no-auth.json` (no Authorization header)

`GET /api/v1/flows/52508586-1afc-4001-a266-af3e66487ecf/executions/e5322ef6-fc29-46cb-ac84-b5471c102074`  (auth: none)

Response **401**:
```json
{
  "detail": "Could not validate credentials"
}
```

### Traps

* **T5 - error bodies on these routes are `{"detail": "<string>"}`**, FastAPI's stock shape, not the `{"success": false, "error": {...}}` envelope used elsewhere. There is no `code` to switch on; match on status.
* **T6 - nullable fields.** `current_node_id`, `result_data`, `error_message`, `started_at`, `completed_at` are always present and may be `null` (capture 14 shows several `null`).
* **T7 - 403 vs 404.** A flow id that does not exist is 404 `Flow not found`; a flow that exists in another tenant is 403. This is the existing behaviour of the sibling flow routes.

## 6. State and polling

No new states. Executions use the existing `status` values (`running` in the capture); poll the execution detail at the cadence the executions list already uses (no new recommendation).

## 7. Verification table

| Behaviour | Verified |
|---|---|
| Template detail returns `template_nodes` equal to `nodes`, edges normalised (capture 01) | verified-live (in-process app, SQLite) |
| `preview` on detail equals `preview` on the list row (captures 01, 02) | verified-live |
| Unknown template 404 (03) | verified-live |
| Update rejects unknown / malformed / foreign `action_id` with 400 (04-06) | verified-live |
| Update with valid action 200 (07); structure error 400 bare message (08); webhook-not-on-plan 402 (09) | verified-live |
| Activate: valid 200, dangling action 400, missing `action_id` 400, loose legacy structure 200 (10-13) | verified-live |
| Execution detail 200 / 404 (wrong flow) / 404 (unknown flow) / 403 (other tenant) / 401 (no auth) (14-18) | verified-live |
| Real JWT login for the tenant admin | **NOT LIVE** - the auth dependency was overridden (except capture 18); the role check is the existing `get_current_tenant_admin` |
| Postgres behaviour of the action lookup | **NOT LIVE** - captured on SQLite. The lookup now binds a `UUID`, which Postgres accepts identically; a malformed id is handled before any SQL |
| A production template's real nodes in the detail panel | **NOT LIVE** - the captured template is a small fixture; same code path as production templates |
| Dashboard rendering of the new fields | **NOT LIVE** - the dashboard already reads `template_nodes` and `preview` (`app/(dashboard)/dashboard/flows/templates/[templateId]/page.tsx`); not exercised against this backend |
| Real execution after a run (`started_at`, `completed_at`, `result_data` populated) | **NOT LIVE** - the capture uses a fixture row; same `FlowExecutionResponse` the list endpoint already returns |
