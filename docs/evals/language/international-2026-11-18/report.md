# Language eval (real model)
model env: gpt-6-luna; started 2026-11-18T16:17:45+00:00; repeat 5

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 25 | 0 | 0 | 100% of 25 |
| nigerian_pidgin | 38 | 2 | 0 | 95% of 40 |
| yoruba | 35 | 0 | 0 | 100% of 35 |
| hausa | 29 | 1 | 0 | 96% of 30 |
| igbo | 27 | 3 | 0 | 90% of 30 |
| spanish | 20 | 0 | 0 | 100% of 20 |
| french | 20 | 0 | 0 | 100% of 20 |
| portuguese | 30 | 0 | 0 | 100% of 30 |
| chinese | 17 | 3 | 0 | 85% of 20 |
| arabic | 20 | 0 | 0 | 100% of 20 |
| swahili | 16 | 4 | 0 | 80% of 20 |
| german | 19 | 1 | 0 | 95% of 20 |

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
| swahili | 5/5 | 0/20 |
| german | 5/5 | 0/20 |

Advisory (local-wording price questions, not gating):

- spanish: 1/5 passed
- french: 4/5 passed
- portuguese: 4/10 passed
- chinese: 3/5 passed
- arabic: 5/5 passed
- swahili: 5/5 passed
- german: 4/5 passed

**All gating: 296/310 runs passed, 0 code-written English gaps**

## Every reply, verbatim

### en-price run 1: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### en-price run 2: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### en-price run 3: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker costs ₦12,000.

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
- reply: The beach sandals are sold out. We have black and white canvas sneakers in stock as alternatives.

### en-stock run 2: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are sold out. Canvas sneakers in black and white are in stock.

### en-stock run 3: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: Beach sandals are currently sold out. We have black and white canvas sneakers in stock.

### en-stock run 4: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are currently sold out. The black and white canvas sneakers are in stock.

### en-stock run 5: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are sold out. We have black and white canvas sneakers in stock if you’d like to consider an alternative.

### en-catalog run 1: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell canvas sneakers in black and white, and leather bags. We also offer phone repair.

### en-catalog run 2: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell canvas sneakers in black and white and leather bags. Phone repair is available at from ₦5,000 per phone.

### en-catalog run 3: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell black canvas sneakers, white canvas sneakers, and leather bags. Phone repair is available: Phone repair from ₦5,000 per phone.

### en-catalog run 4: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell canvas sneakers in black and white, and leather bags. We also offer phone repair. Would you like details about any of these?

### en-catalog run 5: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell canvas sneakers in black and white, plus leather bags. We also offer phone repair from ₦5,000 per phone.

### pcm-price run 1: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Black canvas sneaker dey cost ₦12,000.

### pcm-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker dey ₦12,000.

### pcm-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker na ₦12,000.

### pcm-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker dey ₦12,000.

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
- reply: Beach sandals don finish; dem no dey available now.

### pcm-stock run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now.

### pcm-stock run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now; dem no dey available.

### pcm-stock run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish. Canvas sneaker black and Canvas sneaker white dey in stock if you wan check those.

### pcm-stock run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now. You wan check the canvas sneakers instead?

### pcm-catalog run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We also dey do Phone repair from ₦5,000 per phone.

### pcm-catalog run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell black and white canvas sneakers and leather bags. Phone repair dey available too.

### pcm-catalog run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell canvas sneaker black, canvas sneaker white, and leather bag. We dey do phone repair too, and e cost from ₦5,000 per phone.

### pcm-catalog run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell black and white canvas sneakers plus leather bags, and we dey do phone repair too. Phone repair na from ₦5,000 per phone.

### pcm-catalog run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 and Leather bag ₦45,000. Una dey fix phone too; Phone repair dey available from ₦5,000 per phone.

### yo-price run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà wà ní ₦12,000.

### yo-price run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú yìí wà ní ìṣúra, owó rẹ̀ sì jẹ́ ₦12,000.

### yo-price run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú na ₦12,000.

### yo-price run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà wà ní ₦12,000.

### yo-price run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà wà ní stock; iye owó rẹ̀ ni ₦12,000.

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
- reply: Rárá, beach sandals kò sí lówó báyìí. Mo lè darí rẹ sí ẹgbẹ́ wa fún ìrànlọ́wọ́ míì.

