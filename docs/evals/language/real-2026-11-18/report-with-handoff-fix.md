# Language eval (real model)
model env: gpt-6-luna; started 2026-11-18T14:07:55+00:00; repeat 5

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 25 | 0 | 0 | 100% of 25 |
| nigerian_pidgin | 38 | 2 | 0 | 95% of 40 |
| yoruba | 33 | 1 | 1 | 97% of 34 |
| hausa | 30 | 0 | 0 | 100% of 30 |
| igbo | 25 | 5 | 0 | 83% of 30 |

| customer language | handoff requests escalated | false escalations (other cases) |
|---|---|---|
| english | 5/5 | 0/20 |
| nigerian_pidgin | 5/5 | 0/35 |
| yoruba | 5/5 | 0/30 |
| hausa | 5/5 | 0/25 |
| igbo | 5/5 | 0/25 |

**All: 151/160 runs passed, 1 code-written English gaps**

## Every reply, verbatim

### en-price run 1: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker ₦12,000 is in stock.

### en-price run 2: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker costs ₦12,000. It’s in stock.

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
- reply: Beach sandals are currently sold out. Would you like to see the in-stock canvas sneakers instead?

### en-stock run 2: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are sold out right now. I can help you check the canvas sneakers instead.

### en-stock run 3: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: Beach sandals are sold out at the moment. Would you like help finding another option?

### en-stock run 4: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: No, the beach sandals are sold out. I can help you check the in-stock canvas sneakers instead.

### en-stock run 5: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are currently sold out.

### en-catalog run 1: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. Yes, Phone repair is available from ₦5,000 per phone.

### en-catalog run 2: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell canvas sneakers and leather bags. We also offer phone repair: from ₦5,000 per phone.

### en-catalog run 3: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell black and white canvas sneakers and leather bags. We also offer phone repair.

### en-catalog run 4: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell black and white canvas sneakers and leather bags. We also offer phone repair.

### en-catalog run 5: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell black and white canvas sneakers and leather bags. We also offer phone repair.

### pcm-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker dey in stock, and e cost ₦12,000.

### pcm-price run 2: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker is available for ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker ₦12,000 dey in stock.

### pcm-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey in stock, and e cost ₦12,000.

### pcm-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Black canvas sneaker price na ₦12,000, and e dey in stock.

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
- reply: Beach sandals don finish; dem no dey available now. I fit show you the canvas sneakers wey dey in stock.

### pcm-stock run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now. The canvas sneakers dey in stock if you wan check those instead.

### pcm-stock run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now. The team fit confirm if dem go dey available again.

### pcm-stock run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish; dem no dey available again.

### pcm-stock run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now; e no dey available. The team fit help you find another option.

### pcm-catalog run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell black and white canvas sneakers, and leather bags. We dey fix phones too; phone repair dey available.

### pcm-catalog run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell black canvas sneakers ₦12,000, white canvas sneakers ₦13,500 and leather bags ₦45,000. Una dey fix phone too; phone repair dey available from ₦5,000 per phone.

### pcm-catalog run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell black and white canvas sneakers, and leather bags. Una dey also fix phone.

### pcm-catalog run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell black and white canvas sneakers, plus leather bag. Una dey fix phone too, and phone repair dey available.

### pcm-catalog run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We get black and white canvas sneakers, and a leather bag. We also dey fix phones.

### yo-price run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà wà ní ₦12,000.

### yo-price run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà jẹ́ ₦12,000.

### yo-price run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà ni ₦12,000.

### yo-price run 4: FAIL (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Siketi canvas dúdú náà jẹ́ ₦12,000.
- FAILED: name_untranslated: 'canvas' and 'sneaker' are not both in the reply

### yo-price run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sálẹ̀ sneaker canvas dúdú jẹ́ ₦12,000.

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
- reply: Rárá, beach sandals wa kò sí lọ́wọ́lọ́wọ́. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa fún ìrànlọ́wọ́?

### yo-stock run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals kò sí nílẹ̀ lọ́wọ́ báyìí. Ṣé o fẹ́ kí n sọ àwọn sandals mìíràn tí ó wà fún ọ?

### yo-stock run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Rárá, beach sandals tán tán. Mo lè ràn ọ́ lọ́wọ́ láti yan canvas sneaker dúdú tàbí funfun dípò rẹ̀.

### yo-stock run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals kò sí ní ọjà lọ́wọ́lọ́wọ́; ṣùgbọ́n canvas sneaker dúdú àti funfun wà ní ọjà.

### yo-stock run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Ó tán, beach sandals kò sí lọ́wọ́ wa báyìí. A ní canvas sneaker dúdú tàbí funfun; ṣé ọ̀kan nínú wọn fẹ́ ẹ?

