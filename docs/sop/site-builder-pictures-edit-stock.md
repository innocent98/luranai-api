# Site Builder: edits paint pictures, free stock photos, visible failures (stream Q8, 2026-12-25)

**What shipped.** (1) A chat **edit** now paints the empty picture spaces it added or re-described, like a build does, and the
assistant's reply says truthfully what was made, what was left and why. (2) Optional **free stock photos** from Pexels, behind a
provider interface, off until a key is set. (3) Picture failures are **visible** (a named cause in the reply, in the job status and on
the ledger row) instead of silent empty spaces. (4) The "these are stand-ins, replace them before publishing" warning is said **once
per site**, and the origin of every picture (`upload`, `generated`, `stock`) is in the slot data so one publish-time notice can cover it.
(5) A real bug found on the way: the renderer was never given a picture's address (see "Why"). PR: backend `feature/pictures-edit-stock`
into `develop` (number in the checklist). Not merged by this stream.

## Why

Adebayo's Professional-plan photographer site on staging, 2026-12-25: he asked for an artistic hero "relating images where necessary"
and got a good redesign with **empty picture spaces**; he asked for free Unsplash/Freepik/other images and the assistant said it could
not, rewrote the descriptions "so Luran's AI can create better images", said "some may stay empty", and repeated the replace-before-
publishing warning. Checked in the code, the causes were:

| Finding | Where | Effect |
|---|---|---|
| Pictures were painted only by the **first build** (`paint_build_pictures` from `engine/runner.py::_generate`) | `engine/pictures.py` | an edit that added or re-described slots left them empty; the owner had to press "make one" per slot |
| **A slot's `ref` is an asset id, but the renderer draws `ref` as the picture address** (`luran-sites/src/bundle/assemble.ts::slotSrc` accepts only an https Cloudinary address and otherwise draws fallback art); `public.build` served the stored bundle raw and nothing translated the id | `chat/slots.py::write_slot`, `engine/pictures.py`, `public.py` | **likeliest reason pictures never showed on staging, even for builds that did paint**: every upload, generated picture and (now) stock photo came out as designed fallback art. Fixed in `public.resolve_slot_urls` (the stored bundle is untouched; only the served copy carries addresses) |
| A provider error in the build path was logged and **dropped**: no row, no event, no message (`_make_one` returned `None`) | `engine/pictures.py` | an unverified OpenAI organisation, a wrong model, a refused size or a spent balance all looked like "the build had no pictures" |
| Every OpenAI 400 was reported as a content refusal (`image_refused`); 401, 403, 404 and 429 were all `image_failed` | `chat/images.py` | the real cause (needs organisation verification, model not found, out of balance) was invisible even in the editor button path |
| `@@slot id= alt=` in an edit **reset the slot to empty**, even if it held an upload or an AI picture | `engine/directives.py::ops_from_blocks` | re-describing a picture could erase the owner's photo |
| The assistant's prompt said nothing true about pictures, so it improvised ("some may stay empty", the warning every time) | `engine/prompts/__init__.py` | the misleading replies in the transcript |

