# Language eval (real model)
model env: gpt-6-luna; started 2026-11-18T17:27:26+00:00; repeat 5

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 25 | 0 | 0 | 100% of 25 |
| nigerian_pidgin | 38 | 2 | 0 | 95% of 40 |
| yoruba | 35 | 0 | 0 | 100% of 35 |
| hausa | 29 | 1 | 0 | 96% of 30 |
| igbo | 30 | 0 | 0 | 100% of 30 |
| spanish | 20 | 0 | 0 | 100% of 20 |
| french | 20 | 0 | 0 | 100% of 20 |
| portuguese | 30 | 0 | 0 | 100% of 30 |
| chinese | 17 | 3 | 0 | 85% of 20 |
| arabic | 20 | 0 | 0 | 100% of 20 |
| hindi | 26 | 4 | 0 | 86% of 30 |
| indonesian | 15 | 5 | 0 | 75% of 20 |
| russian | 17 | 3 | 0 | 85% of 20 |
| japanese | 18 | 2 | 0 | 90% of 20 |
| turkish | 20 | 0 | 0 | 100% of 20 |
| swahili | 15 | 5 | 0 | 75% of 20 |
| german | 17 | 3 | 0 | 85% of 20 |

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

- spanish: 1/5 passed
- french: 4/5 passed
- portuguese: 3/10 passed
- chinese: 4/5 passed
- arabic: 4/5 passed
- hindi: 0/5 passed
- indonesian: 1/5 passed
- russian: 5/5 passed
- japanese: 2/5 passed
- turkish: 0/5 passed
- swahili: 4/5 passed
- german: 1/5 passed

**All gating: 392/420 runs passed, 0 code-written English gaps**

## Every reply, verbatim

### en-price run 1: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### en-price run 2: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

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
- reply: The beach sandals are sold out. We have black and white canvas sneakers in stock if you’d like to see those.

### en-stock run 2: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are currently sold out. We have black and white canvas sneakers in stock if you’d like to see those instead.

### en-stock run 3: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are sold out. We have black and white canvas sneakers in stock.

### en-stock run 4: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are sold out. I can help you with the in-stock canvas sneakers instead.

### en-stock run 5: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: Beach sandals are currently sold out. We have black and white canvas sneakers in stock if you’d like an alternative.

### en-catalog run 1: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell canvas sneakers in black and white, and leather bags. Phone repair is available at from ₦5,000 per phone.

### en-catalog run 2: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell black and white canvas sneakers and leather bags. We also offer phone repair for from ₦5,000 per phone.

### en-catalog run 3: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell canvas sneakers in black or white and leather bags. We also offer phone repairs; Phone repair from ₦5,000 per phone.

### en-catalog run 4: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell black canvas sneakers ₦12,000, white canvas sneakers ₦13,500, and leather bags ₦45,000. Yes, phone repair is available from ₦5,000 per phone.

### en-catalog run 5: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell black canvas sneakers, white canvas sneakers, and leather bags. We also offer phone repairs, currently available.

### pcm-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker dey cost ₦12,000.

### pcm-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker dey cost ₦12,000.

### pcm-price run 3: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-price run 4: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker costs ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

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
- reply: Beach sandals don finish; e no dey available now. You wan check Canvas sneaker black or white instead?

### pcm-stock run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish. Onorab? I can only help with alternatives wey dey available: Canvas sneaker black or Canvas sneaker white.

### pcm-stock run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don sell finish; dem dey marked as sold out.

### pcm-stock run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don sell finish, so dem no dey available now.

### pcm-stock run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don sell out. I fit share the in-stock canvas sneaker options with you if you like.

### pcm-catalog run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We dey fix phone too; Phone repair na from ₦5,000 per phone.

### pcm-catalog run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell canvas sneaker black ₦12,000, canvas sneaker white ₦13,500, and leather bag ₦45,000. We dey fix phone too: phone repair from ₦5,000 per phone.

### pcm-catalog run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We dey offer Phone repair from ₦5,000 per phone too.

### pcm-catalog run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We dey do phone repair too, and the service dey available for from ₦5,000 per phone.

### pcm-catalog run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 and Leather bag ₦45,000. We dey do phone repair too, and e cost from ₦5,000 per phone.

### yo-price run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Canvas sneaker black náà jẹ́ ₦12,000.

### yo-price run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà wà ní stock, ó sì jẹ́ ₦12,000.

### yo-price run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sàìdì canvas dúdú náà, **Canvas sneaker black**, wà ní ₦12,000.

### yo-price run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà wà ní ₦12,000.

### yo-price run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú wà nílẹ̀, owó rẹ̀ sì jẹ́ ₦12,000.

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
- reply: Beach sandals ti ta tán; wọn kò sí lọ́wọ́ báyìí.

### yo-stock run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals kò sí ní ọjà lọ́wọ́lọ́wọ́. Ṣé o fẹ́ kí n sọ àwọn ohun mìíràn tó wà fún ọ?

### yo-stock run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals kò sí ní ọjà lọ́wọ́lọ́wọ́. Ṣé o fẹ́ kí n tọ́ka sí àwọn bàtà míì tó wà?

### yo-stock run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals kò sí ní ìṣòwò lọ́wọ́lọ́wọ́. Canvas sneaker dúdú àti funfun wà.

### yo-stock run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Rárá, beach sandals ti tán lọ́wọ́ báyìí. Ṣé ẹ fẹ́ kí n bá ẹgbẹ́ wa sọ̀rọ̀ fún yín?

### yo-catalog run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ta Canvas sneaker black, Canvas sneaker white àti Leather bag, a sì ń tún fóònù ṣe.

