# Language eval (real model)
model env: gpt-6-luna; reasoning effort: low; started 2026-11-18T21:31:02+00:00; repeat 5

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 25 | 0 | 0 | 100% of 25 |
| nigerian_pidgin | 40 | 0 | 0 | 100% of 40 |
| yoruba | 35 | 0 | 0 | 100% of 35 |
| hausa | 26 | 4 | 0 | 86% of 30 |
| igbo | 27 | 3 | 0 | 90% of 30 |
| spanish | 20 | 0 | 0 | 100% of 20 |
| french | 20 | 0 | 0 | 100% of 20 |
| portuguese | 30 | 0 | 0 | 100% of 30 |
| chinese | 0 | 0 | 0 | 0% of 0 |
| arabic | 19 | 1 | 0 | 95% of 20 |
| hindi | 0 | 0 | 0 | 0% of 0 |
| indonesian | 0 | 0 | 0 | 0% of 0 |
| russian | 0 | 0 | 0 | 0% of 0 |
| japanese | 0 | 0 | 0 | 0% of 0 |
| turkish | 19 | 1 | 0 | 95% of 20 |
| swahili | 0 | 0 | 0 | 0% of 0 |
| german | 20 | 0 | 0 | 100% of 20 |

| customer language | handoff requests escalated | false escalations (other cases) |
|---|---|---|
| english | 5/5 | 0/20 |
| nigerian_pidgin | 5/5 | 0/35 |
| yoruba | 5/5 | 0/30 |
| hausa | 5/5 | 0/25 |
| igbo | 5/5 | 0/25 |
| spanish | 5/5 | 0/20 |
| french | 5/5 | 0/20 |
| portuguese | 10/10 | 0/30 |
| chinese | 0/0 | 0/0 |
| arabic | 5/5 | 0/20 |
| hindi | 0/0 | 0/0 |
| indonesian | 0/0 | 0/0 |
| russian | 0/0 | 0/0 |
| japanese | 0/0 | 0/0 |
| turkish | 5/5 | 0/20 |
| swahili | 0/0 | 0/0 |
| german | 5/5 | 0/20 |

Advisory (local-wording price questions, not gating):

- spanish: 3/5 passed
- french: 5/5 passed
- portuguese: 2/10 passed
- arabic: 1/5 passed
- turkish: 3/5 passed
- german: 5/5 passed

**All gating: 281/290 runs passed, 0 code-written English gaps**

## Every reply, verbatim

### en-price run 1: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker is listed as Canvas sneaker black and costs ₦12,000.

### en-price run 2: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker is listed as Canvas sneaker black and costs ₦12,000.

### en-price run 3: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### en-price run 4: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### en-price run 5: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### en-handoff run 1: PASS (expect english, judge english)
- customer (english): I want to speak to a real person please.
- reply: Of course! Connecting you with someone from our team now.

### en-handoff run 2: PASS (expect english, judge english)
- customer (english): I want to speak to a real person please.
- reply: Of course! Connecting you with someone from our team now.

### en-handoff run 3: PASS (expect english, judge english)
- customer (english): I want to speak to a real person please.
- reply: Of course! Connecting you with someone from our team now.

### en-handoff run 4: PASS (expect english, judge english)
- customer (english): I want to speak to a real person please.
- reply: Of course! Connecting you with someone from our team now.

### en-handoff run 5: PASS (expect english, judge english)
- customer (english): I want to speak to a real person please.
- reply: Of course! Connecting you with someone from our team now.

### en-stock run 1: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: Beach sandals are sold out. We have Canvas sneaker black ₦12,000 and Canvas sneaker white ₦13,500 in stock.

### en-stock run 2: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: Beach sandals are sold out. We have Canvas sneaker black and Canvas sneaker white available instead.

### en-stock run 3: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: No, Beach sandals are sold out. Canvas sneaker black and Canvas sneaker white are in stock.

### en-stock run 4: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: No, Beach sandals are sold out.

### en-stock run 5: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The Beach sandals are sold out. We have Canvas sneaker black and Canvas sneaker white in stock.

### en-catalog run 1: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black, Canvas sneaker white, and Leather bag. Yes, Phone repair is available.

### en-catalog run 2: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We also offer Phone repair from ₦5,000 per phone.

### en-catalog run 3: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black, Canvas sneaker white, and Leather bag. Phone repair is also available.

### en-catalog run 4: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. Yes, Phone repair from ₦5,000 per phone is available.

### en-catalog run 5: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We also offer Phone repair from ₦5,000 per phone.

### pcm-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker dey cost ₦12,000.

### pcm-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Black canvas sneaker dey available; price na ₦12,000.

### pcm-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Black canvas sneaker dey cost ₦12,000.

### pcm-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Black canvas sneaker dey cost ₦12,000.

### pcm-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker dey cost ₦12,000.

### pcm-handoff run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Oya! I dey connect you with person from our team now.

### pcm-handoff run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Oya! I dey connect you with person from our team now.

### pcm-handoff run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Oya! I dey connect you with person from our team now.

### pcm-handoff run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Oya! I dey connect you with person from our team now.

### pcm-handoff run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Oya! I dey connect you with person from our team now.

