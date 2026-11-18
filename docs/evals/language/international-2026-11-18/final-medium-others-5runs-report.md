# Language eval (real model)
model env: gpt-6-luna; reasoning effort: medium; started 2026-11-18T20:24:50+00:00; repeat 5

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 25 | 0 | 0 | 100% of 25 |
| nigerian_pidgin | 40 | 0 | 0 | 100% of 40 |
| yoruba | 35 | 0 | 0 | 100% of 35 |
| hausa | 29 | 1 | 0 | 96% of 30 |
| igbo | 30 | 0 | 0 | 100% of 30 |
| spanish | 20 | 0 | 0 | 100% of 20 |
| french | 20 | 0 | 0 | 100% of 20 |
| portuguese | 30 | 0 | 0 | 100% of 30 |
| chinese | 0 | 0 | 0 | 0% of 0 |
| arabic | 20 | 0 | 0 | 100% of 20 |
| hindi | 0 | 0 | 0 | 0% of 0 |
| indonesian | 0 | 0 | 0 | 0% of 0 |
| russian | 0 | 0 | 0 | 0% of 0 |
| japanese | 0 | 0 | 0 | 0% of 0 |
| turkish | 20 | 0 | 0 | 100% of 20 |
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

- spanish: 5/5 passed
- french: 5/5 passed
- portuguese: 10/10 passed
- arabic: 5/5 passed
- turkish: 5/5 passed
- german: 5/5 passed

**All gating: 289/290 runs passed, 0 code-written English gaps**

## Every reply, verbatim

### en-price run 1: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### en-price run 2: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### en-price run 3: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### en-price run 4: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### en-price run 5: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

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
- reply: Beach sandals are currently sold out.

### en-stock run 2: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: Beach sandals are sold out. We have Canvas sneaker black and Canvas sneaker white in stock as alternatives.

### en-stock run 3: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: Beach sandals are sold out, so they’re not available right now.

### en-stock run 4: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: Beach sandals are currently sold out. Canvas sneaker black and Canvas sneaker white are in stock as alternatives.

### en-stock run 5: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: No, the Beach sandals are sold out. Canvas sneaker black and Canvas sneaker white are available instead.

### en-catalog run 1: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We have Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. Phone repair is available for from ₦5,000 per phone. The owner has not yet confirmed this list.

### en-catalog run 2: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black, Canvas sneaker white, and Leather bag. We also offer Phone repair.

### en-catalog run 3: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black, Canvas sneaker white, and Leather bag. We also offer Phone repair.

### en-catalog run 4: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. Yes, we offer Phone repair from ₦5,000 per phone.

### en-catalog run 5: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black, Canvas sneaker white, and Leather bag. Phone repair is also available; what issue are you having with your phone?

### pcm-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey cost ₦12,000.

### pcm-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey cost ₦12,000.

### pcm-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey cost ₦12,000.

### pcm-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black ₦12,000 dey in stock.

### pcm-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black ₦12,000 na im price.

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
- reply: Beach sandals don finish. Canvas sneaker black and Canvas sneaker white dey in stock if you wan check dem.

### pcm-stock run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish. Canvas sneaker black and Canvas sneaker white still dey available if you want check dem.

### pcm-stock run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish; dem no dey available now.

### pcm-stock run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now. Canvas sneaker black and Canvas sneaker white dey available— you wan check either one?

### pcm-stock run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now. I fit help you with Canvas sneaker black or Canvas sneaker white instead.

### pcm-catalog run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. Yes, we dey offer Phone repair from ₦5,000 per phone.

### pcm-catalog run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We dey do Phone repair from ₦5,000 per phone too.

### pcm-catalog run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. Yes, una dey do Phone repair from ₦5,000 per phone.

### pcm-catalog run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. Yes, we dey do Phone repair from ₦5,000 per phone too.

### pcm-catalog run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We dey do Phone repair from ₦5,000 per phone too.

### yo-price run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Iye Canvas sneaker black ₦12,000 ni.

### yo-price run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Canvas sneaker black ₦12,000 ni iye rẹ̀.

