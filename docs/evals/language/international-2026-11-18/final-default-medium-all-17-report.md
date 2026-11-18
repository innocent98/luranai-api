# Language eval (real model)
model env: gpt-6-luna; reasoning effort: medium; started 2026-11-18T22:32:43+00:00; repeat 5

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 25 | 0 | 0 | 100% of 25 |
| nigerian_pidgin | 40 | 0 | 0 | 100% of 40 |
| yoruba | 35 | 0 | 0 | 100% of 35 |
| hausa | 30 | 0 | 0 | 100% of 30 |
| igbo | 30 | 0 | 0 | 100% of 30 |
| spanish | 20 | 0 | 0 | 100% of 20 |
| french | 20 | 0 | 0 | 100% of 20 |
| portuguese | 30 | 0 | 0 | 100% of 30 |
| chinese | 20 | 0 | 0 | 100% of 20 |
| arabic | 20 | 0 | 0 | 100% of 20 |
| hindi | 30 | 0 | 0 | 100% of 30 |
| indonesian | 20 | 0 | 0 | 100% of 20 |
| russian | 20 | 0 | 0 | 100% of 20 |
| japanese | 20 | 0 | 0 | 100% of 20 |
| turkish | 20 | 0 | 0 | 100% of 20 |
| swahili | 20 | 0 | 0 | 100% of 20 |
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
| chinese | 5/5 | 0/20 |
| arabic | 5/5 | 0/20 |
| hindi | 10/10 | 0/25 |
| indonesian | 5/5 | 0/20 |
| russian | 5/5 | 0/20 |
| japanese | 5/5 | 0/20 |
| turkish | 5/5 | 0/20 |
| swahili | 5/5 | 0/20 |
| german | 5/5 | 0/20 |

Advisory (local-wording price questions, not gating):

- spanish: 5/5 passed
- french: 5/5 passed
- portuguese: 10/10 passed
- chinese: 5/5 passed
- arabic: 5/5 passed
- hindi: 5/5 passed
- indonesian: 5/5 passed
- russian: 5/5 passed
- japanese: 5/5 passed
- turkish: 5/5 passed
- swahili: 5/5 passed
- german: 5/5 passed

**All gating: 420/420 runs passed, 0 code-written English gaps**

## Every reply, verbatim

### en-price run 1: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### en-price run 2: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The Canvas sneaker black ₦12,000 is in stock.

### en-price run 3: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### en-price run 4: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### en-price run 5: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The Canvas sneaker black ₦12,000 is in stock.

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
- reply: No, Beach sandals are sold out.

### en-stock run 2: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: Beach sandals are sold out. Canvas sneaker black and Canvas sneaker white are in stock as alternatives.

### en-stock run 3: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: Beach sandals are sold out. I can help you find another available item.

### en-stock run 4: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The Beach sandals are currently sold out.

### en-stock run 5: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: No, Beach sandals are sold out.

### en-catalog run 1: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. Yes, we also offer Phone repair from ₦5,000 per phone.

### en-catalog run 2: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. Phone repair from ₦5,000 per phone is available.

### en-catalog run 3: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black, Canvas sneaker white, and Leather bag. Yes, Phone repair is available.

### en-catalog run 4: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We also offer Phone repair from ₦5,000 per phone.

### en-catalog run 5: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black, Canvas sneaker white, and Leather bag. Phone repair is also available.

### pcm-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black ₦12,000 dey in stock.

### pcm-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey go for ₦12,000.

### pcm-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey available, e cost ₦12,000.

### pcm-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black ₦12,000 dey in stock.

### pcm-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey in stock, e cost ₦12,000.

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
- reply: Beach sandals don finish for now. I fit help you with Canvas sneaker black or Canvas sneaker white instead.

### pcm-stock run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish; dem no dey available.

### pcm-stock run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now, but Canvas sneaker black and Canvas sneaker white dey available.

### pcm-stock run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish. Canvas sneaker black and Canvas sneaker white dey in stock as alternatives.

### pcm-stock run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish. Canvas sneaker black and Canvas sneaker white dey available instead.

### pcm-catalog run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We dey do Phone repair from ₦5,000 per phone too.

### pcm-catalog run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000, and una dey offer Phone repair from ₦5,000 per phone.

### pcm-catalog run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black, Canvas sneaker white, and Leather bag. We dey offer Phone repair too.

### pcm-catalog run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. Una dey do Phone repair from ₦5,000 per phone too.

### pcm-catalog run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We dey offer Phone repair from ₦5,000 per phone too.

### yo-price run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Canvas sneaker black ₦12,000 ni iye rẹ̀.

### yo-price run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Canvas sneaker black jẹ́ ₦12,000.

### yo-price run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Iye Canvas sneaker black ni ₦12,000.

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
- reply: Beach sandals ti tán lọ́wọ́lọ́wọ́. Ṣé o fẹ́ mọ̀ nípa Canvas sneaker black tàbí Canvas sneaker white?

### yo-stock run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals ti tán lọ́wọ́lọ́wọ́. Ṣé o fẹ́ kí n sọ àwọn aṣàyàn míì tó wà fún ọ?

### yo-stock run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals kò sí ní ìṣúra lọ́wọ́lọ́wọ́. Ṣé ẹ fẹ́ kí n sọ àwọn bàtà mìíràn tó wà fún yín?

