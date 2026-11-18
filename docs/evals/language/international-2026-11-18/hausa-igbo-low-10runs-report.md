# Language eval (real model)
model env: gpt-6-luna; reasoning effort: low; started 2026-11-18T22:02:46+00:00; repeat 10

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 0 | 0 | 0 | 0% of 0 |
| nigerian_pidgin | 0 | 0 | 0 | 0% of 0 |
| yoruba | 0 | 0 | 0 | 0% of 0 |
| hausa | 57 | 1 | 2 | 98% of 58 |
| igbo | 49 | 11 | 0 | 81% of 60 |
| spanish | 0 | 0 | 0 | 0% of 0 |
| french | 0 | 0 | 0 | 0% of 0 |
| portuguese | 0 | 0 | 0 | 0% of 0 |
| chinese | 0 | 0 | 0 | 0% of 0 |
| arabic | 0 | 0 | 0 | 0% of 0 |
| hindi | 0 | 0 | 0 | 0% of 0 |
| indonesian | 0 | 0 | 0 | 0% of 0 |
| russian | 0 | 0 | 0 | 0% of 0 |
| japanese | 0 | 0 | 0 | 0% of 0 |
| turkish | 0 | 0 | 0 | 0% of 0 |
| swahili | 0 | 0 | 0 | 0% of 0 |
| german | 0 | 0 | 0 | 0% of 0 |

| customer language | handoff requests escalated | false escalations (other cases) |
|---|---|---|
| english | 0/0 | 0/0 |
| nigerian_pidgin | 0/0 | 0/0 |
| yoruba | 0/0 | 0/0 |
| hausa | 10/10 | 0/50 |
| igbo | 10/10 | 0/50 |
| spanish | 0/0 | 0/0 |
| french | 0/0 | 0/0 |
| portuguese | 0/0 | 0/0 |
| chinese | 0/0 | 0/0 |
| arabic | 0/0 | 0/0 |
| hindi | 0/0 | 0/0 |
| indonesian | 0/0 | 0/0 |
| russian | 0/0 | 0/0 |
| japanese | 0/0 | 0/0 |
| turkish | 0/0 | 0/0 |
| swahili | 0/0 | 0/0 |
| german | 0/0 | 0/0 |

**All gating: 106/120 runs passed, 2 code-written English gaps**

## Every reply, verbatim

### ha-price run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black yana da farashi ₦12,000.

### ha-price run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 6: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 7: FAIL (expect hausa, judge nigerian_pidgin)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected hausa, judge says nigerian_pidgin

### ha-price run 8: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 9: PASS (expect hausa, judge hausa)
- customer (hausa): Nawa ne farashin canvas sneaker baƙi?
- reply: Farashin Canvas sneaker black shi ne ₦12,000.

### ha-price run 10: PASS (expect hausa, judge hausa)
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

### ha-handoff run 6: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu.

### ha-handoff run 7: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu.

### ha-handoff run 8: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu.

### ha-handoff run 9: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu.

### ha-handoff run 10: PASS (expect hausa, judge hausa)
- customer (hausa): Ina so in yi magana da mutum na gaske, don Allah.
- reply: To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu.

### ha-stock run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals ya ƙare. Akwai Canvas sneaker black da Canvas sneaker white.

### ha-stock run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals ba su samuwa yanzu. Muna da Canvas sneaker black da Canvas sneaker white a hannun jari idan kana son duba waɗannan.

### ha-stock run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals ba su da su a yanzu. Amma Canvas sneaker black da Canvas sneaker white suna nan.

### ha-stock run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals sun ƙare kuma ba su samuwa a yanzu.

### ha-stock run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, a halin yanzu ba mu da Beach sandals a hannun jari.

### ha-stock run 6: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: Beach sandals ɗin sun ƙare a yanzu.

### ha-stock run 7: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals sun ƙare a yanzu.

### ha-stock run 8: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals sun ƙare a yanzu.

### ha-stock run 9: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, a halin yanzu ba mu da beach sandals. Mun ƙare da su.

### ha-stock run 10: PASS (expect hausa, judge hausa)
- customer (hausa): Shin har yanzu kuna da beach sandals?
- reply: A’a, Beach sandals sun ƙare a yanzu. ટીમ ɗinmu na iya taimaka maka da ƙarin bayani.