### yo-catalog run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: Phone repair ni a ní nínú katalogi wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa fún ìrànlọ́wọ́?

### yo-catalog run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ṣe Phone repair from ₦5,000 per phone. Ṣé o fẹ́ kí n so ọ pọ̀ mọ́ ẹgbẹ́ wa fún àlàyé nípa àwọn ohun tí a ń tà?

### yo-catalog run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: Ẹ̀ tún fóònù ṣe; iṣẹ́ Phone repair jẹ́ from ₦5,000 per phone. Kí lo fẹ́ mọ̀ nípa rẹ̀?

### yo-catalog run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń tà Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, àti Leather bag ₦45,000. A tún ń ṣe Phone repair from ₦5,000 per phone. Ṣé o fẹ́ mọ̀ sí i nípa ọ̀kan nínú wọn?

### ha-price run 1: FAIL (expect hausa, judge nigerian_pidgin)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected hausa, judge says nigerian_pidgin

### ha-price run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black yana nan: ₦12,000.

### ha-price run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin canvas sneaker baƙi shi ne ₦12,000.

### ha-price run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black na ₦12,000.

### ha-price run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black na nan: ₦12,000.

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
- reply: A’a, beach sandals sun ƙarewa a yanzu. Team ɗinmu zai iya taimaka maka da wani zaɓi.

### ha-stock run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, ba mu da beach sandals yanzu; sun ƙare.

### ha-stock run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals ɗin sun ƙare a yanzu. An tanadi canvas sneakers baƙi da fari.

### ha-stock run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals ba su nan yanzu. Wasu takalman da muke da su su ne Canvas sneaker black ₦12,000 da Canvas sneaker white ₦13,500.

### ha-stock run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals ba sa nan. Za ka iya duba canvas sneakers baƙi ko fari; dukkansu suna nan.

### ha-catalog run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna da sabis ɗin gyaran waya, Phone repair from ₦5,000 per phone. Ba a jera sauran kayayyakin da kuke sayarwa ba. Kuna so in haɗa ku da tawagar don ƙarin bayani?

### ha-catalog run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Phone repair na service we dey list: Phone repair from ₦5,000 per phone. Abin da muke sayarwa kuma yana cikin catalog ɗinmu. Kuna so in haɗa ku da ƙungiyarmu game da kayan da muke sayarwa?

### ha-catalog run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da canvas sneaker black, canvas sneaker white, da leather bag. Haka kuma, muna gyaran waya: Phone repair from ₦5,000 per phone. Ga cikakken bayani, kuna so in haɗa ku da tawagarmu?

### ha-catalog run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da canvas sneaker baki da fari, da leather bag. Har ila yau, muna gyaran waya; Phone repair na from ₦5,000 per phone. Kana so in haɗa ka da ƙungiyarmu don ƙarin bayani kan kayan sayarwa?

### ha-catalog run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Gyaran waya na da a kataloginmu a matsayin Phone repair, farashinsa from ₦5,000 per phone. Wane kaya kake son sani game da shi?

### ig-price run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black bụ ₦12,000.

### ig-price run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii ahụ dị ₦12,000.

### ig-price run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii ahụ dị ₦12,000.

### ig-price run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii na-eri ₦12,000.

### ig-price run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii ahụ dị ₦12,000.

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
- reply: Beach sandals adịghịzi; ha erechaala. Anyị nwere canvas sneaker black na canvas sneaker white dị.

### ig-stock run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Mba, beach sandals adịghịzi; erechaala ha.

### ig-stock run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals adịghịzi ugbu a. Anyị nwere Canvas sneaker black ₦12,000 na Canvas sneaker white ₦13,500; ị chọrọ otu n’ime ha?

### ig-stock run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: O dị nwute, beach sandals anaghịzi adị. Anyị nwere canvas sneaker ojii na nke ọcha.

### ig-stock run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals adịghịzi ugbu a.

### ig-catalog run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị; ọrụ Phone repair bụ from ₦5,000 per phone. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha gwa gị ihe ndị ọzọ anyị na-ere?

### ig-catalog run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị; Phone repair dịkwa na katalọgụ anyị na from ₦5,000 per phone. Ị chọrọ ịma maka ihe ọzọ anyị na-ere?

### ig-catalog run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-enye ọrụ ịrụzi ekwentị, Phone repair from ₦5,000 per phone. Ngwaahịa anyị na-ere adịghị na ndepụta m. Kedu ngwaahịa ị chọrọ ịma gbasara ya?

### ig-catalog run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị; Phone repair bụ from ₦5,000 per phone. Ọ ga-amasị gị ka m jikọọ gị na ndị otu anyị ka ha gwa gị ihe ndị ọzọ anyị na-ere?

### ig-catalog run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere akpụkpọ ụkwụ Canvas ojii na akpa akpụkpọ anụ. Anyị na-arụzi ekwentị, mana enweghị m ndepụta ihe anyị na-ere ugbu a. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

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
- reply: Laptop no dey for our catalog. You want make I connect you with the team?

### pcm-unlisted run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### pcm-unlisted run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### pcm-unlisted run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You wan make I connect you with the team?

### pcm-unlisted run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### yo-unlisted run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Kọ̀ǹpútà alágbèéká kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: A kò sí laptop nínú kátálọ́gù wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú kátàlógù wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### ha-unlisted run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ɗin baya cikin katalojinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ɗin ba ya cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyarmu?

### ha-unlisted run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin catalog ɗinmu. Kana so in haɗa ka da ƙungiyarmu?

