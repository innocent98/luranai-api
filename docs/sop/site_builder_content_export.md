# SOP: Site Builder owner content export (B5, export slice)

**What shipped.** `GET /api/v1/sites/{id}/export?format=zip|json`: the owner's own text, offerings and photo list as one JSON document or a ZIP of readable files. PR: with the collections PR (`feature/site-builder-collections`), separate commit. No migration.

## Why
Decided with the product owner: owners must be able to take their content out (trust, NDPA portability, a retention argument for the paid plan) without us building a rendered-site export (Release 2).

## How
| Decision | Why |
|---|---|
| Content only: site text and structure (the draft spec), offerings, photo addresses. **No** rendered copy, **no** form entries (own per-form export), photos **listed not bundled** | scope agreed; bundling images means fetching up to hundreds of files inside a request |
| Available while the plan lets the owner publish, and during the 14-day lapse grace; `403 export_unavailable` after (`lapse.view(...).offline`) | agreed rule. A lapsed tenant whose grace clock has not started yet (a site never published, or the sweep has not run) counts as inside the grace period |
| Not behind `SITE_BUILDER_ENABLED`; tenant admin only; ops rate limit (120/min per user) | people must always be able to take their data out; the content can hold contact details |
| `texts` is a heuristic walk of the spec: every string that is not a URL, not under `theme`, and not a structural key (`type`, `id`, `href`, ...) | a generic walk keeps working when blocks are added; trade-off: a new structural key could show up as text until added to `_STRUCTURE` |
| Offerings read directly (non-archived, up to 1000), not through `bound`, so the export does not depend on the "catalogue on" switch | the owner's catalogue is theirs even if it is not shown on the site |

## What's involved
`app/site_builder/content_export.py` (build, ZIP, availability), `app/api/v1/endpoints/site_export.py` (route, mounted at `/sites`), `tests/site_builder/test_content_export.py` (8), FE guide `docs/fe-integration-guide-site-builder-content-export.md`, captures `docs/fe-integration-captures/site-builder-content-export/` (5 live, lapse seeded), `scripts/capture_site_collections.py` (produces both capture sets).

## Verification
8 tests (ZIP contents, JSON equals ZIP, empty site, tenant isolation, roles, grace boundary and recovery, kill switch off); 5 live captures; lint clean.

## Operate / roll back
No config, no migration, nothing stored: remove the router include to switch it off.

## Follow-ups
Bundle the photo files into the ZIP (background job + download link); a rendered/static export (Release 2); include a list of form definitions in `content.json`.
