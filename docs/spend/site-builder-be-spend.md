# Site Builder backend: paid model spend (reconstructed 2026-12-18)

**Total attributable to the Site Builder backend and its spike: about $0.80 (estimated), of which about $0.63 is the earlier spike model-comparison runs and about $0.17 is production-code runs.** This is an estimate from token counts and a price table, not an invoice. The OpenAI usage dashboard is the authority; if it shows more than this, the difference is not from the runs listed here (see "What this does not explain").

**Models actually called: `gpt-6-luna` and `gpt-4.1-mini` only.** The metrics contain no `gpt-5.5`, no `gpt-4o-mini`, no other model. `gpt-4o-mini` and `gpt-4.1-mini` are in the price table (`app/site_builder/cost.py`) but `gpt-4o-mini` was never called by this work.

**Price assumptions (per 1M tokens, input / output; reasoning tokens billed as output):** `gpt-6-luna` $0.10 / $0.50 (from the comment in `app/core/config.py`, not verified against an invoice); `gpt-4.1-mini` $0.40 / $1.60 (OpenAI list price as I remember it, **assumed**, not verified). Cost per call in every metrics file is computed with these.

## 1. Spike comparison runs (luran-sites `docs/spike/b-runs/*/*.metrics.json`, measured tokens, USD from the table above)
| Run dir | Model, effort | Generations | API calls | Input tok | Output tok | Est. USD |
|---|---|---|---|---|---|---|
| luna-json | gpt-6-luna, low | 12 | 12 | 96,099 | 50,496 | 0.0349 |
| luna-strict | gpt-6-luna, low | 15 | 15 | 174,035 | 64,989 | 0.0499 |
| luna-strict-v2 | gpt-6-luna, low | 15 | 16 | 187,535 | 83,557 | 0.0605 |
| luna-strict-v3 | gpt-6-luna, low | 15 | 16 | 187,767 | 82,122 | 0.0598 |
| luna-strict-v4 | gpt-6-luna, low | 15 | 15 | 176,711 | 62,366 | 0.0489 |
| luna-strict-seednote | gpt-6-luna, low | 3 | 3 | 35,084 | 14,023 | 0.0105 |
| **luna-strict-medium** | **gpt-6-luna, medium** | 3 | 3 | 36,936 | 22,051 | 0.0147 |
| mini-json | gpt-4.1-mini | 3 | 7 | 85,936 | 35,070 | 0.0905 |
| mini-json-v2 | gpt-4.1-mini | 3 | 6 | 68,200 | 30,735 | 0.0765 |
| mini-strict | gpt-4.1-mini | 6 | 6 | 70,688 | 16,962 | 0.0554 |
| mini-strict-lintrepair | gpt-4.1-mini | 3 | 7 | 90,726 | 13,160 | 0.0573 |
| mini-strict-lintrepair-v2 | gpt-4.1-mini | 3 | 9 | 120,483 | 16,730 | 0.0750 |
| **Subtotal gpt-6-luna** | low + medium | 78 | 80 | 894,167 | 379,604 | **0.279** |
| **Subtotal gpt-4.1-mini** | | 18 | 35 | 436,033 | 112,657 | **0.355** |

The medium-effort runs are 3 generations, 3 calls, $0.0147 in all. Caveat: a call that failed before returning (network error, timeout) has no metrics row and is **not counted**; I cannot reconstruct those.

## 2. Production-code runs (this repo, real `gpt-6-luna`)
| Run | Calls | Input tok | Output tok | Est. USD | Basis |
|---|---|---|---|---|---|
| B2 frozen 20-brief benchmark (`docs/site-builder/benchmark-runs/2026-12-18-gpt-6-luna-b2`) | 20 | 237,333 | 70,144 | 0.0588 | measured, in the run's `summary.json` |
| B3 edit evaluation, 21 requests (`docs/site-builder/edit-evals/2026-12-18-gpt-6-luna-b3`) | 21 | not recorded | not recorded | 0.0190 | measured USD, in `results.json` |
| B3 live captures (the capture script was run 5 times while fixing capture bugs; ledger of the last full state) | 29 jobs | 320,859 | 4,710 | 0.0324 | measured from the scratch ledger (`site_generation_jobs`); real model calls only |
| B2 live captures (generation guide; several runs, a failure run with a non-existent model that cost nothing) | about 6 to 12 generations | | | **about 0.02 to 0.04** | **estimated** ($0.0029 a site x 6 to 12); the scratch ledger was reset between runs, only 2 generations ($0.0066) survive to measure |
| Sanity calls (a few single calls to confirm strict-schema acceptance, JSON mode, timeouts) | under 15 | | | **under 0.05** | **estimated**, not recorded |
| **Subtotal** | | | | **about 0.17** | |

## 3. What this does not explain
Adebayo's dashboard figure for today ($5.51) is **far above** the roughly $0.80 above. Nothing in the Site Builder backend's runs can account for the gap, and no `gpt-5.5` call is in any of them. The likely sources are other sessions or tools using the same `OPENAI_API_KEY` (the key is in the shared repo `.env`): the renderer stream, evals, the chat product, or embeddings. Check the dashboard's per-model and per-key breakdown, and `OPENAI_LLM_MODEL` / `*_MODEL` env values in other worktrees.

## 4. Guardrails from here
* No paid run beyond a handful of sanity calls until the lead approves a budget; the frozen 20-brief benchmark only after an approved budget; any single run above $0.50 needs approval first. The benchmark costs about $0.06 and the edit evaluation about $0.02 at `gpt-6-luna` rates.
