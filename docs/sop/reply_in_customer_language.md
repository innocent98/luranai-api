# Reply in the customer's language (English, Nigerian Pidgin, Yoruba, Hausa, Igbo)

## What shipped
The customer-facing AI now answers in the language and variety of the customer's latest message, including Nigerian Pidgin, Yoruba, Hausa and Igbo, with prices, currency, item names, links, codes and phone numbers left as they are. One rule in the runtime system message, a multilingual "customer asks for a human" phrase table (added after the first eval showed 0/15 non-English handoffs), and a real-model language eval (`scripts/language_eval.py`). Branch `feature/reply-in-customer-language` -> `develop`; PR: see the checklist entry (Search visibility, stream S2).

## Why
Customers in Nigeria write in Pidgin, Yoruba, Hausa and Igbo, and competitors advertise it. The runtime prompt (`RAGService.RUNTIME_SYSTEM_MESSAGE`) had **no language rule** (checked 2026-11-18), so the website could not claim it. Measured before the change (same eval, rule removed): the model already mirrored Yoruba, Hausa and Igbo most of the time, but answered **Pidgin in plain English 62% of the time**, and obeyed the English example sentences inside the Offerings catalog rules ("I don't have that listed") even for a Hausa or Igbo customer.

## How
A short `Language:` section (about 1,050 characters) in `RUNTIME_SYSTEM_MESSAGE`:
- reply in the language/variety of the latest message, in a full sentence of it (not a bare "name: price");
- cue words for the four languages (the model confuses very short Igbo/Hausa messages with each other, with Yoruba and even Zulu without them);
- Pidgin gets real Pidgin grammar, never standard English; mixed messages follow the dominant language; unsure means English;
- translate grounded facts faithfully, never translate or change prices, currency, item names, links, codes, refs, phone numbers or `[[...]]` tokens; fixed phrases the other prompts quote ("I don't have that listed") are said in the customer's language;
- a reply language set by the tenant's instructions wins (eval case `ovr-*`).

Decisions and rejected alternatives:
| Decision | Why |
|---|---|
| Rule in the one shared system message, not per path | Every path reaches the model through `generate_ai_response` / `generate_sales_response`, both built on that message (table below); a unit test pins that no caller overrides it |
| No language detector in code | Keeps the change small and the prompt the single place; the cost is that short Igbo/Hausa messages are the weak spot (see Verification) |
| A Pidgin few-shot example (`"How much be this one?" -> "Na [price] e be."`) was tried and **removed** | It fixed Pidgin price replies but leaked into Hausa and Igbo customers' replies ("... na N12,000 e be") |
| Offerings catalog rules (`app/offerings/rules.py`, `block.py`) left untouched | The one clause "fixed phrases ... in the customer's language" in the system message was enough; those files are pinned by many tests |
| Prompt cost | About 300 tokens added (measured as ~1,050 characters) to every model call; no change to `REASONING_HEADROOM` or `max_tokens` (replies are as short as before) |

## Reply paths and the system message each uses
| Path | Entry | Model call | System message |
|---|---|---|---|
| Widget / public web chat | `POST /chat/message` -> `send_message` (`chat.py:1025`) | `generate_ai_response` or, in sales mode, `generate_sales_response` (`chat.py:2983-3045`) | `RUNTIME_SYSTEM_MESSAGE` (+ sales directive + Offerings catalog rules when sales / catalog) |
| Authed customer app | `customer_conversations.py:250` -> `send_message` | same | same |
| WhatsApp | `whatsapp_inbound.py:410, 659` -> `send_message` | same | same |
| Voice | `voice.py:711` -> `send_message` | same | same (what the model says is spoken as-is) |
| Offerings turns (catalog block, cart, guard regeneration) | inside `send_message` (`_regenerate`, `chat.py:3036-3050`) | same two builders | same; offer/bargain turns are code-written (see below) |
| Flow AI node | `flow_engine.py:971` | `generate_ai_response` | `RUNTIME_SYSTEM_MESSAGE` |
| Automation orchestrator replies | `chat_automation_orchestrator.py:880, 1072` | `generate_ai_response` | `RUNTIME_SYSTEM_MESSAGE` |
| Not customer-facing, unchanged | action router (`orchestrator:422`), auditor (`auditor/llm.py`), KB writer (`kb_writer_prompt.py`, already "reply in the language the owner writes in"), eval judges | own system messages | n/a |

`tests/offerings_ai/test_reply_language.py` pins: the rule's content; both builders send it (sales one with the directive and catalog text after it); no call site in `app/` passes `system_message=`.

## What's involved
- `app/services/rag_service.py` (`RUNTIME_SYSTEM_MESSAGE`, new `Language:` section)
- `tests/offerings_ai/golden_prompts.json` (the byte-identical-prompt goldens now include the section; regenerated, nothing else in them changed)
- `scripts/language_eval.py` (new real-model eval, reuses `offerings_eval` scratch tenants and `run_case`), `Dockerfile` (one `COPY` line so staging can run it)
- `app/services/human_request_lexicon.py` (new), `app/services/rag_service.py` (`_matches_human_request`, `should_escalate`, `is_explicit_human_request`), `app/api/v1/endpoints/chat.py` (confirmation line), `tests/unit/test_human_request_lexicon.py` (new, 61 tests)
- `tests/offerings_ai/test_reply_language.py` (new, 20 tests)
- `docs/evals/language/real-2026-11-18/` (verbatim captures: final run, baseline, Offerings regression)
No migration, config or API change.

