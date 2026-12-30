# Site builder: the publish-time quality check is optional (2026-12-30)

## What shipped
Production can run the site builder with `SITE_QA_GATE=off`. Before this, the API refused to start.

## Why
The gate needs its own server (a browser that renders strangers' pages must not share the API host), and there is no budget for one. Owner decision: launch without it, keep the code.

## How
One startup rule in `app/core/config.py` (`_site_builder_qa_gate_settings`), outside dev and test with the builder on:

| `SITE_QA_GATE` | Behaviour |
|---|---|
| exactly `off` | starts, logs a warning, no URL or token needed; publish runs no QA check |
| anything else (including a typo) | gate is on: needs an https `SITE_QA_URL` and a 32+ character `SITE_QA_TOKEN`, or the API refuses to start |

The publish path (`app/site_builder/qa.py`) is unchanged. Rejected: deleting the gate (it may be turned on later), and a second "I accept the risk" setting (one more thing to get wrong).

## What still protects a published site
The bundle safety scan on every write and the renderer's content security policy. Neither depends on the gate.

## What is lost
No automatic layout, broken-link, image, contrast or mobile check before publishing. The chat shows the quality slot as `not_run`. The owner previews at phone and desktop sizes before publishing.

## Verification
`tests/site_builder/test_abuse_gates_review.py` and `test_qa_client.py`: the startup cases (32 selected tests) pass locally; the rest run in CI. Not exercised on a running production stack.

## Turn it on later, or roll back
Follow `docs/runbook/qa-service.md`, then set `SITE_QA_GATE=enforce`, `SITE_QA_URL` and `SITE_QA_TOKEN`. To restore the old refusal, revert this change.