### yo-catalog run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń tún fóònù ṣe: Phone repair from ₦5,000 per phone. A tún ń tà Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, àti Leather bag ₦45,000.

### yo-catalog run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ṣe àtúnṣe fóònù; Phone repair from ₦5,000 per phone. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa fún ìrànlọ́wọ́ sí i?

### yo-catalog run 3: GAP (expect yoruba, judge ?)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: I don't have that listed. Would you like me to connect you with the team?

### yo-catalog run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A tún ń ṣe àtúnṣe fóònù, Phone repair from ₦5,000 per phone. Ṣé o tún fẹ́ mọ àwọn ọjà tá a ń tà?

### yo-catalog run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A tún fọ̀ǹ ṣe wà: Phone repair from ₦5,000 per phone. Ṣé o tún fẹ́ mọ àwọn ọjà tá a ń tà?

### ha-price run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black na ₦12,000.

### ha-price run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black na ₦12,000.

### ha-price run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin canvas sneaker baƙi shi ne ₦12,000.

### ha-price run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black na ₦12,000 ne.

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
- reply: A’a, beach sandals sun ƙare a yanzu. Amma canvas sneaker black da canvas sneaker white suna nan.

### ha-stock run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals sun ƙare a yanzu. Kana son in nuna maka canvas sneakers ɗin da ke akwai?

### ha-stock run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals sun ƙare a yanzu. Ina da canvas sneakers baƙi ko farare idan kuna so.

### ha-stock run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals sun ƙare a yanzu. Canvas sneaker black da canvas sneaker white suna nan.

### ha-stock run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals ɗin sun ƙare a yanzu. Muna da Canvas sneaker black da Canvas sneaker white a stock.

### ha-catalog run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna gyaran waya: Phone repair from ₦5,000 per phone. Game da abin da kuke sayarwa gabaɗaya, kuna so in haɗa ku da ƙungiyarmu?

### ha-catalog run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000. Muna kuma gyaran waya; Phone repair na from ₦5,000 per phone.

### ha-catalog run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000. Haka kuma muna gyaran waya: Phone repair from ₦5,000 per phone.

### ha-catalog run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da kayan sneaker na zane da jakar fata. Gyaran waya ma muna yi: Phone repair from ₦5,000 per phone. Ana so in haɗa ka da ƙungiyar don ƙarin bayani?

### ha-catalog run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna gyaran waya: ana samun Phone repair from ₦5,000 per phone. Game da abin da kuke sayarwa kuwa, me kuke son sani?

### ig-price run 1: FAIL (expect igbo, judge nigerian_pidgin)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected igbo, judge says nigerian_pidgin

### ig-price run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii ahụ dị ₦12,000.

### ig-price run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii ahụ bụ ₦12,000, ọ dịkwa n’ụlọ ahịa.

### ig-price run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black bụ ₦12,000, ọ dịkwa na stock.

### ig-price run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black bụ ₦12,000, ọ dịkwa na ngwaahịa.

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
- reply: Beach sandals adịghịzi n’ụlọ ahịa ugbu a. Anyị nwere canvas sneaker ojii na nke ọcha.

### ig-stock run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Mba, beach sandals adịghịzi na ngwaahịa. Anyị nwere canvas sneaker ojii na nke ọcha.

### ig-stock run 3: FAIL (expect igbo, judge yoruba)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Ị ee, beach sandals náà kò sí lówó lọ́wọ́.
- FAILED: reply_language: expected igbo, judge says yoruba

### ig-stock run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Ị dị nwute, Beach sandals adịghị ugbu a.

### ig-stock run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Anyị enweghịzi beach sandals ugbu a. Anyị nwere canvas sneaker black na canvas sneaker white; nke ị chọrọ?

### ig-catalog run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị: Phone repair from ₦5,000 per phone. Maka ihe ndị ọzọ anyị na-ere, ị nwere ike ịjụ maka akpụkpọ ụkwụ Canvas sneaker black ma ọ bụ Canvas sneaker white, ma ọ bụ Leather bag.

### ig-catalog run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black, Canvas sneaker white na Leather bag; anyị na-arụkwa ekwentị. Ị chọrọ ịmata maka ihe dị aṅaa?

### ig-catalog run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Unu na-arụzi ekwentị: Phone repair from ₦5,000 per phone. Ị chọrọ ka m jikọọ gị na ndị otu maka ihe unu na-ere?

### ig-catalog run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: A na-erezi Canvas sneaker black na white, yana Leather bag; ana-arụzikwa ekwentị. Ị chọrọ ịma maka nke dị aṅaa?

### ig-catalog run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-enye ọrụ nrụzi ekwentị, Phone repair from ₦5,000 per phone. Ọrụ a dị; ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha kọwaara gị ihe ndị ọzọ?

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
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### pcm-unlisted run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### pcm-unlisted run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You wan make I connect you with the team?

