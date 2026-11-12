# Held-back knowledge files (not for upload yet)

Files in this folder describe features that are **not confirmed working for tenants in production** (state of 2026-11-12). They are kept outside `luran-knowledge-docs/` so they are not uploaded with the main set. Never describe these features as available.

To release a file: confirm its condition below, re-read the file against the live product, move it into `luran-knowledge-docs/`, add it to `README_index.txt` (and to the glossary or FAQ where it fits), then upload it by hand with the rest. Do not upload this README or `_conditions.txt`.

| File | Must be confirmed first |
|---|---|
| `explore_location_chip_customer_app.txt` | The Explore location chip works in the production customer app. `luran-chat` `origin/main` contains the code (stage merged into main 2026-11-12), but it is behind a build-time flag set in the Vercel project, and nobody has confirmed the flag value or a real signed-in customer on production. Check: sign in as a customer on the production customer app, see the location chip in the left menu, pick Nigeria > state > city, reload, and the choice stays. Details in `_conditions.txt`. |
| `voice_chat_pending.txt` | Owner decides to roll voice chat out and tenant grants are switched on. Voice runs on staging; grants are deliberately off (owner decision 2026-10-13). |

## Already moved into the main set (no longer pending)

- Knowledge Writer ("Write with AI"): live in production per the owner (2026-11-12) and described in `knowledge_writer_guide.txt`.
- USD / international billing: live since 2026-11-09 and described in `usd_pricing_and_international_billing.txt`.

## Not written at all (not built)

Explore ranking and personalisation, channel reactions, shares and message-share on posts (planned B1 and B2 only). Customer location is saved but does not change the order of Explore; the main customer-app guide says so plainly.