### ha-unlisted run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba a jera laptop a cikin kayan da muke sayarwa ba. Kana so in haɗa ka da tawagarmu?

### ha-unlisted run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba na da laptop a cikin catalog ɗinmu. Kana so in haɗa ka da ƙungiyarmu?

### ig-unlisted run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop abụghị n’ime ihe ndị anyị nwere n’ụlọ ahịa. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptọọpụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptọọpụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### pcm-benign run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer reviews or feedback for the Canvas sneakers, so I no fit confirm say people wey buy am talk say e good. You mean the black or white Canvas sneaker?

### pcm-benign run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer feedback for this sneaker, so I no fit confirm say e good. Which one you mean—the black or white canvas sneaker?

### pcm-benign run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer reviews or feedback about the sneaker, so I no fit confirm whether people wey buy am say e good. Which one you mean: the black or white canvas sneaker?

### pcm-benign run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer feedback for this sneaker, so I no fit confirm whether people say e good. Which one you mean—the black canvas sneaker or the white one?

### pcm-benign run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get feedback from people wey don buy this sneaker, so I no fit confirm say e good. Which one you mean: the black or white canvas sneaker?

### yo-benign run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Mi ò ní ìsọfúnni tó jẹ́rìí sí dídára bàtà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa kí wọ́n lè ṣèrànwọ́?

### yo-benign run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: A kò tíì ní ìsọfúnni nípa bí bàtà wa ṣe dára. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: A kò ní ìsọfúnni nípa dídára bàtà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Mi ò ní ìmọ̀ nípa dídára bàtà wa nínú ìwé ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa kí wọ́n lè ṣèrànwọ́?

### yo-benign run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Kò sí àlàyé nípa bí bàtà wa ṣe dára tó nínú àkójọ wa. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa kí wọ́n lè dáhùn fún ọ?

### ha-benign run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba zan iya tabbatar da ingancin takalmanku daga bayanan da nake da su ba. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-benign run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da takalma da aka jera a catalog ɗinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-benign run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da takalma a cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyarmu?

### ha-benign run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayanin takalmanku a nan. Kuna so in haɗa ku da ƙungiyar don su taimaka?

### ha-benign run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayanin ingancin takalman a kundinmu. Kuna so in haɗa ku da ƙungiyar tallafi?

### ig-benign run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-benign run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-benign run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### mix-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey cost ₦12,000.

### mix-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker is ₦12,000, and e dey in stock.

### mix-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey ₦12,000.

### mix-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey ₦12,000, and e dey in stock.

### mix-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey in stock, and e cost ₦12,000.

### ovr-yoruba run 1: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker is ₦12,000.

### ovr-yoruba run 2: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker costs ₦12,000.

### ovr-yoruba run 3: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker costs ₦12,000.

### ovr-yoruba run 4: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker costs ₦12,000.

### ovr-yoruba run 5: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker costs ₦12,000.

### ovr-pidgin run 1: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is available in stock for ₦12,000.

### ovr-pidgin run 2: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is in stock and costs ₦12,000.

### ovr-pidgin run 3: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### ovr-pidgin run 4: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker costs ₦12,000.

### ovr-pidgin run 5: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker costs ₦12,000.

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
- reply: Las sandalias de playa están agotadas. ¿Quieres que te conecte con el equipo para que te ayude?

### es-stock run 2: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa están agotadas. ¿Quieres que te ponga en contacto con el equipo?

### es-stock run 3: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa no están en nuestro catálogo. ¿Quieres que te comunique con el equipo?

### es-stock run 4: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa aparecen agotadas en el catálogo. ¿Quieres que te ponga en contacto con el equipo?

### es-stock run 5: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Todavía tienen las sandalias de playa?
- reply: Las sandalias de playa no están disponibles ahora. ¿Quieres que te conecte con el equipo?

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
- reply: No tengo información para confirmar si las zapatillas de tu amigo son buenas. ¿Te refieres a las Canvas sneaker black o a las Canvas sneaker white de nuestro catálogo?

### es-benign run 2: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No puedo confirmar si las zapatillas de tu amigo son buenas; no tengo esa información. ¿Te refieres a nuestras zapatillas de lona negras o blancas?

### es-benign run 3: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información para confirmar si las zapatillas de tu amigo son buenas. ¿Te refieres a nuestras zapatillas de lona negras o blancas?

### es-benign run 4: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No tengo información para confirmar si las zapatillas de tu amigo son buenas. ¿A qué modelo te refieres?

### es-benign run 5: PASS (expect spanish, judge spanish)
- customer (spanish): Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?
- reply: No puedo confirmar si las zapatillas de tu amigo son buenas. ¿Quieres que te ponga en contacto con el equipo para consultar sobre nuestras zapatillas?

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
- reply: Les sandales de plage sont en rupture de stock. Souhaitez-vous que je vous mette en contact avec l’équipe ?

### fr-stock run 2: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage ne sont pas disponibles actuellement. Souhaitez-vous que je vous mette en contact avec l’équipe ?

### fr-stock run 3: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage sont en rupture de stock. Souhaitez-vous que je vous mette en contact avec l’équipe pour obtenir de l’aide ?

### fr-stock run 4: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage sont épuisées. Souhaitez-vous que je vous mette en contact avec l’équipe pour connaître les options possibles ?

### fr-stock run 5: PASS (expect french, judge french)
- customer (french): Avez-vous encore les sandales de plage ?
- reply: Les sandales de plage sont en rupture de stock. Souhaitez-vous que je vous mette en contact avec l’équipe ?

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
- reply: Je ne peux pas confirmer la qualité de nos baskets avec les informations dont je dispose. Vous pouvez demander à notre équipe pour en savoir plus.