**Likeliest cause of the missing pictures on staging, from the code (not yet confirmed against the real service):** for the hero
redesign it is the first row (the edit never painted), and for any site the second row (an asset id the renderer cannot draw). If a
build also shows nothing in the API, read the `image` rows: since this change each failed try is a row with an `error_code`
(`image_org_unverified`, `image_model_unavailable`, `image_bad_request`, `image_quota`, `image_auth`, `image_not_configured`) and
`request.detail` (HTTP status and the provider's own error code, never the prompt).

## How (and what was decided)

| Topic | Decision | Why / rejected |
|---|---|---|
| Edit painting | `engine/pictures.py::paint_edit_pictures`, called from the edit engine's `finish` hook (`engine/edit.py`) right before the first save. Candidates: empty slots the edit **added or re-described**, or **every** empty slot when the owner's message mentions pictures/photos/images. Hero first, then page order. At most `SITE_AI_EDIT_IMAGES_MAX` (4), the plan's per-build rule, and what the picture allowance and credits can pay for (checked twice, once under the tenant lock) | same safeguards as the build: never replaces an owner upload or Offerings photo, never a person or brand mark (team, founder, avatar, testimonial, logo; named in the reply), a failure never fails the edit. Rejected: painting every empty slot on every edit (spends credits on unrelated edits) |
| Head moved during an edit | the slot writes are re-applied (`edit.reapply`) to the newer head, only for slots still empty | the pictures were already paid for; otherwise they would be lost |
| Failures | `ImageError` carries a `detail`; `classify_openai_error` maps 401/403/404/400/429/timeout to named codes; the build and edit path now record **every** try that did not deliver as a free failed `image` row (`error_code`, `request.detail`, `request.auto` = `build` or `edit`), excluded from the failed-job cap | visible on the ledger, in the reply and in the job status; a failed picture still costs the customer nothing |
| What the owner sees | `PictureReport.note` appends 1-4 plain sentences to the reply (what was made, what was skipped and why). The job status gets an additive `pictures` object (`JobOut.pictures`, stored in `request.pictures`) for the dashboard | rejected: a new SSE event (the stream has seven strict shapes and the FE would break on a new one) |
| Stock photos | `app/site_builder/stock.py`: `StockClient` protocol, `PexelsClient`, `set_stock_client` for tests. The edit assistant writes `@@slot id=hero-photo alt="..." stock="search words"`; the engine downloads the photo server-side (https, `*.pexels.com` only, 12 MB cap), stores it with the site image uploader (folder `stock`), writes an `AssetSource.STOCK` row with `credit` (provider, photographer, photographer link, photo page) and fills the slot. No job row, no AI picture, no credits. At most `SITE_STOCK_PHOTOS_MAX_PER_EDIT` (6) per edit | see "Provider choice" |
| Stock rules | never over an owner upload or Offerings photo (an AI picture or earlier stock photo may be swapped on request); never a person or brand slot; **a request that asks for stock photos spends no AI picture** (the owner chose the free route; the reply offers AI pictures when stock is unavailable) | |
| Bundle shape | a stock photo is stored as `upload` in the bundle; **no new bundle slot kind**. The origin lives on the asset (`site_assets.source = stock`, `credit`) and is returned by the slots API as `source.origin` / `source.credit` | adding a `stock` kind would change the bundle contract shared with luran-sites (strict schema) and force a renderer deploy first. Rejected for now |
| Honest unavailability | the edit prompt tells the model whether stock photos are available (`Free stock photos: AVAILABLE / NOT available`) and forbids promising pictures or warning about replacing them; with no key the reply says "Free stock photos are not set up yet: they need a Pexels key that the Luran team has to add. I can make AI pictures instead, or you can upload your own photos." | |
| Tone | the stand-in note ("replace them with your own before you publish if visitors should see your real photos"; for portfolio/photography/gallery/studio/design industries "...with your own work before you publish") is added **once per site**: only when this job adds the first AI picture or stock photo (no earlier `generated` or `stock` asset on the site) | the model is told not to say it |
| Renderer bug | `public.resolve_slot_urls` swaps asset ids for their addresses in the served bundle (copy; kind `upload` and `generated`; an id that is not this site's asset is left alone) | fixes the picture display for every source, including owner uploads |
| `@@slot` never empties a picture | `directives.keep_filled_slots`: a described slot keeps its picture, only the alt text changes | |

### Provider choice (checked 2026-12-25)

* **Pexels** (chosen): free key for any Pexels account, received instantly; `GET https://api.pexels.com/v1/search`, key in the
  `Authorization` header; default **200 requests an hour and 20,000 a month**; photos are free to use; "always credit our photographers
  when possible" and a prominent link to Pexels where photos are shown. The API page does not say anything about storing copies; we
  keep our own copy (a stable address, and the photo must not vanish from a published site) and keep the photographer and photo page.
  **Open question for the owner:** confirm in Pexels' help-center terms that storing a copy on our own image host is fine for a
  website builder (the API page is silent; the licence page allows free use without attribution).
* **Unsplash** (not chosen): the API guidelines require **hotlinking** the URLs the API returns, a **download-tracking call**, attribution with
  UTM links, and an approved production app for more than 50 requests an hour. Hotlinking conflicts with our storing and optimising our own
  copy; it can be added later behind the same interface.
* **Freepik** and any site without an open API: not used, not scraped.

## What is involved

* Config (`app/core/config.py`): `SITE_STOCK_PHOTOS_ENABLED` (default true, inert without a key), `PEXELS_API_KEY` (optional),
  `SITE_STOCK_PHOTOS_MAX_PER_EDIT` (6), `SITE_AI_EDIT_IMAGES_MAX` (4).
* New: `app/site_builder/stock.py`; `alembic/versions/sb31_site_stock_photos.py` (idempotent: adds `site_assets.credit` JSONB and widens
  `ck_site_assets_source` to include `stock`; the downgrade deletes stock rows, restores the old constraint, drops the column).
* Changed: `engine/pictures.py` (build and edit passes, report, note, stock fill), `engine/edit.py` (`finish` hook, `reapply`, stock
  availability line), `engine/runner.py` (edit hook, build note, `request.pictures`), `engine/directives.py` (`stock=`, `keep_filled_slots`),
  `engine/repair.py`, `engine/prompts/__init__.py`, `engine/calls.py` (`Run.pictures`), `chat/images.py` (error classification),
  `chat/slots.py` and `schemas/site_chat.py` (`origin`, `credit`, `pictures`), `chat/service.py`, `public.py` (`resolve_slot_urls`),
  `usage.py` (the failed-job cap skips `auto` = `edit`), `db/models/site.py` (`AssetSource.STOCK`, `SiteAsset.credit`),
  `utils/cloudinary_client.py` (`kind="stock"` folder), `services/account_purge_service.py` (stock assets are purged with the tenant),
  `docs/openapi/site-chat.openapi.json`.
* FE guide: `docs/fe-integration-guide-site-chat.md` ("Edits paint pictures, free stock photos, visible failures (Q8)"); captures
  `docs/fe-integration-captures/site-chat-pictures-edit-stock/`, written by `tests/site_builder/capture_site_pictures_edit_stock.py`.

## Verification

* New `tests/site_builder/test_edit_pictures_stock.py` (32): an edit paints re-described and new slots, not unrelated edits, never an owner
  upload (the description changes, the picture stays), never people slots; a refused provider names its cause and never fails the edit; a
  spent or absent allowance is named; the stand-in note once per site and the portfolio wording; a stock photo fills a slot with its
  credit, costs no AI picture and no credits, never replaces an owner photo or fills a person slot, a stock failure is named; no key says
  so honestly and spends nothing; the edit prompt states availability; the Pexels client (search, download, credit, untrusted hosts,
  429/401/500, no results, no key) over `httpx.MockTransport`; every OpenAI error class maps to its code; the public bundle carries addresses.
* Edited: `test_build_pictures.py` (failed tries are now free failed rows with a code), `test_chat_api.py` (slot `origin`/`credit`, a stock
  slot), `tests/migrations/test_sb31_site_stock_photos.py` (head, upgrade/downgrade, a model-built database).
* Run locally (bounded): those files plus `test_chat_api_contract.py`, `test_engine_runner.py`, `test_edit_units.py`, `test_engine_e2e.py`,
  `test_edit_api.py`, `test_public_api.py`, `test_account_purge_service.py`; `ruff check app/`, `black --check app/`. CI runs the rest.
* Live captures against the real app with a scripted model: the guide's captures `01` to `14`.
* **NOT exercised:** a real OpenAI image call and a real Pexels search/download (no keys in sessions); the shapes come from their documentation.

## Operate / roll back

* **Turn stock photos on (Adebayo, on the VPS `.env`, staging first):** get a free key at <https://www.pexels.com/api/> (sign in with a
  Pexels account, "Your API key"), then add one line to `/opt/luran-staging/.env`:
  `PEXELS_API_KEY=<the key>` and recreate the API and worker (`API_IMAGE="$(docker inspect --format '{{.Config.Image}}' luran_staging_api)" docker compose -p luran_staging --env-file .env -f docker-compose.prod.yml up -d --no-deps api worker`, then `--attach-if-exists` of `scripts/deploy_renderer_staging.sh`; see the staging-ops note). `SITE_STOCK_PHOTOS_ENABLED` is already true by default.
  **Without it:** nothing breaks. Asking for free stock photos gets the honest reply "Free stock photos are not set up yet: they need a Pexels key
  that the Luran team has to add. I can make AI pictures instead, or you can upload your own photos.", and no AI picture is spent on that request.
* The migration `sb31_site_stock_photos` runs with the deploy (`alembic upgrade head`); it is idempotent and metadata-only apart from a CHECK swap on a small table.
* Deploy order does not matter for the renderer: the served bundle now carries addresses the renderer already understands.
* Roll back: revert the PR; `alembic downgrade sb30_tenant_business_address` deletes stock assets (a slot that pointed at one then shows fallback art). Kill switches: `SITE_STOCK_PHOTOS_ENABLED=false` (stock only), `SITE_AI_IMAGES_ENABLED=false` (AI pictures; builds and edits).
* Reading a failure on staging: `site_generation_jobs` rows with `kind='image'`, `status='failed'`: `error_code` and `request->>'detail'`; or the job status `pictures.failed`.

## Follow-ups

* Confirm the OpenAI organisation can use GPT Image models (an `image_org_unverified` row says so); first real generation is the staging test.
* Stock photos in a **build** (the model asks for them in the first message): only edits support `stock=` today.
* A per-tenant limit on Pexels lookups (Pexels allows 200 an hour for the whole key; an edit takes at most 6, edits are plan-limited).
* Unsplash behind the same interface (hotlinking and download tracking), if Pexels results are not enough.
* A dashboard "Photo by ... on Pexels" credit under stock photos and a single publish-time notice from `source.origin` (guide section above has the wording).
* Site deletion queues Cloudinary clean-up only for `upload` assets; AI pictures and stock photos are not queued (pre-existing for AI pictures).