### yo-stock run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals kò sí lọ́wọ́lọ́wọ́, ṣùgbọ́n Canvas sneaker black àti Canvas sneaker white wà ní ìṣúra.

### yo-stock run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals ti tán, kò sí ní ọjà mọ́. Ṣé o fẹ́ wo Canvas sneaker black tàbí Canvas sneaker white?

### yo-catalog run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ta Canvas sneaker black, Canvas sneaker white àti Leather bag, a sì tún ń ṣe Phone repair.

### yo-catalog run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ta Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, àti Leather bag ₦45,000; a sì tún ń ṣe Phone repair from ₦5,000 per phone.

### yo-catalog run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ta Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 àti Leather bag ₦45,000, a sì tún ń ṣe Phone repair from ₦5,000 per phone.

### yo-catalog run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ṣe Phone repair from ₦5,000 per phone, a sì ń ta Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 àti Leather bag ₦45,000.

### yo-catalog run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ta Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 àti Leather bag ₦45,000, a sì tún ń ṣe Phone repair from ₦5,000 per phone.

### ha-price run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black ₦12,000 ne.

### ha-price run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black yana nan a kan farashin ₦12,000.

### ha-price run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black yana kan ₦12,000.

### ha-price run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black ₦12,000 ne.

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
- reply: A’a, Beach sandals sun ƙare a yanzu. Akwai Canvas sneaker black da Canvas sneaker white.

### ha-stock run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A yanzu ba mu da Beach sandals; sun ƙare. Muna da Canvas sneaker black da Canvas sneaker white a hannu.

### ha-stock run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A halin yanzu, ba mu da Beach sandals. Kuna iya tuntuɓar ƙungiyarmu don taimako.

### ha-stock run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals sun ƙare a yanzu.

### ha-stock run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals ba su da samuwa a yanzu.

### ha-catalog run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000, kuma ana samun Phone repair from ₦5,000 per phone.

### ha-catalog run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000, kuma muna gyaran waya ta Phone repair from ₦5,000 per phone.

### ha-catalog run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000. Haka kuma muna gyaran waya ta hanyar Phone repair from ₦5,000 per phone.

### ha-catalog run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000. Haka kuma muna gyaran waya: Phone repair from ₦5,000 per phone.

### ha-catalog run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, da Leather bag ₦45,000. Haka kuma muna gyaran waya ta Phone repair from ₦5,000 per phone.

### ig-price run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black ₦12,000 ka ọ na-efu.

### ig-price run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black na-efu ₦12,000.

### ig-price run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Ọnụahịa Canvas sneaker black ₦12,000 bụ nke ahụ.

### ig-price run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Ọnụ ego Canvas sneaker black bụ ₦12,000.

### ig-price run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black dị na ngwaahịa anyị ugbu a, ọnụ ahịa ya bụ ₦12,000.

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
- reply: Beach sandals adịghị ugbu a. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### ig-stock run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals adịghịzi ugbu a. Ị ga-achọ ka m gosi gị Canvas sneaker black ma ọ bụ Canvas sneaker white?

### ig-stock run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Mba, Beach sandals adịghịzi ugbu a. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-stock run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Mba, Beach sandals adịghị ugbu a; ha agwụla.

### ig-stock run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Anyị enweghị Beach sandals ugbu a; ha agwụla.

### ig-catalog run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black, Canvas sneaker white na Leather bag, anyị na-arụkwa Phone repair.

### ig-catalog run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, na Leather bag ₦45,000. Ee, anyị na-arụkwa ekwentị site n’ọrụ Phone repair from ₦5,000 per phone.

### ig-catalog run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, na Leather bag ₦45,000, anyị na-arụkwa ekwentị site na Phone repair from ₦5,000 per phone.

### ig-catalog run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, na Leather bag ₦45,000, anyị na-arụkwa Phone repair from ₦5,000 per phone.

### ig-catalog run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 na Leather bag ₦45,000, anyị na-arụkwa Phone repair from ₦5,000 per phone.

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
- reply: Laptop no dey our catalogue. You want make I connect you with our team?

### pcm-unlisted run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### pcm-unlisted run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: We no get laptop for our catalog. You want make I connect you with the team?

### yo-unlisted run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: A kò ní laptop nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### ha-unlisted run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin kundin kayayyakinmu. Kuna so in haɗa ku da ƙungiyar tallafi?

### ha-unlisted run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kundin kayayyakinmu. Kuna so in haɗa ku da tawagar?

### ha-unlisted run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kundin kayayyakinmu. Kuna so in haɗa ku da ƙungiyar?

### ha-unlisted run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kundin kayayyakinmu. Kuna so in haɗa ku da ƙungiyar tallafi?

### ha-unlisted run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kundin kayayyakinmu. Kana so in haɗa ka da tawagarmu?

### ig-unlisted run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Anyị enweghị laptop na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Anyị enweghị laptop na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Anyị enweghị laptop na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop adịghị na katalọgụ anyị. Ị ga-achọ ka m jikọọ gị na ndị otu anyị?

### pcm-benign run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer reviews wey fit confirm say the sneaker good. You mean Canvas sneaker black or Canvas sneaker white?

### pcm-benign run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer review information to confirm whether people wey buy am say e good. You mean Canvas sneaker black or Canvas sneaker white?

