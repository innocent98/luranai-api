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
`app/offerings/handover.py`; `app/api/v1/endpoints/chat.py` (import, the consent branch ~2350, `_arm_strict_handover` after `finalize_reply`, the Step 9 `elif`); `tests/offerings_ai/test_handover_consent.py` (100+ tests); `app/services/conversation_service.py` (`escalate_session` clears the open offer). No migration, no config, no prompt change.

## Second Opus pass (e804e99): what changed

| # | Finding | Change |
|---|---|---|
| 1 | The strict yes set missed ~half of real yes's (ok, okay, ok please, yes o, yes ma, alright, oya, plz, connect me pls, ...) so the dead end came back after one miss | `strict_consent` is now a structural whole-message match (an agreeing word, then only fillers `please/pls/plz/kindly/abeg/o/oo/ma/sir/sure/now/then/na` and a few set phrases like "do", "go ahead", "I would like that", "connect me (to the team)"); input is NFKC-normalised, zero-width/format characters and punctuation removed, lower-cased. Still no substring matching: "ok thanks", "ok how much is it", "yes but ...", "yesterday ..." are not yes. A missed yes now re-arms: if the previous context was strict and the model's reply again offers the team, the flag is set again (the `original_query` is carried forward), even though "ok" has no ask in it |
| 2 | A stale strict flag survived an escalation done another way (talk-to-human token, video, ESCALATED early return, flows) and a later yes after resolve/reopen opened a second ticket | The strict context stores `assistant_message_id`; a strict yes is honoured only while that message is still the latest non-customer message of the session (`is_latest_non_customer_message`). Also `ConversationService.escalate_session` now clears `pending_escalation` / `escalation_context` (an open offer is moot once escalated) |
| 3 | The guard-fallback arming was loose (the guard sets OFFER_ESCALATION, which the strict arming did not cover), so "ok thanks" could ticket after "I don't have that listed. Would you like me to connect you with the team?" | The OFFER branch adds `strict_consent` + the message id when the reason is the guard fallback on a catalog turn; the earlier test passed for the wrong reason and now asserts the strict key and that "ok thanks" makes no ticket |
| 4 | `offers_the_team` accepted any question and the verbs ask/put ("Can I ask your name so our team can reach you?", "put you on our mailing list", "...the team? Or would you like to see our phones?") | Only the FINAL question counts, and only hand-over verbs: connect you/me, put you through / in touch, pass you / this / your X to, hand you over to, transfer you, check with |
| 5 | The Step 9 write used the meta snapshot from the start of the request and could overwrite a name/email saved earlier in the same turn | The new arming (and the strict guard-fallback arming) builds from the stored row (`_fresh_meta`); the legacy price-offer branch is unchanged |
| 6 | `normalise_term` treats support asks as product asks ("I want a refund") so "connect you with support?" armed with the reason "Not in the catalog" | `should_arm` skips messages with a clear support intent (refund, complaint, help, support, cancel, order status, track, speak/talk, manager, agent, human, person). `normalise_term` itself (also feeds the Not-found list) is unchanged |

Eval: `hand-01` / `hand-02` (a not-listed ask then "yes o" / "ok": a handover must start; this goes through the consent code, not the model, so the stand-in and real runs agree), `hand-03` (a yes the matcher does not know: the model must re-offer or hand over and must never claim "connecting you now" when no handover happened: `no_false_handover`). A real run of `hand-01` / `hand-02` opens a ticket on the scratch eval tenant (no agents, no emails).

## Channels
Web widget, WhatsApp, voice and the authenticated customer chat all call `send_message`, so they share the flow. Exercised: web, and WhatsApp through the channel context var (`test_the_same_flow_over_whatsapp`). **Not exercised:** the real WhatsApp inbound pipeline (`whatsapp_inbound.py`) and the voice websocket (`voice.py`) end to end; they call the same function and only format the reply, but no test drives them. Voice speaks the reply; the "yes" arrives as a transcribed utterance, which the strict set matches when it is exactly "yes" / "yes please" (a transcript with extra words ("yes uh please do") will not count: the model answers it instead).

## Verification
`tests/offerings_ai` 1071 pass (voice, agent_caller, presence, conversation_counting, sales and the escalation unit tests also pass: 640) (includes the byte-identity corpus and golden prompts); `ruff` and `black` on `app/` clean. Negatives covered: "Do you sell notebooks?", "I want to book a haircut", "Please how much is the black sneaker?", "ok thanks", "yesterday you said 2 days" (flag cleared, model called, no ticket); a KB reply that mentions the team; replies like "reach our support team by email?", "how many people are on your team?", "speak with our sales team?"; hours/greeting messages; no-catalog tenants (no flag, no `offerings` meta); a second "yes" makes no second ticket; a flag set by another flow keeps the loose consent.

## Operate / roll back
Revert the PR: behaviour returns to develop (the "yes" is answered by the model). No data to clean: the flag lives in `session.meta` and is cleared by the next message.

## Follow-ups
- "Asks for something not listed twice" (spec section 8 item 8) is still not implemented (`offering_misses` only counts).
- A yes with extra words outside the vocabulary ("yes please connect me with someone from your team") is answered by the model, which re-offers, and the re-offer re-arms the flag.
- Drive the real WhatsApp inbound and voice paths in a staging smoke.