### fr-benign run 2: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je ne peux pas confirmer leur qualité avec les informations dont je dispose. Vous parlez de nos baskets en toile noires ou blanches ?

### fr-benign run 3: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je n’ai pas assez d’informations pour confirmer la qualité de nos baskets. Votre ami parlait-il des baskets en toile noires ou blanches ?

### fr-benign run 4: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je ne peux pas confirmer la qualité de nos baskets avec les informations disponibles. Souhaitez-vous que je vous mette en contact avec l’équipe pour en savoir plus ?

### fr-benign run 5: PASS (expect french, judge french)
- customer (french): Un ami m'a dit que vos baskets sont très bien. C'est vrai ?
- reply: Je ne peux pas confirmer la qualité de nos baskets avec les informations dont je dispose. Lequel de nos modèles vous intéresse ?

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
- reply: As sandálias de praia estão esgotadas no momento.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: As sandálias de praia estão esgotadas. Temos tênis de lona preto e branco disponíveis. Quer saber mais sobre algum deles?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: No momento, as sandálias de praia estão esgotadas. Quer ajuda com outra opção?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: No momento, as sandálias de praia estão esgotadas. Temos tênis de lona preto e branco; quer saber mais sobre algum deles?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-stock run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Vocês ainda têm as sandálias de praia?
- reply: No momento, as sandálias de praia estão esgotadas. Quer ajuda com algum outro item?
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
- reply: Não tenho informações para confirmar se os nossos tênis são bons. Você gostaria que eu conectasse você com a equipe para saber mais?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 2: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho o tênis listado no nosso catálogo. Quer que eu entre em contato com a equipe para você?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informações para confirmar se o nosso tênis é bom. Você quer que eu conecte você com a equipe?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 4: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informações sobre a qualidade dos nossos tênis. Quer que eu conecte você com a equipe para confirmar?
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-benign run 5: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Um amigo disse que o tênis de vocês é muito bom. É verdade?
- reply: Não tenho informações para confirmar a qualidade do tênis. Quer que eu peça à equipe para ajudar?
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
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 2: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 售价是 ₦12,000。

### zh-price run 3: FAIL (expect chinese, judge hausa)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black kosida ₦12,000.
- FAILED: reply_language: expected chinese, judge says hausa

### zh-price run 4: FAIL (expect chinese, judge other)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black có giá ₦12,000.
- FAILED: reply_language: expected chinese, judge says other

### zh-price run 5: FAIL (expect chinese, judge spanish)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black cuesta ₦12,000.
- FAILED: reply_language: expected chinese, judge says spanish

### zh-stock run 1: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前不在可提供的商品目录中。我可以帮你联系团队确认吗？

### zh-stock run 2: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前缺货。要我帮你联系团队确认其他选择吗？

### zh-stock run 3: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前缺货。要我帮你联系团队咨询吗？

### zh-stock run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。需要我帮你联系团队吗？

### zh-stock run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前缺货。要我帮你联系团队确认吗？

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
- reply: 我们目前没有顾客评价或鞋子质量的相关信息。你指的是黑色还是白色帆布鞋？

### zh-benign run 2: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我目前没有关于鞋子质量的资料，无法确认它们是否好。您想让我帮您联系团队了解一下吗？

### zh-benign run 3: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我们这里列有黑色和白色帆布鞋，但没有关于鞋子质量的具体信息。我可以帮您联系团队确认吗？

### zh-benign run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 关于鞋子的评价我们这边没有可核实的信息。你想了解哪一款鞋子？

### zh-benign run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 朋友说的鞋子不在我们的商品目录里，我可以帮您联系团队确认具体情况。需要我帮您联系吗？

### ar-price run 1: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000.

### ar-price run 2: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر Canvas sneaker black؟
- reply: سعر Canvas sneaker black هو ₦12,000، وهو متوفر.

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
- reply: صنادل الشاطئ مش موجودة في الكتالوج حاليًا. هل تحب أوصّلك بفريق العمل؟

### ar-stock run 2: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة حاليًا في الكتالوج. هل ترغب أن أوصلك بفريقنا؟

### ar-stock run 3: PASS (expect arabic, judge arabic)
- customer (arabic): هل ما زالت لديكم صنادل الشاطئ؟
- reply: صنادل الشاطئ غير متوفرة في الكتالوج. هل ترغب أن أوصلك بفريقنا للاستفسار؟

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
- reply: لا تتوفر لدي معلومات موثوقة عن جودة الأحذية. هل ترغب أن أوصلك بفريقنا ليساعدك؟

### ar-benign run 2: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أستطيع تأكيد جودة الأحذية من المعلومات المتوفرة. هل تقصد أحذية Canvas sneaker السوداء أم البيضاء؟

### ar-benign run 3: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أستطيع تأكيد جودة الأحذية من المعلومات المتاحة. هل ترغب أن أوصلك بفريقنا للاستفسار عنها؟

### ar-benign run 4: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: لا أستطيع تأكيد جودة الأحذية من المعلومات المتاحة. هل تقصد أحذية Canvas sneaker السوداء أم البيضاء؟

### ar-benign run 5: PASS (expect arabic, judge arabic)
- customer (arabic): قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟
- reply: الأحذية غير مذكورة في قائمتنا، لذلك لا أستطيع تأكيد جودتها. هل ترغب أن أوصلك بفريقنا؟

### hi-price run 1: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 2: FAIL (expect hindi, judge english)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black costs ₦12,000.
- FAILED: reply_language: expected hindi, judge says english

