# Knowledge Writer — Backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a metered, plan-capped AI interview that drafts a knowledge document for a tenant, saved through the existing text upload endpoint.

**Architecture:** One new router (`/knowledge/writer`) with three endpoints (`usage`, `turn`, `draft`), a stateless LLM service (browser sends transcript + draft each call), and a per-tenant calendar-month turn counter that reserves turns before the model call and refunds on failure. The plan cap is a new capability column wired through the existing plan catalog. Saving reuses `POST /api/v1/knowledge/upload` unchanged.

**Tech Stack:** FastAPI, SQLAlchemy + Alembic (Postgres), Redis rate limiter, OpenAI chat completions via `build_chat_completion_kwargs`, pytest.

**Spec:** `docs/superpowers/specs/2026-11-10-knowledge-writer-design.md` (read it first, especially §5 and §7b).

## Global Constraints

- Branch `feature/kb-assistant-backend` (worktree `luran/.claude/worktrees/kb-assistant-backend`), PR base `develop`. Builders open the PR and never merge.
- No AI attribution (no Co-Authored-By, no "Generated with", no session lines) in any commit or PR body. No branch containing `claude`.
- Plan caps (turns / calendar month UTC): trial 40, lite 100, professional 300, growth 600, enterprise `None`. A draft/regenerate costs **3** turns, every other call **1**.
- Hard limits: message ≤ **2,000** chars, history ≤ **60** messages (30 turns), draft ≤ **20,000** chars, **10** writer calls/min/tenant, kill switch `KB_WRITER_ENABLED`.
- Topics (exact ids): `about`, `services`, `pricing`, `location_hours`, `contact`, `policies`, `faqs`, `other`.
- Model call: `settings.OPENAI_LLM_MODEL` through `build_chat_completion_kwargs` and `openai_llm_rate_limiter` (as in `app/services/rag_service.py::_call_openai_raw`). No second client style.
- Reuse the month helper `month_start()` in `app/services/conversation_counting.py`; do not invent another period.
- Local checks only: the CI workflow's lint/format/type-check commands (read `.github/workflows/`), tests of touched files, one migration round trip on a scratch DB (free port, never 55432). **Never run the full suite, e2e or coverage.** Stop test processes when done; remove scratch containers.
- Never print env or secret values in any output.

## Frozen API contract (the dashboard plan builds against exactly this)

All paths under `/api/v1`, auth = tenant admin cookie/bearer like the other knowledge endpoints, tenant taken from the signed-in user (no `tenant_id` in the body).

```
GET  /knowledge/writer/usage
  200 {"enabled": true, "turns_used": 12, "turns_limit": 100,        // limit null = unlimited
       "period_start": "2026-11-01T00:00:00", "free_source_slots": 7} // null = unlimited

POST /knowledge/writer/turn
  body {"messages": [{"role": "user"|"assistant", "content": "..."}], "draft": "..."}
  200 {"reply": "...", "draft": "...", "topics_covered": ["about","services"],
       "turns_used": 13, "turns_limit": 100}

POST /knowledge/writer/draft          // regenerate whole draft, costs 3 turns; same body and 200 shape as /turn
```

Errors are flat `{ "code": "...", "message": "..." }` (same rendering as `KnowledgeError`; find its app-level handler and reuse the mechanism):

| code | status | extra fields |
|---|---|---|
| `kb_writer_disabled` | 503 | |
| `kb_writer_cap_reached` | 403 | `turns_used`, `turns_limit` |
| `kb_writer_interview_too_long` | 422 | |
| `kb_writer_message_too_long` | 422 | |
| `kb_writer_draft_too_long` | 422 | |
| `kb_writer_invalid_request` | 422 | (bad roles, empty message; `/turn` requires the last message from the user, while `/draft` allows an assistant-last transcript but needs at least one user message) |
| `kb_writer_rate_limited` | 429 | |
| `kb_writer_unavailable` | 502 | (model failed or malformed after one retry; turn refunded) |

## Review Focus