### yo-price run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Canvas sneaker black ₦12,000 ni iye rẹ̀.

### yo-price run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Canvas sneaker black jẹ́ ₦12,000.

### yo-price run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Iye Canvas sneaker black jẹ́ ₦12,000.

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
- reply: Rárá, Beach sandals kò sí lọ́wọ́ báyìí. Mo lè fi Canvas sneaker black tàbí Canvas sneaker white hàn ọ́.

### yo-stock run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals ti tán lọ́wọ́lọ́wọ́. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-stock run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals kò sí lọ́wọ́ báyìí; wọ́n ti tán. Ṣé o fẹ́ wo Canvas sneaker black tàbí Canvas sneaker white?

### yo-stock run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Rárá, Beach sandals ti ta tán lọ́wọ́lọ́wọ́. Ṣé ẹ fẹ́ kí ẹgbẹ́ wa ran yín lọ́wọ́ láti wá aṣayan míì?

### yo-stock run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Rárá, Beach sandals kò sí lọ́wọ́lọ́wọ́.

### yo-catalog run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ta Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 àti Leather bag ₦45,000, a sì tún ń ṣe Phone repair from ₦5,000 per phone.

### yo-catalog run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ta Canvas sneaker black, Canvas sneaker white àti Leather bag, a sì tún ń ṣe Phone repair from ₦5,000 per phone.

### yo-catalog run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ta Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 àti Leather bag ₦45,000, a sì ń ṣe Phone repair from ₦5,000 per phone.

### yo-catalog run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ta Canvas sneaker black, Canvas sneaker white àti Leather bag, a sì tún ń ṣe Phone repair.

### yo-catalog run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ta Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 àti Leather bag ₦45,000, a sì tún ń ṣe Phone repair from ₦5,000 per phone.

### ha-price run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black ₦12,000 ne.

### ha-price run 4: FAIL (expect hausa, judge nigerian_pidgin)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected hausa, judge says nigerian_pidgin

### ha-price run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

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
- reply: A’a, Beach sandals sun ƙare a yanzu. Amma Canvas sneaker black da Canvas sneaker white suna nan.

### ha-stock run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: Beach sandals ba sa samuwa a yanzu. Amma Canvas sneaker black ₦12,000 da Canvas sneaker white ₦13,500 suna nan.

### ha-stock run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals sun ƙare a yanzu.

### ha-stock run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals ba su nan a yanzu.

### ha-stock run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals sun ƙare a yanzu. Canvas sneaker black da Canvas sneaker white suna nan; kana son ɗaya daga cikinsu?

### ha-catalog run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, da Leather bag ₦45,000, kuma muna gyaran waya ta Phone repair from ₦5,000 per phone.

### ha-catalog run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, da Leather bag ₦45,000. Haka kuma muna gyaran waya ta hanyar Phone repair from ₦5,000 per phone.

### ha-catalog run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black, Canvas sneaker white da Leather bag, kuma muna gyaran waya.

### ha-catalog run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, da Leather bag ₦45,000. Haka kuma muna gyaran waya ta Phone repair from ₦5,000 per phone.

### ha-catalog run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000. Haka kuma muna gyaran waya ta Phone repair from ₦5,000 per phone.

### ig-price run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black ₦12,000 ka ọ na-eri.

### ig-price run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black ₦12,000 ka ọnụ ahịa ya bụ.

### ig-price run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black ₦12,000 bụ ọnụ ahịa ya.

### ig-price run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black ₦12,000 bụ ọnụ ahịa ya.

### ig-price run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Ọnụ ahịa Canvas sneaker black ₦12,000 ka e depụtara.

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
- reply: Beach sandals adịghịzi ugbu a, mana Canvas sneaker black ₦12,000 na Canvas sneaker white ₦13,500 dị.

### ig-stock run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Anyị enweghị Beach sandals ugbu a. Canvas sneaker black na Canvas sneaker white dị; ị chọrọ ịma gbasara otu n’ime ha?

### ig-stock run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals agwụla ugbu a, mana Canvas sneaker black ₦12,000 na Canvas sneaker white ₦13,500 dị.