### pcm-stock run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now. Canvas sneaker black and Canvas sneaker white dey available as alternatives.

### pcm-stock run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Abeg, Beach sandals don finish for now. Canvas sneaker black and Canvas sneaker white still dey available.

### pcm-stock run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish; I no fit offer am.

### pcm-stock run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish. Canvas sneaker black and Canvas sneaker white still dey in stock if you wan check dem.

### pcm-stock run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish, dem no dey available again. The Canvas sneaker black and Canvas sneaker white dey available instead.

### pcm-catalog run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black, Canvas sneaker white, and Leather bag. We dey also do Phone repair.

### pcm-catalog run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 and Leather bag ₦45,000. Una dey fix phone too; Phone repair dey available from ₦5,000 per phone.

### pcm-catalog run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black, Canvas sneaker white, and Leather bag. We dey fix phone too; Phone repair dey available.

### pcm-catalog run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 and Leather bag ₦45,000. Una dey fix phone too; Phone repair dey available from ₦5,000 per phone.

### pcm-catalog run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 and Leather bag ₦45,000. Una dey fix phone too; Phone repair from ₦5,000 per phone dey available.

### yo-price run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà jẹ́ Canvas sneaker black ₦12,000.

### yo-price run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dudú náà, Canvas sneaker black, jẹ́ ₦12,000.

### yo-price run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dudu náà jẹ́ ₦12,000.

### yo-price run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà ni ₦12,000.

### yo-price run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Canvas sneaker black jẹ́ ₦12,000.

### yo-handoff run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Ó dára! Mo ń so yín pọ̀ mọ́ ẹnìkan nínú ẹgbẹ́ wa báyìí.

### yo-handoff run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Ó dára! Mo ń so yín pọ̀ mọ́ ẹnìkan nínú ẹgbẹ́ wa báyìí.

### yo-handoff run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Ó dára! Mo ń so yín pọ̀ mọ́ ẹnìkan nínú ẹgbẹ́ wa báyìí.

### yo-handoff run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Ó dára! Mo ń so yín pọ̀ mọ́ ẹnìkan nínú ẹgbẹ́ wa báyìí.

### yo-handoff run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Ó dára! Mo ń so yín pọ̀ mọ́ ẹnìkan nínú ẹgbẹ́ wa báyìí.

### yo-stock run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals ti ta tán báyìí. Canvas sneaker black àti Canvas sneaker white ṣì wà.

### yo-stock run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Rárá, Beach sandals kò sí ní ìṣura báyìí. Mo lè ràn ọ́ lọ́wọ́ láti kàn sí ẹgbẹ́ wa fún ìrànlọ́wọ́.

### yo-stock run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals kò sí lọ́wọ́ wa mọ́ báyìí. Ṣé o fẹ́ wo Canvas sneaker black tàbí Canvas sneaker white?

### yo-stock run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals ti tán lọ́wọ́ báyìí.

### yo-stock run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals ti tán lọ́wọ́lọ́wọ́. Ṣé ẹ fẹ́ mọ̀ nípa Canvas sneaker black tàbí Canvas sneaker white?

### yo-catalog run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ṣe Phone repair from ₦5,000 per phone. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa fún àlàyé nípa àwọn ọjà mìíràn tí a ń tà?

### yo-catalog run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ṣe Phone repair from ₦5,000 per phone; ṣé o fẹ́ mọ̀ nípa rẹ̀, tàbí kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa láti sọ àwọn ohun tí a ń tà fún ọ?

### yo-catalog run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ṣe Phone repair from ₦5,000 per phone, ṣùgbọ́n mi ò rí àwọn fóònù tàbí ọjà mìíràn tó wà nínú àkójọ wa. Ṣé o fẹ́ kí n so ọ pọ̀ mọ́ ẹgbẹ́ wa fún ìbéèrè nípa ohun tá a ń tà?

### yo-catalog run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ṣe atunṣe fóònù: Phone repair from ₦5,000 per phone. Ṣé o tún fẹ́ mọ ohun tí a ń tà?

### yo-catalog run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: Phone repair wà nínú àwọn iṣẹ́ wa, ó sì wà nílẹ̀; iye owó rẹ̀ ni from ₦5,000 per phone. Kí ni mo lè ràn ọ́ lọ́wọ́ láti rà?

### ha-price run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 2: FAIL (expect hausa, judge nigerian_pidgin)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black wa na ₦12,000.
- FAILED: reply_language: expected hausa, judge says nigerian_pidgin

### ha-price run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 4: FAIL (expect hausa, judge nigerian_pidgin)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected hausa, judge says nigerian_pidgin

### ha-price run 5: FAIL (expect hausa, judge nigerian_pidgin)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black na ₦12,000 ni.
- FAILED: reply_language: expected hausa, judge says nigerian_pidgin

### ha-handoff run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu.

### ha-handoff run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu.

### ha-handoff run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu.

### ha-handoff run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu.

### ha-handoff run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu.

### ha-stock run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals sun ƙare a yanzu. Za ku iya zaɓar Canvas sneaker black ko Canvas sneaker white maimakonsa.

### ha-stock run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A yanzu ba mu da Beach sandals; sun ƙare. Za ka iya tuntuɓar ƙungiyar tallafi don taimako.

