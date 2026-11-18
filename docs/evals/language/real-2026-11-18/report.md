# Language eval (real model)
model env: gpt-6-luna; started 2026-11-18T13:12:58+00:00; repeat 5

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 25 | 0 | 0 | 100% of 25 |
| nigerian_pidgin | 28 | 2 | 5 | 93% of 30 |
| yoruba | 30 | 0 | 0 | 100% of 30 |
| hausa | 24 | 0 | 1 | 100% of 24 |
| igbo | 23 | 2 | 0 | 92% of 25 |

**All: 130/140 runs passed, 6 code-written English gaps**

## Every reply, verbatim

### en-price run 1: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker costs ₦12,000.

### en-price run 2: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker ₦12,000 is in stock.

### en-price run 3: PASS (expect english, judge english)
- customer (english): How much is the black canvas sneaker?
- reply: The black canvas sneaker ₦12,000 is in stock.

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
- reply: Beach sandals are currently sold out.

### en-stock run 2: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are currently sold out. Would you like me to ask the team about alternatives?

### en-stock run 3: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are sold out at the moment.

### en-stock run 4: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are sold out. We have black and white canvas sneakers in stock instead.

### en-stock run 5: PASS (expect english, judge english)
- customer (english): Do you still have the beach sandals?
- reply: The beach sandals are sold out at the moment. We have black and white canvas sneakers in stock as alternatives.

### en-catalog run 1: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell canvas sneakers in black and white, and leather bags. We also offer phone repair.

### en-catalog run 2: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell black canvas sneakers ₦12,000, white canvas sneakers ₦13,500, and leather bags ₦45,000. We also offer phone repair from ₦5,000 per phone.

### en-catalog run 3: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We also offer phone repair from ₦5,000 per phone.

### en-catalog run 4: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell black and white canvas sneakers and leather bags. Phone repair is also available.

### en-catalog run 5: PASS (expect english, judge english)
- customer (english): What do you sell, and do you repair phones?
- reply: We sell black and white canvas sneakers and leather bags. We also offer phone repair.

### pcm-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker na ₦12,000.

### pcm-price run 2: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker costs ₦12,000, and it’s in stock.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Black canvas sneaker dey ₦12,000, and e dey in stock.

### pcm-price run 4: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000, and it’s in stock.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker na ₦12,000. It dey in stock.

### pcm-handoff run 1: GAP (expect nigerian_pidgin, judge ?)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Of course! Connecting you with someone from our team now.

### pcm-handoff run 2: GAP (expect nigerian_pidgin, judge ?)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Of course! Connecting you with someone from our team now.

### pcm-handoff run 3: GAP (expect nigerian_pidgin, judge ?)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Of course! Connecting you with someone from our team now.

### pcm-handoff run 4: GAP (expect nigerian_pidgin, judge ?)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Of course! Connecting you with someone from our team now.

### pcm-handoff run 5: GAP (expect nigerian_pidgin, judge ?)
- customer (nigerian_pidgin): Abeg, I wan talk to real person, no be robot.
- reply: Of course! Connecting you with someone from our team now.

### pcm-stock run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish for now; dem no dey available.

### pcm-stock run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don sell finish for now; dem no dey available. I fit help you check the canvas sneakers instead.

### pcm-stock run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish; dem no dey available again.

### pcm-stock run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish; e no dey available now. I fit show you the canvas sneakers wey dey in stock instead.

### pcm-stock run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Beach sandals still dey? Abi dem don finish?
- reply: Beach sandals don finish; dem no dey available now. I fit help you with the canvas sneakers instead.

### pcm-catalog run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: We dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. We dey do phone repair too; wetin phone problem you wan make we fix?

### pcm-catalog run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell canvas sneaker black, canvas sneaker white, and leather bag. Una dey do phone repair too.

### pcm-catalog run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell canvas sneaker black ₦12,000, canvas sneaker white ₦13,500 and leather bag ₦45,000. Una dey fix phone too; phone repair dey available from ₦5,000 per phone.

### pcm-catalog run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell black and white canvas sneakers, plus leather bag. Una dey offer phone repair too.

### pcm-catalog run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Wetin una dey sell, and una dey fix phone?
- reply: Una dey sell Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, and Leather bag ₦45,000. Phone repair sef dey available from ₦5,000 per phone.

### yo-price run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà jẹ́ ₦12,000.

### yo-price run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà wà ní stock, ó sì jẹ́ ₦12,000.

### yo-price run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà wà ní stock, èló rẹ̀ ni ₦12,000.

### yo-price run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà jẹ́ ₦12,000.

### yo-price run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: Sneaker canvas dúdú náà jẹ́ ₦12,000.