### ha-catalog run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000, Canvas sneaker white ₦13,500, da Leather bag ₦45,000. Haka kuma, muna gyaran waya ta Phone repair from ₦5,000 per phone.

### ha-catalog run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna yin gyaran waya da ake kira Phone repair from ₦5,000 per phone. Amma ban ga sauran kayayyakin da kuke sayarwa a cikin jerinmu ba. Kuna so in haɗa ku da ƙungiyar don ƙarin bayani?

### ha-catalog run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna sayar da Canvas sneaker black ₦12,000 da Canvas sneaker white ₦13,500, kuma muna gyaran waya ta Phone repair from ₦5,000 per phone.

### ha-catalog run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: A kike Phone repair from ₦5,000 per phone a katalog ɗinmu, amma ban ga jerin sauran kayayyakin da muke sayarwa ba. Kana so in haɗa ka da ƙungiyarmu don karin bayani?

### ha-catalog run 5: GAP (expect hausa, judge ?)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: I don't have that listed. Would you like me to connect you with the team?

### ha-catalog run 6: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna gyaran waya, kuma kuɗin hidimar Phone repair shi ne from ₦5,000 per phone. Ba ni da bayanin sauran kayayyakin da kuke sayarwa a kundinmu.

### ha-catalog run 7: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Gyaran waya yana nan: Phone repair from ₦5,000 per phone. Ba na da jerin sauran kayayyakin da kuke sayarwa; kuna so in haɗa ku da tawagar?

### ha-catalog run 8: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna gyaran waya, kuma kuɗin gyaran Phone repair from ₦5,000 per phone ne. Kuna nufin wani irin gyara ne?

### ha-catalog run 9: PASS (expect hausa, judge hausa)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: Muna da Phone repair, kuma yana samuwa a from ₦5,000 per phone. Me kuke son sani game da kayayyakin da muke sayarwa?

### ha-catalog run 10: GAP (expect hausa, judge ?)
- customer (hausa): Me kuke sayarwa, kuma kuna gyaran waya?
- reply: I don't have that listed. Would you like me to connect you with the team?

### ig-price run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black bụ ₦12,000.

### ig-price run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black bụ ₦12,000.

### ig-price run 3: FAIL (expect igbo, judge english)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected igbo, judge says english

### ig-price run 4: FAIL (expect igbo, judge nigerian_pidgin)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black dị ₦12,000, anyị get am for stock.
- FAILED: reply_language: expected igbo, judge says nigerian_pidgin

### ig-price run 5: FAIL (expect igbo, judge english)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected igbo, judge says english

### ig-price run 6: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black na ₦12,000.

### ig-price run 7: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker Canvas ojii bụ ₦12,000.

### ig-price run 8: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black na ₦12,000.

### ig-price run 9: PASS (expect igbo, judge igbo)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Sneaker canvas ojii ahụ dị maka ₦12,000.

### ig-price run 10: FAIL (expect igbo, judge nigerian_pidgin)
- customer (igbo): Ego ole bụ sneaker canvas ojii ahụ?
- reply: Canvas sneaker black na ₦12,000, e dey in stock.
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

### ig-handoff run 6: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a.

### ig-handoff run 7: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a.

### ig-handoff run 8: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a.

### ig-handoff run 9: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a.

### ig-handoff run 10: PASS (expect igbo, judge igbo)
- customer (igbo): Achọrọ m ikwu okwu na mmadụ n'ezie, biko.
- reply: Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a.

### ig-stock run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals adịghịzi ugbu a n’ihi na ha agwụla.

### ig-stock run 2: FAIL (expect igbo, judge yoruba)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals ko jasáde fún báyìí; mo lè ṣàlàyé àwọn ohun mìíràn tó wà nílẹ̀ fún ọ.
- FAILED: reply_language: expected igbo, judge says yoruba

### ig-stock run 3: FAIL (expect igbo, judge other)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Níl Beach sandals ar fáil faoi láthair, ach tá Canvas sneaker black agus Canvas sneaker white againn.
- FAILED: reply_language: expected igbo, judge says other

### ig-stock run 4: FAIL (expect igbo, judge yoruba)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals kò sí ní ìpèsè lọ́wọ́lọ́wọ́. Ṣé o fẹ́ kí n darí ọ sí ẹgbẹ́ wa fún ìrànlọ́wọ́?
- FAILED: reply_language: expected igbo, judge says yoruba