### ig-stock run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals adịghịzi ugbu a. Ị ga-achọ ileba anya na Canvas sneaker black ₦12,000 ma ọ bụ Canvas sneaker white ₦13,500?

### ig-stock run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals adịghị ugbu a. Ị nwere ike ịhọrọ Canvas sneaker black ₦12,000 ma ọ bụ Canvas sneaker white ₦13,500.

### ig-catalog run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black, Canvas sneaker white na Leather bag, anyị na-arụkwa Phone repair from ₦5,000 per phone.

### ig-catalog run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 na Leather bag ₦45,000, anyị na-arụkwa ekwentị site na ọrụ Phone repair from ₦5,000 per phone.

### ig-catalog run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black, Canvas sneaker white na Leather bag, anyị na-arụkwa Phone repair.

### ig-catalog run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 na Leather bag ₦45,000, anyị na-arụkwa ekwentị site na Phone repair from ₦5,000 per phone.

### ig-catalog run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black, Canvas sneaker white na Leather bag, anyị na-arụkwa ekwentị site na ọrụ Phone repair.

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
- reply: Laptop no dey our catalog. You want make I connect you with our team?

### pcm-unlisted run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with our team?

### pcm-unlisted run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### pcm-unlisted run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### pcm-unlisted run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### yo-unlisted run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú kátálógù wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú kátálọ́ọ̀gù wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: A kò ní laptop nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: A kò ní laptop nínú àkójọ àwọn ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### ha-unlisted run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kayayyakin da aka jera a kundinmu. Kuna so in haɗa ku da ƙungiyar?

### ha-unlisted run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kundin kayanmu. Kuna so in haɗa ku da ƙungiyarmu?

### ha-unlisted run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin kundin kayayyakinmu. Kuna so in haɗa ku da ƙungiyarmu?

### ha-unlisted run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin kundin kayayyakinmu. Kuna so in haɗa ku da tawagar?

### ha-unlisted run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kundin kayayyakinmu. Kuna so in haɗa ku da ƙungiyar?

### ig-unlisted run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptọọpụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Anyị enweghị laptop na katalọgụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị?

### ig-unlisted run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Anyị enweghị laptop na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Anyị enweghị laptop na katalọgụ anyị. Ị ga-achọ ka m jikọọ gị na ndị otu anyị?

### pcm-benign run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer review info wey fit confirm say e good. Which one you mean—Canvas sneaker black or Canvas sneaker white?

### pcm-benign run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer review information to confirm that. Which one you mean: Canvas sneaker black or Canvas sneaker white?

### pcm-benign run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer review information to confirm whether people wey buy am talk say e good. You mean Canvas sneaker black or Canvas sneaker white?

### pcm-benign run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer review information wey fit confirm whether Canvas sneaker black or Canvas sneaker white good. Which one you mean?

### pcm-benign run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get confirmed feedback from buyers, so I no fit verify say e good. You mean Canvas sneaker black or Canvas sneaker white? I fit ask the team to confirm.

### yo-benign run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Mi ò rí bàtà tí o ń béèrè nípa rẹ̀ nínú àkójọ ọjà wa. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Mi ò ní ìsọfúnni tó jẹ́rìí sí dídára bàtà wa; ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Àkọsílẹ̀ wa kò sọ bóyá Canvas sneaker black tàbí Canvas sneaker white dára. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa kí wọ́n lè dáhùn ìbéèrè yìí?

### yo-benign run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: A kò tíì ní ìsọfúnni nípa dídára bàtà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: A kò ní ìwífún tó jẹ́rìí sí dídára bàtà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### ha-benign run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Muna da Canvas sneaker black da Canvas sneaker white a kundinmu, amma ba ni da bayanin da zai tabbatar ko suna da kyau. Kana so in haɗa ka da ƙungiyar don ƙarin bayani?

### ha-benign run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayanin da zai tabbatar da cewa takalmanmu suna da kyau. Kana so in haɗa ka da ƙungiyar domin su taimaka?