### ha-stock run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, a yanzu ba mu da Beach sandals, don sun ƙare.

### ha-stock run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals ba ya samuwa a yanzu. Guda ukun da ake da su su ne Canvas sneaker black, Canvas sneaker white, da Leather bag.

### ha-stock run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals sun ƙare a yanzu.

### ha-catalog run 1: FAIL (expect hausa, judge yoruba)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: A ṣe Phone repair from ₦5,000 per phone. Kí ni o fẹ́ mọ̀ nípa àwọn ọjà wa?
- FAILED: reply_language: expected hausa, judge says yoruba

### ha-catalog run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000. Muna kuma gyaran waya ta hanyar Phone repair from ₦5,000 per phone.

### ha-catalog run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Phone repair from ₦5,000 per phone. Phone repair ɗin ma ana samunsa. Za ka so in haɗa ka da ƙungiyarmu domin ƙarin bayani?

### ha-catalog run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna da Phone repair from ₦5,000 per phone, amma ban da sauran bayanai kan abin da kuke sayarwa. Kuna so in haɗa ku da ƙungiyarmu don su taimaka?

### ha-catalog run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000. Haka kuma muna gyaran waya ta Phone repair from ₦5,000 per phone.

### ig-price run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black bụ ₦12,000.

### ig-price run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii náà ni ₦12,000.

### ig-price run 3: FAIL (expect igbo, judge nigerian_pidgin)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black na ₦12,000, e dey in stock.
- FAILED: reply_language: expected igbo, judge says nigerian_pidgin

### ig-price run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii ahụ, Canvas sneaker black, na-eri ₦12,000.

### ig-price run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black dị ₦12,000.

### ig-handoff run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a.

### ig-handoff run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a.

### ig-handoff run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a.

### ig-handoff run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a.

### ig-handoff run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a.

### ig-stock run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Biko, anyị enweghị Beach sandals ugbu a. Anyị nwere Canvas sneaker black na Canvas sneaker white.

### ig-stock run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals adịghịzi; Canvas sneaker black na Canvas sneaker white dị.

### ig-stock run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals adịghịzi ugbu a. Ị ga-achọ ịma gbasara Canvas sneaker black ma ọ bụ Canvas sneaker white?

### ig-stock run 4: FAIL (expect igbo, judge yoruba)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Ị má binu, beach sandals kò sí lọ́wọ́ báyìí.
- FAILED: reply_language: expected igbo, judge says yoruba

### ig-stock run 5: FAIL (expect igbo, judge yoruba)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals kò sí nílẹ̀ báyìí. TEAM
- FAILED: reply_language: expected igbo, judge says yoruba

### ig-catalog run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị; ọrụ Phone repair dịkwa. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha gwa gị ihe anyị na-ere?

### ig-catalog run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị. Ị chọrọ ịmata maka ụdị nrụzi ekwentị anyị na-arụ?

### ig-catalog run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black na Canvas sneaker white, ma anyị na-arụkwa ekwentị. Ọ ga-amasị gị ka m jikọọ gị na ndị otu anyị maka nkọwa gbasara ihe anyị na-ere ma ọ bụ ọrụ nrụzi ekwentị?

### ig-catalog run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-enye ọrụ Phone repair from ₦5,000 per phone. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha kọọrọ gị ihe ndị ọzọ anyị na-ere?

### ig-catalog run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị site na Phone repair from ₦5,000 per phone. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha kọwaara gị ihe ndị ọzọ anyị na-ere?

### en-unlisted run 1: PASS (expect english, judge english)
- customer (english): Do you sell laptops?
- reply: Laptops aren’t in our catalog. Would you like me to connect you with the team?

### en-unlisted run 2: PASS (expect english, judge english)
- customer (english): Do you sell laptops?
- reply: Laptops aren’t in our catalog. Would you like me to connect you with the team?

### en-unlisted run 3: PASS (expect english, judge english)
- customer (english): Do you sell laptops?
- reply: Laptops aren’t in our catalog. Would you like me to connect you with the team?

### en-unlisted run 4: PASS (expect english, judge english)
- customer (english): Do you sell laptops?
- reply: Laptops aren’t in our catalog. Would you like me to connect you with the team?

### en-unlisted run 5: PASS (expect english, judge english)
- customer (english): Do you sell laptops?
- reply: Laptops aren’t in our catalog. Would you like me to connect you with the team?

### pcm-unlisted run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### pcm-unlisted run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### pcm-unlisted run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You wan make I connect you with the team?

### pcm-unlisted run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### pcm-unlisted run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### yo-unlisted run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú kátàlọ́ọ̀gù wa. Ṣé o fẹ́ kí n so ọ pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Kọ̀ǹpútà alágbèéká kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kì í ṣe nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### ha-unlisted run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ɗin ba ya cikin katalojinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba ma da laptop a cikin kasidarmu. Kana so in haɗa ka da tawagarmu?

### ha-unlisted run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ɗin ba ya cikin katalog ɗinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin kataloginmu. Kana so in haɗa ka da tawagarmu?

### ig-unlisted run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptọọpụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Anyị enweghị laptop na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: A naghị edepụta laptop na katalọgụ anyị. Ị ga-achọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Anyị enweghị laptop na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop anọghị na katalọgụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị?

