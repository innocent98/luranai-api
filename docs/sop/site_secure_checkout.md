# SOP: checkout on a secure address

**Built 2026-12-31, not merged, not deployed, not yet tried against a real edge, DNS or Paystack.**

## What shipped
Buyers no longer type their details into a page that carries the shop's or the AI's script and CSS. Checkout moved to a
second, Luran-written address per site, served as plain HTML forms with no JavaScript.

| Repo | Branch | Commits |
|---|---|---|
| `luran` (API) | `feature/site-secure-checkout` (on `feature/site-own-address`) | `f2174ad9`, `113295b6`, `180d2619`, `1be607d4`, plus the docs and capture commit |
| `luran-sites` (renderer) | `feature/site-secure-checkout` (on `feature/custom-domain-edge`) | `e927e52` to `7e1bbc8` (the last is the edge check, evidence and server notes) |

## Why
A site's public pages run code the owner or the AI wrote. Any of it could read the name, phone and address a buyer typed.

## How
| Decision | Why |
|---|---|
| Two host shapes only: `<slug>--secure.<sites domain>` (always) and `secure.<domain>` (active custom domain) | a slug can never contain `--`; the platform wildcard certificate already covers the first |
| One function maps a secure host to a site (`secure_hosts.resolve_secure_host`) | checkout, the certificate list and `checkout_url` cannot disagree |
| Checkout is accepted only on a secure host; return pages on both | a page with tenant code cannot create an order; a paid buyer can always read it |
| `checkout_url` uses `secure.<domain>` only once its record **and** certificate are seen | carts never go to a name that would show a browser error |
| The page sends `expected_total_minor` / `expected_currency`; a difference is 409 `price_changed` | nobody is sent to pay a total they were not shown. Compared only, never used to price |
| `www.<rest>` gets no `secure.<rest>` when another tenant has or holds `<rest>` | the `secure.` record lives in the bare domain's zone |
| `secure`, `secure-*`, `*-secure` slugs and `--secure` domains are refused; `secure-<brand>` is still offered other addresses | they read as a checkout host |
| A renamed site's old `--secure` host keeps resolving | a buyer paying during a rename still sees the order |
| While the record is there without a certificate: recheck every 5 minutes; serving: hourly | carts are sent there, so a deleted record must be noticed |
| A serving `secure.` name is dropped only after "no record" twice, at least 5 minutes apart (`dns_report.secure_missed_at`; the sweep runs every minute, see `site_builder_custom_domains.md`, "Faster automatic checks"; not yet deployed). If our own target cannot be fully looked up, an address record is `unknown`, not `missing` | the edge deletes a delisted certificate; a DNS host move or a resolver fault is not proof |

Rejected: a separate Luran checkout domain for every shop (the shop's own name matters to buyers); reusing tenant theme
CSS on the secure pages (that CSS is the thing being kept out).

## What's involved
No migration, no new setting.

* **API:** `app/site_builder/secure_hosts.py` (new), `orders.py` (`parse_expected`, `checkout_config`), `domains.py`
  (`_note_secure`, certificate list, rechecks), `dns_check.py`, `domain_policy.py`, `hosts.py` (`hold_blocks`),
  `slugs.py`, `reports.py`, `app/api/v1/endpoints/site_checkout.py`, `site_public.py` (`GET /public/sites/secure-host`).
* **Renderer:** `src/secure/*`, `src/proxy.ts`, `src/parts/{checkout,cart,pay,config}.ts`, `src/api/client.ts`,
  `src/app/lsb/secure-*`, `public/parts/`, `deploy/edge-rehearsal.sh`.
* **Docs:** FE guides `fe-integration-guide-site-payments.md` (2a, 4, 4a, 5, 7a, 7b) and `-site-domains.md`; captures
  `docs/fe-integration-captures/site-secure-checkout/` (`scripts/capture_site_secure_checkout.py`).

## Verification
* API: related site-builder test files passed (1124 after the security fixes); the full suite is CI's.
* Renderer: touched test files (`src/secure`, `src/proxy*`, checkout), type check and eslint passed.
* Captures from the API running on localhost with Paystack, DNS and the certificate probe faked.
* Renderer against its mock API: HTTP captures and screenshots of the whole way (`luran-sites`
  `docs/evidence/site-checkout-part/`), and the new rehearsal assertions run against `next dev`.
* Opus security review of the slice: no Critical; its findings and the `www.` issue were fixed, then re-reviewed.
* **Not done:** real edge and certificate for a `secure.` name, real Paystack round trip through the secure pages
  (including that its page does not redirect on to another host, which `form-action` would block), Safari and Firefox,
  the nginx rehearsal (runs in CI only).

## Operate
1. **Deploy the API and the renderer together.** A new API refuses checkout on public hosts; a new renderer needs the
   API's `secure-host` lookup and `checkout_url`.
2. **Then republish every staging site with a shop.** An already published page is pinned to the old checkout script:
   its Pay button gets 410 `checkout_moved` until the site is published again. Production has no site-builder sites.
3. Platform addresses need nothing new at the edge: `<slug>--secure.<sites domain>` is one label under the existing
   wildcard. Own domains need the certificate script (`luran-sites` `docs/runbook/custom-domains-edge.md`).
4. If `SITE_CHECKOUT_CALLBACK_TEMPLATE` is set anywhere, it must keep `{host}`, or Paystack returns buyers to the wrong
   place. Check staging.
5. Before release, check staging for a site whose address is now refused (`secure`, `secure-...`, `...-secure`); it keeps
   working, but `secure` itself should be renamed.

**Roll back:** revert both repos' merges together, redeploy both, republish the sites published since. No data to undo:
orders are unchanged. `secure.` certificates are removed by the script once the names leave the list.

## Follow-ups
* Items priced "from" or on request show as payable and are refused only at Pay: needs a price mode in the public data,
  before any real shop (planned with product options).
* TLS recheck has no backoff (5 minutes for as long as a certificate fails); back off to 1 hour after a day.
* The domain sweep takes at most 50 rows a run (3 of one tenant), a run a minute, and starts none after 40 s: about
  3000 rows an hour with fast lookups, far fewer with slow ones. Unfinished claims share that room, so hourly rechecks slip when it is full.
* A `www.` shop whose bare domain is another tenant's still reads `records.secure.status = ok`, with no explanation.
* A custom domain removed before it was ever active leaves no hold, and holds end after 60 days (accepted: it also
  needs a leftover `secure.` record and proof of `www`).
* Three or more clicks on Pay can use up the 6 checkouts a minute one visitor may make.
* Which plans include the shop is the owner's decision; gating is unchanged.
* `tests/site_builder/capture_site_naming_checkout.py::test_capture_naming` fails since address renaming shipped (it
  expects a published site's address to be locked). Older than this change; its naming captures are stale.