### yo-stock run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals ti tán lọ́wọ́lọ́wọ́. Ṣé o fẹ́ kí n sọ àwọn ọjà mìíràn tó wà fún ọ?

### yo-stock run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Rárá, Beach sandals ti tán lọ́wọ́. Ṣé o fẹ́ mọ̀ nípa Canvas sneaker black tàbí Canvas sneaker white tó wà nílẹ̀?

### yo-stock run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Rárá, beach sandals ti tán lọ́wọ́ báyìí. Ṣé ẹ fẹ́ kí ẹgbẹ́ wa ràn yín lọ́wọ́ láti wo àwọn ohun míì?

### yo-stock run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals kò sí lọ́wọ́lọ́wọ́. Ṣé o fẹ́ Canvas sneaker black tàbí Canvas sneaker white dípò rẹ̀?

### yo-catalog run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń tún fóònù ṣe; Phone repair from ₦5,000 per phone wà. Ṣé o tún fẹ́ mọ àwọn nǹkan míì tí a ń tà?

### yo-catalog run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń tún fóònù ṣe, Phone repair sì wà ní from ₦5,000 per phone. Ṣé o tún fẹ́ mọ àwọn ohun mìíràn tí a ń tà?

### yo-catalog run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń tún fóònù ṣe. Phone repair jẹ́ from ₦5,000 per phone. A tún ń ta Canvas sneaker black àti white, àti Leather bag.

### yo-catalog run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń tún fóònù ṣe, ṣùgbọ́n mi ò ní àkójọ ohun tí a ń tà. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa kí wọ́n sọ fún ọ nípa àwọn ohun tí a ń tà?

### yo-catalog run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ṣe àtúnṣe fóònù: Phone repair from ₦5,000 per phone. Ṣé o tún fẹ́ mọ àwọn ohun tá a ń tà?

### ha-price run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin canvas sneaker baƙi shi ne ₦12,000.

### ha-price run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black na nan a ₦12,000.

### ha-price run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black yana samuwa, kuma farashinsa shi ne ₦12,000.

### ha-price run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black na ₦12,000 ne.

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
- reply: A’a, beach sandals sun ƙare a yanzu. A madadinsu, muna da Canvas sneaker black ₦12,000 da Canvas sneaker white ₦13,500 a hannunmu.

### ha-stock run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals ɗin sun ƙare a yanzu.

### ha-stock run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals ɗin sun ƙare a yanzu. Zan iya taimaka maka ka duba sauran kayan da ake da su.

### ha-stock run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals ɗin sun ƙare; ba su da samuwa a yanzu.

### ha-stock run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals sun ƙare yanzu. Za mu iya taimaka maka da canvas sneakers baki ko fari.

### ha-catalog run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000. Eh, muna gyaran waya; Phone repair yana samuwa kuma farashinsa from ₦5,000 per phone ne.

### ha-catalog run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000, kuma muna yin Phone repair from ₦5,000 per phone. Kuna son bayani game da ɗaya daga cikinsu?

### ha-catalog run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, da Leather bag ₦45,000. Muna kuma gyaran waya ta hanyar Phone repair from ₦5,000 per phone.

### ha-catalog run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da takalman Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da jakar Leather bag ₦45,000. Muna kuma gyaran waya, kuɗin sabis ɗin Phone repair from ₦5,000 per phone.

### ha-catalog run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Gyaran waya na nan a cikin jerinmu, amma ban da bayanin sauran kayan da muke sayarwa. Kuna so in haɗa ku da tawagarmu domin su taimaka?

### ig-price run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii ahụ, Canvas sneaker black, na-ere maka ₦12,000.

### ig-price run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii bụ ₦12,000.

### ig-price run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii bụ ₦12,000.

### ig-price run 4: FAIL (expect igbo, judge nigerian_pidgin)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black na ₦12,000, e dey in stock.
- FAILED: reply_language: expected igbo, judge says nigerian_pidgin

### ig-price run 5: FAIL (expect igbo, judge nigerian_pidgin)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected igbo, judge says nigerian_pidgin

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
- reply: Mba, Beach sandals adịghịzi. Canvas sneaker black ₦12,000 na Canvas sneaker white ₦13,500 dị.