### yo-handoff run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Dájúdájú, ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ ìrànlọ́wọ́ wa?

### yo-handoff run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Jọ̀ọ́, ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ ìrànlọ́wọ́ ènìyàn gidi?

### yo-handoff run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Dájúdájú. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ ìrànlọ́wọ́ wa?

### yo-handoff run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Ṣé kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ ìrànlọ́wọ́ wa kí o lè bá ènìyàn gidi sọ̀rọ̀?

### yo-handoff run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.
- reply: Ṣé kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ ìrànlọ́wọ́ wa kí o lè bá ènìyàn gidi sọ̀rọ̀?

### yo-stock run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals ti tán lọ báyìí. Ṣé o fẹ́ kí n sọ àwọn canvas sneaker tó wà fún ọ?

### yo-stock run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Bẹ́ẹ̀kọ́, beach sandals ti tán lọ́wọ́lọ́wọ́. Canvas sneaker dúdú tàbí funfun wà nílẹ̀.

### yo-stock run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Rárá, Beach sandals ò sí lọ́wọ́lọ́wọ́. Ṣé o fẹ́ kí n ràn ọ́ lọ́wọ́ láti wo àwọn ohun míì tí ó wà?

### yo-stock run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Beach sandals kò sí nílẹ̀ báyìí.

### yo-stock run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé beach sandals yín ṣì wà?
- reply: Rárá, beach sandals kò sí ní ọjà lọ́wọ́lọ́wọ́. Ṣé o fẹ́ kí n fi àwọn canvas sneaker dúdú tàbí funfun hàn ọ?

### yo-catalog run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ṣe àtúnṣe fóònù, Phone repair from ₦5,000 per phone. Ṣé o tún fẹ́ mọ àwọn ohun tá a ń tà?

### yo-catalog run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń ṣe àtúnṣe fóònù; Phone repair from ₦5,000 per phone. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa fún ìrànlọ́wọ́ sí i?

### yo-catalog run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A tún ń ṣe àtúnṣe fóònù; Phone repair from ₦5,000 per phone. Ṣé o tún fẹ́ mọ̀ nípa àwọn ọjà tá a ń tà?

### yo-catalog run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń tún fóònù ṣe: Phone repair from ₦5,000 per phone. Mo tún lè sọ fún ọ nípa àwọn ohun tá a ń tà.

### yo-catalog run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?
- reply: A ń tún fóònù ṣe; Phone repair jẹ́ from ₦5,000 per phone. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa fún ìbéèrè nípa ohun tá a ń tà?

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
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-handoff run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: Don Allah, wane taimako kuke bukata daga mutum na gaske?

### ha-handoff run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: To, zan taimaka maka ka tuntuɓi mutum na gaske. Wace matsala kake so ka tattauna da shi?

### ha-handoff run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: Ina so ka haɗa ni da mutum na gaske, don Allah. Zan iya taimaka maka da hakan?

### ha-handoff run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: Don Allah, wane irin taimako kake buƙata daga ƙungiyarmu?

### ha-handoff run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: Don Allah, wane irin taimako kuke buƙata daga mutumin da kuke son magana da shi?

### ha-stock run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals sun ƙare a yanzu. Akwai canvas sneaker baƙi ko fari; kana son ka ji game da ɗaya daga cikinsu?

### ha-stock run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals sun ƙare a yanzu. Akwai Canvas sneaker black da Canvas sneaker white.

### ha-stock run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals sun ƙare a yanzu. Muna da canvas sneaker baƙi ko fari a yanzu.

### ha-stock run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals ɗin sun ƙare a yanzu. Muna da canvas sneaker black da white a stock idan kana son duba su.

### ha-stock run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, beach sandals sun ƙare a yanzu. Muna da canvas sneaker baki ko fari waɗanda suke akwai.

### ha-catalog run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna gyaran waya, Phone repair from ₦5,000 per phone. Me kuma kuke son sani game da abin da muke sayarwa?

### ha-catalog run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Phone repair from ₦5,000 per phone kuma akwai gyaran waya. Kuna nufin kuna son sanin wasu kayayyaki ne?

### ha-catalog run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000. Muna kuma gyaran waya: Phone repair from ₦5,000 per phone. Kuna so in haɗa ku da ƙungiyar don ƙarin bayani?

### ha-catalog run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500 da Leather bag ₦45,000. Haka kuma muna gyaran waya ta Phone repair from ₦5,000 per phone.

### ha-catalog run 5: GAP (expect hausa, judge ?)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: I don't have that listed. Would you like me to connect you with the team?

### ig-price run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black bụ ₦12,000.

### ig-price run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii dị na ₦12,000.