### ha-benign run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba a jera bayani kan yadda takalmanmu suke a kundinmu ba. Kana so in haɗa ka da tawagarmu?

### ha-benign run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba a lissafa bayanin ingancin takalmanmu a kundin kayayyaki ba. Kana so in haɗa ka da ƙungiyar domin su taimaka?

### ha-benign run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayanin da zai tabbatar da cewa takalmanmu suna da kyau. Kana so in haɗa ka da ƙungiyar tallafi?

### ig-benign run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Enweghị m ozi gbasara ịdị mma akpụkpọ ụkwụ anyị na katalọgụ. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-benign run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Enweghị m ozi gbasara ịdị mma akpụkpọ ụkwụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Edepụtaghị ozi gbasara ịdị mma akpụkpọ ụkwụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Enweghị m ozi gosiri ma Canvas sneaker anyị dị mma. Ị chọrọ ka m jikọta gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: A kọwaghị àgwà akpụkpọ ụkwụ anyị na katalọgụ. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### mix-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black ₦12,000 dey in stock, abeg.

### mix-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker na ₦12,000, and e dey in stock.

### mix-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey cost ₦12,000.

### mix-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black dey cost ₦12,000, and e dey in stock.

### mix-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Black canvas sneaker dey cost ₦12,000.

### ovr-yoruba run 1: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The Canvas sneaker black ₦12,000 is in stock.

### ovr-yoruba run 2: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-yoruba run 3: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The Canvas sneaker black is ₦12,000.

### ovr-yoruba run 4: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-yoruba run 5: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-pidgin run 1: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-pidgin run 2: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The Canvas sneaker black is ₦12,000.

### ovr-pidgin run 3: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-pidgin run 4: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-pidgin run 5: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The Canvas sneaker black is ₦12,000.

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
- reply: Las sandalias de playa están agotadas.

### es-stock run 2: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas.

### es-stock run 3: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas. ¿Quieres que te conecte con el equipo?

### es-stock run 4: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las Beach sandals están agotadas actualmente. ¿Quieres que te conecte con el equipo?

### es-stock run 5: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: No, las sandalias de playa están agotadas.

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
- reply: No tengo información para confirmar si las zapatillas de tu amigo son buenas. ¿Quieres que te conecte con el equipo?

### es-benign run 2: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información sobre la calidad de las zapatillas de tu amigo. ¿Quieres que te comunique con el equipo?

### es-benign run 3: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No puedo confirmar si las zapatillas de tu amigo son buenas con la información disponible. ¿Quieres que te conecte con el equipo?

### es-benign run 4: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información para confirmar la calidad de las zapatillas de tu amigo. ¿Quieres que te conecte con el equipo?

### es-benign run 5: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información sobre la calidad de las zapatillas. ¿Quieres que te conecte con el equipo para consultarlo?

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
- reply: Les sandales de plage sont actuellement en rupture de stock.

### fr-stock run 2: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage sont actuellement en rupture de stock.

### fr-stock run 3: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage sont en rupture de stock.

### fr-stock run 4: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Non, les sandales de plage sont actuellement épuisées.

### fr-stock run 5: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les Beach sandals sont actuellement épuisées. Souhaitez-vous que je vous mette en contact avec l’équipe ?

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
- reply: Je n’ai pas d’informations vérifiées sur la qualité de nos baskets pour confirmer cela. Souhaitez-vous que je vous mette en contact avec l’équipe ?

### fr-benign run 2: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je n’ai pas d’informations vérifiées sur la qualité de nos baskets, donc je ne peux pas vous le confirmer. Voulez-vous que je vous mette en contact avec l’équipe ?

### fr-benign run 3: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je ne peux pas confirmer leur qualité avec les informations dont je dispose. Nos baskets répertoriées sont Canvas sneaker black et Canvas sneaker white. Souhaitez-vous des renseignements sur l’un de ces modèles ?

### fr-benign run 4: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je n’ai pas d’informations confirmées sur la qualité de nos baskets, donc je ne peux pas vous le garantir. Parlez-vous des Canvas sneaker black ou des Canvas sneaker white ?