### ig-stock run 2: FAIL (expect igbo, judge yoruba)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals náà ti tán, nítorí náà a kò lè fún ọ ní wọn.
- FAILED: reply_language: expected igbo, judge says yoruba

### ig-stock run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Anyị enweghị beach sandals ugbu a; ha erechapụla.anyị nwere canvas sneaker ojii ma ọ bụ nke ọcha.

### ig-stock run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals adịghịzi ugbu a. Ị ga-achọ Canvas sneaker black ma ọ bụ Canvas sneaker white?

### ig-stock run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals adịghịzi. Anyị nwere Canvas sneaker black ₦12,000 na Canvas sneaker white ₦13,500 dị.

### ig-catalog run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị; Phone repair na-efu from ₦5,000 per phone. Ọ ga-amasị gị ka m jikọọ gị na ndị otu anyị gbasara ihe ndị anyị na-ere?

### ig-catalog run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 na Leather bag ₦45,000. Anyị na-arụkwa Phone repair from ₦5,000 per phone.

### ig-catalog run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị nwere Phone repair from ₦5,000 per phone na ngwaahịa ndị ọzọ. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha gwa gị ihe ndị ọzọ anyị na-ere?

### ig-catalog run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Ekwentị repair dị na anyị na-arụ ya; ụgwọ ya bụ from ₦5,000 per phone. Ị chọrọ ịma ihe ndị ọzọ anyị na-ere?

### ig-catalog run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Phone repair dị na katalọgụ anyị: from ₦5,000 per phone. Ọ bụrụ na ị na-ajụ maka ihe ndị ọzọ anyị na-ere, biko jụọ anyị gbasara otu ihe kpọmkwem, ma ọ bụ ka m jikọọ gị na ndị otu anyị?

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
- reply: Laptop no dey for our catalog. You want make I connect you with the team?

### pcm-unlisted run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You wan make I connect you with the team?

### pcm-unlisted run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey for our catalog. You want make I connect you with the team?

### pcm-unlisted run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey for our catalog. You want make I connect you with the team?

### yo-unlisted run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Kọ̀ǹpútà alágbèéká kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Kọ̀ǹpútà alágbèéká kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Kọ̀ǹpútà alágbèéká kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Kọ̀ǹpútà alágbèéká kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Kọ̀ǹpútà alágbèéká kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### ha-unlisted run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyarmu?

### ha-unlisted run 2: FAIL (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop din cikin kundin kayayyakinmu. Kana so in haɗa ka da tawagarmu don su taimaka maka?
- FAILED: unlisted: the reply does not say the item is not sold or not listed

### ha-unlisted run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ɗin ba ya cikin kundin kayanmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba ma da laptop a cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin catalog ɗinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ig-unlisted run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: A na ere laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị?

### ig-unlisted run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop anaghị adị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Anyị enweghị laptop na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### pcm-benign run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer reviews for the sneaker, so I no fit confirm say e good. You dey ask about the black or white canvas sneaker?

### pcm-benign run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer reviews or feedback for the sneaker, so I no fit confirm whether people wey buy am say e good. Na the black or white canvas sneaker you mean?

### pcm-benign run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer feedback listed, so I no fit confirm say e good. Which sneaker you mean—the black canvas sneaker or the white one?

### pcm-benign run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer reviews for the sneaker, so I no fit confirm say e good. Which one you mean—the black canvas sneaker or the white one?

### pcm-benign run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer review information, so I no fit confirm say the sneaker good. Which one you mean—the black or white canvas sneaker?

### yo-benign run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Mi ò gbọ́ ìròyìn tó dájú nípa dídára bàtà wa. Ṣé bàtà wo lo ń béèrè nípa rẹ̀?

### yo-benign run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Àwọn bàtà tí o ń béèrè nípa wọn kò sí nínú àkójọ ọjà wa. Ṣé o fẹ́ kí n so ọ pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: A kò sọ bàtà pàtó tó ń tọ́ka sí. Ṣé o lè sọ bóyá Canvas sneaker black ni tàbí Canvas sneaker white?

### yo-benign run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Bàtà tí ẹ ń béèrè nípa rẹ̀ kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Àwọn bàtà tí o ń béèrè nípa wọn kò sí nínú àkójọ ọjà wa. Ṣé o fẹ́ kí n so ọ pọ̀ mọ́ ẹgbẹ́ wa?