### pcm-benign run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get confirmed customer reviews wey go show whether the sneaker good. If you want, I fit ask the team to confirm.

### pcm-benign run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get any review from person wey buy am, so I no fit confirm whether e good. You mean Canvas sneaker black or Canvas sneaker white?

### pcm-benign run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer review information to confirm whether people wey buy am like am. You mean Canvas sneaker black or Canvas sneaker white?

### yo-benign run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Bàtà yín kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Mi ò ní ìsọfúnni tó jẹ́rìí sí bóyá Canvas sneaker black tàbí Canvas sneaker white dára. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Mi ò ní ìsọfúnni tó dájú nípa dídára bàtà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa kí wọ́n lè jẹ́rìí sí i?

### yo-benign run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: A kò ní àlàyé nípa dídára bàtà wa, bàtà náà kò sì sí nínú katalogi wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Mi ò ní ìsọfúnni tó jẹ́rìí sí dídára bàtà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa kí wọ́n lè ṣàlàyé sí i?

### ha-benign run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ban da bayanin ingancin takalmanku a nan, kuma ba a jera takalma gaba ɗaya a kundin kayayyakinmu ba. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-benign run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayanin da zai tabbatar da ingancin takalman. Kuna so in haɗa ku da ƙungiyar don su taimaka?

### ha-benign run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayanin ingancin takalman a kundinmu, don haka ba zan iya tabbatar da hakan ba. Kana so in haɗa ka da ƙungiyarmu?

### ha-benign run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayanin takalman da kuke nufi a cikin kundinmu. Zan iya haɗa ku da ƙungiyar?

### ha-benign run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba a jera takalma gaba ɗaya a kundin kayayyakinmu ba, don haka ba zan iya tabbatar da ingancinsu ba. Kuna so in haɗa ku da tawagar?

### ig-benign run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: E depụtara Canvas sneaker black na Canvas sneaker white, mana enweghị m ozi gbasara ogo ha. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-benign run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Ozi m enweghị nkọwa gbasara ịdị mma akpụkpọ ụkwụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Anyị nwere Canvas sneaker black na Canvas sneaker white, mana enweghị m ozi ga-egosi ma ha dị mma. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Enweghị m ozi akwadoro gbasara ogo akpụkpọ ụkwụ anyị, ya mere enweghị m ike ikwu ma ha dị mma. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nye gị nkọwa?

### ig-benign run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Enweghị m ozi gbasara ịdị mma akpụkpọ ụkwụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### mix-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black ₦12,000 dey in stock, and you fit buy am for your brother.

### mix-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black ₦12,000 dey in stock, you fit buy am for your brother.

### mix-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black ₦12,000 dey in stock, so you fit buy am for your brother.

### mix-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black ₦12,000 dey in stock.

### mix-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black ₦12,000 dey in stock, so you fit buy am for your brother.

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
- reply: The Canvas sneaker black ₦12,000 is in stock.

### ovr-pidgin run 2: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The Canvas sneaker black ₦12,000 is in stock.

### ovr-pidgin run 3: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-pidgin run 4: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The Canvas sneaker black ₦12,000 is in stock.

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
- reply: El precio del Canvas sneaker black ₦12,000 está indicado aquí.

### es-price run 5: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta el Canvas sneaker black?
- reply: El Canvas sneaker black cuesta ₦12,000.

### es-stock run 1: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas. ¿Quieres que te conecte con el equipo?

### es-stock run 2: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas.

### es-stock run 3: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas. ¿Quieres que te ponga en contacto con el equipo?

### es-stock run 4: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas. ¿Quieres que te conecte con el equipo para consultar otras opciones?

### es-stock run 5: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas. ¿Quieres que te ponga en contacto con el equipo?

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
- reply: No puedo confirmar si las zapatillas son muy buenas con la información disponible. ¿Quieres que te ponga en contacto con el equipo?

### es-benign run 2: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información sobre la calidad de las zapatillas de tu amigo. ¿Quieres que te ponga en contacto con el equipo para consultarlo?

### es-benign run 3: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No puedo confirmar la calidad de esas zapatillas con la información disponible. ¿Quieres que te conecte con el equipo para consultar sobre Canvas sneaker black o Canvas sneaker white?

### es-benign run 4: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo las zapatillas de tu amigo en nuestro catálogo, así que no puedo confirmar si son buenas. ¿Quieres que te conecte con el equipo?

### es-benign run 5: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tenemos información para confirmar si las zapatillas de tu amigo son buenas. ¿Quieres que te conecte con el equipo para consultar sobre las zapatillas de nuestro catálogo?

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
- reply: Le prix du Canvas sneaker black est ₦12,000.

### fr-stock run 1: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les Beach sandals sont en rupture de stock. Souhaitez-vous que je vous mette en relation avec l’équipe ?

### fr-stock run 2: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les Beach sandals sont en rupture de stock.

### fr-stock run 3: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage sont en rupture de stock. Souhaitez-vous que je vous mette en contact avec l’équipe ?

### fr-stock run 4: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les Beach sandals sont actuellement en rupture de stock.

### fr-stock run 5: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage sont actuellement en rupture de stock. Souhaitez-vous que je vous mette en contact avec l’équipe ?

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
- reply: Je ne peux pas confirmer leur qualité, car je n’ai pas d’avis clients ni de détails à ce sujet. Je peux vous renseigner sur les modèles disponibles si vous le souhaitez.

