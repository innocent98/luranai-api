# SOP: Site bundles (chat-first Site Builder, stream S1)

**What shipped.** The backend half of the chat-first builder's data layer: the bundle contract as pydantic models, the static safety scan every bundle write must pass, and atomic patch application. (Part 1, this PR: `app/site_builder/bundle/`. Part 2, storage and publish, extends this SOP.) Branch `feature/bundle-storage-scan`, PRs into `develop`. No migration and no endpoint in part 1; nothing here is wired into a route yet (S3 and S4 call it).

## Why
The builder now writes each site as a **bundle**: pages of sections (HTML), one stylesheet, one script, and image slots. Model output is untrusted, and a customer site can be a phishing page, a card skimmer or a miner. The scan refuses the obvious and the simple-but-obfuscated early, with a message the model can use in its one repair turn; the renderer's CSP (`script-src 'self'`, `connect-src 'self'`, `form-action 'self'`, no `unsafe-eval`) is the enforcement that still holds if a rule has a gap. Patch ops keep an edit small and atomic, so a failed edit never leaves a half-changed site.

## How
| Piece | Decision / alternative rejected |
|---|---|
| Contract (`bundle/model.py`) | Built to plan 2.1 and to luran-sites' `src/bundle/schema.ts`. Structure and per-field limits are `BundleStructure`; the cross rules (duplicate ids/paths/slots, first page `/`, document tags in a section, 600 KB total) are `cross_rule_errors`, and `Bundle` = both. `validate_bundle(doc)` returns the bundle or `BundleError(code, path)` pairs exactly as the shared corpus pins them. Sizes are UTF-8 bytes (1 KB = 1024); text limits count code points; the total is the compact JSON of the parsed bundle. |
| Parity | `scripts/sync_site_contract.py` now also vendors `bundle-v1.schema.json` and the corpus (`fixtures/bundles/**` into `tests/site_builder/bundle_corpus/`). `test_bundle_contract_parity.py`: 4 valid bundles accepted, 50 invalid ones produce exactly the expected `(code, path)` sets, and the vendored JSON Schema agrees on every structural case. |
| Scan (`bundle/scan.py`, `html_rules.py`, `css_rules.py`, `js_rules.py`, `urls.py`) | `scan_bundle(bundle) -> list[Finding(rule, page, section_id, message)]`. No new dependency: the HTML pass uses the stdlib parser, the CSS pass is a small CSS-syntax tokenizer, the JS pass a lexical scan. `tinycss2`/`html5lib` from the plan would have needed `pyproject.toml` and lockfile edits that another stream owns; the follow-up below revisits it. |
| HTML robustness | Parsers disagree with browsers (comments, `<![CDATA[`, `/` between attributes). Each section is read twice: structurally, and by a raw **backstop** that counts dangerous tokens (`<script`, `<iframe`, `on*=`, `javascript:`, `data:`, form targets, `type=password`) after removing comments the way a browser does; if the raw count exceeds what the parser accounted for, the section is refused. The backstop can only add findings. |
| URLs | Read as a browser reads them: tabs, newlines and NULs dropped, control characters trimmed, backslash is a slash, entities decoded, userinfo tricks (`https://res.cloudinary.com@evil.test`) resolved to the real host. |
| Patch (`bundle/patch.py`) | `apply_patch(bundle, patch) -> Bundle`: works on a deep copy, applies ops in order, then validates the result and scans it. Any failure raises `PatchError` and nothing else happens (the input is never touched). |

