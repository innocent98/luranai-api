# Site Builder: edits paint pictures, free stock photos, visible failures (stream Q8, 2026-12-25)

> ## Direction change, 2026-12-25 (owner): Pixabay is the source, Unsplash is OFF, visitors see no photo credit
> This supersedes every "Unsplash first" and "credit label on the picture" statement below (kept as the record of what Q8 built).
> * **Pixabay first and the only provider on by default** (`PIXABAY_API_KEY`). Its API docs (read 2026-12-25): permanent hotlinking is
>   **not allowed** (download to our own server), search results are cached 24 h, 100 requests per 60 s per key; the credit it asks for is
>   where its *search results* are shown to users, which this product never does. So a Pixabay photo is downloaded (`largeImageURL`, 1280 px,
>   cap `MAX_DOWNLOAD_BYTES` 12 MB, `DOWNLOAD_DEADLINE_S` 20 s in total, declared `Content-Length` over the cap refused up front),
>   uploaded with the existing `cloudinary_manager.upload_site_image(kind="stock")` path, and the bundle gets our Cloudinary address. This
>   already existed; the change is the order and the default. **Soft failure:** a download, upload or search failure is a named reason in the reply
>   and the slot stays empty; the edit never fails. The `credit` JSON is still stored on the asset (owner-facing, for the dashboard) but is never shown to visitors.
> * **Unsplash is behind `SITE_STOCK_UNSPLASH_ENABLED` (default `false`)**, even when `UNSPLASH_ACCESS_KEY` is set. The code and its tests stay.
>   Unsplash's API terms require a hotlinked picture and a visible photographer credit, so **it must not be used uncredited**. Turning the flag on
>   REQUIRES re-adding a visible credit in the renderer: the per-image label is in git history (luran-sites PR #36, commit `a8c5cac`, replaced by the removal commit
>   on the same PR) and `public.photo_credits` still sends `photoCredits`.
> * **The renderer shows no credit UI at all** (luran-sites PR #36): no footer line, no hover label. Old bundles that carry `photoCredits` render
>   normally and the field is ignored. No schema or corpus change.
> * **Sites that already hold hotlinked Unsplash photos** (made while Unsplash was on) keep showing them, now uncredited. That is against Unsplash's terms:
>   see "Follow-ups" for the decision this needs.
> * **VPS:** add `PIXABAY_API_KEY=<free key from https://pixabay.com/api/docs/>` to the VPS `.env` (Adebayo, by hand), restart the API and `site_worker`,
>   and leave `SITE_STOCK_UNSPLASH_ENABLED` unset. Check: ask the chat for "a free photo of a desk for the hero"; `docker logs luran_staging_site_worker 2>&1 | grep ' pictures: '`
>   shows `stock=['hero-photo']`; `provider_auth` means the key is wrong. Rollback: unset the key (stock reports "not switched on") or `SITE_STOCK_PHOTOS_ENABLED=false`.
> * Tests: `tests/site_builder/test_edit_pictures_stock.py` (Unsplash off by default and ignored with a key, Pixabay-then-Unsplash order when on, Pixabay-only chain by default,
>   download failures soft: 500, empty, over the cap, declared over the cap, over the deadline, upload failure leaves the slot empty).


**What shipped.** (1) A chat **edit** now paints the empty picture spaces it added or re-described, like a build does, and the
assistant's reply says truthfully what was made, what was left and why. (2) Optional **free stock photos** from **Unsplash** (first) and **Pixabay**, behind one
provider interface, off until a key is set. (3) Picture failures are **visible** (a named cause in the reply, in the job status and on
the ledger row) instead of silent empty spaces. (4) The "these are stand-ins, replace them before publishing" warning is said **once
per site**, and the origin of every picture (`upload`, `generated`, `stock`) is in the slot data so one publish-time notice can cover it.
(5) A real bug found on the way: the renderer was never given a picture's address (see "Why"). PR: backend `feature/pictures-edit-stock`
into `develop` (PR #331) and a small renderer change in `innocent98/luran-sites` (PR #34, branch `feature/stock-photo-asset-display`). Neither is merged by this stream.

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

**Where to look on staging.** Site jobs (build, edit, pictures) run in the compose service **`site_worker`** (container
`luran_staging_site_worker`, `arq app.workers.site_builder.WorkerSettings`), **not** in `luran_staging_worker` or the API. Grepping the old worker's
log finds nothing for picture work. Since this change every picture pass writes **one INFO line** there, whatever happened (no prompt, no key):

```
docker logs luran_staging_site_worker 2>&1 | grep ' pictures: '
# site <id> edit pictures: ai=['hero-photo'] stock=[] failed={} stock_failed={} people=[] skipped=None not_tried=0 stock_available=True
# site <id> build pictures: ai=[] stock=[] failed={'hero-photo': 'image_org_unverified'} ... skipped=provider_failed
```

`skipped` names why nothing was tried (`plan_has_no_pictures`, `plan_pictures`, `credits`, `disabled`, `no_provider`, `no_slots`, `no_time`,
`stock_asked`, `error`); `failed` maps slot to the provider's classified code. Before this change the skip paths logged nothing at all, which
is why an earlier grep found no image lines. (`LOG_LEVEL` must be `info` or lower; the compose default is `info`.)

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
| Stock photos | `app/site_builder/stock.py`: `StockClient` protocol (`find`, `track`), `UnsplashClient`, `PixabayClient`, `ChainClient` (Unsplash, then Pixabay when it has no result or fails), `set_stock_client` for tests. The edit assistant writes `@@slot id=hero-photo alt="..." stock="search words"`; the engine finds the photo, writes an `AssetSource.STOCK` row with `credit` (provider, photographer, photographer link, photo page) and fills the slot. No job row, no AI picture, no credits. At most `SITE_STOCK_PHOTOS_MAX_PER_EDIT` (6) per edit | see "Provider choice" |
| Stock rules | never over an owner upload or Offerings photo (an AI picture or earlier stock photo may be swapped on request); never a person or brand slot; **a request that asks for stock photos spends no AI picture** (the owner chose the free route; the reply offers AI pictures when stock is unavailable) | |
| Bundle shape | a stock photo is stored as `upload` in the bundle; **no new bundle slot kind**. The origin lives on the asset (`site_assets.source = stock`, `credit`) and is returned by the slots API as `source.origin` / `source.credit` | adding a `stock` kind would change the bundle contract shared with luran-sites (strict schema) and force a renderer deploy first. Rejected for now |
| Honest unavailability | the edit prompt tells the model whether stock photos are available (`Free stock photos: AVAILABLE / NOT available`) and forbids promising pictures or warning about replacing them; with no key the reply says that Unsplash and Pixabay photos are not switched on for Luran yet (the team has to add a key), that the assistant cannot browse Unsplash, Freepik or other sites, **how many AI pictures the plan can still make this month** (or that the allowance is used up), and that the owner can upload their own photos; empty spaces show the designed fallback art meanwhile | no promise of stock, no warning repeated |
| Tone | the stand-in note ("replace them with your own before you publish if visitors should see your real photos"; for portfolio/photography/gallery/studio/design industries "...with your own work before you publish") is added **once per site**: only when this job adds the first AI picture or stock photo (no earlier `generated` or `stock` asset on the site) | the model is told not to say it |
| Renderer bug | `public.resolve_slot_urls` swaps asset ids for their addresses in the served bundle (copy; kind `upload` and `generated`; an id that is not this site's asset is left alone) | fixes the picture display for every source, including owner uploads |
| `@@slot` never empties a picture | `directives.keep_filled_slots`: a described slot keeps its picture, only the alt text changes | |

### Provider choice (guidelines read 2026-12-25)

| | Unsplash (first) | Pixabay (second) |
|---|---|---|
| Key | free **Access Key** (`UNSPLASH_ACCESS_KEY`), instant | free **API key** (`PIXABAY_API_KEY`), instant after sign-up |
| Call | `GET https://api.unsplash.com/search/photos`, header `Authorization: Client-ID <key>` | `GET https://pixabay.com/api/?key=<key>&q=...&image_type=photo&orientation=horizontal&min_width=1000&safesearch=true` |
| Images | **must be hotlinked** (the `urls` the API returns, keeping `ixid`; only sizing parameters may change). We store `urls.raw` + `&w=1600&q=80` as the asset's `url`; **nothing is copied** | **hotlinking is not allowed ("download to your server first")**: we download `largeImageURL` (1280 px, 12 MB cap) and store it with the site image uploader like an AI picture |
| Required by the provider | (1) call `links.download_location` when a photo is chosen (**done, best effort, once per photo**); (2) credit the photographer **and** Unsplash with links carrying `utm_source=luran&utm_medium=referral` (**done**: the credit is stored on the asset and printed on the published page, see below); (3) the app name must not contain "Unsplash" | results **cached 24 hours** (**done**, in process); credit is appreciated, not required (we print it anyway) |
| Rate limit | **demo app: 50 requests/hour**; 1000/hour once Unsplash approves the app for production ("Apply for production" in the app page, needs screenshots showing hotlinking, tracking and attribution). A photo costs **2** requests (search + tracking; image loads from `images.unsplash.com` do not count) | 100 requests per 60 s per key |
| Safe-search | `content_filter=high` | `safesearch=true` |

* **Why hotlink Unsplash.** Its API guidelines say every use of the API must hotlink; storing a copy would break them. The cost: the published
  page and the editor load the photo from `images.unsplash.com` (a third party), the asset has no Cloudinary id, and a photo Unsplash
  removes would break (the slot then shows broken-image until the owner picks another).
* **Where hotlinking is allowed (checked).** The backend bundle scan (`app/site_builder/bundle/urls.py`, `IMAGE_HOSTS`) only scans URLs the
  *model* writes into the bundle; a stock slot stores an **asset id** and the address is added to the served copy (`public.resolve_slot_urls`),
  so no backend allow-list change was needed. The **renderer** needed two changes (luran-sites PR #34): the slot address check accepts
  `https://images.unsplash.com/<photo>?<plain query>` (at most 200 chars, the slot ref limit; `stock.hotlink` drops `ixlib` when a long
  `ixid` would not fit) and the page CSP `img-src` gains exactly `https://images.unsplash.com`. Nothing else is allowed.
* **Where the credit is shown.** The by-host body gets a top-level `photoCredits` (only when the page shows a stock photo; each entry
  names its `slots`), and the renderer ignores it: **no credit is shown to visitors, neither a footer line nor a label on the picture** (2026-12-25 owner decision, luran-sites PR #36;
  `public.photo_credits` keeps sending it for the day Unsplash is switched on). No data change was needed: the per-image data is the `slots` list. The dashboard shows the same credit next to a stock photo from `source.credit`.
* **Pexels** was the first choice but no longer issues API keys: removed. **Freepik** and any site without an open API: never used, never scraped.

## Get the keys (Adebayo)

**State on 2026-12-25 (from the lead):** the Unsplash app exists and `UNSPLASH_ACCESS_KEY`, `UNSPLASH_SECRET_KEY` and `UNSPLASH_APP_ID` are in the
encrypted staging and production env files (PR `chore/env-unsplash-keys`). **The VPS `.env` still needs those three lines before Unsplash
works there, and Adebayo adds them by hand** (the encrypted files do not reach the running containers by themselves). The settings are
optional strings, empty by default. **Only the access key is used**: search and hotlinking need no secret; `UNSPLASH_SECRET_KEY` and
`UNSPLASH_APP_ID` are read into settings and used by nothing today (never logged). No session read or printed any value; tests use fake clients.

**Unsplash (do this one first)**

1. Go to <https://unsplash.com/developers> and sign in (or join with the owner e-mail).
2. **Your apps → New Application**; tick the boxes accepting the API terms and guidelines.
3. Application name: `Luran Sites` (the name must **not** contain "Unsplash"); description: "A website builder that adds free stock photos
   to customers' sites, credited to their photographers."
4. Open the new app and copy the **Access Key** (the Secret Key and Application ID are only for the other two settings). A new app starts in **Demo** mode (50 requests an hour for the whole
   key, about 25 photos an hour across every customer; **the code caches search results for an hour and, once Unsplash says none are left, pauses calls for ten minutes and tells the owner "the free photo allowance for this hour is used up, try again later"**). Press **Apply for production** once staging shows the credit line and the photos
   (Unsplash asks for screenshots of hotlinking, the credit and tracking; this build does all three); production mode is 1000 an hour.

**Pixabay (optional second provider)**: sign up at <https://pixabay.com>, then open <https://pixabay.com/api/docs/> while signed in; the key is
shown in the parameters table.

**Add them on the VPS** (staging first; sessions never SSH). Edit `/opt/luran-staging/.env` and add:

```
UNSPLASH_ACCESS_KEY=<your Unsplash access key>
UNSPLASH_SECRET_KEY=<your Unsplash secret key>
UNSPLASH_APP_ID=<your Unsplash application id>
PIXABAY_API_KEY=<your Pixabay key, or leave the line out>
```

`SITE_STOCK_PHOTOS_ENABLED` is already `true` by default. Both services read `.env` through `env_file`, so recreate the API and both
workers, then re-attach the API to the renderer network (recreating the API drops it):

```
cd /opt/luran-staging
API_IMAGE="$(docker inspect --format '{{.Config.Image}}' luran_staging_api)" docker compose -p luran_staging --env-file .env -f docker-compose.prod.yml up -d --no-deps api worker site_worker
scripts/deploy_renderer_staging.sh --attach-if-exists
```

**Deploy order:** (1) merge and deploy the renderer PR (it only adds: nothing changes until a stock photo exists); (2) merge the backend PR
(CD runs migration `sb31_site_stock_photos`); (3) add the key(s) and recreate as above. **Without a key nothing breaks:** asking for free
photos gets the honest reply described above, and no AI picture is spent on that request.

## What is involved

* Config (`app/core/config.py`): `SITE_STOCK_PHOTOS_ENABLED` (default true, inert without a key), `UNSPLASH_ACCESS_KEY`, `UNSPLASH_SECRET_KEY`, `UNSPLASH_APP_ID` and `PIXABAY_API_KEY` (all optional strings, empty by default, `.env.example` lists them blank; only the access key and the Pixabay key are used),
  `SITE_STOCK_PHOTOS_MAX_PER_EDIT` (6), `SITE_AI_EDIT_IMAGES_MAX` (4).
* New: `app/site_builder/stock.py`; `alembic/versions/sb31_site_stock_photos.py` (idempotent: adds `site_assets.credit` JSONB and widens
  `ck_site_assets_source` to include `stock`; the downgrade deletes stock rows, restores the old constraint, drops the column).
* Changed: `engine/pictures.py` (build and edit passes, report, note, stock fill), `engine/edit.py` (`finish` hook, `reapply`, stock
  availability line), `engine/runner.py` (edit hook, build note, `request.pictures`), `engine/directives.py` (`stock=`, `keep_filled_slots`),
  `engine/repair.py`, `engine/prompts/__init__.py`, `engine/calls.py` (`Run.pictures`), `chat/images.py` (error classification),
  `chat/slots.py` and `schemas/site_chat.py` (`origin`, `credit`, `pictures`), `chat/service.py`, `public.py` (`resolve_slot_urls`, `photo_credits`, `photoCredits` in the by-host body),
  `usage.py` (the failed-job cap skips `auto` = `edit`), `db/models/site.py` (`AssetSource.STOCK`, `SiteAsset.credit`),
  `utils/cloudinary_client.py` (`kind="stock"` folder), `services/account_purge_service.py` (stock assets are purged with the tenant),
  `docs/openapi/site-chat.openapi.json`.
* Renderer (`innocent98/luran-sites` PR #34): `src/bundle/assemble.ts` (Unsplash address check, `parsePhotoCredits`; `creditLine` was replaced by the per-image `creditLabel` in luran-sites PR #36), `src/bundle/serve.ts`,
  `src/api/{client,schema,security-headers}.ts`, `docs/public-api.md`.
* FE guide: `docs/fe-integration-guide-site-chat.md` ("Edits paint pictures, free stock photos, visible failures (Q8)"); captures
  `docs/fe-integration-captures/site-chat-pictures-edit-stock/`, written by `tests/site_builder/capture_site_pictures_edit_stock.py`.

## Verification

* New `tests/site_builder/test_edit_pictures_stock.py` (38): an edit paints re-described and new slots, not unrelated edits, never an owner
  upload (the description changes, the picture stays), never people slots; a refused provider names its cause and never fails the edit; a
  spent or absent allowance is named; the stand-in note once per site and the portfolio wording; a Pixabay-style stock photo (stored by us)
  and an Unsplash-style one (hotlinked, tracked once, credited, `photoCredits` in the by-host body, absent for a site without stock) fill a
  slot at no AI picture and no credits; a stock photo never replaces an owner photo or fills a person slot; a stock failure is named; no key
  says so honestly (with the count of AI pictures left) and spends nothing; every picture pass logs one INFO line; the edit prompt states
  availability; the **Unsplash client** (search, `Client-ID` header, hotlink address with `ixid`, credit links with UTM, download tracking,
  address too long for a slot, wrong host, 429/401/500, no results) and the **Pixabay client** (search, 24 h cache, download, user link,
  wrong host) over `httpx.MockTransport`; the Unsplash-then-Pixabay chain; availability with and without keys; every OpenAI error class maps
  to its code; the public bundle carries addresses.
* Edited: `test_build_pictures.py` (failed tries are now free failed rows with a code), `test_chat_api.py` (slot `origin`/`credit`, a stock
  slot), `tests/migrations/test_sb31_site_stock_photos.py` (head, upgrade/downgrade, a model-built database).
* Renderer: `assemble.test.ts` (hotlinked address accepted, look-alike hosts and quotes refused, the credit (now a per-image label, PR #36), credit validation and escaping), `api.test.ts` (`photoCredits` pass-through), `security-headers.test.ts` (CSP); `tsc --noEmit` and eslint on the touched files.
* Run locally (bounded): those files plus `test_chat_api_contract.py`, `test_engine_runner.py`, `test_edit_units.py`, `test_engine_e2e.py`,
  `test_edit_api.py`, `test_public_api.py`, `test_account_purge_service.py`; `ruff check app/`, `black --check app/`. CI runs the rest.
* Live captures against the real app with a scripted model: the guide's captures `01` to `14`.
* **NOT exercised:** a real OpenAI image call, a real Unsplash search and download-tracking call, a real Pixabay search and download (no keys in sessions: the shapes come from their documentation; the first real run is the staging test), and the renderer showing a real hotlinked photo with its credit in a browser (the renderer browser QA runs in CI).

## Operate / roll back

* Turn stock photos on: see "Get the keys" above. Check it worked: ask the chat on a site for "a free Unsplash photo for the hero"; then
  `docker logs luran_staging_site_worker 2>&1 | grep ' pictures: '` should show `stock=['hero-photo']`; an Unsplash key problem shows
  `stock_failed={'hero-photo': 'provider_auth'}` (wrong or revoked key) or `rate_limited` (demo limit of 50 an hour reached; calls pause for ten minutes).
* The migration `sb31_site_stock_photos` runs with the deploy (`alembic upgrade head`); it is idempotent and metadata-only apart from a CHECK swap on a small table.
* Roll back: revert the PRs; `alembic downgrade sb30_tenant_business_address` deletes stock assets (a slot that pointed at one then shows fallback art). Kill switches: `SITE_STOCK_PHOTOS_ENABLED=false` (stock only; existing stock photos stay on their sites), `SITE_AI_IMAGES_ENABLED=false` (AI pictures; builds and edits). Removing the key lines has the same effect as the first switch for new requests.
* Reading a failure on staging: the log line above; `site_generation_jobs` rows with `kind='image'`, `status='failed'`: `error_code` and `request->>'detail'`; or the job status `pictures.failed`.

## Follow-ups

* Confirm the OpenAI organisation can use GPT Image models (an `image_org_unverified` row says so); first real generation is the staging test.
* **Apply for Unsplash production** only if Unsplash is ever switched on (needs a visible credit first) (demo mode is 50 requests an hour for all customers together).
* Stock photos in a **build** (the model asks for them in the first message): only edits support `stock=` today.
* A per-tenant limit on stock lookups (the Unsplash search cache and the rate-limit pause are built; the Demo limit is shared by every customer).
* The dashboard: show the credit ("Photo by ... on Unsplash", linked) under stock photos from `source.credit`, allow `images.unsplash.com` in its image allow-list (CSP and `next/image` `remotePatterns`) so hotlinked slot pictures load in the editor, and show one publish-time notice from `source.origin`. Not done here (no dashboard change was needed for the contract; wording is in the FE guide).
* **Decision needed:** sites whose bundles already point at `images.unsplash.com` photos now show them uncredited. Either replace them with Pixabay photos (a one-off job over `site_assets` where `credit->>'provider'='unsplash'`) or accept the risk; not built.
* A hotlinked Unsplash photo that Unsplash later removes breaks on the live site; a periodic check could re-pick (not built).
* Site deletion queues Cloudinary clean-up only for `upload` assets; AI pictures and Pixabay photos are not queued (pre-existing for AI pictures); Unsplash photos hold nothing of ours.