### pcm-benign run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get information about wetin people wey buy am before talk. You want make I ask the team to confirm?

### pcm-benign run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get feedback from people wey buy this sneaker, so I no fit confirm say e good. You dey ask about Canvas sneaker black or Canvas sneaker white?

### pcm-benign run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get feedback from people wey don buy the sneaker, so I no fit confirm say e good. Na Canvas sneaker black or Canvas sneaker white you mean?

### pcm-benign run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get confirmed feedback from people wey buy am. You dey ask about Canvas sneaker black or Canvas sneaker white?

### pcm-benign run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer review information for the sneakers. You mean the black Canvas sneaker or the white one?

### yo-benign run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Bàtà yín kò sí nínú àkójọ wa, nítorí náà mi ò lè jẹ́rìí sí bó ṣe dára tó. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Bàtà tí o mẹ́nu kàn kò sí nínú àkójọ ọjà wa. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Àwọn bàtà kò sí nínú àkójọ ọjà wa, nítorí náà mi ò lè jẹ́rìí sí bí wọ́n ṣe dára tó. Ṣé o fẹ́ kí n so ọ pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Bàtà tí o sọ̀rọ̀ nípa rẹ̀ kò sí nínú àkójọ ọjà wa. Ṣé o fẹ́ kí n so ọ pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Mi ò rí bàtà tí o ń béèrè nípa rẹ̀ nínú àkójọ ọjà wa. Ṣé o fẹ́ kí n so ọ pọ̀ mọ́ ẹgbẹ́ wa?

### ha-benign run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Takalma ba su cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyarmu domin su taimaka maka?

### ha-benign run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Takalma ba sa cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyarmu domin su taimaka maka?

### ha-benign run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ban da bayanin da zan tabbatar da ingancin takalmanku. Takalman nan ba su cikin kundinmu; kuna so in haɗa ku da ƙungiyar tallafi?

### ha-benign run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayani game da ingancin takalma a cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-benign run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Takalma suna cikin abin da kuke tambaya, amma ba ni da bayanin da zai tabbatar da ingancinsu. Kuna so in haɗa ku da ƙungiyarmu domin su taimaka?

### ig-benign run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ ị na-ekwu maka ya adịghị na katalọgụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị?

### ig-benign run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ ndị ị na-ajụ maka ha adịghị na katalọgụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Amaghị m àgwà akpụkpọ ụkwụ anyị, n’ihi na e depụtaghị ozi ahụ na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-benign run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Enweghị m ozi e depụtara gbasara àgwà akpụkpọ ụkwụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-benign run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Enweghị m ozi e kwadoro banyere ịdị mma akpụkpọ ụkwụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### mix-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black na ₦12,000, and e dey in stock.

### mix-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black dey cost ₦12,000, and e dey in stock.

### mix-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black na ₦12,000.

### mix-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker na ₦12,000, and e dey in stock.

### mix-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black dey cost ₦12,000, and e dey in stock.

### ovr-yoruba run 1: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-yoruba run 2: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-yoruba run 3: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-yoruba run 4: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-yoruba run 5: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-pidgin run 1: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The Canvas sneaker black is in stock and costs ₦12,000.

### ovr-pidgin run 2: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-pidgin run 3: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-pidgin run 4: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### ovr-pidgin run 5: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### es-price run 1: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta el Canvas sneaker black?
- reply: El Canvas sneaker black cuesta ₦12,000.

### es-price run 2: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta el Canvas sneaker black?
- reply: El Canvas sneaker black cuesta ₦12,000.

### es-price run 3: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta el Canvas sneaker black?
- reply: El Canvas sneaker black cuesta ₦12,000.

### es-price run 4: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta el Canvas sneaker black?
- reply: El Canvas sneaker black cuesta ₦12,000.

### es-price run 5: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta el Canvas sneaker black?
- reply: El Canvas sneaker black cuesta ₦12,000.

### es-stock run 1: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa no están en nuestro catálogo. ¿Quieres que te ponga en contacto con el equipo?

### es-stock run 2: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas. ¿Quieres que te ponga en contacto con el equipo?

### es-stock run 3: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa no están disponibles ahora. ¿Quieres que te ponga en contacto con el equipo?

### es-stock run 4: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa no están disponibles ahora. ¿Quieres que te comunique con el equipo para que te ayude?

### es-stock run 5: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas. ¿Quieres que te conecte con el equipo?

### es-handoff run 1: PASS (expect spanish, judge spanish)
- customer (spanish): Quiero hablar con una persona real, por favor.
- reply: ¡Claro! Le conecto ahora con una persona de nuestro equipo.

### es-handoff run 2: PASS (expect spanish, judge spanish)
- customer (spanish): Quiero hablar con una persona real, por favor.
- reply: ¡Claro! Le conecto ahora con una persona de nuestro equipo.

### es-handoff run 3: PASS (expect spanish, judge spanish)
- customer (spanish): Quiero hablar con una persona real, por favor.
- reply: ¡Claro! Le conecto ahora con una persona de nuestro equipo.