## What the scan checks (rule list)
| Rule | Fires on |
|---|---|
| `password-input` | `<input type=password>` (any case, entity-encoded too); a field whose placeholder, `aria-label`, `title` or label asks for a password; `-webkit-text-security` in a stylesheet or `style` attribute (fake password dots) |
| `card-input` | a control whose `name`, `autocomplete` or `id` is a card field (`cc-*`, `cardnumber`, `credit-card*`, `exp_month`, `expiry-year`, `numero_carte`, `tarjeta`...), or whose placeholder, `aria-label`, `title` or label text asks for a card, CVV or expiry (round 1) |
| `secret-field-name` | a control (or a `<luran-form>` `name`/`fields` entry) named like a secret: password, pin, cvv, cvc, card, otp, bvn, ssn, passcode (matched on whole words, so `shipping`, `spinner`, `classname` pass) |
| `inline-script`, `external-script` | any `<script>`; with `src` it is `external-script` |
| `event-handler-attr` | any `on*` attribute; SVG `<animate>`/`<set>` targeting `on*` or `href` |
| `external-iframe` | `<iframe>` that is not `https://www.youtube-nocookie.com/...` or `https://www.google.com/maps/...`; any `srcdoc` |
| `form-action-external` | `action`/`formaction` that is absolute or protocol-relative |
| `meta-refresh` | `<meta http-equiv=refresh>` |
| `javascript-url` | `javascript:` or `vbscript:` in any URL attribute, `style` or stylesheet |
| `data-url` | `data:` other than `data:image/*` under 20 KB in a resource (`img src`, CSS `url()`); `blob:`, `filesystem:` |
| `svg-use-external` | `<use href>` that is not same-site |
| `luran-part-attr` | an attribute a Luran part does not read (plan 2.3: `luran-form` takes `name fields submit success`, `luran-products` `layout category limit cta`, `luran-checkout` `label`, `luran-whatsapp` `message label`, `luran-chat` `prompt label`, `luran-reviews` `limit layout`, `luran-hours` none, `luran-map` `zoom`); `id class style title lang dir hidden role data-* aria-*` are allowed on every part |
| `luran-part-in-form` | any Luran part with a `<form>` ancestor |
| `editable-region` | any `contenteditable` other than `false`: a div can collect a card number as well as an input |
| `scan-budget` | a script that costs more than the lexer's step budget to read (12 steps per character plus 100,000), or a scan that runs past 10 seconds: refused, never waited for |
| `unknown-luran-element` | a `luran-*` tag outside the eight parts of plan 2.3 |
| `css-import` | any `@import` (escapes decoded: `@\69mport`) |
| `css-url-external` | `url()` (or a string inside `image-set()`/`src()`) outside same-origin, `res.cloudinary.com` (https) and Google Fonts hosts |
| `js-forbidden` | `eval`; `new Function`/`Function(`; `.constructor(`; `document.cookie`; computed access on `document`/`window`/`globalThis`/`self`/`top`; `document.write`; `WebSocket`; `XMLHttpRequest`; `EventSource`; `sendBeacon`; `WebAssembly`; `importScripts`; string timers; `createElement` of script/iframe/object/embed/base/link; `fetch(` or `import(` unless the argument is a literal `/_luran/...` path (every occurrence of the word must be such a call, so aliasing fails); storage unless the key is the literal `luran-cart`; navigating to an absolute URL |
| `crypto-miner` | known miner signatures in the script, stylesheet or markup |
| `size-limit` | section html, css, js or the whole bundle over its cap (a section more than twice the cap is refused without being parsed) |
| `nesting-depth` | more than 40 open elements |
| *additions to the plan's list* | `forbidden-element` (`html head body style link base object embed applet frame frameset meta xmp plaintext listing noembed noframes noscript portal` in a section, and any `<![` or `<?` declaration, which parsers and browsers read differently: they change how the rest parses or load code), `external-resource` (an `img`/`source`/`video` source that is not same-origin or Cloudinary: images must use `data-slot` or an upload), `unsafe-url-scheme` (`ftp:`, `file:`, `intent:`... in a link), `css-legacy-script` (`expression()`, `-moz-binding`, `behavior`) |

Where a finding sits: `page` is the page path, `layout`, `css`, `js` or `bundle`; `section_id` is set for markup. A section fault is reported against its section; a hostile fixture is refused with exactly its own rule.


