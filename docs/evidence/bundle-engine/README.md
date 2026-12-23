# Bundle engine: real-model run (2026-12-21)

Produced by `scripts/spikes/engine_real_run.py` (the real job body `runner.run_generate` / `run_edit`, real Anthropic clients, scratch Postgres) and `scripts/spikes/engine_qa.ts` (luran-sites QA worker over each saved bundle).

- `round1/`: first pass. The portfolio build first failed (a `01 Weddings` list label read as a statistic); the hostile prompt failed after one repair because the provider's `refusal` stop was not understood. Both fixed after this round; the portfolio job in `round1` is the re-run after the fix (the first failure, `invalid_output` after one repair, cost USD 0.112 and is only in the SOP).
- `round2/`: after the guide learned the QA findings and the refusal fix. This is the reference round.
- Per job folder: `request.json` (what the job was given), `result.json` (status, seconds, USD, credits, per-call tokens and cost, repair count, scan and grounding counts, customer message), `events.json` (the progress events a client would see), `bundle.json` (the saved site) and `qa.json` (QA findings).
- `spend.json` per round: ledger per job. Round 1 USD 0.777, round 2 USD 0.472 (the script adds the earlier round's spend to its stop line). Ledger USD 1.25, plus USD 0.11 for the first failed portfolio run that the re-run overwrote: **USD 1.36 total** of the 3.00 cap, plus `round3/` (one store build with the final guide, USD 0.12).
- No keys or env values are recorded anywhere here.