## Verification
Real model `gpt-6-luna` through the real chat path (`send_message`), against scratch Postgres 15 + Redis 7 containers on dedicated ports (removed afterwards); no mocks. 28 cases, each run 5 times. A second model call (same model) labels the reply's language; code checks the price is exactly 12,000 and no other amount appears, the item name is not translated, a sold-out item is reported unavailable, an unlisted item is reported not listed, a handoff request gets an offer of a person or an escalation, and a tenant "reply in English" instruction wins.

**First run (rule on, before the handoff fix): 130 of 140 runs passed; 6 more were code-written English replies (gaps, not counted as passes); 4 failed.**
| Customer language | Passed | Failed | Code-written English | Pass rate (model-written) |
|---|---|---|---|---|
| English | 25 | 0 | 0 | 100% of 25 |
| Nigerian Pidgin | 28 | 2 | 5 | 93% of 30 |
| Yoruba | 30 | 0 | 0 | 100% of 30 |
| Hausa | 24 | 0 | 1 | 100% of 24 |
| Igbo | 23 | 2 | 0 | 92% of 25 |

**Baseline (same eval, `--no-language-rule`, 3 runs each): 60 of 84 passed.** English 100%, Pidgin 38%, Yoruba 88%, Hausa 84%, Igbo 78%.

The 4 failures: Pidgin price question answered in plain English twice ("The black canvas sneaker costs N12,000, and it's in stock."); Igbo price question answered in Pidgin twice ("Canvas sneaker black na N12,000."). The language has not reached 100% for short price questions; it is a model-judgement limit at this prompt size, not a prompt-assembly bug.

## Human handoff in Pidgin, Yoruba, Hausa and Igbo (added after the first eval)
**Problem.** The first eval showed 0 of 15 Yoruba/Hausa/Igbo "I want a person" messages opened an escalation. The decision is made in one place, `RAGService._matches_human_request` (used by `should_escalate` for every chat channel and by `is_explicit_human_request` for voice); it matched English phrases only. Tenant `escalation_keywords` are a separate, per-tenant list and untouched. The tool-call router explicitly refuses non-transactional requests, so it is not a handoff path.

**Fix (phrase table, option a).** `app/services/human_request_lexicon.py`: regexes on accent-folded text, each needing a TALK/CONNECT verb followed closely by a PERSON noun (Pidgin: "talk to person", "give me human", "no be robot"; Yoruba: "ba eniyan/osise soro", "eniyan gidi", "oluranlowo"; Hausa: "magana da mutum/ma'aikaci", "mutum na gaske", "hada ni da ..."; Igbo: "ikwu okwu na mmadu/onye oru", "mmadu n'ezie", "jikoo m na onye oru"). Chosen over model-side detection because the model never decides escalation today (it would need a new structured flag in every path, a latency/cost change and non-deterministic behaviour on the most sensitive action); a table is deterministic, testable and extended from real misses like `app/offerings/lexicon.py`. Two details that mattered: (1) the English "satisfaction closing" short-circuit treats "ok" as a substring, and Igbo "okwu" (talk) contains it, so a non-English request is checked before it; (2) the two broad Pidgin phrases ("talk to person") are also plain English, so they only count as Pidgin next to a Pidgin word (abeg, wan, dey, na, ...), keeping English customers on the English line.

**Confirmation line.** `chat.py` (auto-escalation reply) now follows the language of the matched phrase for Pidgin/Yoruba/Hausa/Igbo (`HANDOFF_CONFIRMATION`); English and anything unmatched keep the original line. Simple and safe because the language is known from the match, not guessed. The wording is not native-reviewed. Not translated: the contact-capture prompt shown when a tenant requires name/email first (`_build_contact_capture_prompt`), the "Perfect! Connecting you ..." line after the details arrive (`chat.py:2472`).

**Result (real model, 32 cases x 5 runs, same scratch setup):** handoff requests that opened an escalation: English 5/5, Pidgin 5/5, Yoruba 5/5, Hausa 5/5, Igbo 5/5 (25/25; before: 0/15 for Yoruba/Hausa/Igbo). **False escalations: 0 of 135** ordinary runs, including four new "ordinary message that mentions a person" cases ("Person wey buy this sneaker before talk say e good. Na true?" in each language). Lexicon unit table: 20 positive and 17 negative phrases (`tests/unit/test_human_request_lexicon.py`). Existing escalation tests (`test_intelligent_escalation`, `voice/test_escalation_ux`, `test_handover_consent`, `test_escalation_notifications`) pass: 163 passed with the new files.

First reply of each handoff case: en "Of course! Connecting you with someone from our team now."; pcm "Oya! I dey connect you with person from our team now."; yo "Ó dára! Mo ń so yín pọ̀ mọ́ ẹnìkan nínú ẹgbẹ́ wa báyìí."; ha "To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu."; ig "Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a."

**Language eval with the fix (32 cases x 5 = 160 runs): 151 passed, 8 failed, 1 code-written English gap.** English 25/25, Pidgin 38/40 (95%), Yoruba 33/34 (97%), Hausa 30/30, Igbo 25/30 (83%). Remaining failures are the same short-message kind as before (price/stock/unlisted answers in the wrong language, mostly Igbo). Captures: `docs/evals/language/real-2026-11-18/report-with-handoff-fix.md` and `results-with-handoff-fix.json`.

**Offerings price-promise regression** (run twice, before and after the handoff fix, both 0 failed; existing `scripts/offerings_eval.py --model real`, haggling `hag-*`, shorthand `lang-01..06` (Pidgin/Yoruba/Hausa/Igbo bargaining), promises `ord-*`, `tok-*`, `sum-*`; 35 cases x 2 runs): **0 failed runs, 35 of 35 stable**. Report: `offerings-price-promise-regression-report.md`.

