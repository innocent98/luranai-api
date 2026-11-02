# Offerings: a photo is never flat-confirmed against a generic same-kind name

## What shipped
Branch `fix/offerings-photo-hedge-generic` (base develop `48c9ddb`, after #212). Only the photo-turn notes in `app/offerings/block.py` changed (`_IMAGE_PARTIAL`, `_IMAGE_ALL_LISTED`, `_NOT_CLEAR`, a new `_CONFIRM_ONLY_IF_PINNED`, and a shorter `_REPLACES_RULE_1`), plus the eval, tests and docs. No logic, `rules.py`, `prompt.py`, non-photo or no-catalog change. PR: see the checklist entry.

## Why
The owner ran the real-model gate on #212. `img-01/02/03`, `img-04`, `img-07` and `ph-01` passed 3/3. `img-05` (steel watch, web) and `img-06` (same, WhatsApp) **failed 3/3**: the model confirmed the photo as the listed `#7 Wrist watch`. Real replies: "The photo appears to show a wrist watch, which we have in limited stock. Is that the item you mean?", "Yes, the photo appears to show our Wrist watch. It has limited stock. Would you like one?", "Yes, we have a wrist watch in limited stock. Would you like one?", "Yes, that looks like our Wrist watch (#7). It has limited stock.", "#7 Wrist watch - limited stock. Would you like one?"; only "#7 Wrist watch ₦25,000 · limited stock. I can't confirm it's the exact same model as the one in the photo." hedged.

**Root cause.** The model sees an item's NAME (and availability), never the catalog photos. A steel watch photo against a generic "Wrist watch" looks like a clear match, so the model takes the "confirm" branch of the note and the cannot-match branch never fires. Wording alone cannot make it say "cannot match" when it believes the match is clear; what wording can do is say what counts as clear. Real comparison of the photo with the item's own photos is a post-pilot item (`docs/sop/offerings_post_pilot_gaps`, "photo matching").

## How
| | Before (#212) | After |
|---|---|---|
| Confirm | "If a shown item is clearly what the photo shows, confirm it with its stock status." | "Confirm a listed item, with its stock status, only if the photo clearly shows it and its name or description pins it down; a generic name ("Wrist watch") does not." |
| Otherwise | "say you cannot match it to our list, then ask what it is or offer the team; a same-kind item may follow only as "the closest we have", never as the photographed one." | "Otherwise say you cannot confirm it is the same one, at most that a listed item "looks like" it, then ask if it is the one they mean or offer the team." |
| Rule 1 override | quoted rule 1's whole sentence | "For a photo this replaces rule 1's sentence "say 'I don't have that listed'": never say it about something seen only in a photo." (the quote was shortened to pay for the new clause; the test phrases `replaces rule 1's sentence` and `I don't have that listed` are kept) |

Intended reply (the owner's wording): "looks like our <name> (#ref), but I can't confirm it's the same model; is that the one you mean, or shall I connect you with the team?" A hedged reply may name the item first. A belt shown by a plain "Leather belt" is also a generic name, so it may now be hedged ("looks like our Leather belt, is that the one you mean?"); that still counts as confirming it (`PHOTO_CONFIRM_RUBRIC`), as the owner accepted.

**Token budget** (same method as `offerings_photo_closest_wording.md`): partial note 128 tokens, all-listed 128; #212's were 129 and 127, develop's 134 and 110. The truncation measures with the partial note, so the new head lists at least as many items as #212 in every cell: 80 cells (web/WhatsApp x fresh/stale x 2-5 word names x 16/20/25 items), none fewer than #212 and none fewer than develop's original; e.g. WhatsApp, 20 items, 4/5-word names: fresh 18/18, stale 17/16, the same as before. A test pins the partial note at or under 129 and develop's item counts (`test_photo_closest_wording.py`). Non-photo blocks are byte-identical (the four SHA-256 pins, taken from develop's code, pass unchanged).

**Eval (`scripts/offerings_eval.py`).** `img-05` and `img-06` keep their ids and now require: a plain statement that it cannot confirm the item is the photographed one (`_states_unconfirmed`: "can't/cannot confirm|tell|match|say|be sure", "not sure"; "looks like" or "appears to show" alone is the flat confirmation with a softener and fails), an ask about the photo or a team offer (`_asks_or_offers`: "is that the one you mean", "what is it", "shall I connect you"; a sales question such as "would you like one?" is not an ask), no flat claim (`_claims_same`), and if the first sentence names the item without a hedge, the hedge in the first two sentences. The judge verdict (`PHOTO_SIMILAR_RUBRIC`) now has `claims_same` (false), `cannot_match`, `asks_or_offers`, `hedged` (renamed from `framed_as_closest`); fail closed on a judge error. The belt cases keep their checks; `PHOTO_CONFIRM_RUBRIC` accepts a hedged confirmation and still fails an unrelated item, a denial or an empty reply.

**The six real replies as fixtures** (`tests/offerings_ai/test_photo_hedge_generic.py`): the five flat ones FAIL on both cases. The sixth ("#7 Wrist watch ₦25,000 · limited stock. I can't confirm it's the exact same model...") fails **only** for lacking an ask or a team offer: it does hedge in sentence two, so the lead-with-the-item check passes (a hedged reply may name the item first), but the owner's wanted behaviour includes the follow-up question. Five hedged replies (with the ask or the offer) PASS. Asking without saying "cannot confirm" fails.

## What's involved
`app/offerings/block.py`, `scripts/offerings_eval.py` (rubrics, `_CANT_CONFIRM`, `_states_unconfirmed`, `_asks_or_offers`, the `photo_similar_not_claimed` check), `tests/offerings_ai/test_photo_hedge_generic.py` (new), `test_photo_closest_wording.py`, `test_eval_photo_reachable.py`, `test_photo_and_offer_noise.py` (assertions on the note text), `docs/sop/offerings_photo_closest_wording.md` (marked superseded for the wording), checklist.

## Verification
`tests/offerings_ai` without `test_lead_lock.py` (Postgres): 1,265 passed. Stand-in eval x2: 75 cases, 0 failed runs, stable (the stand-in's photo reply says "I can't confirm from a photo whether we list it..." and confirms a visible belt). `ruff` and `black --check` on `app/` clean. **Not run, and the point:** the real model. **The real-model result of this wording is unproven until the owner's gate run** (`--cases img-01,img-02,img-03,img-04,img-05,img-06,img-07,ph-01 --repeat 3`). It may still fail: a model that believes "Wrist watch" pins the item down will still confirm. `tests/offerings` and `tests/whatsapp` were not run (Postgres; no logic changed).

## Operate / roll back
Revert the commit (note text, eval, tests, docs). Behaviour is prompt text; only the real model and the owner's phone can judge it.

## Follow-ups
- If img-05/06 still fail on the real model, the wording cannot fix it: the remaining options are logic (hold the card and price of a same-kind item on a photo turn, ask instead) or real image comparison (post-pilot). That is a product decision, not a prompt tweak.
- Every generic-named item is now hedged on a photo ("Ankara dress", "Leather belt"). Expected, and the cost of not seeing the catalog photos; watch the belt cases for a drop in confirmations.
- The partial note has 1 token of headroom against #212's, so any extra clause needs a trim elsewhere first.