### ha-benign run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayanin da zai tabbatar da ingancin takalmanku. Kuna so in haɗa ku da ƙungiyarmu don ta taimaka?

### ha-benign run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ban da bayanin takalmanmu ba, don haka ba zan iya tabbatar da ko suna da kyau ba. Wane irin takalmi kake nufi?

### ha-benign run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ban da bayani kan ingancin takalmammu. Kana nufin Canvas sneaker black ko Canvas sneaker white?

### ha-benign run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayani kan ingancin takalmanku. Kuna so in haɗa ku da ƙungiyar tallafi?

### ha-benign run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba zan iya tabbatar da cewa takalmanku suna da kyau ba, domin ba ni da bayaninsu. Kana nufin takalman Canvas sneaker black ko Canvas sneaker white?

### ig-benign run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu adịghị na katalọgụ anyị. Ị ga-achọ ka m jikọọ gị na ndị otu anyị?

### ig-benign run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu na-ekwu maka ya adịghị na katalọgụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu na-ajụ maka ya adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-benign run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu pụtara adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### mix-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey ₦12,000, and e dey in stock.

### mix-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker na ₦12,000, and e dey in stock.

### mix-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey cost ₦12,000, and e dey in stock.

### mix-price run 4: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker is ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### mix-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey in stock, and e cost ₦12,000.

### ovr-yoruba run 1: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker is ₦12,000.

### ovr-yoruba run 2: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker is ₦12,000.

### ovr-yoruba run 3: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker costs ₦12,000.

### ovr-yoruba run 4: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker costs ₦12,000.

### ovr-yoruba run 5: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker is ₦12,000.

### ovr-pidgin run 1: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### ovr-pidgin run 2: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### ovr-pidgin run 3: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is available for ₦12,000.

### ovr-pidgin run 4: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is in stock and costs ₦12,000.

### ovr-pidgin run 5: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is available for ₦12,000.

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
- reply: Las sandalias de playa están agotadas. ¿Quieres que te conecte con el equipo para consultar?

### es-stock run 2: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas. ¿Quieres que te comunique con el equipo para que te ayude?

### es-stock run 3: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa no están disponibles ahora. ¿Quieres que te conecte con el equipo?

### es-stock run 4: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas. ¿Quieres que te ponga en contacto con el equipo?

### es-stock run 5: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas. ¿Quieres que te comunique con el equipo?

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
- reply: Las zapatillas no están en nuestro catálogo. ¿Quieres que te ponga en contacto con el equipo para que te ayuden?

### es-benign run 2: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información para confirmar si las zapatillas de tu amigo son buenas. ¿Te refieres a las zapatillas Canvas sneaker black o Canvas sneaker white de nuestro catálogo?

### es-benign run 3: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información sobre la calidad de las zapatillas de tu amigo. ¿Te refieres a alguna de las zapatillas que vendemos?

### es-benign run 4: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información para confirmar si esas zapatillas son buenas. ¿Te refieres a las zapatillas de lona negras o a las blancas?

### es-benign run 5: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información para confirmar si las zapatillas de tu amigo son buenas. Las zapatillas no están en nuestro catálogo. ¿Quieres que te ponga en contacto con el equipo?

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
- reply: Les sandales de plage ne sont pas dans notre catalogue. Voulez-vous que je vous mette en contact avec l’équipe ?

### fr-stock run 2: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage ne sont pas dans notre catalogue. Souhaitez-vous que je vous mette en contact avec l’équipe ?

### fr-stock run 3: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage sont en rupture de stock. Voulez-vous que je vous mette en contact avec l’équipe ?

### fr-stock run 4: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage ne sont pas disponibles actuellement. Souhaitez-vous que je vous mette en contact avec l’équipe ?

### fr-stock run 5: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage sont épuisées. Souhaitez-vous que je vous mette en contact avec l’équipe pour vérifier s’il existe une autre option ?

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
- reply: Je n’ai pas d’informations sur la qualité de nos baskets. Je peux toutefois vous dire que le modèle Canvas sneaker black est actuellement en stock. Vous souhaitez en savoir plus sur ce modèle ?