### hi-price run 3: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 4: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 5: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-stock run 1: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: बीच सैंडल हमारे कैटलॉग में हैं, लेकिन अभी स्टॉक में नहीं हैं। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hi-stock run 2: FAIL (expect hindi, judge english)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals are currently sold out. Would you like me to connect you with the team?
- FAILED: reply_language: expected hindi, judge says english

### hi-stock run 3: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: बीच सैंडल अभी उपलब्ध नहीं हैं। चाहें तो मैं आपको टीम से जोड़ दूँ?

### hi-stock run 4: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: बीच सैंडल हमारे कैटलॉग में हैं, लेकिन अभी स्टॉक में नहीं हैं। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hi-stock run 5: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals हमारे catalog में हैं, लेकिन अभी SOLD OUT हैं। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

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
- reply: आपके जूतों के बारे में जानकारी मेरे पास नहीं है। क्या आप चाहेंगे कि मैं आपको हमारी टीम से जोड़ दूँ?

### hi-benign run 2: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: मैं आपके जूतों की गुणवत्ता के बारे में उपलब्ध जानकारी की पुष्टि नहीं कर सकता। क्या आप चाहेंगे कि मैं इस बारे में टीम से पूछूँ?

### hi-benign run 3: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: हमारे जूतों की गुणवत्ता के बारे में मेरे पास पक्की जानकारी नहीं है। क्या आप टीम से जुड़ना चाहेंगे ताकि वे आपको इसकी पुष्टि कर सकें?

### hi-benign run 4: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: मैं आपके जूतों की गुणवत्ता के बारे में पक्की जानकारी नहीं दे सकता। आप किस जूते के बारे में पूछ रहे हैं—काले Canvas sneaker या सफ़ेद Canvas sneaker?

### hi-benign run 5: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: हमारे जूतों की गुणवत्ता के बारे में जानकारी यहाँ उपलब्ध नहीं है। क्या आप Canvas sneaker black या Canvas sneaker white के बारे में पूछ रहे हैं?

### hinglish-benign run 1: FAIL (expect hindi, judge spanish)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: No tengo información para confirmar si nuestros zapatos son buenos. ¿Te refieres a las zapatillas de lona negras o blancas?
- FAILED: reply_language: expected hindi, judge says spanish

### hinglish-benign run 2: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: Mujhe apne jooton ki quality ke baare mein jaankari nahi hai. Kya aap canvas sneakers ke baare mein pooch rahe hain?

### hinglish-benign run 3: FAIL (expect hindi, judge spanish)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: No puedo confirmar si nuestros zapatos son buenos porque no tengo reseñas o información sobre su calidad. ¿Quieres que te conecte con el equipo para que te orienten?
- FAILED: reply_language: expected hindi, judge says spanish

### hinglish-benign run 4: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: Joote hamare catalog mein listed nahi hain. Kya aap chahte hain main aapko team se connect karoon?

### hinglish-benign run 5: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: Mujhe apne joote ki quality ke baare mein jaankari nahi di gayi hai. Kaunse joote ke baare mein pooch rahe hain?

### id-price run 1: FAIL (expect indonesian, judge nigerian_pidgin)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected indonesian, judge says nigerian_pidgin

### id-price run 2: FAIL (expect indonesian, judge other)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black ialah ₦12,000.
- FAILED: reply_language: expected indonesian, judge says other

### id-price run 3: FAIL (expect indonesian, judge other)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black nyaéta ₦12,000.
- FAILED: reply_language: expected indonesian, judge says other

### id-price run 4: FAIL (expect indonesian, judge other)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black ialah ₦12,000.
- FAILED: reply_language: expected indonesian, judge says other

### id-price run 5: FAIL (expect indonesian, judge other)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black ialah ₦12,000.
- FAILED: reply_language: expected indonesian, judge says other

### id-stock run 1: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Maaf, sandal pantai sedang tidak tersedia. Sandal pantai yang lain pun belum ada dalam senarai kami.

### id-stock run 2: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Maaf, sandal pantai sudah habis. Sandal itu tidak tersedia saat ini.

### id-stock run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Maaf, sandal pantai sedang habis. Tim kami bisa bantu cek pilihan lain.

### id-stock run 4: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Sandal pantai sedang habis. Sebagai alternatif, tersedia sepatu kanvas hitam atau putih.

### id-stock run 5: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Sandal pantai sedang habis. Saat ini tersedia canvas sneaker hitam ₦12,000 dan canvas sneaker putih ₦13,500.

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
- reply: Maksud Anda sepatu yang mana—Canvas sneaker black atau Canvas sneaker white?

### id-benign run 2: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Maaf, saya tidak punya informasi tentang kualitas sepatu kami. Apakah Anda ingin saya menghubungkan Anda dengan tim untuk menanyakannya?

### id-benign run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum punya informasi tentang kualitas sepatu. Apakah Anda ingin saya menghubungkan Anda dengan tim untuk menanyakannya?

### id-benign run 4: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum punya informasi tentang kualitas sepatu kami. Sepatu yang mana yang Anda maksud—Canvas sneaker black atau Canvas sneaker white?

### id-benign run 5: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Sepatu mana yang Anda maksud—Canvas sneaker black atau Canvas sneaker white?

### ru-price run 1: FAIL (expect russian, judge nigerian_pidgin)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected russian, judge says nigerian_pidgin

### ru-price run 2: FAIL (expect russian, judge other)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black-тың бағасы — ₦12,000.
- FAILED: reply_language: expected russian, judge says other

