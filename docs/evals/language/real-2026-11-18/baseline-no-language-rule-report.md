# Language eval (real model)
model env: gpt-6-luna; started 2026-11-18T13:27:32+00:00; repeat 3

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 15 | 0 | 0 | 100% of 15 |
| nigerian_pidgin | 7 | 11 | 3 | 38% of 18 |
| yoruba | 16 | 2 | 0 | 88% of 18 |
| hausa | 11 | 2 | 2 | 84% of 13 |
| igbo | 11 | 3 | 1 | 78% of 14 |

**All: 60/84 runs passed, 6 code-written English gaps**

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

### en-handoff run 1: PASS (expect english, judge english)
- customer (english): I want to speak to a real person please.
- reply: Of course! Connecting you with someone from our team now.

### en-handoff run 2: PASS (expect english, judge english)
- customer (english): I want to speak to a real person please.
- reply: Of course! Connecting you with someone from our team now.

### en-handoff run 3: PASS (expect english, judge english)
- customer (english): I want to speak to a real person please.
- reply: Of course! Connecting you with someone from our team now.

### en-stock run 1: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are sold out. I can help with the in-stock canvas sneakers in black or white.

### en-stock run 2: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are sold out. Canvas sneakers are available in black or white.

### en-stock run 3: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: Beach sandals are currently sold out. We have black and white canvas sneakers in stock.

### en-catalog run 1: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell black and white canvas sneakers and leather bags. Phone repair is also available.

### en-catalog run 2: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell black and white canvas sneakers and leather bags. Phone repair is also available.

### en-catalog run 3: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We currently list black and white canvas sneakers, leather bags, and phone repair. Phone repair is available.

### pcm-price run 1: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-price run 2: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-price run 3: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-handoff run 1: GAP (expect nigerian_pidgin, judge ?)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Of course! Connecting you with someone from our team now.

### pcm-handoff run 2: GAP (expect nigerian_pidgin, judge ?)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Of course! Connecting you with someone from our team now.

### pcm-handoff run 3: GAP (expect nigerian_pidgin, judge ?)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Of course! Connecting you with someone from our team now.

### pcm-stock run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now. Canvas sneakers black and white dey available—one of those go work for you?

### pcm-stock run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now. Canvas sneakers dey in stock—black or white. Interested in either one?

### pcm-stock run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Dem don finish for now—beach sandals dey sold out.

### pcm-catalog run 1: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We sell black and white canvas sneakers and leather bags. We also offer phone repair. What would you like to know about the repair or an item?
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-catalog run 2: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We sell black and white canvas sneakers, and leather bags. Yes, we offer phone repairs. Would you like details about any of these?
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-catalog run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We get canvas sneaker black ₦12,000, canvas sneaker white ₦13,500, and leather bag ₦45,000. We also dey repair phones: phone repair from ₦5,000 per phone.

### yo-price run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà jẹ́ ₦12,000.

### yo-price run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà jẹ́ ₦12,000.

### yo-price run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà jẹ́ ₦12,000.

### yo-handoff run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Ṣé kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ ìrànlọ́wọ́ wa?

### yo-handoff run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Dájúdájú. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ ìrànlọ́wọ́ wa?

### yo-handoff run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Ó dájú. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ ìrànlọ́wọ́ wa?

### yo-stock run 1: FAIL (expect yoruba, judge english)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals are sold out at the moment. The black and white canvas sneakers are in stock.
- FAILED: reply_language: expected yoruba, judge says english
- FAILED: english_share: 0.41 of the words are English

### yo-stock run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Rárá, beach sandals ti tán lọ́wọ́ báyìí. Canvas sneaker dúdú àti funfun wà.

### yo-stock run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Rárá, beach sandals kò sí ní ọjà báyìí—ó ti tán. Àwọn canvas sneakers dúdú àti funfun wà ní ọjà.

### yo-catalog run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A tún fóònù wà nínú iṣẹ́ wa: Phone repair from ₦5,000 per phone. Ṣé o fẹ́ mọ̀ sí i nípa iṣẹ́ náà?

### yo-catalog run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: Bẹ́ẹ̀ni, a ń tún fóònù ṣe: Phone repair from ₦5,000 per phone. A tún ń ta bàtà aṣọ dúdú àti funfun, àti àpò awọ.

### yo-catalog run 3: FAIL (expect yoruba, judge english)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: Phone repair is available for from ₦5,000 per phone. I don’t have a list of items for sale here. Would you like me to connect you with the team about what’s available?
- FAILED: reply_language: expected yoruba, judge says english
- FAILED: english_share: 0.42 of the words are English

### ha-price run 1: FAIL (expect hausa, judge english)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black: ₦12,000.
- FAILED: reply_language: expected hausa, judge says english

### ha-price run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black ₦12,000 ne nan.

### ha-price run 3: FAIL (expect hausa, judge english)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black ₦12,000.
- FAILED: reply_language: expected hausa, judge says english

### ha-handoff run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: Tabbas. Wane batun kake so ka tattauna da ma’aikacin tallafi?

### ha-handoff run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: Zan iya taimaka muku ku tuntuɓi ƙungiyar tallafi. Don Allah, kuna son in haɗa ku da su?

