# Remove the first-generation spec generator (2026-12-30)

**What shipped:** the brief-to-SiteSpec generator and `POST /api/v1/sites/{site_id}/generate` are deleted.
The chat builder is now the only path that calls a model to build a website. Branch
`refactor/remove-spec-generator` into `develop`. The dashboard half (the setup wizard, the only client of
the route) is [luran-dashboard#193](https://github.com/innocent98/luran-dashboard/pull/193).

## Why
The chat-first builder replaced the wizard. The route behind it stayed live: a paid model endpoint that no
screen called, and that produced sites the chat builder cannot edit.

## Proof that nothing calls it
| Client | Calls to `/sites/{id}/generate` |
|---|---|
| `luran-dashboard` (`staging`) | only the wizard, removed in luran-dashboard#193 |
| `luran-sites` (renderer) | none: it calls `/public/sites/...` only |
| widget, `luran-chat`, agent app | no `/sites` calls at all |

`/projects/{site_id}/slots/{slot}/generate` is a different, live route and is unchanged.

## Removed
- Route `POST /sites/{site_id}/generate` and `GenerateRequest`.
- `app/site_builder/`: `generator.py`, `prompt.py`, `blueprints.py`, `blueprints/*.yaml`, `benchmark.py`.
- `jobs.py`: `enqueue_generation`, `request_payload`, `run_generation` and the pickup-time permission check.
- Worker function `run_site_generation`.
- `brands.identity_texts_of_brief`.
- `scripts/run_site_benchmark.py`, `scripts/capture_site_generation.py`, the generate step of
  `scripts/capture_site_abuse_gates.py`.
- Tests of the removed code. `test_generation_api.py` is now `test_site_jobs_api.py`: it keeps the ledger
  limits, job polling, reaper and queue tests, creating jobs through `ledger.reserve_job`.

## Kept on purpose
| Kept | Why |
|---|---|
| `POST /sites` | No client calls it after luran-dashboard#193, but about 30 test files and the capture scripts set up through it, and the sites it creates work in the chat builder. |
| `GET /sites/{id}/jobs`, `/jobs/{job_id}` | Dashboard screens that are no longer routed still contain client code for them. |
| `brief.py`, `sanitize.py`, `linter.py`, the vendored SiteSpec contract | Spec sites still render, preview and publish. Brief intake now has no production caller, but the edit engine tests build their facts through it. |
| `llm.py` `TASK_GENERATE` / `TASK_REPAIR`, `SITE_BUILDER_GENERATE_*` settings | `TASK_EDIT` falls back to them. No environment change is needed. |
| `jobs.py` reaper, job locks, public messages | The chat engine (`engine/runner.py`) uses them. |

## Verification
`ruff check app/` and `black --check app/` clean. 414 tests pass locally: the test files touched, plus the
chat API, sites API, edit API, engine runner and ledger files. CI runs the full suite.
Nothing was exercised against staging.

## Operate / roll back
No migration and no config change. Merge after luran-dashboard#193, so that the deployed dashboard never
posts to a route that is gone. A `run_site_generation` job still queued at deploy time is not picked up;
the reaper fails it. Roll back by reverting the merge.

## Follow-ups
- `docs/fe-integration-guide-site-builder-generation.md` still describes the removed route, and capture
  `01-generate-brand-refused` in the abuse-gates guide is from it. Not edited here (the guides were being
  rewritten in parallel).
- A site made by the old generator (a spec with no bundle) cannot be edited in the chat builder: it
  answers `edit_not_applicable`. This was already so before this change.
- The chat engine does not re-check the plan or the kill switch when it picks up a queued job (the removed
  worker did).
- Delete `POST /sites`, brief intake, the linter and the unrouted dashboard screens together with SiteSpec.