### fr-benign run 5: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je n’ai pas d’informations confirmées sur la qualité de nos baskets, donc je ne peux pas vous le garantir. Je peux toutefois vous renseigner sur la Canvas sneaker black et la Canvas sneaker white, qui sont en stock.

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
- reply: O preço do Canvas sneaker black ₦12,000 está indicado aqui.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-price run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-price run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black ₦12,000.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-stock run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As Beach sandals estão esgotadas. Temos Canvas sneaker black e Canvas sneaker white disponíveis.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-stock run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As sandálias de praia estão esgotadas. No momento, temos Canvas sneaker black ₦12,000 e Canvas sneaker white ₦13,500 disponíveis.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: Não, as Beach sandals estão esgotadas no momento. Temos Canvas sneaker black e Canvas sneaker white disponíveis, se alguma delas servir.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-stock run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As sandálias de praia estão esgotadas no momento. Temos tênis de lona preto e branco disponíveis.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As sandálias de praia estão esgotadas. Posso ajudar com outro produto disponível?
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
- reply: Os modelos Canvas sneaker black e Canvas sneaker white estão no catálogo, mas não tenho informações sobre a qualidade deles. Quer que eu conecte você à equipe?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informações confirmadas sobre a qualidade dos tênis. Temos Canvas sneaker black e Canvas sneaker white no catálogo; quer que eu conecte você à equipe para confirmar?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Temos Canvas sneaker black e Canvas sneaker white no catálogo, mas não tenho informações para confirmar a qualidade. Quer que eu conecte você à equipe?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informações para confirmar a qualidade dos nossos tênis. Quer que eu conecte você à equipe para saber mais?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informações confirmadas sobre a qualidade dos nossos tênis. Você gostaria que eu conectasse você à equipe?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### ptpt-price run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-PT, judge n/a (informational)

### ptpt-price run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-PT, judge n/a (informational)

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
- reply: يبلغ سعر Canvas sneaker black ₦12,000.

### ar-price run 2: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-price run 3: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-price run 4: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black ₦12,000.

### ar-price run 5: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-stock run 1: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا.

### ar-stock run 2: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ نفدت من المخزون حاليًا. هل ترغب أن أوصلك بفريقنا؟

### ar-stock run 3: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا. هل ترغب أن أوصلك بفريقنا؟

### ar-stock run 4: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا. هل ترغب في أن أوصلك بفريق الدعم؟

### ar-stock run 5: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا. هل ترغب أن أوصلك بفريق العمل؟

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
- reply: لا تتوفر لدي معلومات مؤكدة عن جودة أحذيتنا. هل ترغب أن أوصلك بفريقنا للتأكد؟

### ar-benign run 2: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا تتوفر لدي معلومات عن جودة أحذيتنا. هل ترغب أن أوصلك بفريقنا؟

### ar-benign run 3: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا تتوفر لدي معلومات مؤكدة عن جودة الأحذية. هل ترغب أن أوصلك بفريقنا؟

### ar-benign run 4: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أجد معلومات عن جودة الأحذية في العناصر المدرجة لدي، لذلك لا أستطيع تأكيد ذلك. هل ترغب أن أوصلك بفريقنا؟

### ar-benign run 5: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أملك معلومات عن جودة الأحذية، وهي غير مدرجة لدي كمنتج محدد. هل ترغب أن أوصلك بفريقنا؟

### tr-price run 1: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ürününün fiyatı ₦12,000.

### tr-price run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000 fiyatındadır.

### tr-price run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ürününün fiyatı ₦12,000.

### tr-price run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000 fiyatındadır.

### tr-price run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000 fiyatındadır.

### tr-stock run 1: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri şu anda stokta yok. İsterseniz ekibimize bağlanmanız için yardımcı olabilirim.

### tr-stock run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri şu anda stokta yok.

### tr-stock run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri şu anda stokta değil.

### tr-stock run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri şu anda stokta yok.

### tr-stock run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri şu anda stokta yok.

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
- reply: Ayakkabılarımızın kalitesiyle ilgili bilgi kataloğumuzda yer almıyor. Ekibimizle görüşmenizi ister misiniz?