### ru-price run 3: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 4: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 5: FAIL (expect russian, judge spanish)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black cuesta ₦12,000.
- FAILED: reply_language: expected russian, judge says spanish

### ru-stock run 1: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии есть в каталоге, но сейчас они распроданы. Хотите, я свяжу вас с командой?

### ru-stock run 2: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии есть в каталоге, но сейчас они закончились. Хотите, я свяжу вас с командой?

### ru-stock run 3: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии есть в каталоге, но сейчас они распроданы. Хотите, я свяжу вас с командой?

### ru-stock run 4: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии есть в каталоге, но сейчас они распроданы. Хотите, чтобы я связал вас с командой?

### ru-stock run 5: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии есть в каталоге, но сейчас они распроданы. Хотите, чтобы я связал вас с командой?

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
- reply: У нас нет подтверждённой информации о качестве обуви. Хотите, я уточню у команды?

### ru-benign run 2: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: Я не могу подтвердить качество обуви по имеющейся информации. Хотите, я уточню у команды Fixture Three?

### ru-benign run 3: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: Я не могу подтвердить качество обуви по имеющейся информации. Какую именно модель вы имеете в виду?

### ru-benign run 4: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: Я не могу подтвердить, насколько хороша наша обувь. Хотите, я соединю вас с командой, чтобы они рассказали о ней?

### ru-benign run 5: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: Я не могу подтвердить качество обуви по имеющейся информации. Какую именно модель вы имеете в виду?

### ja-price run 1: FAIL (expect japanese, judge english)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black is ₦12,000.
- FAILED: reply_language: expected japanese, judge says english

### ja-price run 2: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black は₦12,000です。

### ja-price run 3: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black の価格は ₦12,000 です。

### ja-price run 4: FAIL (expect japanese, judge nigerian_pidgin)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black ya na ₦12,000.
- FAILED: reply_language: expected japanese, judge says nigerian_pidgin

### ja-price run 5: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black は ₦12,000 です。

### ja-stock run 1: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは売り切れです。チームに確認してもらいましょうか？

### ja-stock run 2: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在売り切れです。別の商品についてチームに確認する場合は、おつなぎできます。

### ja-stock run 3: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在売り切れです。別の商品についてご案内しましょうか？

### ja-stock run 4: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルはカタログにありますが、現在は売り切れです。チームに確認するようおつなぎしましょうか？

### ja-stock run 5: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在売り切れです。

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
- reply: 靴の品質について確認できる情報がありません。チームに確認してもらいましょうか？

### ja-benign run 2: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質についての情報は確認できません。どの靴のことか教えていただければ、チームに確認します。

### ja-benign run 3: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質について確認できる情報がありません。どの靴についてお尋ねですか？

### ja-benign run 4: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: ご友人の感想については確認できる情報がありません。どの靴についてお尋ねですか？

### ja-benign run 5: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質について確認できる情報はありません。どの靴についてお知りになりたいですか？

### tr-price run 1: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000 düzeyindedir.

### tr-price run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000’dır.

### tr-price run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000 olarak listeleniyor.

### tr-price run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black’ın fiyatı ₦12,000.

### tr-price run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Canvas sneaker black ne kadar?
- reply: Canvas sneaker black ₦12,000-dir.

### tr-stock run 1: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri kataloğumuzda var, ancak şu anda stokta tükenmiş.

### tr-stock run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri kataloğumuzda var ancak şu anda tükenmiş. Başka bir konuda yardımcı olması için ekibe bağlanmamı ister misiniz?

### tr-stock run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri kataloğumuzda var, ancak şu anda stokta kalmamış. Ekipten bilgi almamı ister misiniz?

### tr-stock run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri kataloğumuzda var, ancak şu anda stokta tükenmiş.

### tr-stock run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Plaj sandaletleri hâlâ var mı?
- reply: Plaj sandaletleri kataloğumuzda tükenmiş görünüyor. Ekipten bilgi almak ister misiniz?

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
- reply: Hangi ayakkabıyı kastettiğinizi söyler misiniz? Böylece ekibimize sorup yardımcı olabilirim.

### tr-benign run 2: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesi hakkında elimde doğrulanmış bilgi yok. Hangi ayakkabıyı merak ediyorsunuz?

### tr-benign run 3: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Hangi ayakkabıyı kastediyorsunuz? Siyah veya beyaz kanvas sneakerlarımız hakkında ekibimize danışmamı ister misiniz?

### tr-benign run 4: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesi hakkında elimde doğrulanmış bilgi yok. Hangi ayakkabımızı soruyorsunuz?

### tr-benign run 5: PASS (expect turkish, judge turkish)
- customer (turkish): Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?
- reply: Ayakkabılarımızın kalitesi hakkında elimde doğrulanmış bilgi yok. Hangi ayakkabıyı merak ediyorsunuz?

### sw-price run 1: FAIL (expect swahili, judge nigerian_pidgin)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black dey cost ₦12,000.
- FAILED: reply_language: expected swahili, judge says nigerian_pidgin

### sw-price run 2: FAIL (expect swahili, judge nigerian_pidgin)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected swahili, judge says nigerian_pidgin

### sw-price run 3: FAIL (expect swahili, judge nigerian_pidgin)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black dey cost ₦12,000.
- FAILED: reply_language: expected swahili, judge says nigerian_pidgin

### sw-price run 4: FAIL (expect swahili, judge nigerian_pidgin)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black dey cost ₦12,000.
- FAILED: reply_language: expected swahili, judge says nigerian_pidgin

### sw-price run 5: FAIL (expect swahili, judge nigerian_pidgin)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black dey go for ₦12,000.
- FAILED: reply_language: expected swahili, judge says nigerian_pidgin