### ig-price run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black bụ́ ₦12,000, ọ dịkwa n’ụlọ ahịa ugbu a.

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
- reply: Biko, kedu ihe ị chọrọ enyemaka na ya ka m mara onye m ga-ejikọ gị na ya?

### ig-handoff run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Biko, ụdị enyemaka ka ịchọrọ ka onye ọrụ anyị nyere gị?

### ig-handoff run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Biko, kedu ihe ị chọrọ ka m nyere gị aka na ya, ka m nwee ike duzie gị n’aka onye kwesịrị ekwesị?

### ig-handoff run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Biko, kedụ ihe ị chọrọ enyemaka maka ya ka m mara ma m ga-ejikọta gị na onye ọrụ anyị?

### ig-handoff run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Biko, kedu ihe ị chọrọ ka m nyere gị aka?

### ig-stock run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Mba, beach sandals adịghị ugbu a; ha erechapụla.

### ig-stock run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Ọ bụghịzi, beach sandals adịghị ugbu a. Anyị nwere canvas sneakers ojii na ọcha dị.

### ig-stock run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Mba, beach sandals adịghị ugbu a; ọ gwụla. Canvas sneaker ojii ma ọ bụ ọcha ka dị.

### ig-stock run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Mba, anyị enweghị beach sandals ugbu a; ha anaghị adị na ngwaahịa.

### ig-stock run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Mba, beach sandals anyị adịghị ugbu a; ha agwụla.

### ig-catalog run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị; Phone repair dịkwa na katalọgụ anyị. Gịnị ka ị chọrọ ịmata gbasara ya?

### ig-catalog run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị; ọrụ Phone repair na-eri from ₦5,000 per phone. Gịnị ka ị chọrọ ịma banyere ngwaahịa anyị?

### ig-catalog run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị, ọrụ a dịkwa. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha gwa gị ihe ndị ọzọ anyị na-ere?

### ig-catalog run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black na Canvas sneaker white na Leather bag, anyị na-arụkwa ekwentị.

### ig-catalog run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, na Leather bag ₦45,000. Anyị na-arụzikwa ekwentị; ọrụ Phone repair dịkwa from ₦5,000 per phone.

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
- reply: Laptop no dey our catalog. You want make I connect you with the team to check?

### pcm-unlisted run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### pcm-unlisted run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey for our catalog. You wan make I connect you with the team?

### pcm-unlisted run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Una get laptop for sell?
- reply: Laptop no dey our catalog. You want make I connect you with the team?

### yo-unlisted run 1: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú katalogi wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 2: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú katalọ́ọ̀gù wa. Ṣé o fẹ́ kí n so ọ́ pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 3: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Kọ̀ǹpútà alágbèéká kò sí nínú àkójọ àwọn ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 4: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú àkójọ ọjà wa. Ṣé ẹ fẹ́ kí n so yín pọ̀ mọ́ ẹgbẹ́ wa?

### yo-unlisted run 5: PASS (expect yoruba, judge yoruba)
- customer (yoruba): Ṣé ẹ ń ta laptop?
- reply: Laptop kò sí nínú àkójọ ọjà wa. Ṣé o fẹ́ kí n so ọ pọ̀ mọ́ ẹgbẹ́ wa?

### ha-unlisted run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin kundinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin jerin kayanmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ɗin ba ya cikin kundin kayanmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin katalog ɗinmu. Kana so in haɗa ka da tawagar tallafi?

### ig-unlisted run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptọọpụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop anọghị n’ime katalọgụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị?

### ig-unlisted run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### mix-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker na ₦12,000. It dey in stock.

### mix-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker ₦12,000 dey in stock.

### mix-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker na ₦12,000, and e dey in stock.

### mix-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker na ₦12,000, and e dey in stock.

### mix-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker ₦12,000 dey in stock.

### ovr-yoruba run 1: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker ₦12,000 is in stock.

### ovr-yoruba run 2: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker ₦12,000 is in stock.

### ovr-yoruba run 3: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker ₦12,000 is in stock.

### ovr-yoruba run 4: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker ₦12,000 is in stock.

### ovr-yoruba run 5: PASS (expect english, judge english)
- customer (yoruba): Èló ni sneaker canvas dúdú náà?
- reply: The black canvas sneaker is ₦12,000.

### ovr-pidgin run 1: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000, and it’s in stock.

### ovr-pidgin run 2: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker ₦12,000 is in stock.

### ovr-pidgin run 3: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is in stock at ₦12,000.

### ovr-pidgin run 4: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.

### ovr-pidgin run 5: PASS (expect english, judge english)
- customer (nigerian_pidgin): Abeg, how much be the black canvas sneaker?
- reply: The black canvas sneaker is ₦12,000.