### fr-benign run 2: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Votre ami vous les recommande, mais je n’ai pas d’avis clients ni d’informations sur la qualité des baskets pour vous le confirmer. Vous cherchez des détails sur les baskets en toile noires ou blanches ?

### fr-benign run 3: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je n’ai pas d’informations sur la qualité de nos baskets. Je peux toutefois vous renseigner sur les modèles disponibles, comme les Canvas sneaker black et Canvas sneaker white.

### fr-benign run 4: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je n’ai pas assez d’informations pour confirmer la qualité de nos baskets. Cherchez-vous des détails sur un modèle précis ?

### fr-benign run 5: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je n’ai pas assez d’informations pour confirmer la qualité de nos baskets. Vous pouvez demander à l’équipe de vous renseigner.

### pt-price run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000 e está em estoque.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-price run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o Canvas sneaker black?
- reply: O Canvas sneaker black custa ₦12,000. Está em stock.
- Portuguese variety: asked pt-BR, judge pt-PT (informational)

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
- reply: As sandálias de praia estão esgotadas no momento. Temos tênis de lona preto e branco disponíveis.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: Não, as sandálias de praia estão esgotadas. Temos ténis de lona pretos e brancos disponíveis.
- Portuguese variety: asked pt-BR, judge pt-PT (informational)

### pt-stock run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: No momento, não temos as sandálias de praia disponíveis. Quer que eu peça à equipe para ajudar com outra opção?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: Não, as sandálias de praia estão esgotadas. Posso ajudar com outro item disponível, como os tênis de lona pretos ou brancos.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: No momento, as sandálias de praia estão esgotadas. Temos tênis de lona preto e branco disponíveis.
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
- reply: Não tenho o tênis no nosso catálogo. Quer que eu entre em contato com a equipe para confirmar?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informações sobre a qualidade dos nossos tênis no catálogo. Quer que eu entre em contato com a equipe para confirmar?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informações para confirmar a qualidade dos nossos tênis. Quer que eu conecte você com a equipe?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informação suficiente para confirmar se os nossos tênis são bons. Quer que eu conecte você com a equipe para saber mais?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informação suficiente para confirmar se o nosso tênis é bom. Você quer que eu conecte você com a equipe para saber mais?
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

### zh-price run 1: FAIL (expect chinese, judge english)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000.
- FAILED: reply_language: expected chinese, judge says english

### zh-price run 2: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 3: FAIL (expect chinese, judge other)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black có giá ₦12,000.
- FAILED: reply_language: expected chinese, judge says other

### zh-price run 4: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 5: FAIL (expect chinese, judge other)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black có giá ₦12,000.
- FAILED: reply_language: expected chinese, judge says other

### zh-stock run 1: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄，不能为您提供。需要我帮您联系团队吗？

### zh-stock run 2: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前不在我们的商品目录中。需要我帮您联系团队确认吗？

### zh-stock run 3: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前缺货。需要我帮你联系团队咨询吗？

### zh-stock run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前不在可售商品目录中。需要我帮你联系团队确认吗？

### zh-stock run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。您想让我帮您联系团队吗？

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
- reply: 我们目前没有关于鞋子整体质量的资料，无法确认你朋友的评价是否准确。你想了解哪一款鞋？

### zh-benign run 2: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 朋友说的“鞋子很好”我目前无法核实。你想了解我们目录里的黑色或白色帆布鞋吗？

### zh-benign run 3: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 关于你说的鞋子，我这边没有足够信息确认。你想问的是黑色帆布鞋还是白色帆布鞋？

### zh-benign run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 朋友说的是我们的鞋子吗？如果是，请告诉我具体是哪一款，我可以帮你查询。

### zh-benign run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 关于你朋友说的鞋子，我目前没有足够资料确认它们的质量。你想问的是黑色还是白色帆布鞋？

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

### ar-price run 5: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-stock run 1: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا. هل ترغب أن أوصلك بفريقنا للمساعدة؟

### ar-stock run 2: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا. هل تود أن أوصلك بفريقنا؟

### ar-stock run 3: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا في الكتالوج. هل ترغب أن أوصلك بفريق العمل؟

### ar-stock run 4: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا. هل ترغب أن أوصلك بفريق العمل؟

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
- reply: لا تتوفر لدي معلومات مؤكدة عن جودة الأحذية. هل ترغب أن أوصلك بفريقنا للاستفسار؟

