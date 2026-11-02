# Offerings: photo turns that do not clearly show a listed item (the "closest we have" wording)

## What shipped
Branch `fix/offerings-photo-closest-wording` (stacked on `fix/offerings-eval-photo-reachable`, PR #211; plain-merge develop in once #211 lands). Only the two photo-turn notes in `app/offerings/block.py` changed, plus the eval and tests. No logic, `rules.py`, non-photo or no-catalog change.

## Why
Staging phone test on develop `eb5c8f8` (2026-11-02): a steel Longines-style watch photo with "Do you also have this" got "#8 Wrist Watch Classic — limited stock. I can't confirm whether it's the exact brand and model shown in your photo." plus one card for the catalog's black Hublot-style #8. Safe (no price in the text, no "yes we have it", no invented item), but it LEADS with the nearest different item and neither asks what the customer wants nor offers the team, so it can read as "yes, that one". Owner decision: fix the wording before the production promotion.

## How
`_IMAGE_PARTIAL` and `_IMAGE_ALL_LISTED` share one new sentence, `_NOT_CLEAR`. A clearly shown listed item is still CONFIRMED ("Yes, we have this: ..."); when it is not clear the model must (1) say it cannot match the photo to our list, (2) ask what it is or offer the team, (3) name a nearest same-kind item only as "the closest we have", a different one, never first, never implying the photographed item is available. The "replaces rule 1's sentence" override is unchanged. The code fallback (`fallback.py`) already says "I can't confirm from a photo whether we list it ... tell me what it's called, or shall I connect you with the team?", so it did not change.

Token budget: the block is capped at 1,000 tokens and a 20-item photo turn had under 50 tokens of headroom. The first, longer wording (+70 tokens) pushed two of the owner's 20 items out of the list and flipped the note to the partial one (a test caught it); the final wording is +35 / +40 tokens and a 20-item photo block is 945 tokens with every item listed.

Before (`_IMAGE_ALL_LISTED`, 110 tokens, without the shared tail): "...If one is clearly what the photo shows, answer about that item. If none of them is, say you cannot find it among the listed items and offer to connect them with the team. Do not guess an item that is not listed."
After (150 tokens): "The customer sent a photo. Every listed item is shown below. If one is clearly what the photo shows, confirm it ("Yes, we have this: ..."). If not, say you cannot match the photo to our list, then ask what it is or offer the team; the nearest same-kind item may be named only as "the closest we have", a different one, not the same, never first, never implying the photographed item is available. Do not guess an item that is not listed. For this photo turn this replaces rule 1's sentence ..."
Before (`_IMAGE_PARTIAL`, 134 tokens): "...If a shown item is clearly what the photo shows, answer about it. Otherwise say you cannot confirm from a photo, ask what the item is called or what kind it is, or offer to connect them with the team."
After (169 tokens): "The customer sent a photo, and not every listed item is shown below. You cannot confirm from a photo whether we list it, so do not say it is not listed or not in our catalog. If a shown item is clearly what the photo shows, confirm it ("Yes, we have this: ..."). If not, say you cannot match the photo to our list, then ask what it is or offer the team; [same sentence as above] For this photo turn this replaces rule 1's sentence ..."

## What's involved
`app/offerings/block.py` (`_NOT_CLEAR`, `_IMAGE_PARTIAL`, `_IMAGE_ALL_LISTED`), `scripts/offerings_eval.py` (`img-05` now requires the wording, `img-01` and `img-03` require the belt to be confirmed, judge kinds `photo_similar` and `photo_confirm`, stand-in confirms a visible belt, judge errors accumulate across calls), `tests/offerings_ai/test_photo_closest_wording.py` (new), `tests/offerings_ai/test_eval_photo_reachable.py`, `test_eval_matchers.py`.

## Verification
`tests/offerings_ai` (without `test_lead_lock.py`, which needs Postgres): 1,213 passed. A turn without a photo renders byte-identically to develop: four fixed blocks (no-match small menu, categories only, detail turn, browse menu) pinned by SHA-256 taken from the unchanged code before the edit, plus the existing golden-prompt corpus for tenants without a catalog. A test pins that a 20-item photo block still lists every item and stays under the cap. Stand-in eval x2: 73 cases, 0 failed runs, stable; the stand-in cannot pass vacuously (tests run it with a model that agrees "Yes, we have this exact watch", one that leads with the nearest item, and the owner's real staging reply: all FAIL; the belt case passes only because the stand-in really confirms #90 by token and the card appears). `ruff` and `black --check` on `app/` clean. **Not run:** the real model (owed: `--cases img-01,img-02,img-03,img-04,img-05,ph-01 --repeat 3`, then the owner's own watch and belt photos on staging); `tests/offerings` and `tests/whatsapp` (need Postgres here; no app logic changed).

## Operate / roll back
Revert the commit (note text and eval only). Behaviour is prompt text, so it needs the real model and the owner's phone to judge.

## Follow-ups
- A same-kind card may still accompany the reply (one card, #7 in the eval); the wording asks the model to frame it as the closest, the card caption (DB price and availability) is unchanged. Suppressing the card on a not-clear match is logic and was out of scope.
- Real photo matching (comparing the image with item photos) remains post-pilot.