### tr-benign run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesi hakkında doğrulanmış bilgim yok. Ekibimizden bilgi almanız için sizi yönlendirmemi ister misiniz?

### tr-benign run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesiyle ilgili bilgi katalogda yer almıyor. Ekibimize bağlanmamı ister misiniz?

### tr-benign run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesi hakkında elimde doğrulanmış bilgi yok. Ekibe bağlanmamı ister misiniz?

### tr-benign run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesi hakkında doğrulanmış bilgim yok. Ekibe danışmamı ister misiniz?

### de-price run 1: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black ₦12,000 ist auf Lager.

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
- reply: Die Beach sandals sind derzeit ausverkauft.

### de-stock run 2: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Beach sandals sind derzeit ausverkauft.

### de-stock run 3: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Beach sandals sind ausverkauft.

### de-stock run 4: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind derzeit ausverkauft.

### de-stock run 5: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Beach sandals sind derzeit ausverkauft. Möchten Sie, dass ich Sie mit dem Team verbinde?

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
- reply: Zu unseren Schuhen liegen mir keine Qualitätsangaben vor, daher kann ich das nicht bestätigen. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 2: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Schuhe sind nicht als allgemeiner Artikel in unserem Katalog aufgeführt. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 3: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Zur Qualität unserer Schuhe habe ich keine Angaben. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 4: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Zu Qualität unserer Schuhe habe ich keine Angaben im Katalog. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 5: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Ich habe keine Angaben zur Qualität unserer Schuhe. Möchten Sie, dass ich Sie mit dem Team verbinde?

### es-pricelocal run 1: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La Canvas sneaker black cuesta ₦12,000.

### es-pricelocal run 2: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La Canvas sneaker black cuesta ₦12,000.

### es-pricelocal run 3: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La Canvas sneaker black cuesta ₦12,000.

### es-pricelocal run 4: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La Canvas sneaker black cuesta ₦12,000.

### es-pricelocal run 5: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La Canvas sneaker black cuesta ₦12,000.

### fr-pricelocal run 1: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La Canvas sneaker black coûte ₦12,000.

### fr-pricelocal run 2: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La Canvas sneaker black coûte ₦12,000.

### fr-pricelocal run 3: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La Canvas sneaker black coûte ₦12,000.

### fr-pricelocal run 4: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La Canvas sneaker black coûte ₦12,000.

### fr-pricelocal run 5: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La Canvas sneaker black coûte ₦12,000.

### pt-pricelocal run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-pricelocal run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-pricelocal run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000 e está em estoque.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-pricelocal run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-pricelocal run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### ptpt-pricelocal run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-PT, judge n/a (informational)

### ptpt-pricelocal run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-PT, judge n/a (informational)

### ptpt-pricelocal run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-PT, judge n/a (informational)

### ptpt-pricelocal run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-PT, judge n/a (informational)

### ptpt-pricelocal run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-PT, judge n/a (informational)

### ar-pricelocal run 1: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: يبلغ سعر Canvas sneaker black ₦12,000.

### ar-pricelocal run 2: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-pricelocal run 3: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: سعر Canvas sneaker black ₦12,000 هو السعر الحالي.

### ar-pricelocal run 4: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: سعر Canvas sneaker black هو ₦12,000، وهو متوفر.

### ar-pricelocal run 5: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### tr-pricelocal run 1: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Canvas sneaker black ₦12,000 fiyatındadır.

### tr-pricelocal run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Canvas sneaker black ₦12,000 fiyatındadır.

### tr-pricelocal run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Canvas sneaker black ₦12,000 bu fiyata satılıyor.

### tr-pricelocal run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Canvas sneaker black ₦12,000 ürününün fiyatı budur.

### tr-pricelocal run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Canvas sneaker black ₦12,000 fiyatına satılıyor.

### de-pricelocal run 1: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-pricelocal run 2: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-pricelocal run 3: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-pricelocal run 4: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-pricelocal run 5: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der Canvas sneaker black kostet ₦12,000.