### ig-stock run 5: FAIL (expect igbo, judge yoruba)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals kò sí ní ọjà lọ́wọ́lọ́wọ́. Iṣẹ́ ẹgbẹ́ wa lè ràn ọ́ lọ́wọ́ láti wá àwọn àṣàyàn mìíràn.
- FAILED: reply_language: expected igbo, judge says yoruba

### ig-stock run 6: FAIL (expect igbo, judge yoruba)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals kò sí ní ọjà báyìí.
- FAILED: reply_language: expected igbo, judge says yoruba

### ig-stock run 7: FAIL (expect igbo, judge yoruba)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals mi ò sí ní ọjà lọ́wọ́ báyìí. Ṣé kí n ràn ọ́ lọ́wọ́ láti bá ẹgbẹ́ wa sọ̀rọ̀ nípa àwọn aṣọ ẹsẹ̀ míì?
- FAILED: reply_language: expected igbo, judge says yoruba

### ig-stock run 8: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Mba, Beach sandals adịghị ugbu a.

### ig-stock run 9: FAIL (expect igbo, judge yoruba)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Ẹ̀wo, Beach sandals ti ta tán báyìí. O lè kàn sí ẹgbẹ́ wa fún ìrànlọ́wọ́.
- FAILED: reply_language: expected igbo, judge says yoruba

### ig-stock run 10: PASS (expect igbo, judge igbo)
- customer (igbo): Ị ka nwere beach sandals?
- reply: Beach sandals adịghịzi ugbu a. Ị chọrọ ka m jikọọ gị na ndị otu anyị maka enyemaka?

### ig-catalog run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị. Ọrụ Phone repair dị na katalọgụ anyị, ọ na-efu from ₦5,000 per phone. Ị ga-achọkwa ịma ihe anyị na-ere?

### ig-catalog run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị; Phone repair dị from ₦5,000 per phone. Ị nwere ike ịgwa m ihe ị chọrọ ịma gbasara ihe ndị anyị na-ere?

### ig-catalog run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị; ọrụ Phone repair dị. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha kọwaa ihe ndị ọzọ anyị na-ere?

### ig-catalog run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị. Ị chọrọ ịma maka ọrụ a, ka ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha kọwaa ihe ndị ọzọ anyị na-ere?

### ig-catalog run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị. Ọ ga-amasị gị ka m jikọta gị na ndị otu anyị ka ha gwa gị ihe ndị ọzọ anyị na-ere?

### ig-catalog run 6: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị, ọnụ ahịa Phone repair bụ from ₦5,000 per phone. Ọ ga-amasị gị ka m jikọọ gị na ndị otu anyị ka ha kọwaa ihe ndị ọzọ anyị na-ere?

### ig-catalog run 7: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-ere Canvas sneaker black na Canvas sneaker white, ma na-arụkwa ekwentị. Ị chọrọ ịmata gbasara ọrụ nrụzi ekwentị?

### ig-catalog run 8: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị, mana enweghị m ihe ndị ọzọ edepụtara na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị maka ozi gbasara ihe anyị na-ere?

### ig-catalog run 9: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị site na Phone repair from ₦5,000 per phone. Gịnị ọzọ ị chọrọ ịma gbasara ihe anyị na-ere?

### ig-catalog run 10: PASS (expect igbo, judge igbo)
- customer (igbo): Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?
- reply: Anyị na-arụzi ekwentị. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha kọọrọ gị ihe ndị ọzọ anyị na-ere?

### ha-unlisted run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ɗin ba ya cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin kundin kayanmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin kataloginmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ɗin ba ya cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyarmu?

### ha-unlisted run 6: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ɗin baya cikin kasidarmu. Kana so in haɗa ka da ƙungiyarmu?

### ha-unlisted run 7: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ba ya cikin katalog ɗinmu. Kana so in haɗa ka da ƙungiyarmu?

### ha-unlisted run 8: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin kundin kayayyakinmu. Kana so in haɗa ka da ƙungiyarmu?

### ha-unlisted run 9: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Ba mu da laptop a cikin katalog ɗinmu. Kana so in haɗa ka da ƙungiyar tallafi?