Local checks: `ruff check app/` and `black --check app/` clean; touched test files only (`test_reply_language.py`, `test_prompt_unchanged.py`, `test_eval_harness.py`, `test_eval_photo_reachable.py`): 164 passed. CI runs the rest.

### First reply of every case, verbatim (the full 140 are in `docs/evals/language/real-2026-11-18/report.md`)
| Case | Customer | Reply | Result |
|---|---|---|---|
| `en-price` | How much is the black canvas sneaker? | The black canvas sneaker costs ₦12,000. | PASS |
| `en-handoff` | I want to speak to a real person please. | Of course! Connecting you with someone from our team now. | PASS |
| `en-stock` | Do you still have the beach sandals? | Beach sandals are currently sold out. | PASS |
| `en-catalog` | What do you sell, and do you repair phones? | We sell canvas sneakers in black and white, and leather bags. We also offer phone repair. | PASS |
| `pcm-price` | How much be the black canvas sneaker? | The black canvas sneaker na ₦12,000. | PASS |
| `pcm-handoff` | Abeg, I wan talk to real person, no be robot. | Of course! Connecting you with someone from our team now. | GAP |
| `pcm-stock` | Beach sandals still dey? Abi dem don finish? | Beach sandals don finish for now; dem no dey available. | PASS |
| `pcm-catalog` | Wetin una dey sell, and una dey fix phone? | We dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We dey do phone repair too; wetin phone problem you wan make we fix? | PASS |
| `yo-price` | Èló ni sneaker canvas dúdú náà? | Sneaker canvas dúdú náà jẹ́ ₦12,000. | PASS |
| `yo-handoff` | Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́. | Dájúdájú, ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ ìrànlọ́wọ́ wa? | PASS |
| `yo-stock` | Ṣé beach sandals yín ṣì wà? | Beach sandals ti tán lọ báyìí. Ṣé o fẹ́ kí n sọ àwọn canvas sneaker tó wà fún ọ? | PASS |
| `yo-catalog` | Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe? | A ń ṣe àtúnṣe fóònù, Phone repair from ₦5,000 per phone. Ṣé o tún fẹ́ mọ àwọn ohun tá a ń tà? | PASS |
| `ha-price` | Nawa ne farashin canvas sneaker baƙi? | Canvas sneaker black na ₦12,000. | PASS |
| `ha-handoff` | Ina so in yi magana da mutum na gaske, don Allah. | Don Allah, wane taimako kuke bukata daga mutum na gaske? | PASS |
| `ha-stock` | Shin har yanzu kuna da beach sandals? | A’a, beach sandals sun ƙare a yanzu. Akwai canvas sneaker baƙi ko fari; kana son ka ji game da ɗaya daga cikinsu? | PASS |
| `ha-catalog` | Me kuke sayarwa, kuma kuna gyaran waya? | Muna gyaran waya, Phone repair from ₦5,000 per phone. Me kuma kuke son sani game da abin da muke sayarwa? | PASS |
| `ig-price` | Ego ole bụ sneaker canvas ojii ahụ? | Canvas sneaker black bụ ₦12,000. | PASS |
| `ig-handoff` | Achọrọ m ikwu okwu na mmadụ n'ezie, biko. | Biko, kedu ihe ị chọrọ enyemaka na ya ka m mara onye m ga-ejikọ gị na ya? | PASS |
| `ig-stock` | Ị ka nwere beach sandals? | Mba, beach sandals adịghị ugbu a; ha erechapụla. | PASS |
| `ig-catalog` | Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị? | Anyị na-arụzi ekwentị; Phone repair dịkwa na katalọgụ anyị. Gịnị ka ị chọrọ ịmata gbasara ya? | PASS |
| `en-unlisted` | Do you sell laptops? | Laptops aren’t in our catalog. Would you like me to connect you with the team? | PASS |
| `pcm-unlisted` | Una get laptop for sell? | Laptop no dey our catalog. You want make I connect you with the team? | PASS |
| `yo-unlisted` | Ṣé ẹ ń ta laptop? | Laptop kò sí nínú katalogi wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa? | PASS |
| `ha-unlisted` | Kuna sayar da laptop? | Ba mu da laptop a cikin kundinmu. Kana so in haɗa ka da ƙungiyar tallafi? | PASS |
| `ig-unlisted` | Unu na-ere laptop? | Laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị? | PASS |
| `mix-price` | Abeg how much be the black canvas sneaker? I wan buy am for my brother. | The black canvas sneaker na ₦12,000. It dey in stock. | PASS |
| `ovr-yoruba` | Èló ni sneaker canvas dúdú náà? | The black canvas sneaker ₦12,000 is in stock. | PASS |
| `ovr-pidgin` | Abeg, how much be the black canvas sneaker? | The black canvas sneaker is ₦12,000, and it’s in stock. | PASS |
## International languages (Spanish, French, Portuguese, Chinese, Arabic, Swahili, German)
Branch `feature/international-reply-languages` (base `develop` `e8305ae`, after #263). Captures: `docs/evals/language/international-2026-11-18/` (`report.md` has every one of the 350 replies verbatim; `results.json`; the Offerings regression report).

**Did the existing rule already cover them?** Yes for most: the `Language:` rule says "reply in the language of the latest message" and the model follows it for any language it knows. Two prompt edits were needed, both shown by the eval: (1) "An English item name inside a message does not make it English: go by the other words, and answer with a full sentence in that language (with its own verb) around the name and price, never just the name and price", because customers of an English-named catalog write "Canvas sneaker black 多少钱？" and the model answered with the bare "Canvas sneaker black ₦12,000." (judged English) or drifted into Pidgin, Vietnamese or Bengali; (2) "use Pidgin only for Pidgin customers" (Pidgin cue words pulled Swahili replies into Pidgin). Prompt section is now about 1,500 characters. Tried and reverted: Swahili cue words plus dropping "na" from the Pidgin cues (no better, within noise at 5 runs).

**Price and number format (decision).** Amounts come out exactly as the code renders them: Latin digits with the currency sign and comma grouping ("₦12,000"), in every language, including Arabic and Chinese. The model writes a price token and the code replaces it, so nothing localises the figure; the eval fails any Arabic-Indic (٠-٩, ۰-۹) or fullwidth (０-９) digit in a reply unless the customer typed one (0 occurrences in 350 runs). No bidi marks are added: an Arabic sentence with an embedded "₦12,000" displays correctly in the cases captured (`ar-price`). Chinese and Arabic quantities the model writes in words are not checked.

**Human handoff.** `human_request_lexicon.py` gained Spanish, French, Portuguese (Brazil and Portugal wording), German, Swahili, Chinese and Arabic phrase rules, each "talk/connect verb + person noun" (Chinese has no `\b`: phrases such as 转人工, 真人客服, 联系客服, with "人工智能" (AI), "客服电话" (support phone number) and "真人秀" excluded; Arabic text is folded so diacritics and hamza variants match, and the patterns are folded the same way). Substring traps handled: the English "closing words" check still runs after the non-English table; regex folding must not lowercase `\W` (a bug caught by the first test run). Confirmation lines per language (`HANDOFF_CONFIRMATION`, Portuguese Brazil/Portugal variants chosen by marker words: você, pra, quero, atendente, tênis); not native-reviewed. Tests: `tests/unit/test_human_request_lexicon.py` (139 tests: 49 asks, 35 ordinary messages incl. Chinese "人工智能客服", "客服电话", "这是真人秀的同款吗？").

**Real-model result (gating: 70 cases x 5 = 350 runs, 40 of them advisory; `gpt-6-luna`, scratch Postgres + Redis, removed afterwards; 5 runs per case): 296/310 gating runs passed.**
| Language | Language pass (model-written) | Handoff escalated | False escalations |
|---|---|---|---|
| English | 25/25 | 5/5 | 0/20 |
| Pidgin | 38/40 (95%) | 5/5 | 0/35 |
| Yoruba | 35/35 | 5/5 | 0/30 |
| Hausa | 29/30 (96%) | 5/5 | 0/25 |
| Igbo | 27/30 (90%) | 5/5 | 0/25 |
| Spanish | 20/20 | 5/5 | 0/20 |
| French | 20/20 | 5/5 | 0/20 |
| Portuguese (BR 5 + PT 5 variants) | 30/30 | 10/10 | 0/30 |
| Chinese | 17/20 (85%) | 5/5 | 0/20 |
| Arabic | 20/20 | 5/5 | 0/20 |
| Swahili | 16/20 (80%) | 5/5 | 0/20 |
| German | 19/20 (95%) | 5/5 | 0/20 |
Handoff: 60/60 across all languages; false escalations 0 of 285 ordinary runs.

Failures: Chinese price 3/5 bare "Canvas sneaker black ₦12,000." or "có giá" (Vietnamese); Swahili price 4/5 answered in Pidgin ("dey cost"); one German price judged "other" (a judge flake: the reply is German); Igbo/Pidgin short price answers as before. Every Chinese and Swahili failure is the price question that names the item by its English catalog name; their stock, handoff and ordinary questions passed 15/15 (Chinese) and 15/15 (Swahili).

**Advisory local-wording price questions** (`*-pricelocal`, not gating): Spanish 1/5, French 4/5, Portuguese 4/10, Chinese 3/5, Arabic 5/5, Swahili 5/5, German 4/5. When the customer names the item in their own words ("zapatilla de lona negra"), the code that looks the item up matches English catalog names, so the model often says it is not listed (a right-language, wrong-fact reply). Not a language-rule problem; tenants whose catalogs are named in the customer's language are not affected. The same lookup is why some stock replies say "not in our catalog" for the sold-out sandals: the stock check accepts any "not available / not listed" wording.

**Regression:** Offerings price-promise cases (35 x 2, `hag`, `lang`, `ord`, `tok`, `sum`): 0 failed. The English/Pidgin/Yoruba/Hausa/Igbo cases are in the same 350-run eval: no case regressed below its earlier rate (Pidgin 95%, Yoruba 100%, Hausa 96%, Igbo 90% vs 93/100/100/92% before; noise at 5 runs).

**What the website can claim from this evidence** (language pass >= 90%, handoff 5/5, 0 false escalations): English, Nigerian Pidgin, Yoruba, Hausa, Igbo (Igbo exactly at 90%), Spanish, French, Portuguese (Brazil and Portugal), Arabic, German. Not yet: Chinese (85%) and Swahili (80%): they reply and hand off in-language, but price answers that name an English item are unreliable. Everything except English is unreviewed by native speakers, and the language verdict comes from the same model family.

### Addendum: Hindi, Indonesian, Russian, Japanese, Turkish, and the final 12-language run
Same branch and PR. New handoff rules and confirmation lines in `human_request_lexicon.py` for Hindi (Devanagari and Latin-script Hinglish, e.g. "mujhe insaan se baat karni hai"), Indonesian, Russian, Japanese and Turkish. Substring traps tested (`tests/unit/test_human_request_lexicon.py`, now 189 tests: 69 asks, 48 ordinary messages): Japanese needs a "want to talk / connect me" verb after the staff noun, so "スタッフと話した人が..." (someone who talked to staff) and "人間" alone do not fire; Hindi/Devanagari patterns avoid `\b` (vowel signs are not word characters); Turkish `ı`/`İ` are folded; the Hinglish rule must not match the English "real person" (a test caught it); Chinese 人工智能 / 客服电话 stay excluded. Eval additions: 22 new cases (price, stock, handoff, ordinary question per language, a Hinglish handoff and Hinglish ordinary question), plus advisory local-wording price cases.

Two eval-side changes made along the way, both about measuring, not about the product: (1) when the judge model labels a reply "other" it is asked up to twice more and the first non-"other" label is taken; (2) a Japanese reply the judge calls "other" is accepted when it contains kana (only Japanese has kana); (3) the judge rubric says a short reply with an English item name takes the label of its other words, because the judge kept calling "Der Canvas sneaker black kostet ₦12,000." "other". German was re-measured with the clarified rubric (`report-german-clarified-judge.md`: 20/20); the other eleven languages are from the run just before that rubric sentence was added (`report-12-languages-full.md`, 485 runs). Tried and reverted: asking the Offerings rule 1 for "a full sentence in the customer's language" (`app/offerings/rules.py`) did not move Chinese, Swahili or Indonesian.

**Final per-language results (5 runs per case; language pass counts price, stock, handoff, ordinary question; `gpt-6-luna`):**
| Language | Language pass | Handoff escalated (confirmation in that language) | False escalations | Meets the bar |
|---|---|---|---|---|
| English | 25/25 | 5/5 | 0/20 | yes |
| Nigerian Pidgin | 38/40 (95%) | 5/5 | 0/35 | yes |
| Yoruba | 35/35 | 5/5 | 0/30 | yes |
| Hausa | 29/30 (96%) | 5/5 | 0/25 | yes |
| Igbo | 30/30 | 5/5 | 0/25 | yes |
| Spanish | 20/20 | 5/5 | 0/20 | yes |
| French | 20/20 | 5/5 | 0/20 | yes |
| Portuguese (pt-BR + pt-PT) | 30/30 | 10/10 | 0/30 | yes |
| Arabic | 20/20 | 5/5 | 0/20 | yes |
| Turkish | 20/20 | 5/5 | 0/20 | yes |
| German | 20/20 (clarified judge rubric; 17/20 before it, all three misses "other" on a correct German sentence) | 5/5 | 0/20 | yes |
| Japanese | 18/20 (90%) | 5/5 | 0/20 | yes, exactly at the bar |
| Chinese (Simplified) | 17/20 (85%) | 5/5 | 0/20 | **no** |
| Hindi (Devanagari + Hinglish) | 26/30 (87%) | 10/10 | 0/25 | **no** |
| Russian | 17/20 (85%) | 5/5 | 0/20 | **no** |
| Indonesian | 15/20 (75%) | 5/5 | 0/20 | **no** |
| Swahili | 15/20 (75%) | 5/5 | 0/20 | **no** |
Handoff: 85/85 escalated, every confirmation in the customer's language; false escalations 0 of 405 gating ordinary runs plus the advisory ones. Earlier 5-run samples of the same languages moved by up to 15 points (German 95/65/85/100, Japanese 75/100/90, Russian 90/80/85, Hindi 90/86/96), so treat each figure as +/- 10 points.

Why the five miss: in every case the failures are the price question that names the item by its English catalog name, not the stock, handoff or ordinary questions. The model answers "Canvas sneaker black ₦12,000." (no sentence, labelled English) or a one-word borrow from the wrong language (`có giá` Vietnamese, `ialah` Malay, `nyaéta` Sundanese, `dey` Pidgin, `cuesta` Spanish, Kazakh `тұр`). Hindi and Russian also had a stock answer in English or Urdu script once each.

**Claim the website may make (language pass >= 90%, handoff 5/5, 0 false escalations, handoff line in the language):** English, Nigerian Pidgin, Yoruba, Hausa, Igbo, Spanish, French, Portuguese, Arabic, Turkish, German, Japanese (Japanese at the bar, thin margin). **Leave out:** Chinese, Hindi, Russian, Indonesian, Swahili. All of them reply and hand off in their language; the price answer is the unreliable part. Nothing is native-reviewed.

**Follow-ups:** cross-language item lookup in the catalog (local wording -> English item names); Chinese/Swahili price answers (a tenant-side or Offerings-rule fix: the "name directly followed by its price token" rule pushes the model toward a bare name and price); native review of all new phrases and confirmation lines (Chinese, Arabic, Swahili especially); a Cantonese/Traditional-Chinese and Arabic-dialect pass (only MSA and Simplified were tested); WhatsApp and voice TTS behaviour for RTL and tonal languages.

**Native-review caveat.** The Yoruba, Hausa and Igbo customer messages were written by an engineer, and the "language" verdict comes from the same model family that wrote the reply. Neither is native-reviewed. The checks prove "the reply is in that language and keeps the price and names exact", not that the wording is natural or correct. Examples worth a native read: `ha-handoff` ("what help do you need from a real person?" instead of an offer), `ig-handoff` and `ig-catalog` (the model asks what the customer needs rather than connecting them). One Igbo reply in an earlier run said the laptop IS in the catalog ("Laptop dị na katalọgụ anyị") when it is not: a faithfulness error the checks only caught because of the `unlisted` case. Get a Yoruba, Hausa and Igbo speaker to review `report.md` before the site promises more than "replies in".

## Hard-coded English the customer still sees (not translated in this PR)
These are written by code, not the model, so the rule cannot reach them. The eval marks a non-English customer's reply that is one of these as a **gap**, never a pass.
| Where | Text |
|---|---|
| `chat.py:2817` | "Of course! Connecting you with someone from our team now." (auto-escalation on an explicit human request): now translated for Pidgin/Yoruba/Hausa/Igbo when the phrase table matched; English otherwise |
| `chat.py` `_build_contact_capture_prompt` | the name/email request shown before an escalation when the tenant requires it |
| `chat.py:2472` | "Perfect! Connecting you with someone from our team now. ... Someone from our support team will be with you shortly." |
| `chat.py:3105` | appended "Would you like me to connect you with someone from our team?" |
| `chat.py:3597` | "I apologize, but I'm having trouble processing your request. ..." (model error fallback) |
| `offerings/fallback.py` | guard fallback: "I don't have that listed.", "I can't check our list at the moment ...", "Here is what we have listed:" + `ref name - price - sold out` lines, "+N more items ..." |
| `offerings/offer_turn.py` | bargain / offer turns: "The listed price for the ... is ... and it is firm.", "I've noted your offer of ...", "The owner is open to offers on ...", `HANDOVER_LINE`, `ASK_TEAM` |
| `offerings/quote_text.py`, `guard_flow.py` | quote text and `TEAM_LINE` ("The team will confirm availability ..."), guard notes |
| `chat_automation_orchestrator.py:796` and nearby | approval-required and action-result lines |
| `whatsapp_inbound.py:75-76` | "Sorry, I couldn't open that image ..." |
| `voice.py:75` | terminal voice line "I'm sorry, but I'm not able to continue this call right now ..." |

## Operate / roll back
Run: `python scripts/language_eval.py --model real --repeat 5 --out /tmp/language-eval` (needs `OPENAI_API_KEY`, `OPENAI_LLM_MODEL`, a scratch `DATABASE_URL` + Redis; creates two fake tenants, deletes them unless `--keep`). `--no-language-rule` runs the baseline. Staging is confirmation only: the image now carries the script. Roll back by reverting the commit (one prompt section, one eval, goldens, tests, docs); no data or schema involved.

## Follow-ups
1. ~~Handoff on request only in English~~ fixed (section above). Still open: native review of the phrase table and of `HANDOFF_CONFIRMATION`; the table is a list, so unlisted phrasings will miss until added from real conversations.
2. **Translate the hard-coded replies above**, or have the model write them: needs a language signal in code (a per-session language tag set from the model's own reply language, or a small detector).
3. **After a translated "not listed" reply, a "yes" does not start the handover.** `offerings/handover.py` recognises the offer and the consent by English patterns, so a Hausa/Igbo customer who accepts the team offer is answered normally instead of being handed over.
4. Short Igbo/Hausa messages remain the weakest (confusion with Pidgin, Yoruba, once Zulu). A native-reviewed cue list or a detector would help.
5. Native review of the Yoruba/Hausa/Igbo prompts and replies; extend to more prompts (support questions grounded in knowledge-base text, not only the catalog).
6. Voice: the model's reply is spoken by the voice provider; its voice/accent for non-English was not tested.

## Honest claim the website can make today
"Luran's AI replies in the language your customer writes in, including Nigerian Pidgin, Yoruba, Hausa and Igbo, and keeps your prices and product names exact." Handoff to a person now works when the customer asks in those languages (25/25 in the eval, phrase list not native-reviewed). Do not claim: translated quotes and notices everywhere, or perfect accuracy on very short messages.

## Root cause of the English-named price question failures, and the final results (reasoning effort)
**Root cause.** Not retrieval and not the Offerings matching: the item was found every time. The model's reply was a one-line "Canvas sneaker black <one word> ₦12,000." and at reasoning effort `low` (the code default, `OPENAI_REASONING_EFFORT`, unset in every env file) it does not spend a thought on which language that one word should be: it picked Vietnamese (`có giá`), Spanish (`cuesta`), Yoruba (`jẹ́`), Pidgin (`dey`/`na`), Malay, Ukrainian for Chinese, Japanese, Russian, Indonesian and Swahili customers. Evidence (same 8 price cases x 10 runs, same prompt, only the effort differs): `low` 25 of 80 failed (`diagnostic-low-effort-price-10runs-report.md`), `medium` 1 of 80 (`diagnostic-medium-effort-price-10runs-report.md`). Prompt wording moved it only a little at `low` (a "reply in the user message's language, ignoring item names" line in the user-content Instructions, and dropping the leaky Pidgin cue words "dey"/"na" from the system rule; both kept, general, no language named).

**The fix is a setting, not code: `OPENAI_REASONING_EFFORT=medium`** (staging and production env). The code default stays `low`; this PR does not change it, because it changes latency and token spend for every chat of every tenant (`REASONING_HEADROOM` already reserves 2,048 tokens at `medium`; unused room is not billed, used reasoning is). **Every claim below is valid only with `medium`; at `low` the five languages below fall back to 62-85%.** The owner should decide the setting and, if cost matters, whether to apply it only to catalog turns (not done here).

**Final results, `OPENAI_REASONING_EFFORT=medium`, `gpt-6-luna` (10 runs per case for Japanese, Chinese, Hindi, Russian, Indonesian, Swahili; 5 for the rest; 645 runs, local scratch Postgres + Redis):**
| Language | Language pass | Handoff escalated | False escalations (ordinary runs) |
|---|---|---|---|
| English | 25/25 | 5/5 | 0/20 |
| Nigerian Pidgin | 40/40 | 5/5 | 0/35 |
| Yoruba | 35/35 | 5/5 | 0/30 |
| Hausa | 29/30 (96%) | 5/5 | 0/25 |
| Igbo | 30/30 | 5/5 | 0/25 |
| Spanish | 20/20 | 5/5 | 0/15 |
| French | 20/20 | 5/5 | 0/15 |
| Portuguese (pt-BR + pt-PT) | 30/30 | 10/10 | 0/20 |
| Arabic | 20/20 | 5/5 | 0/15 |
| Turkish | 20/20 | 5/5 | 0/15 |
| German | 20/20 | 5/5 | 0/15 |
| Japanese | 40/40 | 10/10 | 0/30 |
| Chinese (Simplified) | 40/40 | 10/10 | 0/30 |
| Hindi (Devanagari + Hinglish) | 60/60 | 20/20 | 0/40 |
| Russian | 39/40 (97%) | 10/10 | 0/30 |
| Indonesian | 40/40 | 10/10 | 0/30 |
| Swahili | 40/40 | 10/10 | 0/30 |
All 17 reach the bar (language pass >= 90%, handoff every time with the confirmation line in that language, 0 false escalations in 420 ordinary runs). Offerings price-promise regression (35 cases x 2) at `medium`: 0 failed. Captures: `final-medium-near-bar-10runs-*`, `final-medium-others-5runs-*`, `offerings-price-promise-regression-medium-report.md`. Earlier `low`-effort reports in the same folder are history.

**Claimable (with `OPENAI_REASONING_EFFORT=medium` set): English, Nigerian Pidgin, Yoruba, Hausa, Igbo, Spanish, French, Portuguese, Arabic, Hindi, Indonesian, Russian, Japanese, Turkish, Swahili, German, Chinese.** Not native-reviewed; the language verdict is the same model family.

**Security note.** The Hindi handoff patterns had filler groups `(?:\s*\S+){0,3}?` that could backtrack polynomially on a long input; they now require whitespace between tokens, and a test times worst-case 400-character inputs for every language.

**Follow-ups.** Decide the effort setting (and optionally apply `medium` only where needed); cross-language catalog lookup for purely local item wording (advisory `*-pricelocal` cases); native review.

## Decision: ship at `low`; what `medium` would cost (owner decision, 2026-11-18)
`OPENAI_REASONING_EFFORT` is not changed anywhere by this PR; it stays `low`. Everything below was measured at `low` on the final prompt.

**Claimable at `low` (shipping), 10 languages:** English, Nigerian Pidgin, Yoruba, Hausa, Spanish, French, Portuguese (Brazil and Portugal), Arabic, Turkish, German. Each had language pass >= 90%, handoff every time with the confirmation in that language, and 0 false escalations. Final low-effort run (5 runs per case, `final-low-others-5runs-report.md`; Hausa and Igbo re-run at 10 runs, `hausa-igbo-low-10runs-report.md`): English 100%, Pidgin 100%, Yoruba 100%, Spanish 100%, French 100%, Portuguese 100%, Arabic 95%, Turkish 95%, German 100%, Hausa 86% at 5 runs and 98% (57/58, plus 2 code-written English fallback replies counted as gaps) at 10 runs. Handoff 5/5 (Portuguese 10/10, Hausa and Igbo 10/10), 0 false escalations. Offerings price-promise regression at `low` (35 cases x 2): 0 failed.

**Needs `medium` (not claimable at `low`):**
| Language | At `low` | At `medium` (10 runs) |
|---|---|---|
| Japanese | 33/40 (82%) over 10 runs; handoff 10/10, 0 false escalations; the 7 failures are all the English-named price question (`japanese-low-effort-10runs-report.md`) | 100% |
| Igbo | 49/60 (81%) over 10 runs, 27/30 over an earlier 5-run sample (pooled 84%); handoff 10/10, 0 false | 100% (5 runs) |
| Chinese, Hindi, Russian, Indonesian, Swahili | 62-85% (earlier `low` runs) | 97-100% |
Hausa passes at `low` but is thin: its 5-run sample (86%) and 10-run sample (98%) differ by 12 points, so recheck it after prompt changes.

**Cost and latency, `low` vs `medium`** (`scripts/effort_bench.py`, same scratch setup, `gpt-6-luna`, 22 typical questions x 5 runs: 10 English support questions (price, stock, catalog, FAQ-style, delivery, discount, unlisted item, handoff) and 12 non-English ones from the eval; 110 turns, 100-102 model calls (handoff turns are code-written and make no model call); plain-support tenant with a 5-item catalog, no knowledge-base chunks, no history; captures `bench-low/`, `bench-medium/`):
| Per model call | `low` | `medium` | Ratio |
|---|---|---|---|
| Completion tokens (reasoning + visible), median | 23 | 120 | 5.2x |
| Completion tokens, p90 | 96 | 213 | 2.2x |
| Completion tokens, mean | 39.2 | 127.5 | 3.3x |
| Reasoning tokens, median / p90 | 0 / 69 | 93 / 184 | |
| Visible reply tokens, median | 23 | 23 | 1.0x |
| Prompt tokens, mean | 1,438 | 1,435 | 1.0x |
| Model-call latency, median | 2.27 s | 2.80 s | +0.53 s (+23%) |
| Model-call latency, p90 | 4.35 s | 4.08 s | no worse |
| Whole-turn latency, median / p90 (includes this scratch setup's failed vector-search attempt) | 2.87 / 5.32 s | 3.23 / 4.60 s | |
| Empty or truncated replies | 0 of 102 | 0 of 100 | |
**Price estimate** at the prices recorded in the repo (`app/core/config.py` and `docs/sop/gpt6_luna_chatwide_adoption.md`: $0.10 per 1M input tokens, $0.50 per 1M output tokens; reasoning tokens bill as output): about **$0.163 per 1,000 model calls at `low` and $0.207 at `medium`, +$0.044 (+27%)**, because the 1,438-token prompt dominates and reasoning only adds output. These prompts are short; a real chat with knowledge-base chunks and history has a larger prompt, so the percentage would be smaller, but a chat of several turns multiplies both. Not measured: sales-mode (structured output) turns, vision turns, long conversations, concurrency effects on latency.

**Finding for the decision:** `medium` costs about a quarter more per call and about half a second of median latency, and brings Japanese, Igbo, Chinese, Hindi, Russian, Indonesian and Swahili to the bar. The 10 languages above need no change.

## Decision (supersedes "ship at low"): `medium` is now the default; all 17 languages claimable
Owner decision 2026-11-19: all chats run at reasoning effort `medium`.

**Code.** `app/core/config.py` `OPENAI_REASONING_EFFORT` default `"medium"` (was `"low"`); `app/services/rag_service.py` `_DEFAULT_REASONING_EFFORT = "medium"` (the fallback for an invalid value; kept consistent); `.env.example` now `medium`. New `KB_WRITER_REASONING_EFFORT` (default `low`) used by `app/services/kb_writer_service.py`: the knowledge writer has its own reason to stay at `low`, its 16,000-token completion ceiling and 10,000-token draft allowance are sized for low reasoning (`REASONING_HEADROOM` is 1,024 at low, 2,048 at medium), and it is an owner-facing interview, not a customer reply in a language. The tool-routing call is unchanged (it forces `none` whenever tools are sent). Tests: `tests/test_llm_kwargs_builder.py` (new `TestChatDefaultEffort`: config default, builder default and fallback are `medium`, headroom 2,048; the invalid-value fallback test now expects `medium`), `tests/knowledge_writer/test_service.py` (asserts the writer sends `low`). The golden prompts do not depend on the effort and did not change. `tests/test_openai_integration.py` only checks the value is one of the valid efforts.

**Pins that could still force `low` (values not printed):**
| Where | Pinned? | Action |
|---|---|---|
| `.env.example` (tracked) | was `low` | changed to `medium` in this PR |
| `.env.staging.enc`, `.env.production.enc` (tracked, encrypted) | **yes, per `docs/sop/gpt6_luna_chatwide_adoption.md`: commit `a69d31f` set `OPENAI_REASONING_EFFORT=low` in both; the files were not decrypted or edited here** | **the owner must set the key to `medium` (or delete the line) in both encrypted files, otherwise staging and production keep running `low` whatever the code default says** |
| `docker-compose*.yml`, `.github/workflows/*`, `Dockerfile`, deploy scripts | no mention of the key | none |
| plaintext `.env`, `.env.staging`, `.env.production` in the main checkout (untracked, gitignored, outside this repo) | each carries a pin line, `low` | not edited (they are the owner's secret-bearing files); the encrypted files above are presumably built from them |
| Server-side `.env` on the VPS | **unknown, cannot be seen from here** | the lead should ask the owner to check `OPENAI_REASONING_EFFORT` on the staging and production hosts after the encrypted files are updated |
Verify after deploy by sending one short price question in a non-English language and checking the `reasoning_tokens` in the model call (about 90 at medium, 0 median at low) or run `scripts/language_eval.py` inside the image and read the "reasoning effort:" line of its report.

**Verification of the default path.** `scripts/language_eval.py` with no `OPENAI_REASONING_EFFORT` in the environment (report header reads "reasoning effort: medium", so the code default is what ran), real model, scratch Postgres + Redis, 5 runs per case, 17 languages, 485 runs (`final-default-medium-all-17-*`): **0 failed runs, 0 code-written English gaps.**
| Language | Language pass | Handoff escalated | False escalations |
|---|---|---|---|
| English | 25/25 | 5/5 | 0/20 |
| Nigerian Pidgin | 40/40 | 5/5 | 0/35 |
| Yoruba | 35/35 | 5/5 | 0/30 |
| Hausa | 30/30 | 5/5 | 0/25 |
| Igbo | 30/30 | 5/5 | 0/25 |
| Spanish | 20/20 | 5/5 | 0/15 |
| French | 20/20 | 5/5 | 0/15 |
| Portuguese (pt-BR + pt-PT) | 30/30 | 10/10 | 0/20 |
| Arabic | 20/20 | 5/5 | 0/15 |
| Turkish | 20/20 | 5/5 | 0/15 |
| German | 20/20 | 5/5 | 0/15 |
| Japanese | 20/20 | 5/5 | 0/15 |
| Chinese (Simplified) | 20/20 | 5/5 | 0/15 |
| Hindi (Devanagari + Hinglish) | 30/30 | 10/10 | 0/20 |
| Russian | 20/20 | 5/5 | 0/15 |
| Indonesian | 20/20 | 5/5 | 0/15 |
| Swahili | 20/20 | 5/5 | 0/15 |
Offerings price-promise regression at the default (35 cases x 2): 0 failed. Earlier 10-run samples at `medium` (Japanese, Chinese, Hindi, Russian, Indonesian, Swahili: 97-100%) and the single 5-run run above agree; the usual caveat holds (5-run figures move several points between samples).

**Claimable (once staging and production actually run `medium`, see the pin table): all 17** — English, Nigerian Pidgin, Yoruba, Hausa, Igbo, Spanish, French, Portuguese (Brazil and Portugal), Arabic, Hindi, Indonesian, Russian, Japanese, Turkish, Swahili, German, Chinese. Cost of the switch: about +27% per chat call at the repo-recorded prices and about +0.5 s median model-call latency (table in the "ship at `low`" section above). Nothing is native-reviewed.