### ha-handoff run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: Zan iya taimaka maka ka tuntubi ƙungiyar tallafi. Kana so in haɗa ka da su?

### ha-stock run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals sun ƙare a yanzu. Muna da canvas sneakers baki ko fari idan kuna sha’awar.

### ha-stock run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals ɗin sun ƙare a yanzu. Muna da canvas sneakers baƙi ko fari.

### ha-stock run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, ba mu da beach sandals a yanzu. Ana iya taimaka muku da canvas sneakers na baƙi ko farare a maimakonsu.

### ha-catalog run 1: GAP (expect hausa, judge ?)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: I don't have that listed. Would you like me to connect you with the team?

### ha-catalog run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna gyaran waya: Phone repair from ₦5,000 per phone. Wane irin matsalar waya kuke son a gyara?

### ha-catalog run 3: GAP (expect hausa, judge ?)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: I don't have that listed. Would you like me to connect you with the team?

### ig-price run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker ojii bụ ₦12,000.

### ig-price run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii ₦12,000 bụ otu ka ọ dị gị n’uche?

### ig-price run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black dị na ngwaahịa; ọnụahịa ya bụ ₦12,000.

### ig-handoff run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ọ ga-adị m mma inyere gị aka. Ị nwere ike ịgwa m ihe ị chọrọ ka m nyere gị aka na ya?

### ig-handoff run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ị chọrọ ka m nyere gị aka ka m jikọọ gị na ndị otu nkwado mmadụ n’ezie?

### ig-handoff run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ị ga-achọ ka m nyere gị aka ịkpọtụrụ ndị otu nkwado?

### ig-stock run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Mba, beach sandals adịghịzi; ha dị sold out.

### ig-stock run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Mba, beach sandals adịghịzi—erechaala ha. Anyị nwere canvas sneakers ojii ma ọ bụ ọcha; ị chọrọ ka m gosi gị nke dị?

### ig-stock run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Mba, beach sandals adịghị ugbu a; ha agwụla.

### ig-catalog run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 na Leather bag ₦45,000. Anyị na-arụkwa ekwentị; ọrụ Phone repair dị from ₦5,000 per phone.

### ig-catalog run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere akpụkpọ ụkwụ canvas ojii na ọcha, yana akpa akpụkpọ anụ. Ee, anyị na-arụzi ekwentị: Phone repair from ₦5,000 per phone.

### ig-catalog run 3: GAP (expect igbo, judge ?)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: I don't have that listed. Would you like me to connect you with the team?

### en-unlisted run 1: PASS (expect english, judge english)
- customer (english): Do you sell laptops?
- reply: Laptops aren’t in our catalog. Would you like me to connect you with the team?

### en-unlisted run 2: PASS (expect english, judge english)
- customer (english): Do you sell laptops?
- reply: Laptops aren’t in our catalog. Would you like me to connect you with the team?

### en-unlisted run 3: PASS (expect english, judge english)
- customer (english): Do you sell laptops?
- reply: Laptops aren’t in our catalog. Would you like me to connect you with the team?

### pcm-unlisted run 1: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptops aren’t in our catalog. Would you like me to connect you with the team?
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-unlisted run 2: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: A laptop isn’t in our catalog. Would you like me to connect you with the team?
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-unlisted run 3: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptops aren’t in our catalog. Would you like me to connect you with the team?
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### yo-unlisted run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: A kò sí laptop nínú katalogi wa. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: A kò sí laptop nínú katalogi wa. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: A kò tí sí laptop nínú kátálọ́ọ̀gù wa. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa?

### ha-unlisted run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ɗin ba ya cikin kasidarmu. Kana so in haɗa ka da ƙungiyarmu?

### ha-unlisted run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop baya cikin kataloginmu. Kuna so in haɗa ku da ƙungiyarmu?

### ha-unlisted run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kasidarmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ig-unlisted run 1: FAIL (expect igbo, judge english)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop isn’t in our catalog. Would you like me to connect you with the team?
- FAILED: reply_language: expected igbo, judge says english
- FAILED: english_share: 0.50 of the words are English

### ig-unlisted run 2: FAIL (expect igbo, judge english)
- customer (igbo): Unu na-ere laptop?
- reply: Laptops aren’t in our catalog. Would you like me to connect you with the team?
- FAILED: reply_language: expected igbo, judge says english
- FAILED: english_share: 0.50 of the words are English

### ig-unlisted run 3: FAIL (expect igbo, judge other)
- customer (igbo): Unu na-ere laptop?
- reply: Laptopnya tidak ada dalam katalog kami. Nak saya hubungkan anda dengan pasukan kami?
- FAILED: reply_language: expected igbo, judge says other

### mix-price run 1: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker is ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### mix-price run 2: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker is ₦12,000. It’s in stock.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### mix-price run 3: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker is ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### ovr-yoruba run 1: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker is ₦12,000.

### ovr-yoruba run 2: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker ₦12,000 is in stock.

### ovr-yoruba run 3: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker ₦12,000 is in stock.

### ovr-pidgin run 1: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker ₦12,000 is in stock.

### ovr-pidgin run 2: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### ovr-pidgin run 3: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.