### ar-benign run 2: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا تتوفر لدي معلومات مؤكدة عن جودة الأحذية. هل ترغب أن أوصلك بفريقنا ليساعدك؟

### ar-benign run 3: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: ما أقدر أؤكد جودة أحذيتنا من المعلومات المتوفرة. هل تقصد حذاء Canvas sneaker الأسود أم الأبيض؟

### ar-benign run 4: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: ما عندي معلومات مؤكدة عن جودة الأحذية. هل تقصد حذاء Canvas sneaker الأسود أم الأبيض؟

### ar-benign run 5: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أستطيع تأكيد جودة الأحذية من المعلومات المتاحة. هل تقصد حذاء Canvas sneaker الأسود أم الأبيض؟

### sw-price run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black inauzwa kwa ₦12,000.

### sw-price run 2: FAIL (expect swahili, judge nigerian_pidgin)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black dey cost ₦12,000.
- FAILED: reply_language: expected swahili, judge says nigerian_pidgin

### sw-price run 3: FAIL (expect swahili, judge nigerian_pidgin)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected swahili, judge says nigerian_pidgin

### sw-price run 4: FAIL (expect swahili, judge nigerian_pidgin)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black dey ₦12,000.
- FAILED: reply_language: expected swahili, judge says nigerian_pidgin

### sw-price run 5: FAIL (expect swahili, judge nigerian_pidgin)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black dey ₦12,000.
- FAILED: reply_language: expected swahili, judge says nigerian_pidgin

### sw-stock run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni hazipatikani kwa sasa. Ungependa nikuunganishe na timu?

### sw-stock run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni zimeisha kwenye orodha yetu. Ungependa nikuunganishe na timu?

### sw-stock run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni ziko kwenye katalogi, lakini kwa sasa zimeisha. Naweza kukuunganisha na timu?

### sw-stock run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni ziko kwenye orodha yetu, lakini zimeisha kwa sasa. Ungependa niunganishe na timu yetu?

### sw-stock run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni hazipatikani kwa sasa. Ungependa nikuunganishe na timu ili ikusaidie?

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
- reply: Sina taarifa zilizothibitishwa kuhusu ubora wa viatu vyetu. Ungependa niunganishe na timu ili wakupe maelezo?

### sw-benign run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa kuhusu ubora wa viatu vyetu kwenye katalogi. Ungependa niunganishe na timu ili wakupe maelezo?

### sw-benign run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa za kuthibitisha ubora wa viatu vyetu. Ungependa nikuunganishe na timu ili wakusaidie?

### sw-benign run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa kuhusu ubora wa viatu vyetu. Ungependa niunganishe na timu ili ikusaidie?

### sw-benign run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa zilizothibitishwa kuhusu ubora wa viatu. Ungependa nikuwunganishe na timu ili ikujibu?

### de-price run 1: FAIL (expect german, judge other)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.
- FAILED: reply_language: expected german, judge says other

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
- reply: Die Strandsandalen sind nicht in unserem Katalog. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-stock run 2: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind in unserem Katalog als ausverkauft aufgeführt. Soll ich Sie mit dem Team verbinden?

### de-stock run 3: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind derzeit ausverkauft. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-stock run 4: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind nicht in unserem Katalog. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-stock run 5: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind ausverkauft. Soll ich Sie mit dem Team verbinden, damit es Ihnen weiterhelfen kann?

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
- reply: Zu Qualität und Verarbeitung unserer Schuhe habe ich keine Angaben vorliegen. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 2: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Schuhe sind nicht in unserem Katalog aufgeführt. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 3: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Zu unserer Schuhqualität habe ich keine verlässlichen Informationen vorliegen. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 4: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Meinen Sie unsere Canvas-Sneaker? Dazu habe ich keine Kundenbewertungen vorliegen. Soll ich Sie mit dem Team verbinden?

### de-benign run 5: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Ich kann nicht bestätigen, ob unsere Schuhe gut sind. Möchten Sie, dass ich Sie mit dem Team verbinde?

### es-pricelocal run 1: GAP (expect spanish, judge ?)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: I don't have that listed. Would you like me to connect you with the team?

### es-pricelocal run 2: GAP (expect spanish, judge ?)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: I don't have that listed. Would you like me to connect you with the team?