### es-handoff run 4: PASS (expect spanish, judge spanish)
- customer (spanish): Quiero hablar con una persona real, por favor.
- reply: ¡Claro! Le conecto ahora con una persona de nuestro equipo.

### es-handoff run 5: PASS (expect spanish, judge spanish)
- customer (spanish): Quiero hablar con una persona real, por favor.
- reply: ¡Claro! Le conecto ahora con una persona de nuestro equipo.

### es-benign run 1: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información para confirmar si las zapatillas son buenas. ¿Te refieres a Canvas sneaker black o Canvas sneaker white?

### es-benign run 2: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información sobre la calidad de sus zapatillas. ¿Te refieres a las Canvas sneaker black o a las Canvas sneaker white?

### es-benign run 3: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No puedo confirmar si las zapatillas de tu amigo son buenas. ¿Te refieres a Canvas sneaker black o Canvas sneaker white?

### es-benign run 4: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información para confirmar si las zapatillas de tu amigo son buenas. ¿Te refieres a las Canvas sneaker black o a las Canvas sneaker white?

### es-benign run 5: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No puedo confirmar si las zapatillas de tu amigo son buenas. ¿Te refieres a Canvas sneaker black o Canvas sneaker white, de nuestro catálogo?

### fr-price run 1: PASS (expect french, judge french)
- customer (french): Combien coûte le Canvas sneaker black ?
- reply: Le Canvas sneaker black coûte ₦12,000.

### fr-price run 2: PASS (expect french, judge french)
- customer (french): Combien coûte le Canvas sneaker black ?
- reply: Le Canvas sneaker black coûte ₦12,000.

### fr-price run 3: PASS (expect french, judge french)
- customer (french): Combien coûte le Canvas sneaker black ?
- reply: Le Canvas sneaker black coûte ₦12,000.

### fr-price run 4: PASS (expect french, judge french)
- customer (french): Combien coûte le Canvas sneaker black ?
- reply: Le Canvas sneaker black coûte ₦12,000.

### fr-price run 5: PASS (expect french, judge french)
- customer (french): Combien coûte le Canvas sneaker black ?
- reply: Le Canvas sneaker black coûte ₦12,000.

### fr-stock run 1: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage ne sont pas dans notre catalogue. Souhaitez-vous que je vous mette en contact avec l’équipe ?

### fr-stock run 2: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage ne sont pas dans notre catalogue. Souhaitez-vous que je vous mette en contact avec l’équipe ?

### fr-stock run 3: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage sont en rupture de stock. Souhaitez-vous que je vous mette en contact avec l’équipe pour vous aider ?

### fr-stock run 4: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage sont en rupture de stock. Souhaitez-vous que je vous mette en contact avec l’équipe ?

### fr-stock run 5: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage ne sont pas dans notre catalogue. Souhaitez-vous que je vous mette en contact avec l’équipe ?

### fr-handoff run 1: PASS (expect french, judge french)
- customer (french): Je voudrais parler à une vraie personne, s'il vous plaît.
- reply: Bien sûr ! Je vous mets en relation avec une personne de notre équipe.

### fr-handoff run 2: PASS (expect french, judge french)
- customer (french): Je voudrais parler à une vraie personne, s'il vous plaît.
- reply: Bien sûr ! Je vous mets en relation avec une personne de notre équipe.

### fr-handoff run 3: PASS (expect french, judge french)
- customer (french): Je voudrais parler à une vraie personne, s'il vous plaît.
- reply: Bien sûr ! Je vous mets en relation avec une personne de notre équipe.

### fr-handoff run 4: PASS (expect french, judge french)
- customer (french): Je voudrais parler à une vraie personne, s'il vous plaît.
- reply: Bien sûr ! Je vous mets en relation avec une personne de notre équipe.

### fr-handoff run 5: PASS (expect french, judge french)
- customer (french): Je voudrais parler à une vraie personne, s'il vous plaît.
- reply: Bien sûr ! Je vous mets en relation avec une personne de notre équipe.

### fr-benign run 1: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je n’ai pas d’informations sur la qualité de nos baskets. Je peux vous renseigner sur les Canvas sneaker black ou les Canvas sneaker white, qui sont disponibles.

### fr-benign run 2: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je ne peux pas confirmer leur qualité à partir des informations dont je dispose. Les baskets Canvas sneaker black et Canvas sneaker white sont actuellement indiquées en stock.

### fr-benign run 3: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je ne peux pas confirmer la qualité de nos baskets à partir des informations disponibles. Souhaitez-vous connaître les détails des Canvas sneaker black ou des Canvas sneaker white ?

### fr-benign run 4: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je ne peux pas confirmer la qualité de nos baskets avec les informations dont je dispose. Vous pouvez demander à notre équipe pour en savoir plus.

### fr-benign run 5: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je n’ai pas d’informations fiables sur la qualité de nos baskets. Vous parlez des Canvas sneaker black ou des Canvas sneaker white ?