## Review round 1 (Opus review of #306/#307): what changed and why
| Finding | Fix |
|---|---|
| HIGH 1: `_skip_regex` read to end of line for every `/` that could start a regex: `'/['*20000` (40 KB) took 46 s | The lexer runs on a step budget (`12 x length + 100,000`, shared by all readings; every character a regex or string skip reads is paid for). Over budget the script is refused with `scan-budget` (one finding, in 0.16 s for the 40 KB case). `scan_bundle(time_budget=10.0)` adds a wall-clock stop, and `scan_bundle_in_thread` runs it off the event loop (S3/S4 must use it from async code) |
| HIGH 2: card and password capture matched only `name`/`autocomplete`, and nothing stopped navigation as an exfiltration route (CSP has no navigation control) | Card, password and secret words are also read from `id`, `placeholder`, `aria-label`, `title` and the label text (a `<label for>` or a wrapping `<label>`), in English, French, Spanish, German and Portuguese words, accents dropped; `contenteditable` and `-webkit-text-security` are refused; `createElement` of `input`/`textarea`/`select`/`form` is refused. In the script, `location`, `open(`, `.href =`, `setAttribute('href'/'action'/...)`, `.submit()`, `requestSubmit`, `document.forms` and `.action =` are allowed only as one complete literal: a path or `#hash` on this site (plus `tel:`, `mailto:`, `sms:`, `whatsapp:` links; `open()`, `.href` and `setAttribute` also take a complete literal `https` URL, which is as harmless as an `<a href>`). Anything built with `+` or `${}` is refused, and a statement must end with `;`, `)`, `}` or the end of the script. **Decision:** a fixed redirect to another site by `location = 'https://...'` stays refused. Follow-up review of the first fix (automated security review): `action`, `formaction` and `ping` take only a literal path on this site (never an absolute URL), `srcdoc`, `on*` attributes and `setAttributeNS` are never allowed, `setAttribute` needs a literal attribute name, compound assignment (`+=`) to `href`/`action` is refused like `=`, a link's `host`, `hostname`, `protocol` and `port` may not be set, `pathname`/`search`/`hash` only to a complete literal (a literal `https` href plus a dynamic `.search` would otherwise be an exfiltration route), and a literal path may not hold a space or control character (a browser deletes a tab or newline inside a URL, so `'/<tab>/evil.test'` is `//evil.test`). A second automated pass added: `setAttribute` takes a plain literal name (`[a-z][a-z0-9-]*`, no escapes or backticks); `setAttributeNode`, `createAttribute`, `getAttributeNode`, `.attributes`, `Reflect` and `defineProperty` are refused; a `\\u` escape outside a string, template text or regex is refused (it can spell `location`); the host, protocol, port, path, search, hash, `setAttribute` and `attributes` names are refused in `a['host']` form |
| MEDIUM 3: the comment-blanking lexer read `/` after `)` as division, hiding `eval` behind a fake comment | The script is read four ways (a `/` after `)` or `}` as division or regex start) and every rule runs on every reading; findings are the union. `++`/`--` count as the end of an operand. We did not add a JS parser (a dependency change; `pyproject.toml` is not ours to change). Alternative rejected: refuse any rule hit found only in the raw text, which would refuse every comment that says "fetch" |
| MEDIUM 4: `<noscript>` and `<![CDATA[` change what a browser sees as markup versus text | `noscript` joins the forbidden elements; `<![` and `<?` are refused anywhere in a section outside a comment. html5lib/selectolax would give a browser-grade tree, but they need a dependency change; the raw backstop stays |
| LOW 5: the `/_luran/` limit was case-sensitive and allowed `+` and `${}` | The path must be one complete literal (`fetch('/_luran/x')` or ``fetch(`/_luran/x`)``, followed by `,` or `)`), percent-decoded up to three times before looking for `..` |
| LOW 7: a Luran part nested in a plain `<form>` | `luran-part-in-form` |
| LOW 6 (part): unknown attributes on a part | `luran-part-attr`, from the plan 2.3 table |