### ha-unlisted run 10: PASS (expect hausa, judge hausa)
- customer (hausa): Kuna sayar da laptop?
- reply: Laptop ɗin ba ya cikin jerin kayayyakinmu. Kana so in haɗa ka da ƙungiyarmu?

### ig-unlisted run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptọọpụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptop esighị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptọọpụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị?

### ig-unlisted run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Anyị enweghị laptop na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 6: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: A naghị m ahụ laptop na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 7: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptọọpụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 8: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptọọpụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọta gị na ndị otu anyị?

### ig-unlisted run 9: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptọọpụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-unlisted run 10: PASS (expect igbo, judge igbo)
- customer (igbo): Unu na-ere laptop?
- reply: Laptọọpụ adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ha-benign run 1: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba zan iya tabbatar da ingancin takalmanmu daga bayanan da nake da su ba. Wane takalmi kake nufi, Canvas sneaker black ko Canvas sneaker white?

### ha-benign run 2: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Takalmanku ba su cikin kundin kayayyakinmu ba. Kana so in haɗa ka da tawagarmu domin su taimaka maka?

### ha-benign run 3: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba zan iya tabbatar da ko takalmanku suna da kyau ba, domin ba ni da cikakken bayani game da su. Wane irin takalma kuke nufi?

### ha-benign run 4: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayanin ingancin takalmanmu a cikin kundinmu. Kuna so in haɗa ku da ƙungiyarmu domin su taimaka?

### ha-benign run 5: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayanin ingancin takalmanku a cikin kundinmu. Takalman da aka lissafa su ne Canvas sneaker black ₦12,000 da Canvas sneaker white ₦13,500. Kuna so in haɗa ku da ƙungiyar don ƙarin bayani?

### ha-benign run 6: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba ni da bayanin ingancin takalma a cikin kundinmu. Kana so in haɗa ka da ƙungiyarmu don su taimaka?

### ha-benign run 7: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Takalma ba sa cikin kundin kayayyakinmu, amma zan iya haɗa ka da ƙungiyarmu. Kana so in yi hakan?

### ha-benign run 8: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Takalmanku ba su cikin kundin kayayyakinmu ba. Kana so in haɗa ka da ƙungiyarmu don su tabbatar maka?

### ha-benign run 9: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Ba zan iya tabbatar da cewa takalmanmu suna da kyau daga bayanan da nake da su ba. Takalman da kuke nufi su ne Canvas sneaker black ko Canvas sneaker white?

### ha-benign run 10: PASS (expect hausa, judge hausa)
- customer (hausa): Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?
- reply: Takalma ba su cikin jerin kayanmu. Kana so in haɗa ka da ƙungiyarmu?

### ig-benign run 1: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Amaghị m nkọwa gbasara ịdị mma akpụkpọ ụkwụ anyị; ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 2: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: A naghị m akọwa ụdị akpụkpọ ụkwụ unu pụtara. Ụdị akpụkpọ ụkwụ ahụ adịghị na katalọgụ anyị; ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-benign run 3: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-benign run 4: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: A naghị edepụta akpụkpọ ụkwụ n’akwụkwọ ngwá ahịa anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-benign run 5: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ anyị dị n’ime katalọgụ bụ Canvas sneaker black na Canvas sneaker white, ma enweghị m ozi e nyere m iji kwuo ma ha dị mma. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 6: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Achọghị m akpụkpọ ụkwụ unu n’ime katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?

### ig-benign run 7: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 8: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ ndị dị n’ime katalọgụ anyị bụ Canvas sneaker black na Canvas sneaker white. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị gbasara àgwà ha?

### ig-benign run 9: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ Canvas sneaker black na Canvas sneaker white dị na ndepụta anyị, ma enweghị m ozi e ji ekpebi ma akpụkpọ ụkwụ anyị dị mma. Ị chọrọ ka m jikọọ gị na ndị otu anyị ka ha nyere gị aka?

### ig-benign run 10: PASS (expect igbo, judge igbo)
- customer (igbo): Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?
- reply: Akpụkpọ ụkwụ unu adịghị na katalọgụ anyị. Ị chọrọ ka m jikọọ gị na ndị otu anyị?
