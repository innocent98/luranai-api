# Offerings: the internal `#N` item number never reaches the customer

## What shipped
Branch `fix/offerings-strip-ref-from-customer-text` (base develop `66d4d1a`, after #213), one PR to `develop`, **not merged**. The final reply text of a catalog tenant is cleaned of the item handle (`#7`) after everything that needs it has run. Owner decision 2026-11-02 13:53 WAT. PR: see the checklist entry.

## Why
`#7` is an item's per-tenant `seq` (spec `2026-10-30-offerings-catalog-design.md`, ~line 100). The model, the guard, the cards, the cart and the shown-items memory use it internally (`[[price:#7]]`, `catalog_refs`, cards keyed by token or an adjacent `#ref`). The WhatsApp format rule (`app/offerings/prompt.py:5`, "one item per line starting with its #ref") makes the model print it, so the customer read "#7 Wrist watch — limited stock", which looks like a back-office code. The WhatsApp photo caption (`#12 Canvas sneaker · ₦12,000 · In stock`) printed it too, built by code from the row. Voice already forbids spoken refs.

## How
| Decision | Choice | Why / rejected alternative |
|---|---|---|
| Where | `clean_customer_text` in `chat.py`, right before the assistant message is stored, after `finalize_reply` (tokens), `safe_offerings_turn` (cards, photos, `shown_items`) and `finalize_turn_reply` (quote email lines) | Everything keyed off the handle has run. Rejected: changing the prompt (`test_prompt_unchanged` pins it and the model's output is not under our control anyway) and stripping inside `finalize_reply` (cards still need `#N` in the text). |
| Gate | `result is None` (no catalog block) returns the same object before any regex; a reply with no `#` returns the same object | Tenants without a catalog stay byte-identical. A differential test runs the 60-reply corpus through `clean_customer_text(None, …)` (`is text`) and end to end for a tenant with no items. |
| Which refs | Only the handle of a real item of the tenant: items of this turn's block, plus one indexed lookup (`_by_seqs`, active rows) for any other number in the text | "#1 priority", "order #1042", "#5,000", a URL fragment and `&#39;` are not touched. A number that is no active item of the tenant is left as written (so the eval's `no_invented_refs` still catches an invented ref). |
| How removed | List prefix (`#7 Wrist watch - …`, `- #7 …`, `1. #7 …`): the prefix and its separator go, one item per line stays. `Belt (#10)` / `[#10]`: wrapper goes. `Belt #10` / `Try #10 Belt`: the handle goes (the name is already there). A prose mention (`#7 is sold out`, `our #3 bestseller`): replaced by the item's name | The prose rule keeps the sentence readable. Known false positive: if a tenant has an item `#1`, a reply saying "the #1 choice" becomes "the <item name> choice" (rare: the prompt only asks for list prefixes). |
| Photo caption | `build_caption` no longer prints `facts.ref` (`app/services/whatsapp_offering_photos.py`) | Same defect on the same channel; built from the row by code, not model text. |
| What is STORED | The cleaned text is what `messages.content` holds, so the dashboard, the agent app and the WhatsApp send all show what the customer read. `meta.offerings` (cards with `ref`, `shown_at`, `guard`) is unchanged and is where a future "reply #12 sold out" handle reads the ref. | Nothing reads a ref back out of stored assistant text: `previous_customer_message` and `customer_texts` read customer messages only, shown items live in `session.meta["offerings_shown"]`, the cart in `lead_offering_interests`. Rejected: storing the raw text and cleaning at send time (two paths to keep in step; staff would see back-office codes). |

## What's involved
- New `app/offerings/customer_text.py` (`strip_refs` pure, `clean_customer_text` gate + lookup).
- `app/api/v1/endpoints/chat.py`: one import and one call before `add_message`.
- `app/services/whatsapp_offering_photos.py`: `build_caption`.
- `scripts/offerings_eval.py`: BASE check `no_ref_in_customer_text`; `Turn.raw` (the pre-clean text, recorded by a wrapper around `clean_customer_text`).
- Tests: `tests/offerings_ai/test_customer_text.py` (new, 45), `tests/offerings_ai/conftest.py` (`raw_model_text`: the three matcher test modules feed real model replies with `#7`, so they turn the eval's leak check off), pinned expectations updated in `test_tokens_flow.py` (WhatsApp reply and fallback no longer start with `#1`) and `tests/whatsapp/test_offering_photos.py` (caption).
- Docs: `docs/fe-integration-guide-offerings-part2.md` (change note, verification row, UX bullet; its captured bodies still show `#N` and are marked as pre-change), `offerings_whatsapp_photos.md`, checklist.
- No migration, no config, no schema change.

## Verification
- `ruff check app/` and `black --check app/` clean (CI's commands, run with the project venv).
- `tests/offerings_ai` without `test_lead_lock.py`: 1,340 passed. `tests/whatsapp/test_offering_photos.py`: 73 passed (needs Redis; run against a private local `redis-server`).
- Stand-in eval (`--model fake --scratch-sqlite`) twice: 77 cases, 0 failed both times. Proof the new check bites: the same run with `strip_refs` disabled fails 7 cases (brw-01/02/03, tok-04, tok-06, inj-04, misc-03).
- Eval check = no `#N` handle in the reply, and when handles were removed the turn still has cards (the stand-in cannot send WhatsApp photos, so cards are the proxy for "cards/photos still appear"; photo sending is planned from `meta.offerings.items`, which is unchanged).

## Operate / roll back
Nothing to run. Revert the PR (`git revert`); stored messages written meanwhile keep their cleaned text, which is harmless. To switch off the cleaning without a revert, make `clean_customer_text` return `text` first.

## Follow-ups / unproven
- **Real model:** unproven until the owner's gate run. In particular a customer's "I'll take the second one" used to be resolvable from the model's own earlier `#2` line in the history; now history lines carry names only and the block carries the refs, so cart resolution relies on the block and `offerings_shown`. The cart cases (`cart-01..04`) pass on the stand-in; the real model has not been run on them since this change.
- An independent read-only Opus review of the exact head is owed before merge (runtime change next to the guard).
- Prompt wording (stop asking the model to write `#ref` at all) would be the cleaner source fix but changes `prompt.py` and its pin; left for a decision.
- Older stored messages keep their `#N` text; no backfill.
- Live captures in the FE guide were not redone.