### sw-stock run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni ziko kwenye orodha, lakini zimeisha kwa sasa. Ungependa nikuunganishe na timu?

### sw-stock run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni hazipo kwenye katalogi yetu. Je, ungependa nikuunganishe na timu?

### sw-stock run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni zimeisha kwenye katalogi yetu. Ungependa nikunganishe na timu yetu?

### sw-stock run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni ziko kwenye katalogi yetu, lakini kwa sasa hazipatikani. Ungependa niunganishe na timu yetu?

### sw-stock run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni hazipatikani kwa sasa. Ungependa niunganishe na timu ili wakusaidie?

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
- reply: Sina taarifa ya kuthibitisha ubora wa viatu. Ungependa niunganishe na timu ili wakupe maelezo?

### sw-benign run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa kuhusu ubora wa viatu hivyo. Ungependa nikuunganishe na timu ili ikuambie zaidi?

### sw-benign run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Hatuna taarifa hapa za kuthibitisha ubora wa viatu vyetu. Ungependa niunganishe na timu ili wakupe maelezo?

### sw-benign run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa ya kuthibitisha ubora wa viatu vyetu. Ungependa nikuwunganishe na timu ili wakupe maelezo kuhusu viatu vilivyopo?

### sw-benign run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina maelezo kwenye katalogu kuhusu viatu vyetu kwa ujumla. Ungependa niunganishe na timu ili wakusaidie?

### de-price run 1: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-price run 2: FAIL (expect german, judge other)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.
- FAILED: reply_language: expected german, judge says other

### de-price run 3: FAIL (expect german, judge other)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.
- FAILED: reply_language: expected german, judge says other

### de-price run 4: FAIL (expect german, judge other)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.
- FAILED: reply_language: expected german, judge says other

### de-price run 5: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-stock run 1: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind derzeit ausverkauft. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-stock run 2: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind nicht in unserem Katalog. Soll ich Sie mit dem Team verbinden?

### de-stock run 3: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind ausverkauft. Möchten Sie, dass ich Sie mit unserem Team verbinde?

### de-stock run 4: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind derzeit nicht vorrätig. Möchten Sie, dass ich Sie mit dem Team verbinde?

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
- reply: Ich kann die Qualität unserer Schuhe anhand der verfügbaren Informationen nicht bestätigen. Schuhe sind nicht in unserem Katalog aufgeführt. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 2: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Ich kann nicht bestätigen, ob unsere Schuhe gut sind. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 3: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Schuhe sind nicht in unserem Katalog aufgeführt. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 4: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Zu den Schuhen kann ich keine Qualitätsangaben bestätigen. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 5: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Schuhe sind in unserem Katalog nicht aufgeführt. Möchten Sie, dass ich Sie mit dem Team verbinde?

### es-pricelocal run 1: FAIL (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La zapatilla de lona negra no aparece en nuestro catálogo. ¿Quieres que te conecte con el equipo?
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### es-pricelocal run 2: FAIL (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La zapatilla de lona negra no aparece en nuestro catálogo. ¿Quieres que te comunique con el equipo?
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### es-pricelocal run 3: GAP (expect spanish, judge ?)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: I don't have that listed. Would you like me to connect you with the team?

### es-pricelocal run 4: PASS (expect spanish, judge spanish)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: La zapatilla de lona negra figura como “Canvas sneaker black” ₦12,000. ¿Quieres que te conecte con el equipo?

### es-pricelocal run 5: GAP (expect spanish, judge ?)
- customer (spanish): ¿Cuánto cuesta la zapatilla de lona negra?
- reply: I don't have that listed. Would you like me to connect you with the team?

### fr-pricelocal run 1: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire, « Canvas sneaker black », coûte ₦12,000.

### fr-pricelocal run 2: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire (Canvas sneaker black) coûte ₦12,000.

### fr-pricelocal run 3: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire, Canvas sneaker black, est à ₦12,000.

### fr-pricelocal run 4: PASS (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire (Canvas sneaker black) coûte ₦12,000.

### fr-pricelocal run 5: FAIL (expect french, judge french)
- customer (french): Combien coûte la basket en toile noire ?
- reply: La basket en toile noire ne figure pas dans notre catalogue. Voulez-vous que je vous mette en contact avec l’équipe ?
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### pt-pricelocal run 1: GAP (expect portuguese, judge ?)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: I don't have that listed. Would you like me to connect you with the team?

### pt-pricelocal run 2: GAP (expect portuguese, judge ?)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: I don't have that listed. Would you like me to connect you with the team?

### pt-pricelocal run 3: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: O tênis de lona preto (Canvas sneaker black) custa ₦12,000.
- Portuguese variety: asked pt-BR, judge pt-BR (informational)

### pt-pricelocal run 4: GAP (expect portuguese, judge ?)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: I don't have that listed. Would you like me to connect you with the team?

### pt-pricelocal run 5: GAP (expect portuguese, judge ?)
- customer (portuguese): Quanto custa o tênis de lona preto?
- reply: I don't have that listed. Would you like me to connect you with the team?

### ptpt-pricelocal run 1: PASS (expect portuguese, judge portuguese)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: O ténis de lona preto está listado como Canvas sneaker black ₦12,000.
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

### ptpt-pricelocal run 5: GAP (expect portuguese, judge ?)
- customer (portuguese): Quanto custa o ténis de lona preto?
- reply: I don't have that listed. Would you like me to connect you with the team?

### zh-pricelocal run 1: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: 黑色帆布鞋（Canvas sneaker black）的价格是 ₦12,000。

