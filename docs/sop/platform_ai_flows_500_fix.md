# SOP: Platform AI/Flow comparison 500 fix, 2026-11-15

## What shipped
`GET /api/v1/platform/analytics/ai-flows` no longer returns 500. PR: see branch `fix/platform-ai-flows-500` -> `develop`.

## Why
Every call failed with `NotImplementedError: Operator 'getitem' is not supported on this expression`, with or without data. Root cause: `Message.meta` is an `EncryptedJSON` column (a `TypeDecorator` over `Text`; the value is Fernet ciphertext). `get_ai_flow_comparison_metrics` built its AI-vs-Flow split in SQL as `Message.meta["flow_triggered"]`, which a Text-backed column cannot do (and even a JSON-capable column could not be filtered, because the database only holds ciphertext). The Platform Overview page swallowed the error and showed 0 / 0.0% on the AI and Flow cards under an "ALL SYSTEMS OPERATIONAL" header.

The endpoint also returned `f"...: {str(e)}"` in the 500 body, leaking internal exception text.

## How
- `app/services/platform_analytics_service.py` (`get_ai_flow_comparison_metrics`): the flow flag is now read in Python. One query loads the window's assistant replies (`session_id, created_at, meta, tenant`), and a single pass derives AI vs flow interaction counts, the daily trend, the per-tenant mix and the non-flow metadata rows for the RAG-quality block. A reply is a flow reply when `meta["flow_triggered"]` is `True` (or the string `"true"`, as the old expression accepted).
- Escalations and resolution use sets of session ids: flow sessions = distinct `FlowExecution.session_id` in the window; AI sessions = sessions with a non-flow reply minus flow sessions; tickets are fetched as `session_id` values and counted by membership; resolved AI sessions use `IN` queries in chunks of 1000. Metric definitions are unchanged.
- `app/api/v1/endpoints/platform/analytics.py` (`/ai-flows` only): logs the exception server-side and returns the fixed detail `Failed to fetch AI/Flow comparison metrics`. Other endpoints in that file still echo `str(e)`; deliberately not touched here.
- Rejected: wrapping in try/except (hides the failure), a plain `flow_triggered` column (needs a migration and backfill for Monday), `JSONB` cast (ciphertext, cannot work).

Same bug elsewhere: none. `Message.meta` / `ConversationSession.meta` appear in SQL expressions nowhere else in `app/`.

## Verification
`tests/api/v1/test_platform_ai_flows_analytics.py` (7 tests, real Postgres, new file only):
- Before the fix: empty-DB service call raised the exact `getitem` error; the 500 body contained the exception text.
- After: empty case returns zeros and 200; seeded case (2 tenants, AI-only / flow-only / mixed sessions, a 60-day-old message) gives AI 5 / Flow 3 interactions, flow completion 50.0 and failure 50.0, AI resolution 66.67, escalations 1 / 1, tenant mix B 60.0% flow, RAG hit 50.0 and uncertainty 25.0; auth required; failure body is generic.
- `ruff check app/` and `black --check app/` clean. CI runs the full suite.

## Operate / roll back
No migration, no config. Revert the PR to roll back. Cost note: the endpoint loads and decrypts `meta` for every assistant reply in the window (up to 365 days), once. The old AI-quality block already did this for AI replies. If volume makes it slow, the fix is a plain indexed `is_flow` column on `messages`.

## Follow-ups
- Dashboard: the Platform Overview swallows errors from this endpoint and shows zeros; it should show an error state.
- Other endpoints in `platform/analytics.py` still leak `str(e)` in 500 details.
