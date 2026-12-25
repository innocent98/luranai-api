# Site Builder: builder layout, page selector and full screen (2026-12-25)

**What shipped.** Three fixes to the chat-first website builder's layout after Adebayo used the Q4 pass on staging and was not satisfied. Dashboard PR [innocent98/luran-dashboard#188](https://github.com/innocent98/luran-dashboard/pull/188) (`feature/builder-layout-fullscreen`, into `staging`, open, not merged). **Nothing changed in this (backend) repo or in the renderer**: no endpoint, no migration, no config. Dashboard-side record: `docs/sop/builder_layout.md` there (it also lists the files and the test names). Follows `docs/sop/site-builder-builder-ux.md`.

## Why (what Adebayo reported)

| Complaint | Cause | Fix |
|---|---|---|
| "Hide menu" hides the app menu but the builder's own Websites panel stays fixed, so chat and preview still do not get the width | The folded preference only touched the dashboard sidebar; the websites list was a fixed 252 px column that became a drawer only under a container width (1199 px on a website), so on a laptop it never folded | The app menu and the websites list are one **rail**, folded by the same top-bar button and the same remembered choice. Folded, only the chat and the preview remain; a button in the page header opens the websites list as an **overlay drawer** (never pushes content; Esc, scrim, focus in and back) |
| A long row of page tabs across the preview is not professional | Tabs grow with the page count (up to 12 pages) | One **compact page selector** (a native select, so a combobox for keyboard and screen readers) in the preview toolbar next to Select / Browse and the device buttons; it follows links followed in Browse |
| No way to see the site as a visitor does | n/a | A **Full screen** button: the site alone, edge to edge, no builder chrome |

Also: the Select / Browse hint text is shorter.

## How (decisions)

* One preference, two consumers (`luran:builder:app-menu`): no new key and no migration; someone who had the menu open keeps both open. Rejected: a second key for the websites list (that is the "two menus" problem again).
* Folded rail reuses the narrow-screen drawer CSS at every width; the drawer is `visibility: hidden` while closed so Tab cannot reach it.
* Page selector is a native `<select>`: keyboard, touch wheel and screen readers for free, search-free as asked. Rejected: a Radix menu (more to get wrong on a phone).
* Full screen uses the browser Fullscreen API on the preview, with a CSS fallback (`position: fixed; inset: 0`) where it is unavailable (iPhone) or refused. The same frame is kept (no reload). In full screen the page is laid out at the window's size, the toolbar (page selector, mode switch, **device buttons**) is hidden, and the mode is forced to Browse so links work; the toolbar's choice returns afterwards. Esc, a floating Exit control (fades in on entering, along the top edge and on focus) or the browser leaving full screen all exit.

## What's involved

Dashboard only: `ChatBuilderShell.tsx`, `PreviewPane.tsx`, new `useFullscreen.ts`, `B2BDashShell.tsx` (button labels), `chat-builder.css`; tests `ChatBuilderShell.rail.test.tsx`, `ProjectView.test.tsx`, `B2BDashShell.menu.test.tsx`; screenshots and `capture.mjs` in `docs/evidence/builder-layout/` there. Backend and renderer: none.

## Verification

* Dashboard: `tsc --noEmit` and `eslint` on the touched folders clean; vitest on the touched folders (108 tests) pass; the full suite is left to CI.
* Browser check on the dev mock (no backend, no staging login): the left rail folds in one click (chat from 258 px to 0 px from the left, preview 772 px to 1030 px), the drawer opens over the page, the choice survives a reload, the selector follows a link followed in Browse, full screen fills 1440 x 900 with no toolbar, divider width 520 px kept after a reload, phone and tablet frames 375 and 768 px.
* **Not verified:** a real staging session, the browser's native full screen in a real browser (the headless run shows the CSS form; the native path is covered by a test with a mocked API), a real phone, Safari.

## Operate / roll back

Nothing to run or deploy on the backend. Reverting the dashboard PR restores the Q4 layout; the stored keys are unchanged.

## Follow-ups

* In the CSS form of full screen, once focus is inside the site, Esc goes to the site; use the exit button (the browser's own full screen takes Esc itself). The renderer bridge could forward Esc to the page.
* The websites list is now folded by default too (same default as the menu); the header button is the way back.
