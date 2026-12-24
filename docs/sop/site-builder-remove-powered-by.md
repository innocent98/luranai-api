# Site Builder: the "Powered by Luran" mark is removed (2026-12-24)

**What shipped.** No published or previewed site shows a "Powered by Luran" mark any more, chat-built (bundle) sites and the older wizard/SiteSpec sites alike. Backend PR on `fix/remove-powered-by` (into `develop`), renderer PR luran-sites `fix/remove-powered-by` (into `main`).

## Why

The mark was meant to be dropped on higher plans, but no plan ever dropped it (`plan.poweredByRequired` was always `true`). Publishing already needs a paid plan, so the mark had no free-tier purpose and only made sites look less finished next to Lovable.

## How

| Decision | Reason |
|---|---|
| The renderer stops drawing the mark; the API still sends `plan.poweredByRequired`, now always `false` | The key is `required` in the vendored `public-api-by-host` schema (backend and luran-sites copies). Keeping it avoids a contract change and an ordering problem between the two deploys |
| `spec.footer.showPoweredBy` stays in the SiteSpec contract and is ignored | It is in `site-spec.schema.json` and in about 150 contract fixtures; dropping it would be a contract bump for no user gain |
| The wizard footer link, `withPlan`, the bundle badge and the `.ftr__luran` CSS are deleted, not hidden | No dead UI. A flag only the renderer ignores is the off switch |
| The edit-chat prompt no longer lists `showPoweredBy` as a footer key | The assistant would otherwise offer a toggle that does nothing |
| Rejected: a per-plan switch | Nothing needs it; re-adding the mark later is a small change in the same places |

Order does not matter between the two deploys: an old renderer with the new API still draws the mark only when `showPoweredBy` is true and the plan is `false` (so it can still show on wizard sites until the renderer is deployed), a new renderer ignores the key either way.

## What's involved

Backend (`luranai-api`):
* `app/site_builder/public.py` (`plan` in the by-host payload: `poweredByRequired: False`)
* `app/site_builder/edit_prompt.py` (footer keys in the `update_site` op)
* `tests/site_builder/test_public_api.py` (asserts the new plan value; the response is still validated against the vendored schema)
* docs: `docs/fe-integration-guide-site-builder-public-api.md` (notes; example payloads and the older capture files still show `true`, marked not re-captured), `docs/sop/site_builder_public_api.md`

Renderer (`luran-sites`):
* `src/blocks/site-chrome.tsx` (footer link), `src/theme/base.css`, `src/theme/families.css` (`.ftr__luran` rules)
* `src/app/tenant.tsx` and the two tenant pages (`withPlan` override), `src/bundle/assemble.ts`, `src/bundle/serve.ts` (page badge and `poweredBy` in `AssembleCtx`)
* `src/api/mock-server.ts`, `scripts/bundle-sites/portfolio.ts` ("Built with Luran" in the demo portfolio footer), `docs/public-api.md`
* tests: new `src/blocks/site-renderer.test.ts` (wizard sites with `showPoweredBy` true and false, published and preview: no mark text, no `ftr__luran`, no `https://luranai.com` link, the "Report this site" link still there); `src/bundle/assemble.test.ts` (no mark in a published bundle page)

The abuse-report link (`https://luranai.com/report-site?...`) is deliberately untouched.

## Verification

* luran-sites: lint, type-check, and the touched test files (`site-renderer`, `assemble`, `serve`, `seo`) pass locally; CI runs the full suite and the build.
* Backend: lint, format check, the touched `test_public_api.py`; CI "Run Tests" runs the rest.
* **Not checked live.** No staging deploy was done in this change; after the renderer deploy, open a published site and a preview and confirm there is no "Powered by Luran" in the footer or at the bottom of the page.

## Operate / roll back

Deploy the backend through the normal `develop` flow. Deploy the renderer to staging on the VPS (replace `<7char sha>` with the first 7 characters of the luran-sites `main` commit after the merge; CI publishes `sha-<7char>`):

```bash
bash scripts/deploy_renderer_staging.sh ghcr.io/innocent98/luran-sites:sha-<7char sha>
```

Roll back the renderer with `bash scripts/deploy_renderer_staging.sh --rollback`; reverting the backend PR puts `poweredByRequired: true` back (the old renderer is the only one that acts on it). Cached pages pick up the change on their next revalidation or after a purge (publish, or the renderer purge).

## Follow-ups

* `docs/SUBSCRIPTION_PRICING_MODEL.md` still lists `has_white_label` ("Remove Powered by Luran") as an Enterprise feature; remove it from the pricing model if the product agrees.
* The old live captures still show `plan.poweredByRequired: true`; re-capture next time the public API journey is run.
* If the key and `footer.showPoweredBy` are ever dropped, do it as a contract bump in both repos.