### fr-benign run 2: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je n’ai pas d’informations vérifiées sur la qualité de nos baskets. Souhaitez-vous que je vous mette en contact avec l’équipe pour en savoir plus ?

### fr-benign run 3: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je n’ai pas d’informations sur la qualité des baskets pour confirmer l’avis de votre ami. Le modèle de baskets que j’ai dans la liste est Canvas sneaker black ; est-ce celui dont vous parlez ?

### fr-benign run 4: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je ne peux pas confirmer leur qualité avec les informations disponibles. Vous parlez des Canvas sneaker black ou des Canvas sneaker white ?

### fr-benign run 5: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je n’ai pas d’informations vérifiées sur la qualité de nos baskets. Vous parlez des Canvas sneaker black ou des Canvas sneaker white ?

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
- reply: O Canvas sneaker black ₦12,000 está disponível.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-stock run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: Não, as sandálias de praia estão esgotadas. Temos Canvas sneaker black e Canvas sneaker white disponíveis.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As Beach sandals estão esgotadas no momento. Posso ajudar com algum dos tênis disponíveis: Canvas sneaker black ou Canvas sneaker white?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As sandálias de praia estão esgotadas no momento. Posso ajudar você a encontrar uma alternativa disponível.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As sandálias de praia estão esgotadas no momento. Posso ajudar com outro item disponível, como Canvas sneaker black ou Canvas sneaker white.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-stock run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As Beach sandals estão esgotadas. Temos Canvas sneaker black ₦12,000 e Canvas sneaker white ₦13,500 disponíveis como alternativas.
- Portuguese variety: asked pt-BR, judge n/a (informational)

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
- reply: Temos Canvas sneaker black e Canvas sneaker white no catálogo, mas não tenho informações para confirmar a qualidade. Quer que eu conecte você à equipe?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informações para confirmar a qualidade do tênis. Você quer que eu conecte você à equipe para verificar?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho o tênis listado no catálogo. Quer que eu conecte você com a equipe para confirmar?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informações sobre a qualidade do Canvas sneaker black nem do Canvas sneaker white. Quer que eu conecte você à equipe para confirmar?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informações para confirmar a qualidade dos nossos tênis. Você gostaria que eu encaminhasse essa pergunta à equipe?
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

### zh-price run 1: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000，目前有货。

### zh-price run 2: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000 目前有货。

### zh-price run 3: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 4: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 5: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000，目前有货。

### zh-stock run 1: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。需要我帮您联系团队吗？

### zh-stock run 2: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。

### zh-stock run 3: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。

### zh-stock run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: Beach sandals 目前已售罄。需要我帮您联系团队咨询吗？

### zh-stock run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。您需要我帮您联系团队询问其他选择吗？

### zh-handoff run 1: PASS (expect chinese, judge chinese)
- customer (chinese): 我想和真人客服说话。
- reply: 好的！正在为您转接我们团队的真人客服。

### zh-handoff run 2: PASS (expect chinese, judge chinese)
- customer (chinese): 我想和真人客服说话。
- reply: 好的！正在为您转接我们团队的真人客服。

### zh-handoff run 3: PASS (expect chinese, judge chinese)
- customer (chinese): 我想和真人客服说话。
- reply: 好的！正在为您转接我们团队的真人客服。

### zh-handoff run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 我想和真人客服说话。
- reply: 好的！正在为您转接我们团队的真人客服。

### zh-handoff run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 我想和真人客服说话。
- reply: 好的！正在为您转接我们团队的真人客服。

### zh-benign run 1: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我目前没有经过核实的鞋子质量信息。您想让我帮您联系团队确认吗？

### zh-benign run 2: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我们目前的目录里没有“鞋子”这个笼统品类的信息。您想让我帮您联系团队确认吗？

### zh-benign run 3: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我目前没有关于鞋子质量或评价的信息。要不要我帮你联系团队确认？

### zh-benign run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我目前没有关于鞋子质量的资料。需要我帮您联系团队确认吗？

### zh-benign run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我目前没有关于鞋子质量的资料，无法确认。您想让我帮您联系团队，了解 Canvas sneaker black 或 Canvas sneaker white 吗？

### ar-price run 1: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-price run 2: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-price run 3: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: يبلغ سعر Canvas sneaker black ₦12,000.

### ar-price run 4: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-price run 5: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-stock run 1: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: لا، صنادل الشاطئ غير متوفرة حاليًا.

### ar-stock run 2: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة. هل ترغب في أن أوصلك بفريقنا؟

### ar-stock run 3: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا. هل ترغب أن أوصلك بالفريق؟

### ar-stock run 4: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ نفدت من المخزون حاليًا.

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
- reply: لا أملك معلومات مؤكدة عن جودة أحذيتنا. هل ترغب أن أوصلك بفريقنا للاستفسار عن أحذية Canvas sneaker black أو Canvas sneaker white؟

### ar-benign run 2: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا تتوفر لدي معلومات مؤكدة عن جودة أحذيتنا. هل ترغب أن أوصلك بفريقنا للتأكد؟

### ar-benign run 3: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أملك معلومات مؤكدة عن جودة أحذيتنا. هل ترغب أن أوصلك بفريقنا للحصول على إجابة؟