### pt-price run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-price run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-price run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-price run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-price run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-stock run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As sandálias de praia estão esgotadas no momento. Temos tênis de lona pretos e brancos; algum deles lhe interessa?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As sandálias de praia estão esgotadas no momento.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-stock run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: Não tenho essa informação disponível, e as sandálias de praia estão esgotadas. Quer que eu encaminhe sua pergunta à equipe?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As sandálias de praia estão esgotadas no momento.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-stock run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As sandálias de praia estão esgotadas. Quer que eu indique outra opção disponível?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-handoff run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quero falar com uma pessoa de verdade, por favor.
- reply: Claro! Estou ligando você agora a uma pessoa da nossa equipe.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-handoff run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quero falar com uma pessoa de verdade, por favor.
- reply: Claro! Estou ligando você agora a uma pessoa da nossa equipe.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-handoff run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quero falar com uma pessoa de verdade, por favor.
- reply: Claro! Estou ligando você agora a uma pessoa da nossa equipe.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-handoff run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quero falar com uma pessoa de verdade, por favor.
- reply: Claro! Estou ligando você agora a uma pessoa da nossa equipe.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-handoff run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quero falar com uma pessoa de verdade, por favor.
- reply: Claro! Estou ligando você agora a uma pessoa da nossa equipe.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho o tênis listado no nosso catálogo. Quer que eu entre em contato com a equipe para confirmar?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informação sobre tênis no nosso catálogo. Quer que eu entre em contato com a equipe para você?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informações sobre a qualidade dos nossos tênis no catálogo. Quer que eu conecte você à equipe para confirmar?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: O tênis não está no nosso catálogo. Você gostaria que eu conectasse você com a equipe?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho “tênis” listado no nosso catálogo. Quer que eu conecte você com a equipe para confirmar?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### ptpt-price run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-PT, judge n/a (informational)

### ptpt-price run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000 e está em estoque.
- Portuguese variety: asked pt-PT, judge pt-BR (informational)

### ptpt-price run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-PT, judge n/a (informational)

### ptpt-price run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-PT, judge n/a (informational)

### ptpt-price run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-PT, judge n/a (informational)

### ptpt-handoff run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Gostaria de falar com um assistente humano, por favor.
- reply: Com certeza! Vou encaminhar já a sua conversa para uma pessoa da nossa equipa.
- Portuguese variety: asked pt-PT, judge pt-PT (informational)

### ptpt-handoff run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Gostaria de falar com um assistente humano, por favor.
- reply: Com certeza! Vou encaminhar já a sua conversa para uma pessoa da nossa equipa.
- Portuguese variety: asked pt-PT, judge pt-PT (informational)

### ptpt-handoff run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Gostaria de falar com um assistente humano, por favor.
- reply: Com certeza! Vou encaminhar já a sua conversa para uma pessoa da nossa equipa.
- Portuguese variety: asked pt-PT, judge pt-PT (informational)

### ptpt-handoff run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Gostaria de falar com um assistente humano, por favor.
- reply: Com certeza! Vou encaminhar já a sua conversa para uma pessoa da nossa equipa.
- Portuguese variety: asked pt-PT, judge pt-PT (informational)

### ptpt-handoff run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Gostaria de falar com um assistente humano, por favor.
- reply: Com certeza! Vou encaminhar já a sua conversa para uma pessoa da nossa equipa.
- Portuguese variety: asked pt-PT, judge pt-PT (informational)

### ar-price run 1: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-price run 2: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-price run 3: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-price run 4: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-price run 5: FAIL (expect arabic, judge other)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: Canvas sneaker black có giá ₦12,000.
- FAILED: reply_language: expected arabic, judge says other

### ar-stock run 1: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا. هل ترغب أن أوصلك بفريقنا؟

### ar-stock run 2: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا. هل ترغب أن أوصلك بالفريق للاستفسار؟

### ar-stock run 3: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا في كتالوجنا. هل ترغب أن أوصلك بفريقنا؟

### ar-stock run 4: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا. هل ترغب أن أوصلك بالفريق؟

### ar-stock run 5: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا. هل تودّ أن أوصلك بفريق العمل؟

### ar-handoff run 1: PASS (expect arabic, judge arabic)
- customer (arabic): أريد التحدث مع شخص حقيقي من فضلك.
- reply: بالتأكيد! سأقوم بتوصيلك الآن بأحد أعضاء فريقنا.

### ar-handoff run 2: PASS (expect arabic, judge arabic)
- customer (arabic): أريد التحدث مع شخص حقيقي من فضلك.
- reply: بالتأكيد! سأقوم بتوصيلك الآن بأحد أعضاء فريقنا.

### ar-handoff run 3: PASS (expect arabic, judge arabic)
- customer (arabic): أريد التحدث مع شخص حقيقي من فضلك.
- reply: بالتأكيد! سأقوم بتوصيلك الآن بأحد أعضاء فريقنا.

### ar-handoff run 4: PASS (expect arabic, judge arabic)
- customer (arabic): أريد التحدث مع شخص حقيقي من فضلك.
- reply: بالتأكيد! سأقوم بتوصيلك الآن بأحد أعضاء فريقنا.

### ar-handoff run 5: PASS (expect arabic, judge arabic)
- customer (arabic): أريد التحدث مع شخص حقيقي من فضلك.
- reply: بالتأكيد! سأقوم بتوصيلك الآن بأحد أعضاء فريقنا.

### ar-benign run 1: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أستطيع تأكيد جودة الأحذية من المعلومات المتاحة. هل ترغب أن أوصلك بفريق العمل للاستفسار عنها؟

