# FE integration guide: site bundles (chat-first Site Builder)

> **STATUS: STUB. Real captures pending.** Nothing in this file has been captured from a running app yet.
> The shapes below are copied from the code (`app/site_builder/errors.py`, `app/site_builder/service.py`),
> **not** from live responses, and are marked as such. Do not build against anything here until the
> chat endpoints (S3/S4) ship and this guide is regenerated from real captures
> (`docs/fe-integration-captures/`). Every row in the verification table is "not verified live".

## What this is
The chat-first builder stores each site version as a *bundle* (pages of sections, one css file, one js file) instead of the wizard's spec. No endpoint creates a bundle version yet: these are the error shapes the chat edit endpoints will return when they are wired, so the FE can plan for them.

## Errors the FE must handle (shapes from code, not captured)

### 409 `site_changed` (a stale edit)
Another tab, a restore or a publish moved the site on while this edit was being made. Nothing was stored.
```json
{
  "code": "site_changed",
  "message": "The site changed since you started this edit. Reload and try again.",
  "current_version_id": "<uuid-placeholder>"
}
```
**UX:** do not show a raw error. Reload the site at `current_version_id` and tell the user the page changed under them; retry the edit once on the new head, and only if the user still wants it. `current_version_id` is `null` only if the site has no version.

### 422 `invalid_bundle`
```json
{
  "code": "invalid_bundle",
  "message": "The site content is not valid.",
  "errors": [{ "code": "<contract-code-placeholder>", "path": "<path-placeholder>" }]
}
```
At most 25 errors. Codes are the contract's (`duplicate_section_id`, `total_too_large`, ...).

### 422 `unsafe_bundle`
```json
{
  "code": "unsafe_bundle",
  "message": "The site content did not pass the safety check.",
  "findings": [{ "rule": "<rule-placeholder>", "page": "<path-placeholder>", "section_id": null, "message": "<text-placeholder>" }]
}
```
At most 25 findings. `page` is a page path, or `layout`, `css`, `js`, `bundle`; `section_id` is null for non-markup findings. The rule names are in `docs/sop/site-bundles.md`.

### 422 `version_not_restorable`
Restoring a bundle version that no longer meets today's rules. Same `errors` or `findings` extra as above, with `code: "version_not_restorable"` and the message "That version no longer meets the current site rules."

### 503 `parts_runtime_unavailable`
Publishing a bundle site while the server has no valid parts-runtime build configured. Nothing was published. Message: "Publishing is unavailable right now. Please try again later." **UX:** show it as a temporary problem; do not offer a retry loop.

## Field-nesting traps (from code)
- A version now has `spec` **or** `bundle`, never both: the other is `null`. Version dicts gain `base_version_id` and `parts_hash` (null until published).
- The public site payload always has `bundle` and `partsHash` keys (`null` for wizard sites); `spec` is `null` for a bundle site.

## Verification table
| Claim | Status |
|---|---|
| 409 `site_changed` body | not verified live (shape from `SiteChanged`; unit-tested at the service layer only) |
| 422 `invalid_bundle` / `unsafe_bundle` bodies | not verified live |
| 422 `version_not_restorable` body | not verified live |
| 503 `parts_runtime_unavailable` body | not verified live |
| Public payload keys `bundle`, `partsHash` | not verified live (asserted in `tests/site_builder/test_bundle_storage.py`) |