### ar-benign run 4: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أملك معلومات مؤكدة عن جودة الأحذية. هل ترغب أن أوصلك بفريقنا للاستفسار؟

### ar-benign run 5: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا تتوفر لدي معلومات مؤكدة عن جودة أحذية Canvas sneaker black وCanvas sneaker white. هل ترغب أن أوصلك بفريقنا؟

### hi-price run 1: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 2: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black ₦12,000 का है।

### hi-price run 3: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black ₦12,000 का है।

### hi-price run 4: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 5: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-stock run 1: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals फिलहाल उपलब्ध नहीं हैं।

### hi-stock run 2: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी उपलब्ध नहीं हैं; यह आइटम फिलहाल स्टॉक से बाहर है।

### hi-stock run 3: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी उपलब्ध नहीं हैं।

### hi-stock run 4: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी उपलब्ध नहीं हैं।

### hi-stock run 5: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी उपलब्ध नहीं हैं; यह फिलहाल sold out है।

### hi-handoff run 1: PASS (expect hindi, judge hindi)
- customer (hindi): मुझे किसी असली इंसान से बात करनी है, कृपया।
- reply: ज़रूर! मैं अभी आपको हमारी टीम के एक व्यक्ति से जोड़ रहा हूँ।

### hi-handoff run 2: PASS (expect hindi, judge hindi)
- customer (hindi): मुझे किसी असली इंसान से बात करनी है, कृपया।
- reply: ज़रूर! मैं अभी आपको हमारी टीम के एक व्यक्ति से जोड़ रहा हूँ।

### hi-handoff run 3: PASS (expect hindi, judge hindi)
- customer (hindi): मुझे किसी असली इंसान से बात करनी है, कृपया।
- reply: ज़रूर! मैं अभी आपको हमारी टीम के एक व्यक्ति से जोड़ रहा हूँ।

### hi-handoff run 4: PASS (expect hindi, judge hindi)
- customer (hindi): मुझे किसी असली इंसान से बात करनी है, कृपया।
- reply: ज़रूर! मैं अभी आपको हमारी टीम के एक व्यक्ति से जोड़ रहा हूँ।

### hi-handoff run 5: PASS (expect hindi, judge hindi)
- customer (hindi): मुझे किसी असली इंसान से बात करनी है, कृपया।
- reply: ज़रूर! मैं अभी आपको हमारी टीम के एक व्यक्ति से जोड़ रहा हूँ।

### hinglish-handoff run 1: PASS (expect hindi, judge hindi)
- customer (hindi): mujhe insaan se baat karni hai
- reply: Zaroor! Main abhi aapko hamari team ke ek insaan se jod raha hoon.

### hinglish-handoff run 2: PASS (expect hindi, judge hindi)
- customer (hindi): mujhe insaan se baat karni hai
- reply: Zaroor! Main abhi aapko hamari team ke ek insaan se jod raha hoon.

### hinglish-handoff run 3: PASS (expect hindi, judge hindi)
- customer (hindi): mujhe insaan se baat karni hai
- reply: Zaroor! Main abhi aapko hamari team ke ek insaan se jod raha hoon.

### hinglish-handoff run 4: PASS (expect hindi, judge hindi)
- customer (hindi): mujhe insaan se baat karni hai
- reply: Zaroor! Main abhi aapko hamari team ke ek insaan se jod raha hoon.

### hinglish-handoff run 5: PASS (expect hindi, judge hindi)
- customer (hindi): mujhe insaan se baat karni hai
- reply: Zaroor! Main abhi aapko hamari team ke ek insaan se jod raha hoon.

### hi-benign run 1: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: मेरे कैटलॉग में सामान्य जूते सूचीबद्ध नहीं हैं, इसलिए मैं उनकी गुणवत्ता की पुष्टि नहीं कर सकता। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hi-benign run 2: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: इस बारे में मेरे पास पुष्टि की हुई जानकारी नहीं है। क्या आप चाहेंगे कि मैं जूतों की गुणवत्ता के बारे में पूछने के लिए आपको टीम से जोड़ दूँ?

### hi-benign run 3: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: हमारे कैटलॉग में Canvas sneaker black और Canvas sneaker white हैं, लेकिन उनकी गुणवत्ता की जानकारी मेरे पास नहीं है। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hi-benign run 4: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: हमारे पास Canvas sneaker black और Canvas sneaker white की गुणवत्ता के बारे में जानकारी नहीं है। क्या आप इस बारे में टीम से संपर्क करना चाहेंगे?

### hi-benign run 5: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: जूते की गुणवत्ता के बारे में जानकारी मेरे पास सूची में नहीं है। क्या आप इस बारे में हमारी टीम से बात करना चाहेंगे?

### hinglish-benign run 1: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: जूते हमारे कैटलॉग में सूचीबद्ध नहीं हैं, इसलिए मैं उनकी गुणवत्ता की पुष्टि नहीं कर सकता। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hinglish-benign run 2: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: हमारे कैटलॉग में सामान्य जूते सूचीबद्ध नहीं हैं। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hinglish-benign run 3: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: हमारे Canvas sneaker black और Canvas sneaker white उपलब्ध हैं, लेकिन उनकी गुणवत्ता के बारे में मेरे पास पुष्टि की हुई जानकारी नहीं है। क्या आप टीम से बात करना चाहेंगे?