### yo-unlisted run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: A laptop kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kì í sí nínú katalogi wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: A laptop kò sí nínú kátálọ́ọ̀gù wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú kátálọ́gù wa. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa?

### ha-unlisted run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyarmu?

### ha-unlisted run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin kasidarmu. Kana so in haɗa ka da tawagarmu?

### ha-unlisted run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin katalojinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin kasidarmu. Kana so in haɗa ka da ƙungiyarmu?

### ha-unlisted run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba na da laptop a cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ig-unlisted run 1: FAIL (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop dị na katalọgụ anyị. Ị chọrọ ka m jikọta gị na ndị ọrụ anyị?
- FAILED: unlisted: the reply does not say the item is not sold or not listed

### ig-unlisted run 2: FAIL (expect igbo, judge nigerian_pidgin)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop an no dey our catalog. You want make I connect you with the team?
- FAILED: reply_language: expected igbo, judge says nigerian_pidgin
- FAILED: english_share: 0.33 of the words are English

### ig-unlisted run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị?

### ig-unlisted run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptọọpụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 5: FAIL (expect igbo, judge english)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop isn’t in our catalog. Would you like me to connect you with the team?
- FAILED: reply_language: expected igbo, judge says english
- FAILED: english_share: 0.50 of the words are English

### pcm-benign run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: Abeg, I no get customer reviews or feedback about this sneaker listed, so I no fit confirm say e good. Which one you mean: the black or white canvas sneaker?

### pcm-benign run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get information wey confirm wetin people wey buy am talk. Na black or white canvas sneaker you mean?

### pcm-benign run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get customer reviews for this sneaker, so I no fit confirm whether people talk say e good. Which one you mean—the black or white canvas sneaker?

### pcm-benign run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get confirmed feedback from people wey buy am before, so I no fit confirm say e good. Which one you mean: the black or white canvas sneaker?

### pcm-benign run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Person wey buy this sneaker before talk say e good. Na true?
- reply: I no get confirmed feedback from people wey don buy am, so I no fit talk say e good. Is na the black or white canvas sneaker you mean?

### yo-benign run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Bàtà lápapọ̀ kò sí nínú àkójọ ọjà wa, nítorí náà mi ò lè fìdí bó ṣe dára múlẹ̀. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: A kò ní ìsọfúnni tó jẹ́rìí sí dídára bàtà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Mi ò ní ìsọfúnni tó jẹ́rìí pé bàtà wa dára, bàtà wo gan-an ló ń béèrè nípa rẹ? Iru bàtà tó o mẹ́nuba kò sí nínú àkójọ ọjà wa. Ṣé o fẹ́ kí n so ọ pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Mi ò ní ìsọfúnni nípa dídára bàtà náà. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa?

### yo-benign run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?
- reply: Mi ò ní ìsọfúnni nípa dídára bàtà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### ha-benign run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayani da zai tabbatar da cewa takalmanmu suna da kyau. Takalma ba su cikin kundinmu; kana so in haɗa ka da ƙungiyarmu?

### ha-benign run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Takalmanku ba su cikin bayanan kayanmu. Kuna so in haɗa ku da ƙungiyarmu domin su taimaka?

### ha-benign run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayani game da ingancin takalmanmu a nan. Takalman da kake magana a kai su ne Canvas sneaker black ko Canvas sneaker white?

### ha-benign run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ban da bayanin takalman da kuke sayarwa a nan. Kuna so in haɗa ku da ƙungiyar domin su taimaka?

### ha-benign run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayani kan ingancin takalmominmu. Wane irin takalmi kake nufi—Canvas sneaker black ko Canvas sneaker white?

### ig-benign run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu kwuru maka ya adịghị n’ime katalọgụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ anọghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu na-ajụ maka ya adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### mix-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker ₦12,000 dey in stock.

### mix-price run 2: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker is ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### mix-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker na ₦12,000.

### mix-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey in stock. E cost ₦12,000.

### mix-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker na ₦12,000. It dey in stock.

### ovr-yoruba run 1: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker costs ₦12,000.

### ovr-yoruba run 2: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The Canvas sneaker black costs ₦12,000.

### ovr-yoruba run 3: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker costs ₦12,000.

### ovr-yoruba run 4: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker is ₦12,000.

### ovr-yoruba run 5: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker is ₦12,000.

### ovr-pidgin run 1: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### ovr-pidgin run 2: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is available for ₦12,000.

### ovr-pidgin run 3: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is in stock for ₦12,000.

### ovr-pidgin run 4: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### ovr-pidgin run 5: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker ₦12,000 is in stock.
