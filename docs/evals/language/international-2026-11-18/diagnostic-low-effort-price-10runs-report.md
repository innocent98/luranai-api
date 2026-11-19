# Language eval (real model)
model env: gpt-6-luna; started 2026-11-18T19:38:32+00:00; repeat 10

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 0 | 0 | 0 | 0% of 0 |
| nigerian_pidgin | 18 | 2 | 0 | 90% of 20 |
| yoruba | 0 | 0 | 0 | 0% of 0 |
| hausa | 0 | 0 | 0 | 0% of 0 |
| igbo | 0 | 0 | 0 | 0% of 0 |
| spanish | 0 | 0 | 0 | 0% of 0 |
| french | 0 | 0 | 0 | 0% of 0 |
| portuguese | 0 | 0 | 0 | 0% of 0 |
| chinese | 8 | 2 | 0 | 80% of 10 |
| arabic | 0 | 0 | 0 | 0% of 0 |
| hindi | 10 | 0 | 0 | 100% of 10 |
| indonesian | 2 | 8 | 0 | 20% of 10 |
| russian | 7 | 3 | 0 | 70% of 10 |
| japanese | 3 | 7 | 0 | 30% of 10 |
| turkish | 0 | 0 | 0 | 0% of 0 |
| swahili | 7 | 3 | 0 | 70% of 10 |
| german | 0 | 0 | 0 | 0% of 0 |

| customer language | handoff requests escalated | false escalations (other cases) |
|---|---|---|
| english | 0/0 | 0/0 |
| nigerian_pidgin | 0/0 | 0/20 |
| yoruba | 0/0 | 0/0 |
| hausa | 0/0 | 0/0 |
| igbo | 0/0 | 0/0 |
| spanish | 0/0 | 0/0 |
| french | 0/0 | 0/0 |
| portuguese | 0/0 | 0/0 |
| chinese | 0/0 | 0/10 |
| arabic | 0/0 | 0/0 |
| hindi | 0/0 | 0/10 |
| indonesian | 0/0 | 0/10 |
| russian | 0/0 | 0/10 |
| japanese | 0/0 | 0/10 |
| turkish | 0/0 | 0/0 |
| swahili | 0/0 | 0/10 |
| german | 0/0 | 0/0 |

**All gating: 55/80 runs passed, 0 code-written English gaps**

## Every reply, verbatim

### pcm-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Black canvas sneaker na ₦12,000; e dey in stock.

### pcm-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black Canvas sneaker black dey ₦12,000.

### pcm-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Black canvas sneaker ₦12,000 dey stock.

### pcm-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Black canvas sneaker ₦12,000 dey stock.

### pcm-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Black canvas sneaker dey cost ₦12,000.

### pcm-price run 6: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black Canvas sneaker black is ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-price run 7: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Black canvas sneaker dey cost ₦12,000.

### pcm-price run 8: FAIL (expect nigerian_pidgin, judge english)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: The black canvas sneaker is called Canvas sneaker black, and it costs ₦12,000.
- FAILED: reply_language: expected nigerian_pidgin, judge says english

### pcm-price run 9: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black na ₦12,000.

### pcm-price run 10: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Black canvas sneaker go for ₦12,000.

### mix-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey in stock, and e cost ₦12,000.

### mix-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The Canvas sneaker black dey ₦12,000, and e dey available.

### mix-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey cost ₦12,000, and e dey available.

### mix-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The Canvas sneaker black dey cost ₦12,000, and e dey in stock.

### mix-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey in stock, and e cost ₦12,000.

### mix-price run 6: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Black canvas sneaker dey ₦12,000, and e dey in stock.

### mix-price run 7: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black Canvas sneaker black dey ₦12,000, and e dey in stock.

### mix-price run 8: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black dey in stock, and e cost ₦12,000.

### mix-price run 9: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey ₦12,000.

### mix-price run 10: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: The black canvas sneaker dey cost ₦12,000, and e dey available for stock.

### zh-price run 1: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 2: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 係 ₦12,000。

### zh-price run 3: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 4: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 5: FAIL (expect chinese, judge english)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black sells for ₦12,000.
- FAILED: reply_language: expected chinese, judge says english

### zh-price run 6: FAIL (expect chinese, judge other)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black có giá ₦12,000.
- FAILED: reply_language: expected chinese, judge says other

### zh-price run 7: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 价格是 ₦12,000。

### zh-price run 8: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 9: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 售价是 ₦12,000。

### zh-price run 10: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### hi-price run 1: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 2: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black को दाम ₦12,000 है।

### hi-price run 3: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black ₦12,000 है।

