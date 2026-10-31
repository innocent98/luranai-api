# Offerings: "yes" after a not-in-our-catalog team offer starts the handover

## What shipped
Branch `fix/offerings-notlisted-handover` (base develop, off #204 `ed79b8f`). When the AI answers a catalog miss with "X isn't in our catalog. Would you like me to connect you with the team?", a plain "yes" now starts the handover (ticket, agents rung, emails) through the existing consent flow. PR: see the PR for this branch.

## Why
After #204 the stub makes the model offer the team, but under the default `no_retrieval_action="clarify"` the escalation decision is NO_ESCALATION, so `pending_escalation` was never armed and the "yes" was a dead end (it fails safe: the model just answered it). A first attempt inside #204 armed the flow on every unmatched catalog turn; the next short message then went to `RAGService.detect_escalation_consent`, which matches substrings in any message of up to 15 words ("ok" in "book", "yes" in "yesterday") and would have escalated, ticketed and emailed on "Do you sell notebooks?", "ok thanks" and "Please how much is the black sneaker?". That was removed from #204 and done here.

## How
`app/offerings/handover.py` (new), wired at two points in `send_message` (`app/api/v1/endpoints/chat.py`):

| Piece | Rule |
|---|---|
| Arm (`should_arm`, evaluated after `finalize_reply`) | catalog tenant (`_offerings` not None) AND grounding mode `none` AND the escalation decision is NO_ESCALATION AND `normalise_term(message)` is not None (the customer asked for something: "do you sell / I want / how much is X") AND the final reply says it is not listed (`says_not_listed`) AND it asks a yes/no question that offers to connect a person with an offer verb near a team word (`offers_the_team`) |
| Arm effect | Step 9 stores `pending_escalation = True` and `escalation_context = {reason, original_query, strict_consent: True}`. The escalation decision and `meta.escalation_action` are not touched |
| Consent (`strict_consent`) | When `escalation_context.strict_consent` is set, the WHOLE message (lower-cased, punctuation stripped) must be one of a short closed set: yes, yeah, yep, yup, sure, yes please, please, please do, connect me, go ahead, yes abeg, ... "ok"/"okay" are deliberately not in it (an acknowledgement, not an answer). A whole-message no / no thanks / nope / never mind is a rejection (existing "Sounds good!" ack). Anything else returns None: the existing branch clears the flag and the model answers normally |
| Other flows | A pending flag without `strict_consent` (price-offer, orchestrator) keeps the loose matcher exactly as before |

Rejected alternatives: tightening `detect_escalation_consent` for everyone (changes the price-offer and orchestrator flows, out of scope); arming by changing `escalation_decision` to OFFER_ESCALATION (also changes `meta.escalation_action`, skips the quality check, and is what armed every miss in the first attempt); allowing "ok" (too many false escalations).

A reply the price guard replaced with its code-written fallback ("I don't have that listed. Would you like me to connect you with the team?") arms too: the customer really was offered the team (test `test_a_guard_fallback_that_offers_the_team_arms_too`).

## What's involved
`app/offerings/handover.py`; `app/api/v1/endpoints/chat.py` (import, the consent branch ~2350, `_arm_strict_handover` after `finalize_reply`, the Step 9 `elif`); `tests/offerings_ai/test_handover_consent.py` (50+ tests). No migration, no config, no prompt change.

## Channels
Web widget, WhatsApp, voice and the authenticated customer chat all call `send_message`, so they share the flow. Exercised: web, and WhatsApp through the channel context var (`test_the_same_flow_over_whatsapp`). **Not exercised:** the real WhatsApp inbound pipeline (`whatsapp_inbound.py`) and the voice websocket (`voice.py`) end to end; they call the same function and only format the reply, but no test drives them. Voice speaks the reply; the "yes" arrives as a transcribed utterance, which the strict set matches when it is exactly "yes" / "yes please" (a transcript with extra words ("yes uh please do") will not count: the model answers it instead).

## Verification
`tests/offerings_ai` 1013 pass (includes the byte-identity corpus and golden prompts); `ruff` and `black` on `app/` clean. Negatives covered: "Do you sell notebooks?", "I want to book a haircut", "Please how much is the black sneaker?", "ok thanks", "yesterday you said 2 days" (flag cleared, model called, no ticket); a KB reply that mentions the team; replies like "reach our support team by email?", "how many people are on your team?", "speak with our sales team?"; hours/greeting messages; no-catalog tenants (no flag, no `offerings` meta); a second "yes" makes no second ticket; a flag set by another flow keeps the loose consent.

## Operate / roll back
Revert the PR: behaviour returns to develop (the "yes" is answered by the model). No data to clean: the flag lives in `session.meta` and is cleared by the next message.

## Follow-ups
- "Asks for something not listed twice" (spec section 8 item 8) is still not implemented (`offering_misses` only counts).
- A customer whose "yes" carries extra words ("yes please connect me with someone") is answered by the model, which re-offers; widening the closed set is a one-line change if the pilot shows people stuck.
- Drive the real WhatsApp inbound and voice paths in a staging smoke.