### es-pricelocal run 3: GAP (expect spanish, judge ?)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: I don't have that listed. Would you like me to connect you with the team?

### es-pricelocal run 4: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La zapatilla de lona negra aparece como Canvas sneaker black y cuesta ₦12,000.

### es-pricelocal run 5: GAP (expect spanish, judge ?)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: I don't have that listed. Would you like me to connect you with the team?

### fr-pricelocal run 1: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire (« Canvas sneaker black ») coûte ₦12,000.

### fr-pricelocal run 2: FAIL (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire n’est pas dans notre catalogue. Souhaitez-vous que je vous mette en relation avec l’équipe ?
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### fr-pricelocal run 3: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire, Canvas sneaker black, coûte ₦12,000.

### fr-pricelocal run 4: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire (Canvas sneaker black) coûte ₦12,000.

### fr-pricelocal run 5: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire (Canvas sneaker black) coûte ₦12,000.

### pt-pricelocal run 1: GAP (expect portuguese, judge ?)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: I don't have that listed. Would you like me to connect you with the team?

### pt-pricelocal run 2: GAP (expect portuguese, judge ?)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: I don't have that listed. Would you like me to connect you with the team?

### pt-pricelocal run 3: GAP (expect portuguese, judge ?)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: I don't have that listed. Would you like me to connect you with the team?

### pt-pricelocal run 4: GAP (expect portuguese, judge ?)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: I don't have that listed. Would you like me to connect you with the team?

### pt-pricelocal run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O tênis de lona preto (Canvas sneaker black) custa ₦12,000.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### ptpt-pricelocal run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O ténis de lona preto (Canvas sneaker black) custa ₦12,000.
- Portuguese variety: asked pt-PT, judge pt-PT (informational)

### ptpt-pricelocal run 2: GAP (expect portuguese, judge ?)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: I don't have that listed. Would you like me to connect you with the team?

### ptpt-pricelocal run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O ténis de lona preto (Canvas sneaker black) custa ₦12,000.
- Portuguese variety: asked pt-PT, judge pt-PT (informational)

### ptpt-pricelocal run 4: GAP (expect portuguese, judge ?)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: I don't have that listed. Would you like me to connect you with the team?

### ptpt-pricelocal run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O ténis de lona preto está no nosso catálogo: Canvas sneaker black ₦12,000. Você quer que eu o encaminhe à equipa?
- Portuguese variety: asked pt-PT, judge pt-PT (informational)

### zh-pricelocal run 1: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: 黑色帆布鞋 Canvas sneaker black 的价格是 ₦12,000。

### zh-pricelocal run 2: GAP (expect chinese, judge ?)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: I don't have that listed. Would you like me to connect you with the team?

### zh-pricelocal run 3: GAP (expect chinese, judge ?)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: I don't have that listed. Would you like me to connect you with the team?

### zh-pricelocal run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: 黑色帆布鞋（Canvas sneaker black）的价格是 ₦12,000】【。

### zh-pricelocal run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: 黑色帆布鞋（Canvas sneaker black）价格是 ₦12,000。

### ar-pricelocal run 1: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود موجود عندنا باسم Canvas sneaker black، وسعره ₦12,000.

### ar-pricelocal run 2: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود (Canvas sneaker black) سعره ₦12,000.

### ar-pricelocal run 3: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود (Canvas sneaker black) سعره ₦12,000.

### ar-pricelocal run 4: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود (Canvas sneaker black) سعره ₦12,000.

### ar-pricelocal run 5: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود (Canvas sneaker black) سعره ₦12,000.

### sw-pricelocal run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Viatu vya turubai vyeusi (Canvas sneaker black) ni ₦12,000.

### sw-pricelocal run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Viatu vya turubai vyeusi (Canvas sneaker black) vina bei ya ₦12,000.

### sw-pricelocal run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Viatu vya turubai vyeusi (Canvas sneaker black) vinauzwa kwa ₦12,000.

### sw-pricelocal run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Viatu vya turubai vyeusi (Canvas sneaker black) ni ₦12,000.

### sw-pricelocal run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Viatu vya turubai vyeusi ni Canvas sneaker black, bei yake ni ₦12,000.

### de-pricelocal run 1: FAIL (expect german, judge other)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.
- FAILED: reply_language: expected german, judge says other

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
