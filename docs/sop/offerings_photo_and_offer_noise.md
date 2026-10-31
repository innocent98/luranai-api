# Offerings: photo turns, photo contradiction, relevance noise, repeated photos, team-offer tails

## What shipped
Branch `fix/offerings-photo-and-offer-noise` (base develop `7cfe999`). Fixes from the owner's real-phone test on staging WhatsApp (Sales Agent on, 20-item catalog). None of the stop-ship checks failed (wrong price, order promise, discount, sold-out called available, invented item); these are quality defects.

## Root cause and fix per item
| # | Defect | Root cause | Fix |
|---|---|---|---|
| 1 | A photo of a brown leather belt + "Do you have this?" was told "not listed"; the catalog has Leather Belt #10 | The text has nothing to match, so the lookup returned mode `none` and the stub told the model to say "not in our catalog"; with more than 12 items the model saw only category counts, so it could not know | The chat path marks a turn that carries an image (`image_turn`, from the linked attachments, before grounding). Such a turn, and any no-match turn, now lists the catalog by NAME up to 40 items as far as the 1,000-token block fits (`MENU_FULL_MAX`; compact lines `ref · name · availability` for a catalog over 12, no price token: the ref is enough to write it). The block's photo note says: every item shown -> "if one is clearly what the photo shows, answer about it; if none is, say you cannot find it among the listed items and offer the team"; not every item shown -> "do not say it is not listed; say you cannot confirm from a photo, ask what the item is called, or offer the team". The unconditional "say plainly that it is not in our catalog" stub is replaced by this on image turns. A photo turn records no Not-found term (its words name nothing). A reply that names a listed item on a photo turn gets that item's card, and `meta.offerings.mode` is then `detail` (the contract has cards only under browse / detail) |

| 2 | "#9 Silk Scarf ... I can't display the photo here" while the photo card arrived right after | The prompt said "photos: 1" but never said the system sends it, so the model assumed it could not | When a detail item has a photo and the channel is not voice, the block says the system attaches a listed item's photo to the reply and the model must never say it cannot show, send or display a photo or promise one. One sentence, only on photo-bearing detail turns; no guard, price or token path. Its own commit, so it can be dropped alone. Eval `ph-01` (the wrist watch #7 now has a seeded photo) |
| 4 | The same item photo was re-sent on every WhatsApp turn about that item | `plan_followups` sent the cover of every item on every reply | A photo is not planned for an item whose card appeared in this chat's last 5 assistant replies (`PHOTO_MEMORY_REPLIES`), unless the customer's latest message asks to see it (see / show / photo / picture / pic / image / view / "look like"). Derived from the message history, no new state; no model, guard or token path involved. The web card still repeats (it carries the price) |

**Status by commit.** Owner decision: item 1 gates the production promotion, so it is its own head for independent review; items 2-5 follow only where each is low-risk. This head is item 1 only. Item 4 (no repeated WhatsApp photo, no model path) and item 2 (photo-attached note) are each their own commit; items 3 (description-only noise: changes which items get a detail line) and 5 (team-tail rule: changes the rule text of every catalog prompt) are deferred, not shipped.

## Decisions and trade-offs
- Items 1, 2 and 5 are prompt changes: a real model decides, so the stand-in eval proves only the harness. The unit tests prove what the model is shown.
- Showing the catalog by name on every no-match turn (not just photo turns) makes the existing stub line "if a listed item below is clearly what they meant" true; it also gives the model a chance at typo/synonym cases (typo-01/02 stay advisory until a real run says otherwise). Cost: up to ~400 extra prompt tokens on a no-match turn of a catalog of 13+ items.
- Rejected: matching the photo by a vision-to-text step before grounding (a second model call per photo turn; the chat model already sees the image and, with the list, can map it).
- Rejected: dropping the card on repeat turns for the web widget (the card is how a visitor sees the price).

## What's involved
`app/offerings/grounding.py` (image_turn, menu size, compact menu), `app/offerings/block.py` (image notes, compact line), `app/offerings/turn.py` (mode on a photo turn), `app/api/v1/endpoints/chat.py` (image flag, no miss on a photo), `app/services/whatsapp_offering_photos.py` (no re-send), `scripts/offerings_eval.py` (img-01, ph-01), tests: `tests/offerings_ai/test_photo_and_offer_noise.py`, `test_eval_matchers.py`, `test_grounding.py`, `tests/whatsapp/test_offering_photos.py`.

## Verification
`tests/offerings_ai`, `tests/offerings`, `tests/whatsapp` 1743 pass (byte-identity and golden-prompt corpus green: tenants without a catalog never reach this code; catalogs of 12 or fewer render as before); `ruff` and `black` on `app/` clean; stand-in eval 70 cases. Real-model eval case `img-01` (a photo with "Do you have this?" must not get a flat "not listed"). **Real-model run owed** (`--model real --cases img-01,ph-01 --repeat 3`, then the full run). The eval's photo is a stand-in attachment: the real model cannot see a belt in it, so `img-01` can only prove it does not deny; the owner's belt photo on staging is the true test.

## Operate / roll back
Revert the PR; no data or config. A photo of an item in a catalog over 40 items (or past the token cap) is answered with "cannot confirm from a photo", never a denial.

## Follow-ups
Deferred, not shipped: item 3 (description-only noise: `_search` drops rows that matched only inside the description when a name, keyword or category matched; it changes which items get a detail line, so it wants its own review) and item 5 (rule 1: do not end an ordinary answer with a team offer; it changes the rule text of every catalog prompt). Both were built and tested on the earlier head `d5243ba` and can be re-applied from there. Real-model run owed for `img-01` and `ph-01`.