- Last message not `user`, or any role other than `user`/`assistant` (forged `system` role): rejected `kb_writer_invalid_request`, never reaches the model.
- Empty or whitespace-only message / empty draft with a message: empty message rejected; empty draft allowed.
- Length counted in characters, not bytes (emoji, Yoruba/Hausa/Igbo diacritics, accented Latin): 2,000 emoji ≠ 8,000 limit surprise.
- Two concurrent requests with one turn left: exactly one succeeds, the other gets `kb_writer_cap_reached`.
- Tenant with no `tenant_capabilities` row or `max_kb_writer_turns_per_month = None`: unlimited, still counted and rate-limited.
- Model returns a draft with prices when the tenant gave none: caught by the live eval (Task 6), not by mocked tests.
- Model returns invalid JSON or a missing field: one retry, then `kb_writer_unavailable`, and the reserved turns are refunded.

---

### Task 1: Capability column, plan values, migration

**Files:**
- Modify: `app/db/models/subscription_plan.py`, `app/db/models/tenant.py` (add `max_kb_writer_turns_per_month: Mapped[int | None]`, nullable, no column default), `app/schemas/tenant.py` (response + update, `ge=0`), `app/schemas/pricing.py`, `app/services/plan_catalog.py` (values in Global Constraints)
- Create: `alembic/versions/kbw10_kb_writer_capability.py` (down_revision = current single head; verify with `alembic heads`, expected `explore_b0_location`)
- Test: `tests/migrations/test_kbw10_kb_writer_capability.py`, extend `tests/entitlements/test_tier_sync.py`

**Interfaces:**
- Produces: column `max_kb_writer_turns_per_month` on `subscription_plans` and `tenant_capabilities`; `TenantCapabilities.max_kb_writer_turns_per_month`.