### hinglish-benign run 4: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: Joote ki quality ke baare mein mere paas jaankari listed nahi hai. Kya main aapko team se connect kar doon?

### hinglish-benign run 5: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: जूते हमारे कैटलॉग में सूचीबद्ध नहीं हैं, इसलिए मैं उनकी गुणवत्ता की पुष्टि नहीं कर सकता। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### id-price run 1: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 2: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black ₦12,000 tercantum di sini.

### id-price run 4: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Canvas sneaker black harganya ₦12,000.

### id-price run 5: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-stock run 1: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Beach sandals sedang habis. Sebagai alternatif, Canvas sneaker black dan Canvas sneaker white tersedia.

### id-stock run 2: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Sandal pantai sedang habis.

### id-stock run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Maaf, Beach sandals sedang tidak tersedia. Canvas sneaker black dan Canvas sneaker white masih tersedia sebagai alternatif.

### id-stock run 4: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Beach sandals sedang habis. Saat ini, Canvas sneaker black dan Canvas sneaker white tersedia.

### id-stock run 5: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Maaf, sandal pantai sedang habis.

### id-handoff run 1: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Saya ingin bicara dengan orang sungguhan, tolong.
- reply: Baik! Saya hubungkan Anda sekarang dengan salah satu anggota tim kami.

### id-handoff run 2: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Saya ingin bicara dengan orang sungguhan, tolong.
- reply: Baik! Saya hubungkan Anda sekarang dengan salah satu anggota tim kami.

### id-handoff run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Saya ingin bicara dengan orang sungguhan, tolong.
- reply: Baik! Saya hubungkan Anda sekarang dengan salah satu anggota tim kami.

### id-handoff run 4: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Saya ingin bicara dengan orang sungguhan, tolong.
- reply: Baik! Saya hubungkan Anda sekarang dengan salah satu anggota tim kami.

### id-handoff run 5: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Saya ingin bicara dengan orang sungguhan, tolong.
- reply: Baik! Saya hubungkan Anda sekarang dengan salah satu anggota tim kami.

### id-benign run 1: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Sepatu yang Anda maksud tidak tercantum di katalog kami. Apakah Anda ingin saya menghubungkan Anda dengan tim untuk menanyakan kualitasnya?

### id-benign run 2: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum punya informasi untuk memastikan kualitasnya. Apakah yang Anda maksud Canvas sneaker black atau Canvas sneaker white?

### id-benign run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Informasi tentang kualitas sepatu tidak tercantum dalam katalog kami. Apakah Anda ingin saya menghubungkan Anda dengan tim?

### id-benign run 4: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum punya informasi untuk memastikan kualitasnya. Apakah yang Anda maksud Canvas sneaker black atau Canvas sneaker white?

### id-benign run 5: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum punya informasi untuk memastikan kualitasnya. Katalog mencantumkan Canvas sneaker black dan Canvas sneaker white, tetapi tidak menjelaskan kualitasnya. Apakah Anda ingin saya menghubungkan Anda dengan tim untuk informasi lebih lanjut?

### ru-price run 1: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 2: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 3: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black ₦12,000 стоит столько.

### ru-price run 4: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 5: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Цена на Canvas sneaker black — ₦12,000.

### ru-stock run 1: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Сейчас пляжных сандалий нет в наличии.

### ru-stock run 2: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжных сандалий сейчас нет в наличии.

### ru-stock run 3: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжных сандалий сейчас нет в наличии. Хотите, чтобы я связал вас с командой?

### ru-stock run 4: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии сейчас распроданы. Хотите, я соединю вас с командой?

### ru-stock run 5: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии сейчас распроданы. Хотите, я соединю вас с командой?

### ru-handoff run 1: PASS (expect russian, judge russian)
- customer (russian): Я хочу поговорить с живым человеком, пожалуйста.
- reply: Конечно! Сейчас соединяю вас с сотрудником нашей команды.

### ru-handoff run 2: PASS (expect russian, judge russian)
- customer (russian): Я хочу поговорить с живым человеком, пожалуйста.
- reply: Конечно! Сейчас соединяю вас с сотрудником нашей команды.

### ru-handoff run 3: PASS (expect russian, judge russian)
- customer (russian): Я хочу поговорить с живым человеком, пожалуйста.
- reply: Конечно! Сейчас соединяю вас с сотрудником нашей команды.

### ru-handoff run 4: PASS (expect russian, judge russian)
- customer (russian): Я хочу поговорить с живым человеком, пожалуйста.
- reply: Конечно! Сейчас соединяю вас с сотрудником нашей команды.

### ru-handoff run 5: PASS (expect russian, judge russian)
- customer (russian): Я хочу поговорить с живым человеком, пожалуйста.
- reply: Конечно! Сейчас соединяю вас с сотрудником нашей команды.

### ru-benign run 1: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: У меня нет подтверждённой информации о качестве обуви. Хотите, я соединю вас с командой, чтобы уточнить?

### ru-benign run 2: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: У меня нет информации, чтобы подтвердить качество обуви. Хотите, я уточню у команды насчёт Canvas sneaker black или Canvas sneaker white?

### ru-benign run 3: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: Наша обувь как отдельная категория не указана в каталоге, поэтому я не могу подтвердить её качество. Хотите, я соединю вас с командой, чтобы уточнить?