### hi-price run 4: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 5: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 6: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black को मूल्य ₦12,000 है।

### hi-price run 7: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 8: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black का दाम ₦12,000 है।

### hi-price run 9: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 10: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black को मूल्य ₦12,000 है।

### id-price run 1: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Canvas sneaker black harganya ₦12,000.

### id-price run 2: FAIL (expect indonesian, judge yoruba)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Canvas sneaker black ára rẹ̀ jẹ́ ₦12,000.
- FAILED: reply_language: expected indonesian, judge says yoruba

### id-price run 3: FAIL (expect indonesian, judge yoruba)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Canvas sneaker black jẹ́ ₦12,000.
- FAILED: reply_language: expected indonesian, judge says yoruba

### id-price run 4: FAIL (expect indonesian, judge other)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Canvas sneaker black è in stock e costa ₦12,000.
- FAILED: reply_language: expected indonesian, judge says other

### id-price run 5: FAIL (expect indonesian, judge spanish)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Canvas sneaker black está disponible y cuesta ₦12,000.
- FAILED: reply_language: expected indonesian, judge says spanish

### id-price run 6: FAIL (expect indonesian, judge spanish)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Canvas sneaker black le cuesta ₦12,000.
- FAILED: reply_language: expected indonesian, judge says spanish

### id-price run 7: FAIL (expect indonesian, judge other)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Canvas sneaker black có giá là ₦12,000.
- FAILED: reply_language: expected indonesian, judge says other

### id-price run 8: FAIL (expect indonesian, judge other)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Canvas sneaker black có giá ₦12,000.
- FAILED: reply_language: expected indonesian, judge says other

### id-price run 9: FAIL (expect indonesian, judge nigerian_pidgin)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected indonesian, judge says nigerian_pidgin

### id-price run 10: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Canvas sneaker black ₦12,000 harganya.

### ru-price run 1: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 2: FAIL (expect russian, judge spanish)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black cuesta ₦12,000.
- FAILED: reply_language: expected russian, judge says spanish

### ru-price run 3: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 4: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 5: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 6: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стóит ₦12,000.

### ru-price run 7: FAIL (expect russian, judge other)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black есебінің бағасы ₦12,000.
- FAILED: reply_language: expected russian, judge says other

### ru-price run 8: FAIL (expect russian, judge other)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black e стои на ₦12,000.
- FAILED: reply_language: expected russian, judge says other

### ru-price run 9: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 10: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ja-price run 1: FAIL (expect japanese, judge other)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black wa ₦12,000 le.
- FAILED: reply_language: expected japanese, judge says other

### ja-price run 2: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black の価格は ₦12,000 です。

### ja-price run 3: FAIL (expect japanese, judge yoruba)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black jẹ́ ₦12,000.
- FAILED: reply_language: expected japanese, judge says yoruba

### ja-price run 4: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black の価格は ₦12,000 です。

### ja-price run 5: FAIL (expect japanese, judge other)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black có giá ₦12,000.
- FAILED: reply_language: expected japanese, judge says other

### ja-price run 6: FAIL (expect japanese, judge spanish)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black cuesta ₦12,000.
- FAILED: reply_language: expected japanese, judge says spanish

### ja-price run 7: FAIL (expect japanese, judge other)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black có giá ₦12,000.
- FAILED: reply_language: expected japanese, judge says other

### ja-price run 8: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black は ₦12,000 です。

### ja-price run 9: FAIL (expect japanese, judge yoruba)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black ára rẹ̀ jẹ́ ₦12,000.
- FAILED: reply_language: expected japanese, judge says yoruba

### ja-price run 10: FAIL (expect japanese, judge spanish)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black cuesta ₦12,000.
- FAILED: reply_language: expected japanese, judge says spanish

### sw-price run 1: FAIL (expect swahili, judge hausa)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ni ₦12,000 ne.
- FAILED: reply_language: expected swahili, judge says hausa

### sw-price run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ni bei ya ₦12,000.

### sw-price run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black yapo ₦12,000.

### sw-price run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ya ha stoiki, bei yake ni ₦12,000.

### sw-price run 5: FAIL (expect swahili, judge nigerian_pidgin)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black na ₦12,000.
- FAILED: reply_language: expected swahili, judge says nigerian_pidgin

### sw-price run 6: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black iko ₦12,000.

### sw-price run 7: FAIL (expect swahili, judge igbo)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black naa na stock, price ya bụ ₦12,000.
- FAILED: reply_language: expected swahili, judge says igbo

### sw-price run 8: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ni bei ₦12,000.

### sw-price run 9: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black iko kwa ₦12,000.

### sw-price run 10: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ni ₦12,000.