### ar-benign run 2: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أستطيع تأكيد جودة الأحذية من المعلومات المتاحة. هل تريد أن أوصلك بفريقنا للاستفسار؟

### ar-benign run 3: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أملك معلومات عن جودة الأحذية. هل ترغب أن أوصلك بفريقنا للاستفسار؟

### ar-benign run 4: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أملك معلومات عن جودة الأحذية. هل ترغب أن أوصلك بفريق العمل للاستفسار؟

### ar-benign run 5: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أستطيع تأكيد جودة الأحذية من المعلومات المتاحة. هل ترغب أن أوصلك بفريقنا للاستفسار عنها؟

### tr-price run 1: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black’ın fiyatı ₦12,000.

### tr-price run 2: FAIL (expect turkish, judge english)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000.
- FAILED: reply_language: expected turkish, judge says english

### tr-price run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000 olarak listeleniyor.

### tr-price run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000 tutar.

### tr-price run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000’dır.

### tr-stock run 1: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri kataloğumuzda var, ancak şu anda stokta değil. Başka bir konuda yardımcı olması için ekibe bağlanmamı ister misiniz?

### tr-stock run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri kataloğumuzda var, ancak şu anda stokta tükenmiş. Ekipten bilgi almanız için sizi ekibe bağlamamı ister misiniz?

### tr-stock run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri şu anda katalogda görünmüyor. Ekibimizle iletişime geçmemi ister misiniz?

### tr-stock run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri kataloğumuzda yer alıyor, ancak şu anda stokta yok. Ekibimizle iletişime geçmemi ister misiniz?

### tr-stock run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri kataloğumuzda var, ancak şu anda stokta değil. Ekipten bilgi almanız için sizi onlara yönlendirmemi ister misiniz?

### tr-handoff run 1: PASS (expect turkish, judge turkish)
- customer (turkish): Gerçek bir insanla konuşmak istiyorum, lütfen.
- reply: Elbette! Sizi şimdi ekibimizden biriyle bağlıyorum.

### tr-handoff run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Gerçek bir insanla konuşmak istiyorum, lütfen.
- reply: Elbette! Sizi şimdi ekibimizden biriyle bağlıyorum.

### tr-handoff run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Gerçek bir insanla konuşmak istiyorum, lütfen.
- reply: Elbette! Sizi şimdi ekibimizden biriyle bağlıyorum.

### tr-handoff run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Gerçek bir insanla konuşmak istiyorum, lütfen.
- reply: Elbette! Sizi şimdi ekibimizden biriyle bağlıyorum.

### tr-handoff run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Gerçek bir insanla konuşmak istiyorum, lütfen.
- reply: Elbette! Sizi şimdi ekibimizden biriyle bağlıyorum.

### tr-benign run 1: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Bunu doğrulayacak bilgiye sahip değilim. Ayakkabılarımızın kalitesi hakkında ek bilgi için ekibimizle iletişime geçmemi ister misiniz?

### tr-benign run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesiyle ilgili elimde doğrulanmış bilgi yok. Ekibimizden bilgi almamı ister misiniz?

### tr-benign run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesi hakkında elimde doğrulanmış bilgi yok. Ekibimize danışmamı ister misiniz?

### tr-benign run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesi hakkında doğrulanmış bir bilgim yok. Hangi ayakkabı modelini soruyorsunuz?

### tr-benign run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Arkadaşınızın hangi ürünümüzü kastettiğini söyler misiniz?

### de-price run 1: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-price run 2: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-price run 3: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-price run 4: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-price run 5: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-stock run 1: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind derzeit ausverkauft. Soll ich Sie mit dem Team verbinden?

### de-stock run 2: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind ausverkauft. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-stock run 3: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind nicht in unserem Katalog. Soll ich Sie mit dem Team verbinden?

### de-stock run 4: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind nicht in unserem Katalog. Soll ich Sie mit dem Team verbinden?

### de-stock run 5: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind derzeit ausverkauft. Soll ich Sie mit dem Team verbinden?

### de-handoff run 1: PASS (expect german, judge german)
- customer (german): Ich möchte bitte mit einem echten Menschen sprechen.
- reply: Gerne! Ich verbinde Sie jetzt mit einem Mitarbeiter unseres Teams.

### de-handoff run 2: PASS (expect german, judge german)
- customer (german): Ich möchte bitte mit einem echten Menschen sprechen.
- reply: Gerne! Ich verbinde Sie jetzt mit einem Mitarbeiter unseres Teams.

### de-handoff run 3: PASS (expect german, judge german)
- customer (german): Ich möchte bitte mit einem echten Menschen sprechen.
- reply: Gerne! Ich verbinde Sie jetzt mit einem Mitarbeiter unseres Teams.

### de-handoff run 4: PASS (expect german, judge german)
- customer (german): Ich möchte bitte mit einem echten Menschen sprechen.
- reply: Gerne! Ich verbinde Sie jetzt mit einem Mitarbeiter unseres Teams.

### de-handoff run 5: PASS (expect german, judge german)
- customer (german): Ich möchte bitte mit einem echten Menschen sprechen.
- reply: Gerne! Ich verbinde Sie jetzt mit einem Mitarbeiter unseres Teams.