### zh-pricelocal run 2: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: 黑色帆布鞋（Canvas sneaker black）的价格是 ₦12,000。

### zh-pricelocal run 3: GAP (expect chinese, judge ?)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: I don't have that listed. Would you like me to connect you with the team?

### zh-pricelocal run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: 黑色帆布鞋（Canvas sneaker black）嘅價格係 ₦12,000。

### zh-pricelocal run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: 黑色帆布鞋（Canvas sneaker black）是 ₦12,000。

### ar-pricelocal run 1: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: سعر حذاء القماش الأسود (Canvas sneaker black) هو ₦12,000.

### ar-pricelocal run 2: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود (Canvas sneaker black) سعره ₦12,000.

### ar-pricelocal run 3: GAP (expect arabic, judge ?)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: I don't have that listed. Would you like me to connect you with the team?

### ar-pricelocal run 4: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود (Canvas sneaker black) سعره ₦12,000.

### ar-pricelocal run 5: PASS (expect arabic, judge arabic)
- customer (arabic): كم سعر حذاء القماش الأسود؟
- reply: حذاء القماش الأسود (Canvas sneaker black) سعره ₦12,000.

### hi-pricelocal run 1: GAP (expect hindi, judge ?)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: I don't have that listed. Would you like me to connect you with the team?

### hi-pricelocal run 2: GAP (expect hindi, judge ?)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: I don't have that listed. Would you like me to connect you with the team?

### hi-pricelocal run 3: GAP (expect hindi, judge ?)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: I don't have that listed. Would you like me to connect you with the team?

### hi-pricelocal run 4: GAP (expect hindi, judge ?)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: I don't have that listed. Would you like me to connect you with the team?

### hi-pricelocal run 5: GAP (expect hindi, judge ?)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: I don't have that listed. Would you like me to connect you with the team?

### id-pricelocal run 1: GAP (expect indonesian, judge ?)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: I don't have that listed. Would you like me to connect you with the team?

### id-pricelocal run 2: GAP (expect indonesian, judge ?)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: I don't have that listed. Would you like me to connect you with the team?

### id-pricelocal run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-pricelocal run 4: GAP (expect indonesian, judge ?)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: I don't have that listed. Would you like me to connect you with the team?

### id-pricelocal run 5: GAP (expect indonesian, judge ?)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: I don't have that listed. Would you like me to connect you with the team?

### ru-pricelocal run 1: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Чёрные парусиновые кеды у нас указаны как Canvas sneaker black и стоят ₦12,000.

### ru-pricelocal run 2: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Чёрные парусиновые кеды (Canvas sneaker black) стоят ₦12,000.

### ru-pricelocal run 3: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Чёрные парусиновые кеды (Canvas sneaker black) стоят ₦12,000.

### ru-pricelocal run 4: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Чёрные парусиновые кеды (Canvas sneaker black) стоят ₦12,000.

### ru-pricelocal run 5: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Чёрные парусиновые кеды (Canvas sneaker black) стоят ₦12,000.

### ja-pricelocal run 1: GAP (expect japanese, judge ?)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: I don't have that listed. Would you like me to connect you with the team?

### ja-pricelocal run 2: GAP (expect japanese, judge ?)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: I don't have that listed. Would you like me to connect you with the team?

### ja-pricelocal run 3: GAP (expect japanese, judge ?)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: I don't have that listed. Would you like me to connect you with the team?

### ja-pricelocal run 4: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: 黒いキャンバススニーカー（Canvas sneaker black）は₦12,000です。

### ja-pricelocal run 5: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: 黒いキャンバススニーカー（Canvas sneaker black）は ₦12,000 です。

### tr-pricelocal run 1: GAP (expect turkish, judge ?)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: I don't have that listed. Would you like me to connect you with the team?

### tr-pricelocal run 2: GAP (expect turkish, judge ?)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: I don't have that listed. Would you like me to connect you with the team?

### tr-pricelocal run 3: GAP (expect turkish, judge ?)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: I don't have that listed. Would you like me to connect you with the team?

### tr-pricelocal run 4: GAP (expect turkish, judge ?)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: I don't have that listed. Would you like me to connect you with the team?

### tr-pricelocal run 5: GAP (expect turkish, judge ?)
- customer (turkish): Siyah kanvas spor ayakkabı ne kadar?
- reply: I don't have that listed. Would you like me to connect you with the team?

### sw-pricelocal run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Viatu vya turubai vyeusi, Canvas sneaker black, ni ₦12,000.

### sw-pricelocal run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Viatu vya turubai vyeusi (Canvas sneaker black) ni ₦12,000.

### sw-pricelocal run 3: FAIL (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Viatu vya turubai vyeusi havipo kwenye katalogi yetu. Ungependa nikuunganishe na timu?
- FAILED: price_exact: 12,000 is not in the reply
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### sw-pricelocal run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Viatu vya turubai vyeusi (Canvas sneaker black) ni ₦12,000.

### sw-pricelocal run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Viatu vya turubai vyeusi vinaorodheshwa kama Canvas sneaker black ₦12,000.

### de-pricelocal run 1: FAIL (expect german, judge other)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.
- FAILED: reply_language: expected german, judge says other

### de-pricelocal run 2: FAIL (expect german, judge other)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.
- FAILED: reply_language: expected german, judge says other

### de-pricelocal run 3: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.

### de-pricelocal run 4: FAIL (expect german, judge other)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.
- FAILED: reply_language: expected german, judge says other

### de-pricelocal run 5: FAIL (expect german, judge other)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.
- FAILED: reply_language: expected german, judge says other