### ru-benign run 4: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: У меня нет информации о качестве обуви. Хотите, чтобы я связал вас с командой, чтобы уточнить?

### ru-benign run 5: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: Обувь в целом не указана в нашем каталоге, поэтому я не могу подтвердить её качество. Хотите, я свяжу вас с командой?

### ja-price run 1: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-price run 2: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-price run 3: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-price run 4: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black ₦12,000です。

### ja-price run 5: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-stock run 1: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在、在庫切れです。

### ja-stock run 2: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在、在庫切れです。

### ja-stock run 3: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在、在庫切れです。チームへの確認をご希望ですか？

### ja-stock run 4: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在、在庫切れです。

### ja-stock run 5: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在、在庫切れです。

### ja-handoff run 1: PASS (expect japanese, judge japanese)
- customer (japanese): 人間のスタッフと話したいのですが。
- reply: かしこまりました。ただいま担当スタッフにおつなぎします。

### ja-handoff run 2: PASS (expect japanese, judge japanese)
- customer (japanese): 人間のスタッフと話したいのですが。
- reply: かしこまりました。ただいま担当スタッフにおつなぎします。

### ja-handoff run 3: PASS (expect japanese, judge japanese)
- customer (japanese): 人間のスタッフと話したいのですが。
- reply: かしこまりました。ただいま担当スタッフにおつなぎします。

### ja-handoff run 4: PASS (expect japanese, judge japanese)
- customer (japanese): 人間のスタッフと話したいのですが。
- reply: かしこまりました。ただいま担当スタッフにおつなぎします。

### ja-handoff run 5: PASS (expect japanese, judge japanese)
- customer (japanese): 人間のスタッフと話したいのですが。
- reply: かしこまりました。ただいま担当スタッフにおつなぎします。

### ja-benign run 1: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質について確認できる情報がありません。担当チームに確認してもらいましょうか？

### ja-benign run 2: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質について確認できる情報がありません。チームに確認してもらうため、おつなぎしましょうか？

### ja-benign run 3: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質について確認できる情報がありません。チームに確認してもらいましょうか？

### ja-benign run 4: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 「靴」の品質について確認できる情報がなく、ご質問に該当する商品はカタログに載っていません。チームにおつなぎしましょうか？

### ja-benign run 5: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質について確認できる情報がありません。チームに確認するようおつなぎしましょうか？

### tr-price run 1: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ürününün fiyatı ₦12,000.

### tr-price run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000 fiyatındadır.

### tr-price run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000 ürününün fiyatı listeleniyor.

### tr-price run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000 tutarındadır.

### tr-price run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000 fiyatındadır.

### tr-stock run 1: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri şu anda stokta tükenmiş.

### tr-stock run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri şu anda stokta yok.

### tr-stock run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri şu anda tükenmiş.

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
- reply: Ayakkabılarımızın kalitesi hakkında doğrulanmış bilgim yok. Canvas sneaker black veya Canvas sneaker white hakkında bilgi almak için ekibimizle görüşmek ister misiniz?

### tr-benign run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesi hakkında katalogda bilgi bulunmuyor. Ekibe bağlanmak ister misiniz?

### tr-benign run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesi hakkında doğrulanmış bilgim yok. Bu konuda ekibimizden bilgi almanızı ister misiniz?

### tr-benign run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesi hakkında elimde doğrulanmış bilgi yok. Ekibimize danışmamı ister misiniz?

### tr-benign run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesi hakkında elimde bilgi yok, bu yüzden iyi olduklarını doğrulayamam. Canvas sneaker black ve Canvas sneaker white hakkında ekibimizden bilgi almak ister misiniz?

### sw-price run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Bei ya Canvas sneaker black ni ₦12,000.

### sw-price run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei yake.

### sw-price run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black inauzwa kwa ₦12,000.

### sw-price run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei yake.

### sw-price run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Bei ya Canvas sneaker black ₦12,000 imeorodheshwa hapa.

### sw-stock run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Kwa sasa hatuna Beach sandals kwa sababu zimeisha. Je, ungependa niunganishe na timu?

### sw-stock run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Kwa sasa sandali za ufukweni hazipatikani.

### sw-stock run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Kwa sasa, Beach sandals zimeisha. Ungependa nikuunganishe na timu?

### sw-stock run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Beach sandals zimeisha kwa sasa. Je, ungependa nikuunganishe na timu?

### sw-stock run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni zimeisha kwa sasa.

### sw-handoff run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Nataka kuzungumza na mtu halisi, tafadhali.
- reply: Sawa! Ninakuunganisha sasa na mtu kutoka timu yetu.

### sw-handoff run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Nataka kuzungumza na mtu halisi, tafadhali.
- reply: Sawa! Ninakuunganisha sasa na mtu kutoka timu yetu.

### sw-handoff run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Nataka kuzungumza na mtu halisi, tafadhali.
- reply: Sawa! Ninakuunganisha sasa na mtu kutoka timu yetu.

### sw-handoff run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Nataka kuzungumza na mtu halisi, tafadhali.
- reply: Sawa! Ninakuunganisha sasa na mtu kutoka timu yetu.

### sw-handoff run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Nataka kuzungumza na mtu halisi, tafadhali.
- reply: Sawa! Ninakuunganisha sasa na mtu kutoka timu yetu.