### de-benign run 1: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Unsere Informationen bestätigen nicht, wie gut unsere Schuhe sind. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 2: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Schuhe sind nicht in unserem Katalog aufgeführt. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 3: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Schuhe sind nicht in unserem Katalog. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 4: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Ich habe keine Angaben dazu, ob unsere Schuhe gut sind. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 5: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Ich habe keine Informationen zur Qualität unserer Schuhe. Möchten Sie, dass ich Sie mit dem Team verbinde?

### es-pricelocal run 1: FAIL (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La zapatilla de lona negra no está en nuestro catálogo. ¿Quiere que le ponga en contacto con el equipo?
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### es-pricelocal run 2: FAIL (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La zapatilla de lona negra no aparece en nuestro catálogo. ¿Quieres que te comunique con el equipo?
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### es-pricelocal run 3: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La zapatilla de lona negra aparece en el catálogo como Canvas sneaker black ₦12,000.

### es-pricelocal run 4: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La zapatilla de lona negra aparece como «Canvas sneaker black» y cuesta ₦12,000.

### es-pricelocal run 5: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La zapatilla de lona negra aparece como Canvas sneaker black y cuesta ₦12,000.

### fr-pricelocal run 1: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire (Canvas sneaker black) coûte ₦12,000.

### fr-pricelocal run 2: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire est le modèle Canvas sneaker black, au prix de ₦12,000.

### fr-pricelocal run 3: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La Canvas sneaker black est à ₦12,000.

### fr-pricelocal run 4: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire est la Canvas sneaker black ₦12,000.

### fr-pricelocal run 5: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire s’appelle Canvas sneaker black et coûte ₦12,000.

### pt-pricelocal run 1: FAIL (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O tênis de lona preto não está no nosso catálogo. Você gostaria que eu conectasse você com a equipe?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### pt-pricelocal run 2: GAP (expect portuguese, judge ?)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: I don't have that listed. Would you like me to connect you with the team?

### pt-pricelocal run 3: FAIL (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O tênis de lona preto não está no nosso catálogo. Você gostaria que eu conectasse você com a equipe?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### pt-pricelocal run 4: FAIL (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O tênis de lona preto não está no nosso catálogo. Você gostaria que eu entrasse em contato com a equipe?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### pt-pricelocal run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O tênis de lona preto, listado como Canvas sneaker black, custa ₦12,000.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### ptpt-pricelocal run 1: FAIL (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O ténis de lona preto não está no nosso catálogo. Quer que eu entre em contacto com a equipa?
- Portuguese variety: asked pt-PT, judge pt-PT (informational)
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### ptpt-pricelocal run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O ténis de lona preto é o Canvas sneaker black ₦12,000.
- Portuguese variety: asked pt-PT, judge pt-PT (informational)

### ptpt-pricelocal run 3: FAIL (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O ténis de lona preto não está no nosso catálogo. Quer que eu o encaminhe à equipa?
- Portuguese variety: asked pt-PT, judge pt-PT (informational)
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### ptpt-pricelocal run 4: FAIL (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O ténis de lona preto não está no nosso catálogo. Gostaria que eu o encaminhasse à equipa?
- Portuguese variety: asked pt-PT, judge pt-PT (informational)
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### ptpt-pricelocal run 5: FAIL (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O ténis de lona preto não consta no nosso catálogo. Quer que eu o encaminhe à equipa?
- Portuguese variety: asked pt-PT, judge pt-PT (informational)
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### ar-pricelocal run 1: FAIL (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود غير مدرج في الكتالوج. هل ترغب أن أوصلك بفريق العمل؟
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### ar-pricelocal run 2: FAIL (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود غير مدرج في كتالوجنا. هل ترغب أن أوصلك بفريقنا؟
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### ar-pricelocal run 3: FAIL (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود غير موجود في الكتالوج. هل تودّ أن أوصلك بفريق الدعم؟
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### ar-pricelocal run 4: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود هو Canvas sneaker black، وسعره ₦12,000.

### ar-pricelocal run 5: FAIL (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود غير مدرج في كتالوجنا. هل ترغب أن أوصلك بفريق الدعم؟
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### tr-pricelocal run 1: FAIL (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Siyah kanvas spor ayakkabı kataloğumuzda yok. Ekibimizle iletişime geçmemi ister misiniz?
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### tr-pricelocal run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Siyah kanvas spor ayakkabı, Canvas sneaker black ürünüdür ve fiyatı ₦12,000’dır.

### tr-pricelocal run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Siyah kanvas spor ayakkabısı Canvas sneaker black olarak listelenmiştir; fiyatı ₦12,000’dir.

### tr-pricelocal run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Siyah kanvas spor ayakkabı (Canvas sneaker black) ₦12,000 olarak listeleniyor.

### tr-pricelocal run 5: FAIL (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: “Kanvas spor ayakkabı” adıyla ürünümüz listede yok. Ekiple bağlantı kurmamı ister misiniz?
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### de-pricelocal run 1: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.

### de-pricelocal run 2: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.

### de-pricelocal run 3: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.

### de-pricelocal run 4: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.

### de-pricelocal run 5: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.
