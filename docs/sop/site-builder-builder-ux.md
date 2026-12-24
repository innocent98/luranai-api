# Site Builder: builder UX pass (2026-12-24)

**What shipped.** Six fixes to the chat-first website builder, found in Adebayo's staging walk-through. Dashboard PR [innocent98/luran-dashboard#187](https://github.com/innocent98/luran-dashboard/pull/187) (`feature/builder-ux`, into `staging`, head `b58612a`), renderer PR [innocent98/luran-sites#31](https://github.com/innocent98/luran-sites/pull/31) (`feature/builder-preview-nav`, into `main`, head `d5df902`). **Nothing changed in this (backend) repo**: `ProjectOut.pages` already carried what the dashboard needed. Dashboard-side record: `docs/sop/builder_ux.md` there; renderer-side: `docs/sop/builder-preview-nav.md` there.

## Why (what Adebayo reported, and the cause)

| Complaint | Cause | Fix |
|---|---|---|
| The app menu eats space on the builder | Nothing folded the sidebar | Menu folded by default on the website routes, a labelled toggle re-opens it, choice remembered |
| Chat and preview have a fixed split | A fixed grid column | Draggable, keyboard-accessible divider, width remembered (300 to 720 px) |
| Pages hard to switch; preview links do nothing | The API returned `pages: [{path,title}]` but the dashboard type dropped it, so the switcher relied on a per-tab session store. The preview bridge also swallowed **every** click in a section, including header and footer links | Page tabs from the project's own list; a Select/Browse switch (`luran:mode` message) so Browse lets links navigate and the tab follows the page |
| Click-to-select only ever picked the header | Not reproduced on the real staging site. Reproduced in a browser test: an element inside the header markup but outside the header's box (a fixed or full-bleed layer) makes `closest()` return the header | Renderer bridge resolves the section from the pointer position (`elementsFromPoint`), keyboard clicks excepted. Dashboard payload handling checked and correct (four distinct picks in a test) |
| No real mobile preview | The device toggle only scaled the frame | Frame at the true width (phone 375, tablet 768, desktop fills) with a width label, so the site's `luran-nav` hamburger shows |
| Publish dialog stale after publishing; "Live, changes not published" badge | `usePublish` and `useUnpublish` updated only the old `siteKeys` cache; the builder reads `chatKeys.project` | `adoptSiteIntoProject` writes the returned site into the builder cache and invalidates project, projects and versions |

## How (decisions)

* Preferences live in `localStorage` through `useSyncExternalStore` (`luran:builder:app-menu`, `chat-width`, `preview-device`); no server setting, because they are per browser.
* The divider sets a CSS variable while dragging and commits on release (no re-render per pixel).
* Select/Browse is a message to the page, not a dashboard-side guess: the renderer decides what a click does. An older renderer ignores `luran:mode` and behaves as before, so deploy order does not matter.
* Page tabs only show for known pages (from the project list); a `luran:ready` from the frame can move the tab only to a known page (a forged page is ignored).
* Rejected: changing the backend to add a pages endpoint (already there); a separate "browse" window (the Browse switch is cheaper).

## What's involved

Dashboard: `app/lib/chat-builder/layout-prefs.ts`, `SplitDivider.tsx`, `PreviewPane.tsx`, `ProjectView.tsx`, `chat-builder.css`, `B2BDashShell.tsx`, `useChatBuilder.ts` (`adoptSiteIntoProject`), `PublishDialog.tsx`, `client.ts` (`readPages`), `types.ts`, `view-model.ts`, mock adapter. Renderer: `src/bridge/preview-bridge.ts` and the rebuilt `public/parts/preview-bridge.js`. Backend: none. No migration, no config, no new env.

## Verification

* Dashboard: `tsc --noEmit`, `eslint` on touched folders, vitest on the touched folders (231 tests). The publish-refresh test was shown to fail with the fix removed.
* Renderer: bridge browser tests 9 of 9 (the browse and covering-layer tests fail on the old bridge), typecheck, eslint, `check:parts`.
* Dashboard mock-mode screenshots (menu folded and open, divider drag and reload, three distinct selections, Browse following a link, phone and tablet frames, publish dialog after publish): `docs/evidence/builder-ux/` in the dashboard repo.
* CI: renderer PR checks green on the pushed head; dashboard PR runs the Vercel build (pending when this was written).

## Not verified

* Against the real staging site or a real LLM-built page: the header-only pick was **not** reproduced there; the cause is a reproduced hypothesis, not a confirmed one. Re-test after deploy by clicking three different sections of a built site.
* A real phone; the new renderer image is not deployed (Select/Browse and the position-based picking need it; the dashboard parts work without it).
* The full test suite and `next build` locally (CI's job).

## Operate / roll back

Revert the dashboard PR (UI only). The renderer change is additive; reverting it returns the old click behaviour. Users can clear the three `luran:builder:*` keys to reset layout.

## Follow-ups

* Re-walk on staging after both deploys (three section picks, Browse across pages, phone hamburger, publish then reopen the dialog).
* Dashboard PR #186 (pictures UI) touches nearby files; a trial merge is clean. Rebase on `staging` after it merges.
