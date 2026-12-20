# Site Builder: the Anthropic (Claude) model client

**What shipped:** `AnthropicClient.complete` in `app/site_builder/llm.py` now works (it used to raise `ProviderUnavailable`), Claude prices are built into `app/site_builder/cost.py`, and a throwaway comparison harness lives in `scripts/spikes/site_model_compare.py`. Branch `feature/anthropic-client`, PR [#305](https://github.com/innocent98/luranai-api/pull/305) into `develop`. **Nothing changes by default:** `SITE_BUILDER_GENERATE_PROVIDER` is still `openai`; the anthropic slot only runs when an operator sets the provider to `anthropic` and a Claude model name.

**Why:** the product owner is pivoting Site Builder to a chat-first, prompt-to-website builder (the model writes each site as HTML, CSS and light JS instead of a fixed 16-block spec) and asked for OpenAI and Claude to be compared on it. The `anthropic` slot already existed in the registry and config, so this is the client class the original docstring described, with no refactor.

**How:**

| Concern | Decision |
|---|---|
| SDK | `anthropic>=2.23,<3.0` (2.23.0 locked), imported lazily like `openai`. `max_retries=0` and the same per-call timeout as `OpenAIClient` (`SITE_BUILDER_CALL_TIMEOUT_S`, or the `timeout` passed to `get_client`). |
| Structured output | The OpenAI-shaped `response_format` is unpacked: `json_schema.schema` becomes the `input_schema` of one tool, and the tool input is returned as JSON text (`json.dumps`), so callers parse it exactly like an OpenAI reply. A `response_format` without a schema raises `ModelCallError(schema_rejected=True)` before any request. |
| Forced tool | First try is `tool_choice: {type: tool}`. **Sonnet 5.5 and Opus 5.5 answer that with HTTP 400** (`tool_choice: type "tool" and "any" are not supported for this model`); Haiku 5.5 accepts it. On that 400 (not billed) the client remembers the model in `_NO_FORCED_TOOL_CHOICE` (per process) and asks once more with `tool_choice: auto` plus a line appended to the system prompt telling the model to answer only through the tool. Found by a live call, not from docs. |
| Messages | System messages are joined into the `system` parameter; the rest go as `messages`. |
| Thinking | Never requested. `reasoning_effort` is ignored. Note: Sonnet and Opus 5.5 still spent some tokens on built-in thinking on some calls (up to ~1,000 per call); the SDK reports them as `output_tokens_details.thinking_tokens`, mapped to `Usage.reasoning_tokens` (already inside `output_tokens`, so cost is right). |
| Usage | `input_tokens` = SDK input + cache creation + cache read (conservative, like the OpenAI cached-input note in `cost.py`); `output_tokens` as reported. |
| finish reason | `max_tokens` becomes `"length"` (the generator branches on it); `tool_use`, `end_turn`, `stop_sequence` become `"stop"`. |
| Errors | Same mapping as `OpenAIClient`: 400 → `ModelCallError(status=400, schema_rejected=…)`; `APITimeoutError` → `timed_out=True, retryable=True`; other `APIError` → `retryable` when there is no status or status ≥ 429 (so connection errors, 429, 5xx, 529 retry). Messages are cut to 600 chars. |
| No key | `AnthropicClient()` raises `ProviderUnavailable` when `settings.ANTHROPIC_API_KEY` is empty, so selecting the provider without a key fails the job with the existing clear code. `get_client("anthropic", timeout=…)` now passes the timeout through, like OpenAI. |
| Pricing | `BUILT_IN_PRICING` gains `claude-haiku-5-5` 0.10/0.50, `claude-sonnet-5-5` 2/10, `claude-opus-5-5` 4/20 USD per 1M tokens in/out (supplied by the product owner; override with `SITE_BUILDER_PRICING_JSON`; re-check against the Anthropic price list). |

Rejected: setting `strict: true` on the tool (stricter schema subset than OpenAI's, a separate risk to take on its own); always using `tool_choice: auto` (loses the forced-call guarantee on models that support it); retrying inside the SDK (hidden double spend).

**What's involved:**

| File | Change |
|---|---|
| `app/site_builder/llm.py` | `AnthropicClient`, `_tool_from_response_format`, `_split_messages`, `_NO_FORCED_TOOL_CHOICE`; `get_client` timeout for anthropic; module docstring |
| `app/site_builder/cost.py` | three Claude entries in `BUILT_IN_PRICING` |
| `pyproject.toml`, `poetry.lock` | `anthropic` added (adds `docstring-parser`; no other package moved) |
| `tests/site_builder/test_anthropic_client.py` | 27 unit tests, fake SDK client, no network or key |
| `scripts/spikes/site_model_compare.py` | THROWAWAY spike (below); nothing in `app/` imports it |
| `app/site_builder/generator.py`, the SiteSpec contract, `SITE_BUILDER_*` defaults, env files | **untouched** |

**Verification:**
- `poetry run ruff check app/` and `poetry run black --check app/` clean (ruff 0.8.6, black 24.10); CI has no mypy step.
- `pytest tests/site_builder/test_anthropic_client.py tests/site_builder/test_generator.py`: all pass (27 new). Covered: forced tool and schema equality, system split, no thinking/temperature sent, tool input extraction, plain-text path, usage and price math, cache and thinking tokens, `max_tokens` → `length`, empty tool reply, safe tool name, the `auto` fallback and its memory, 400 schema vs other 400, timeout, 429/500/529 retryable, 401 not retryable, connection error, error truncation, missing key, registry build with `max_retries=0` and timeout.
- **Live:** the spike called all four models for real (20 successful generations and edits, USD 1.60 total): every Claude call parsed and validated, which also proves the forced-tool path (Haiku) and the `auto` fallback (Sonnet, Opus) end to end. Results and screenshots: `/Users/adebayovictor/Library/Application Support/Claude/side-session-notes/local_0050b9d0-c3dc-48a4-8c36-10f3f2ebfa1e/model-compare/` (`REPORT.md`, `index.html`, `LEDGER.md`).
- Full suite, e2e and scans were left to CI.

**The throwaway spike (`scripts/spikes/site_model_compare.py`):** generates free-form static sites (`{pages:[{path,title,sections:[{id,html}]}], css, js}` via a forced tool call; the model may use `<luran-form>`, `<luran-products>`, `<luran-checkout>`, `<luran-whatsapp>`, `<luran-chat>`), then one edit round per model returning a patch (`{replace, add_after, css_append}`), builds static folders with the luran-* elements stubbed as dashed boxes, screenshots at 1280 and 390 px (Playwright from `../luran-sites`), and writes `results.json`, a spend ledger, `index.html` and `REPORT.md`. It hard-stops at USD 5.50 total and at 2x a per-call estimate, and does at most one repair per call. The contract is defined only inside the script; the production spec contract is not touched. Delete it when the decision is made.

**Operate / roll back:**
- Enable: set `SITE_BUILDER_GENERATE_PROVIDER=anthropic`, `SITE_BUILDER_GENERATE_MODEL=claude-…` (and `…_EDIT_MODEL`/`…_REPAIR_MODEL` if different) and `ANTHROPIC_API_KEY`. Staging and production env files already hold the key. The current spec generator asks for the strict SiteSpec schema; not yet tried on a Claude model with that schema (see follow-ups).
- Roll back: leave the provider at `openai` (the default) and nothing here runs. To remove the code, revert the PR; the registry entry and config fields existed before it.

**Follow-ups:**
- Run the production SiteSpec schema through a Claude model before switching any real job to it; the spike used its own simpler schema.
- Sonnet and Opus 5.5 apply built-in thinking you cannot switch off the usual way (`thinking: disabled` is rejected on both; Opus's error suggests `output_config.effort` low, Sonnet's suggests `thinking: {type: between_tools}`). Worth wiring `reasoning_effort` to that if their thinking cost matters.
- `_NO_FORCED_TOOL_CHOICE` is per process; one wasted (unbilled) request per model per worker start is accepted.
- Streaming is not used; at the 150 s default timeout a 32k-token Opus generation (about 90 s seen) fits, but a much larger budget would need streaming.
- Cache-token pricing is ignored (counted at the input rate).
- Add a row for these Claude models to the platform cost view if the provider is ever enabled.