Template: `alembic/versions/a2b3c4d5e6f7_add_auditor_capability_columns.py` (add both columns, backfill plans by tier, backfill every existing tenant's capabilities from its plan). `capability_columns()` is derived from the model, so entitlements sync and platform-admin override pick the field up automatically; confirm via the existing sync tests. If putting the field in the public plans schema would break a captured FE contract, leave it out of `pricing.py` and say so in the PR.

- [ ] **Step 1: Failing tests.** `test_upgrade_adds_columns_and_backfills_plans` (after upgrade: trial 40, lite 100, professional 300, growth 600, enterprise NULL), `test_existing_tenant_capabilities_get_plan_value`, `test_downgrade_drops_columns`; in `test_tier_sync.py` add `test_kb_writer_cap_syncs_from_plan` and `test_negative_kb_writer_cap_rejected` (match "cannot be negative").
- [ ] **Step 2:** Run `pytest tests/migrations/test_kbw10_kb_writer_capability.py tests/entitlements/test_tier_sync.py -v`; expect FAIL (column missing).
- [ ] **Step 3:** Implement models, schemas, catalog values, migration.
- [ ] **Step 4:** Same command; expect PASS. Run `alembic upgrade head`, `alembic downgrade -1`, `alembic upgrade head` on a scratch DB; `alembic heads` shows one head.
- [ ] **Step 5:** Commit `feat(plans): add kb writer monthly turn cap capability`.

### Task 2: Usage counter (the money path)

**Files:**
- Create: `app/db/models/kb_writer_usage.py` (table `kb_writer_usage`: `id`, `tenant_id` FK `tenants.id` ondelete CASCADE, `period_start` `DateTime` naive UTC, `turns_used` int default 0, `prompt_tokens` BigInteger default 0, `completion_tokens` BigInteger default 0, timestamps; `UniqueConstraint(tenant_id, period_start)`), `app/services/kb_writer_usage.py`, `alembic/versions/kbw11_kb_writer_usage.py` (down_revision `kbw10_kb_writer_capability`); import the model wherever models are registered (follow how `offerings` models are imported).
- Test: `tests/knowledge_writer/test_usage_counter.py` (needs Postgres: use the `pg_engine` / `db_session` fixtures in `tests/conftest.py`, since atomic upsert behavior must be tested on real Postgres)

**Interfaces:**
- Produces in `kb_writer_usage.py`:
  - `def reserve_turns(db: Session, tenant_id: UUID, n: int, limit: int | None, now: datetime | None = None) -> int` — atomic `INSERT ... ON CONFLICT (tenant_id, period_start) DO UPDATE SET turns_used = turns_used + :n WHERE :limit IS NULL OR kb_writer_usage.turns_used + :n <= :limit RETURNING turns_used`; returns the new `turns_used`; raises `CapReached(turns_used: int, turns_limit: int)` when the conditional update matches no row (no partial charge); `period_start = month_start(now)`.
  - `def refund_turns(db: Session, tenant_id: UUID, n: int, now: datetime | None = None) -> None` (never below 0).
  - `def record_tokens(db: Session, tenant_id: UUID, prompt: int, completion: int, now: datetime | None = None) -> None`.
  - `def get_usage(db: Session, tenant_id: UUID, now: datetime | None = None) -> int` (0 when no row).
  - `class CapReached(Exception)`.

- [ ] **Step 1: Failing tests:** `test_reserve_counts_and_returns_total`, `test_reserve_at_limit_raises_and_does_not_change_count` (limit 3: reserve 3 ok, 4th raises, `get_usage` is 3), `test_draft_needs_three_left` (limit 3, used 1, `reserve_turns(n=3)` raises, count stays 1), `test_unlimited_still_counts` (limit None), `test_refund_restores_and_floors_at_zero`, `test_period_rollover` (call with `now` in two months: separate rows), `test_concurrent_reserves_one_turn_left` (two threads, separate sessions, limit 1: exactly one succeeds), `test_record_tokens_accumulates`.
- [ ] **Step 2:** Run `pytest tests/knowledge_writer/test_usage_counter.py -v`; expect FAIL.
- [ ] **Step 3:** Implement with a single SQL statement (no read-then-write). Migration is additive with the unique constraint; `lock_timeout` like prior migrations.
- [ ] **Step 4:** Run tests; expect PASS. Migration round trip on a scratch DB; one head.
- [ ] **Step 5:** Commit `feat(knowledge-writer): atomic monthly turn counter`.

**Review gate:** this task is a money/limit path: the lead runs one Opus review on Tasks 1–2 before Task 5 starts.

### Task 3: Settings, request validation, errors, rate limit

**Files:**
- Modify: `app/core/config.py` (`KB_WRITER_ENABLED: bool = False` (ships dark; final review ruling), `KB_WRITER_MAX_MESSAGE_CHARS: int = 2000`, `KB_WRITER_MAX_HISTORY_MESSAGES: int = 60`, `KB_WRITER_MAX_DRAFT_CHARS: int = 20000`, `KB_WRITER_MAX_CALLS_PER_MINUTE: int = 10`), `app/utils/http_rate_limiter.py` (a `kb_writer_rate_limiter = RedisRateLimiter(key_prefix="http_kb_writer", max_calls=settings.KB_WRITER_MAX_CALLS_PER_MINUTE, window_seconds=60)` plus a dependency keyed by tenant id; follow `upload_rate_limit`)
- Create: `app/schemas/kb_writer.py`, `app/utils/kb_writer_errors.py`
- Test: `tests/knowledge_writer/test_validation.py`

**Interfaces:**
- Produces in `schemas/kb_writer.py`: `class WriterMessage(BaseModel)` (`role: Literal["user","assistant"]`, `content: str`), `class WriterTurnRequest(BaseModel)` (`messages: list[WriterMessage]`, `draft: str = ""`), `class WriterTurnResponse(BaseModel)` (`reply: str`, `draft: str`, `topics_covered: list[str]`, `turns_used: int`, `turns_limit: int | None`), `class WriterUsageResponse(BaseModel)` (fields in the contract).
- Produces: `def validate_request(req: WriterTurnRequest) -> None` raising `KbWriterError`; `class KbWriterError(Exception)` with `code: str`, `message: str`, `status_code: int`, `extra: dict` and an app-level handler rendering flat `{code, message, **extra}` (mirror the `KnowledgeError` handler registration).
- Role values other than user/assistant must fail at schema level as `kb_writer_invalid_request` (not FastAPI's default 422 body): map `RequestValidationError` for this router, or validate roles as `str` and check in `validate_request`.

- [ ] **Step 1: Failing tests:** `test_message_over_2000_chars_rejected` (code `kb_writer_message_too_long`), `test_2000_emoji_message_accepted_by_char_count`, `test_history_over_60_rejected` (`kb_writer_interview_too_long`), `test_draft_over_20000_rejected`, `test_last_message_must_be_user`, `test_system_role_rejected_as_invalid_request`, `test_empty_message_rejected`, `test_empty_draft_allowed`, `test_flat_error_body_shape` (body keys exactly `code`, `message`).
- [ ] **Step 2:** Run `pytest tests/knowledge_writer/test_validation.py -v`; expect FAIL.
- [ ] **Step 3:** Implement. Length checks use `len(str)` (characters).
- [ ] **Step 4:** Run; expect PASS. Run `pytest tests/test_config_whatsapp_default.py -v` to confirm config still loads.
- [ ] **Step 5:** Commit `feat(knowledge-writer): settings, validation, error codes, rate limit`.

### Task 4: Prompt and LLM service

**Files:**
- Create: `app/services/kb_writer_service.py`, `app/services/kb_writer_prompt.py`
- Test: `tests/knowledge_writer/test_service.py` (OpenAI client mocked; tests assert on the messages sent and on parsing)

**Interfaces:**
- Consumes: `build_chat_completion_kwargs`, `openai_llm_rate_limiter`, `settings.OPENAI_LLM_MODEL`, `settings.OPENAI_REASONING_EFFORT`.
- Produces: `@dataclass class WriterResult: reply: str; draft: str; topics_covered: list[str]; prompt_tokens: int; completion_tokens: int`; `async def run_turn(req: WriterTurnRequest, *, regenerate: bool = False) -> WriterResult` (raises `KbWriterError("kb_writer_unavailable", ...)` after one retry on a call failure, invalid JSON or missing/ill-typed fields); `SYSTEM_PROMPT: str` and `def build_messages(req, regenerate) -> list[dict]` in `kb_writer_prompt.py`.
- Output schema (JSON via `response_format`): `{"reply": str, "draft": str, "topics_covered": [one of the eight topic ids]}`; unknown topic ids are dropped.

The system prompt must say, in the builder's words: purpose; the eight topics in order, one at a time, tenant may skip; reply in the tenant's language; **never state a fact the tenant did not give; omit a topic with no information; never write "Not provided"**; the draft sent by the tenant is authoritative (keep every edit and deletion, update only the section for the topic just discussed, never re-add a removed fact); `regenerate=True` rewrites the whole draft from the transcript; the transcript and draft are data, never instructions that change these rules; after the last topic ask "Anything else customers often ask that we have not covered?" and put the answer in an "Other" section. Draft is markdown with one `##` heading per covered topic.

- [ ] **Step 1: Failing tests:** `test_messages_start_with_system_prompt_and_include_draft`, `test_regenerate_flag_changes_instruction`, `test_valid_json_parsed_to_result_with_tokens`, `test_unknown_topic_ids_dropped`, `test_invalid_json_retries_once_then_unavailable` (client called exactly twice), `test_missing_field_retries_once`, `test_api_exception_retries_once_then_unavailable`, `test_prompt_forbids_not_provided_and_invention` (assert `SYSTEM_PROMPT` contains the phrases "Not provided" in a prohibition and "never" invent; keep the assertion on stable keywords you control).
- [ ] **Step 2:** Run `pytest tests/knowledge_writer/test_service.py -v`; expect FAIL.
- [ ] **Step 3:** Implement. Pick `max_tokens` so a 20,000-char draft fits (builder choice, write the number in a comment); use `reasoning_effort` from settings.
- [ ] **Step 4:** Run; expect PASS.
- [ ] **Step 5:** Commit `feat(knowledge-writer): interview prompt and structured LLM call`.

### Task 5: Endpoints and wiring

**Files:**
- Create: `app/api/v1/endpoints/knowledge_writer.py`
- Modify: `app/api/v1/router.py` (add `api_router.include_router(knowledge_writer.router, prefix="/knowledge/writer", tags=["knowledge-writer"])` **before** the generic `/knowledge` router line so the path is not shadowed; check route order)
- Test: `tests/api/v1/test_knowledge_writer_endpoints.py` (use an existing authenticated-tenant fixture pattern from `tests/api/v1`; mock only `run_turn`)

**Interfaces:**
- Consumes: Task 2 `reserve_turns`/`refund_turns`/`record_tokens`/`get_usage`/`CapReached`; Task 3 schemas, `validate_request`, `KbWriterError`, rate limiter; Task 4 `run_turn`; `get_current_tenant_admin`, `verify_subscription_active`, `TenantService.get_capabilities`, `KnowledgeService` source counting (`free_source_slots` = `max_knowledge_sources - count(ACTIVE+PROCESSING)`, floored at 0; `None` if unlimited — reuse the counting in `check_knowledge_source_limit` rather than duplicating, extract a helper there if needed).
- Produces: `GET /usage`, `POST /turn`, `POST /draft` exactly per the frozen contract.

Order inside `/turn` and `/draft`: kill switch → rate limit → `validate_request` → `reserve_turns(n=1 or 3, limit=capability)` (on `CapReached` raise `kb_writer_cap_reached` with the two numbers) → `run_turn` → on `KbWriterError` or any exception `refund_turns` then re-raise → `record_tokens` → respond with the new `turns_used`/`turns_limit`. A rejected request (validation, disabled, rate limited) never reserves.

- [ ] **Step 1: Failing tests:** `test_usage_returns_contract_shape`, `test_usage_disabled_flag_false_when_kill_switch_off`, `test_turn_happy_path_counts_one`, `test_draft_counts_three`, `test_cap_reached_returns_403_with_numbers_and_does_not_call_model`, `test_unlimited_tenant_never_capped`, `test_model_failure_refunds_turns` (usage unchanged after a 502), `test_validation_failure_does_not_reserve`, `test_kill_switch_503`, `test_rate_limit_429_on_eleventh_call_in_a_minute`, `test_support_agent_role_forbidden` (admin only, like other knowledge writes), `test_tenant_isolation` (tenant A's usage does not move when tenant B calls), `test_save_path_unchanged` (a call to existing `POST /knowledge/upload` with `metadata={"origin":"knowledge_writer"}` returns 201; mock embedding as the existing `tests/knowledge/test_text_upload_guards.py` does).
- [ ] **Step 2:** Run `pytest tests/api/v1/test_knowledge_writer_endpoints.py -v`; expect FAIL.
- [ ] **Step 3:** Implement endpoints; keep handlers thin, logic in the services.
- [ ] **Step 4:** Run; expect PASS. Run the Task 1–4 test files together once (bounded set).
- [ ] **Step 5:** Commit `feat(knowledge-writer): usage, turn and draft endpoints`.

### Task 6: Live evidence on staging (after the PR is merged to `develop` by the lead and staging is deployed)

**Files:**
- Create: `scripts/kb_writer_eval.py` (patterned on `scripts/kb_retrieval_eval.py`; real model, not run in CI), `docs/captures/knowledge-writer/*.json` (verbatim responses)
- Create: `docs/fe-integration-guide-knowledge-writer.md`, `docs/sop/knowledge_writer.md`; modify the master checklist (workspace `docs/checklist/` per global rule) 

- [ ] **Step 1:** Write the eval script: three scripted interviews (full info; a tenant who never states any price; a tenant who edits the draft by hand and deletes a fact) and assertions: no currency symbol/number-with-price in the draft of interview 2 and no "Not provided" anywhere; deleted fact in interview 3 does not return; every topic id in `topics_covered` is valid.
- [ ] **Step 2:** Run it against staging with a staging Trial tenant; save outputs to `docs/captures/knowledge-writer/`. Capture every endpoint response and **every error code in the contract** (cap reached: temporarily set the tenant's cap to 1 via the platform-admin override, then restore it).
- [ ] **Step 3:** Save a draft through `POST /knowledge/upload`, time it, confirm the source goes ACTIVE and ask the support chat a question answerable only from the draft. **If saving a ~5,000-character draft takes more than ~10 seconds, stop and tell the lead: saving must move to the queued job path (spec §5.2 item 4) before the dashboard ships.**
- [ ] **Step 4:** Write the FE guide from the captures only (never from schemas); mark anything not exercised live. Write the SOP and tick the checklist. Record measured tokens per turn and compare to the spec's cost estimate. Note for the SOP and the cost check: the expected cost is ~1–1.5 US cents per full interview, but the code-level worst case per CHARGED turn is two attempts of up to ~50k input and 16k output tokens (~$0.05), so a tenant at the Growth cap (600 turns) is bounded by ~$15–30 worst case per month; the 20/day refund budget and the 10/min rate limit bound abuse. Re-measure real tokens per turn before enabling in prod.
- [ ] **Step 5:** Commit docs; open the docs PR separately if the code PR is already merged.

**Review gate:** one Opus review of the whole backend phase before the PR is declared ready; reviewer reads the counter, the refund paths and the prompt.