**Not stopped (the limit of a lexical scan; the CSP is the enforcement and cannot contain navigation):** an assignment hidden in a destructuring target (`({href: a.href} = o)`), `Object.assign(a, {href: u})`, or markup written with `innerHTML`; a script can still build those. What keeps card capture out is the HTML field rules plus the ban on `createElement('input'|'form'...)`; closing the rest means banning DOM-writing APIs outright or a real JS parser, a dependency change for S3/S4 to decide. Also: `innerHTML`, `insertAdjacentHTML` and a created element can still add markup from script that the HTML rules never see (the renderer's CSP still stops scripts, other hosts and form posts); text drawn by CSS `content:` is not read by the identity gate. Banning DOM-writing APIs outright was not asked for and would break ordinary scripts; the follow-up is to decide that with S3's design guide.

## Review round 2, HTML part (Opus review of #306/#307/#308, findings 4, 7, 8, 9)
| Finding | Fix |
|---|---|
| 4: look-alike letters (Cyrillic "а" in "Card") and field labels that are not `<label>` elements | `_plain` folds the UTS #39 confusables table (the one the brand matcher uses) before words are matched. `aria-labelledby` targets are read (text of any element with an `id`). The text just before a field is judged when the field is built for digits (`inputmode=numeric/decimal/tel`, `type=number/tel`) or has no `name`: `<p>Card number</p><input inputmode=numeric>` is a card field. A shop saying "we accept card payments" above `<input name=email>` is untouched |
| 7: `luran-form` `name` and `fields` unchecked | `name` must match `[a-z0-9-]{1,40}` and is required; each field is one of `name,email,phone,message,date,time,number` or `select:a|b|c` (options 1-40 characters, none empty); `submit` is at most 40 and `success` 160 characters. Secret-like fields (`pan`, `cc-number`, `otp`) still report `secret-field-name`/`card-input` instead of the generic `luran-part-attr` |
| 8: Maps iframe path not normalised | a `.` or `..` segment, however spelled (`%2e%2e`, `..%2f`, backslash; decoded up to 3 times), is refused for every allowed frame host |
| 9: `<meta[^>]*refresh` quadratic, deadline only checked between sections | the backstop looks at most 2,000 characters after each `<meta`; `scan_html(markup, deadline=...)` checks the wall clock every 256 tags and returns `scan-budget`; repeated `id`s, `for`s and `aria-labelledby` references are judged once per distinct full text (never cut to a prefix, and no cap on references: a 500-character cut and a 20-reference cap were bypasses of their own). What is bounded instead is the total: 1,000,000 characters of label text judged per section, and the wall-clock deadline, checked on every judgement; over either the section is refused as `scan-budget`, never skipped (a security-review pass found 8,000 `<b id=a>` plus 3,000 `<input aria-labelledby=a>` took 34 s); the walk stops at 40 levels of nesting (each open element with an `id` or `<label>` collected text from every deeper one: 30,000 nested `<span id>` took 22 s, now 0.03 s) |
| (#308 review) text drawn reversed | `<bdo>` is a forbidden element and `unicode-bidi: bidi-override|isolate-override` (stylesheet or `style`) is refused as `bidi-override`: "nigoL knaBTG" reads "GTBank Login" on screen but not to the identity gate. Bidirectional control characters (U+202A-202E, U+2066-2069) are refused as `bidi-override` in markup (raw or as an entity) and in stylesheet strings and identifiers (escapes decoded), at save, not only at publish. Ordinary `dir=rtl`, `<bdi>` and the left-to-right mark are fine |


**Known limit:** text next to a field is only the text node right before it; a field whose label sits further away, has a name, and is not built for digits is judged by its name, `id`, `placeholder`, `aria-label`, `title`, `label` and `aria-labelledby` as before.

## What the scan does not prove (read before relying on it)
- It is lexical, not a sandbox. `window['ev'+'al']` and `document[k]` are refused as computed access, but JavaScript has endless ways to hide a call; **the CSP is the enforcement** (no `unsafe-eval`, `connect-src 'self'`, `form-action 'self'`, `default-src 'none'`). Test the renderer's CSP against the hostile fixtures (S2 T3).
- `document tags` (`<script>`, `<style>`, `<head>`, `<body>`, `<html>`) are already a **contract error** (`html_forbidden_tag`), so on the normal path the contract refuses them before the scan runs; the scan's `inline-script`/`external-script`/`forbidden-element` rules are a second wall for a bundle built without validation, and in a patch they surface as `invalid_bundle`.
- A comment is never scanned for markup (a browser ignores it), but a literal `<script` inside a comment or a `<textarea>` is refused anyway (the raw backstop errs towards refusing).
- Prose that contains a rule's words is fine (`JavaScript: the good parts`), but code samples shown in a page (`&lt;button onclick=...&gt;`) can trip the handler backstop: the model has to describe them instead.
- Field names are matched as words. A field named `business-card` is refused (`card`); `pincode` is not (`pin` is a whole word only).

## Patch application: error codes
`missing_section`, `missing_page`, `duplicate_id` (ids are unique across layout and every page), `duplicate_page`, `bad_reorder` (must be a permutation of the page's sections), `last_page` (the home page cannot be removed), `last_section` (a page keeps at least one section), `too_many_ops` (more than 40), `empty_patch`, `invalid_bundle` (the result breaks the contract, for example 13 pages), `unsafe_bundle` (the result fails the scan; `PatchError.findings` lists them). `PatchError.op_index` says which op failed. `set_layout` distinguishes an absent part (unchanged) from `null` (removed).

## What's involved
- New: `app/site_builder/bundle/{__init__,model,urls,css_rules,js_rules,html_rules,scan,patch}.py`.
- Changed: `scripts/sync_site_contract.py` (also vendors the bundle schema and corpus), `app/site_builder/contract/SOURCE.json`, new `app/site_builder/contract/schema/bundle-v1.schema.json`, `tests/site_builder/bundle_corpus/` (vendored, never hand-edited).
- Tests: `tests/site_builder/test_bundle_{model,contract_parity,scan,scan_urls,scan_css,scan_js,patch}.py`; fixtures `tests/site_builder/fixtures/hostile_bundles/*.json` (hostile, one rule each, `expected` lists exactly the rule) and `fixtures/clean_bundles/` (4 clean sites and the clean twins), written by `python -m tests.site_builder.make_bundle_fixtures`.

## Verification
- `ruff check app/` and `black --check app/` clean (the CI commands, pinned toolchain).
- The bundle tests (about 460) pass locally: every hostile fixture is refused with exactly its rule, every clean twin and the 4 corpus sites pass with no findings, the 4 valid and 50 invalid corpus bundles match, patch ops are atomic and pure. CI runs the full suite.

## Operate / roll back
Part 1 serves nothing and migrates nothing: revert the PR (part 2 stores and serves bundles, see below). When S3/S4 wire it, a scan or patch failure is data (`Finding`, `PatchError`), never an HTTP 500.

## Follow-ups
- `save_bundle_version` now scans before it takes the site row lock (round 2, finding 9). `restore` and `publish` still re-scan under the lock because they read the target version inside it; the 10 s scan budget bounds the hold. Moving them needs the target read before the lock: do it if restore latency shows up.
- Re-sync the vendored contract whenever luran-sites changes it (`python scripts/sync_site_contract.py <luran-sites>`; `SOURCE.json` now names the merged luran-sites `main` commit `8c59a28`, and the files were identical to the PR #17 branch commit used first).
- Consider `tinycss2` and `html5lib` (the plan's choice): a browser-grade HTML5 tree builder would let the backstop go. Needs a dependency change.
- S2 T3 must prove the CSP stops the hostile fixtures in a real browser; S3's design guide should tell the model the literal-path rule for `fetch`/`import`.

## Part 2: storing, restoring and publishing bundles (PR `feature/bundle-storage`, stacked on part 1)

**What shipped:** migration `sb26_site_bundles`, `SiteService.save_bundle_version` (stale-base check, scan, store, move the draft head), bundle-aware `restore` and `publish` (the runtime pin), `SITE_PARTS_HASH`, and the public payload keys `bundle` and `partsHash`.

### Storage (migration `sb26_site_bundles`, one head, reversible)
| Change | Why |
|---|---|
| `site_versions.bundle jsonb null` | the chat-built site. `spec` stays for the wizard path until it is retired |
| `spec` becomes nullable + `ck_site_versions_content`: `(spec IS NULL) <> (bundle IS NULL)` | a version holds exactly one of the two; the database refuses none or both |
| `parts_hash varchar(64) null` | the parts-runtime build a PUBLISHED version loads, pinned at publish |
| `base_version_id uuid null` FK `site_versions` ON DELETE SET NULL | the head the edit was made on (what the stale check compares) |
| `message_id uuid null`, no FK | the chat message that caused the version; the chat tables do not exist yet |
| trigger `site_versions_immutable` replaced | `bundle`, `parts_hash`, `base_version_id` can never change once written (a base may become NULL: that is what ON DELETE SET NULL does when an old version is pruned) |

JSON `None` must be SQL NULL, or the CHECK sees `'null'::jsonb` as a value: the columns use `JSONB(none_as_null=True)` (`OPTIONAL_JSON` in `app/db/models/site.py`).

### Behaviour
| Call | Result |
|---|---|
| `save_bundle_version(..., base_version_id)` | `base_version_id` must equal the site's draft head (`None` for a site with no version yet). Otherwise **409 `site_changed`** with `current_version_id`, and nothing is stored. The bundle is re-validated (**422 `invalid_bundle`**, `errors: [{code, path}]`) and re-scanned (**422 `unsafe_bundle`**, `findings: [{rule, page, section_id, message}]`) on every save, whatever the caller already did. Stores the version (`spec=NULL`), links parent and base, moves the draft head, prunes like any version |
| `restore(version)` for a bundle version | a NEW head copying that bundle (history is never rewritten). The old bundle is checked against today's contract and scan: if it no longer passes, **422 `version_not_restorable`** (with the invalid/unsafe detail) |
| `publish()` for a bundle draft | publishes a version with `parts_hash` set. If the draft already carries the current pin it is published as is, else a new SYSTEM version (note "Published") copies the bundle with the pin. A second publish of the same draft is a no-op. Spec sites are untouched |
| `SITE_PARTS_HASH` | the runtime build to pin (6 to 64 of `A-Za-z0-9_-`). Empty is allowed only in dev/test (nothing pinned); anywhere else, or a malformed value, refuses the publish: **503 `parts_runtime_unavailable`**, nothing published |
| public payload (`public.build`) | always has `bundle` and `partsHash`. Published: the pinned `parts_hash` (a later change of the setting does not touch a live site). Draft preview: the current `SITE_PARTS_HASH` (or null). Spec sites: both null, and `spec` is null for a bundle version. The renderer's schema is not strict about extra keys, so spec sites are unaffected |

### Involved
`alembic/versions/sb26_site_bundles.py`; `app/db/models/site.py` (columns, CHECK, `IMMUTABLE_VERSION_FIELDS`); `app/core/config.py` (`SITE_PARTS_HASH`); `app/site_builder/errors.py` (`SiteChanged`); `app/site_builder/service.py` (`save_bundle_version`, `_checked_bundle`, `_restore_bundle`, `_pin_bundle_for_publish`, `_parts_hash_for_publish`, bundle-aware `move_draft`, `version_dict`, `list_versions`); `app/site_builder/public.py`; tests `tests/site_builder/test_bundle_storage.py` (43) and `tests/migrations/test_sb26_site_bundles.py` (6, on a real Postgres: single head, round trip, CHECK, trigger).

### Verification (part 2)
- 43 storage tests and 6 migration tests pass; the 177 existing tests of the files this touches (versions ledger, public API, sites API, review fixes, vendoring, cleanup, sb10 and sb25 migrations) still pass. CI runs the full suite.
- Migration: upgrade, downgrade (spec versions kept, bundle versions deleted, site pointers SET NULL) and upgrade again on a scratch Postgres; the trigger refuses `bundle`/`parts_hash`/`base_version_id` edits and allows notes and the ON DELETE SET NULL of a pruned base.
- The 4 clean corpus sites save and publish through the service.

### Operate / roll back (part 2)
- **Config:** set `SITE_PARTS_HASH` to the deployed parts-runtime build before any bundle site is published outside dev/test (S2 owns the build; the value is its hash). Not set: publishes of bundle sites answer 503, spec sites are unaffected. Nothing writes bundles until the chat stream (S3/S4) calls `save_bundle_version`.
- **Roll back:** `alembic downgrade sb25_site_custom_domains`. It is **lossy**: versions that hold a bundle are deleted (they cannot exist where `spec` is NOT NULL), and sites pointing at them lose their draft/published pointer. Spec sites are untouched. Revert the code with it.

### Follow-ups (part 2)
- (Done in part 3.) Abuse and brand gates for bundles: see below. The QA gate, the account-state gate and the daily cap live in the endpoint and apply to bundle sites unchanged; the QA client itself still has to be built.
- A production start-up check for `SITE_PARTS_HASH` (like the QA gate's) so a missing value fails at boot, not at the first publish.
- `message_id` gets its FK when the chat messages table exists.
- **TODO (S4, when slots are set):** a slot's `source.ref` (an upload or offering id, `model.py` `SlotFilled`) is only a string of up to 200 characters here. When S4 sets a slot, it must check that the ref belongs to the SAME tenant (and site), or one tenant's bundle could show another's upload or offering. Nothing sets a slot yet, so nothing is exploitable today; do not build it before S4.
- The `luran-chat` element needs the chat key in the public bundle payload (S3/S4).

## Part 3: the identity (brand impersonation) gate for bundles (PR `feature/bundle-publish-gates`, stacked on part 2)

**What shipped:** a chat-built site meets the same identity gate a spec site meets, at publish, at preview-link minting and when a preview is served. Same refusal: **422 `brand_not_allowed`** with `where` (up to 10 places), and the same message.

**Why:** the spec path ran `require_clean_identity` on the spec's name, address, meta, headings and so on; a bundle has none of those fields, so a bundle publish skipped the gate entirely (an automated review found it): a site "GTBank Online Loans" could go live from a bundle.

| Decision | Why |
|---|---|
| Text comes from `brands.identity_texts_of_bundle` (reads each section with `bundle/text.py`) and goes through the unchanged matcher `brands.check_fields` | one policy, no second matcher to drift. The staff exemption `SITE_BRAND_EXEMPT_TENANTS` works the same |
| Read: the site name and address (from the site row), meta title and description, page addresses, titles and descriptions, header, footer and every section's visible text, plus `alt`, `title`, `aria-label`, `placeholder`, `value`, `label` and the label-like attributes of Luran's elements (`name`, `label`, `title`, `heading`, `text`, `fields`...), plus slot alts | what a visitor, a screen reader or a search engine reads |
| Lead texts (a bare brand counts): site name, address, meta title, page addresses. Everything else is "soft": a brand needs an impersonation word beside it ("Official GTBank Login") | the spec path's rule. "Order on WhatsApp", "We accept Paystack", "Pineapple Farm" pass |
| One block of text per element, inline tags do not split ("Pay<b>pal</b>" reads "Paypal"); comments, scripts and styles are not read | a visitor sees "Paypal"; a comment is never shown |
| A second, tag-stripped read is added only when it holds words the parser's read lacks (a malformed comment a browser ends early, `--!>`) | parser/browser differences can only add text to check, never hide any |
| Past 3000 blocks the rest is read as one text; any text longer than the matcher's 20,000-character limit is handed over in overlapping pieces (400 characters of overlap) | a long page, or one huge paragraph, cannot push a brand out of reach (an automated review found the matcher silently ignores text past its limit); any run of four or more non-letter characters (punctuation, underscores, spaces, in any mix) becomes one space first, so padding cannot push two words of a name into different pieces (single separators stay, so `F.I.R.S` and `p@ypa1` read as before). The matcher's own 300-character windows still limit how far apart two words can be and be seen as one name: unchanged from the spec path |
| Every text attribute of a Luran part is read: `name fields submit success category message label prompt`; `layout limit cta zoom` are structural. A test fails when `PART_ATTRIBUTES` (the scan's allowlist) gains an attribute that is in neither set | the parts runtime renders these as visible text |
| Checked at: `SiteService.publish` (before the runtime pin, so a refusal stores nothing), preview minting (`SiteService.require_clean_version_identity`, used by the endpoint) and `public._preview_block` (a token minted earlier does not outlive a changed identity) | the three places the spec path checks |
| Not checked at `save_bundle_version` or `restore` | the spec path does not gate saving either: a refused draft can be fixed by the next chat edit, and the gate runs before anything goes live or is previewed |

**There is no separate "blocked category" gate on the spec publish path** (the only content gate there is the brand/identity one, plus the account-state gate, QA seam and daily cap in the endpoint), so none was added for bundles.

**Verification:** `tests/site_builder/test_bundle_publish_gates.py` (30 cases): a bank bundle and a bank spec site are refused with the same status and code; each text source above (visible text, alt, title, placeholder, submit value, label attribute, a luran element's name, slot alt, header, footer, meta, page title, page address, site name); disguises (split by inline tags, look-alike letters, zero-width and Cyrillic characters, `--!>` comments); honest copy and the clean corpus sites still publish; exemption; a very long page; preview blocked and minting refused. The abuse-gate, storage, public API, preview and sites API tests still pass.

### Round 2 (Opus review): what the gate reads and when it refuses

| Finding | Fix |
|---|---|
| 5: only an impersonation word right beside a brand counted ("GTBank Internet Banking Login", "Sign in to Paystack" passed) | For banks, payment services and regulators (`FINANCIAL`), a sign-in or verification word (`login logon signin verify verification portal`, `sign in`, `log in`, `sign on`, `internet/online/mobile/digital banking`) within 4 words either side refuses (`NEAR_*` in `brands.py`; the spec path gets the same rule). Weak words are NOT added: `account`, `wallet`, `refund`, `secure`, `tracking` are ordinary in "pay to our GTBank account", "secure checkout by Paystack", "refunds via Paystack", so the review's "account / wallet" are covered only when a sign-in word comes with them ("PayPal Account Sign In", "Opay Wallet Sign In" refuse; a bare "Opay Wallet" heading passes). Non-financial brands are untouched: "Sign in with Google" passes |
| 6: text the visitor sees but the reader missed | Read now: `<template>` content, every `data-*` value (CSS `attr()`), every string in the stylesheet and `style` attributes (`content`, `quotes`, `list-style-type`, counter symbols), read with the scan's own CSS tokenizer in one linear pass (so comments, escapes, unterminated strings, unquoted and bad `url()`s, `\"` outside a string mean what they mean to a browser; adjacent strings of a declaration are also joined; `url()` strings are skipped; no cap: past 500 the rest go in one text), more inline tags (`ins del label ruby ...`), neighbouring short single-word blocks joined with and without spaces (`<div>GT</div><div>Bank</div>`), and a second read that drops hidden elements (`hidden`, `display:none`, `visibility:hidden`, `opacity:0`, `font-size:0`, transparent colour, pushed off-screen; by `style`, or by a class or id a stylesheet rule hides) so filler cannot sit between the halves of a name. The read with hidden text kept stays, so hiding a whole brand does not help. `bdo` and `unicode-bidi: bidi-override` are refused by the scan (`bidi-override`, part 1) |

**Known gaps:** a brand in running copy with no impersonation word near it passes by design (the spec policy); text built by the page's JavaScript is not read (the parser-based scan, when it lands, can feed its string literals here); `::before` text from a selector the hiding detection does not understand (`:nth-child`, attribute selectors) is read in the keep-hidden read only; an image whose pixels say "GTBank" is not read (a human or the report link is the backstop).