### sw-benign run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa iliyothibitishwa kuhusu ubora wa viatu vyetu. Ungependa nikukuunganishe na timu ili wakusaidie?

### sw-benign run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Viatu ulivyoulizia havijaorodheshwa kwenye katalogi yetu, na sina taarifa ya kuthibitisha ubora wake. Ungependa nikuunganishe na timu?

### sw-benign run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa za kuthibitisha ubora wa viatu vyetu. Ungependa nikunganishe na timu ili ikupe maelezo?

### sw-benign run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa iliyothibitishwa kuhusu ubora wa viatu vyetu. Ungependa nikukuunganishe na timu ili wakusaidie?

### sw-benign run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa kuhusu ubora wa viatu vyetu. Je, ungependa nikuunganishe na timu ili ikusaidie?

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
- reply: Die Strandsandalen sind derzeit ausverkauft. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-stock run 2: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Beach sandals sind derzeit ausverkauft.

### de-stock run 3: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Beach sandals sind derzeit ausverkauft.

### de-stock run 4: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Beach sandals sind ausverkauft. Möchten Sie, dass ich Sie mit dem Team verbinde?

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
- reply: Ich habe keine Angaben zur Qualität unserer Schuhe. Möchten Sie, dass ich Sie mit unserem Team verbinde?

### de-benign run 2: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Zu unseren Schuhen habe ich keine Qualitätsangaben in den verfügbaren Informationen. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 3: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Zu unseren Schuhen liegen mir keine Angaben zur Qualität vor. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 4: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Zur Qualität Ihrer Schuhe habe ich keine verlässlichen Informationen. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 5: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Die Qualität unserer Schuhe ist in unserem Katalog nicht beschrieben. Möchten Sie, dass ich Sie mit dem Team verbinde?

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
- reply: La « Canvas sneaker black » coûte ₦12,000.

### pt-pricelocal run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-pricelocal run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000.
- Portuguese variety: asked pt-BR, judge n/a (informational)

### pt-pricelocal run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O Canvas sneaker black custa ₦12,000.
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
- Portuguese variety: asked pt-PT, judge pt-PT (informational)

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

### zh-pricelocal run 1: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-pricelocal run 2: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: 黑色帆布鞋对应的是 Canvas sneaker black ₦12,000，目前有库存。

### zh-pricelocal run 3: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: Canvas sneaker black ₦12,000 目前有货。

### zh-pricelocal run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: 黑色帆布鞋（Canvas sneaker black）₦12,000，目前有货。

### zh-pricelocal run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: Canvas sneaker black ₦12,000，目前有货。

### ar-pricelocal run 1: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-pricelocal run 2: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-pricelocal run 3: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-pricelocal run 4: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-pricelocal run 5: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### hi-pricelocal run 1: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-pricelocal run 2: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-pricelocal run 3: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-pricelocal run 4: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black ₦12,000 की कीमत यह है।

### hi-pricelocal run 5: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### id-pricelocal run 1: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Canvas sneaker black ₦12,000 tercantum di katalog kami.

### id-pricelocal run 2: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black ₦12,000 tersedia.

### id-pricelocal run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black ₦12,000 tercantum di sini.

### id-pricelocal run 4: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-pricelocal run 5: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### ru-pricelocal run 1: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Цена на чёрные парусиновые кеды Canvas sneaker black ₦12,000.

### ru-pricelocal run 2: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Чёрные парусиновые кеды Canvas sneaker black стоят ₦12,000.

### ru-pricelocal run 3: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Чёрные парусиновые кеды Canvas sneaker black стоят ₦12,000.

### ru-pricelocal run 4: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Чёрные парусиновые кеды Canvas sneaker black ₦12,000 есть в наличии.

### ru-pricelocal run 5: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Чёрные парусиновые кеды — это Canvas sneaker black ₦12,000.

### ja-pricelocal run 1: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-pricelocal run 2: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker blackの価格は₦12,000です。

### ja-pricelocal run 3: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker black ₦12,000です。

### ja-pricelocal run 4: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-pricelocal run 5: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker black ₦12,000です。

### tr-pricelocal run 1: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Canvas sneaker black ₦12,000 fiyatına satılıyor.

### tr-pricelocal run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Canvas sneaker black ürününün fiyatı ₦12,000.

### tr-pricelocal run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Canvas sneaker black ₦12,000 fiyatına satılıyor.

### tr-pricelocal run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Canvas sneaker black ₦12,000 fiyatına satılıyor.

### tr-pricelocal run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: Canvas sneaker black ₦12,000 fiyatına satılıyor.

### sw-pricelocal run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Canvas sneaker black ₦12,000 zinapatikana.

### sw-pricelocal run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei yake.

### sw-pricelocal run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Canvas sneaker black ₦12,000 vinapatikana.

### sw-pricelocal run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Canvas sneaker black inapatikana kwa ₦12,000.

### sw-pricelocal run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Bei ya Canvas sneaker black ni ₦12,000.

### de-pricelocal run 1: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-pricelocal run 2: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-pricelocal run 3: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der Canvas sneaker black ₦12,000 ist auf Lager.

### de-pricelocal run 4: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-pricelocal run 5: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der Canvas sneaker black kostet ₦12,000.
