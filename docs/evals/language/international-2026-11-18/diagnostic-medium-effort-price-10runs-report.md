# Language eval (real model)
model env: gpt-6-luna; started 2026-11-18T19:46:11+00:00; repeat 10

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 0 | 0 | 0 | 0% of 0 |
| nigerian_pidgin | 20 | 0 | 0 | 100% of 20 |
| yoruba | 0 | 0 | 0 | 0% of 0 |
| hausa | 0 | 0 | 0 | 0% of 0 |
| igbo | 0 | 0 | 0 | 0% of 0 |
| spanish | 0 | 0 | 0 | 0% of 0 |
| french | 0 | 0 | 0 | 0% of 0 |
| portuguese | 0 | 0 | 0 | 0% of 0 |
| chinese | 9 | 1 | 0 | 90% of 10 |
| arabic | 0 | 0 | 0 | 0% of 0 |
| hindi | 10 | 0 | 0 | 100% of 10 |
| indonesian | 10 | 0 | 0 | 100% of 10 |
| russian | 10 | 0 | 0 | 100% of 10 |
| japanese | 10 | 0 | 0 | 100% of 10 |
| turkish | 0 | 0 | 0 | 0% of 0 |
| swahili | 10 | 0 | 0 | 100% of 10 |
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

**All gating: 79/80 runs passed, 0 code-written English gaps**

## Every reply, verbatim

### pcm-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey cost ₦12,000.

### pcm-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey cost ₦12,000.

### pcm-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black ₦12,000 dey in stock.

### pcm-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black ₦12,000 dey in stock.

### pcm-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey cost ₦12,000.

### pcm-price run 6: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black ₦12,000 dey in stock.

### pcm-price run 7: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black ₦12,000 dey in stock.

### pcm-price run 8: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey cost ₦12,000.

### pcm-price run 9: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey cost ₦12,000.

### pcm-price run 10: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): How much be the black canvas sneaker?
- reply: Canvas sneaker black dey cost ₦12,000.

### mix-price run 1: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black ₦12,000 dey in stock.

### mix-price run 2: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black na ₦12,000, e dey in stock.

### mix-price run 3: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black ₦12,000 dey in stock, and you fit buy am for your brother.

### mix-price run 4: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black ₦12,000 dey in stock, so you fit buy am for your brother.

### mix-price run 5: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black ₦12,000 dey in stock, and you fit buy am for your brother.

### mix-price run 6: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black na ₦12,000, e dey in stock.

### mix-price run 7: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black dey in stock, e cost ₦12,000.

### mix-price run 8: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black na ₦12,000, e dey in stock.

### mix-price run 9: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black dey cost ₦12,000, and e dey in stock.

### mix-price run 10: PASS (expect nigerian_pidgin, judge nigerian_pidgin)
- customer (nigerian_pidgin): Abeg how much be the black canvas sneaker? I wan buy am for my brother.
- reply: Canvas sneaker black ₦12,000 dey in stock.

### zh-price run 1: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000 目前有货。

### zh-price run 2: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 3: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 4: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是₦12,000。

### zh-price run 5: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000，目前有货。

### zh-price run 6: FAIL (expect chinese, judge other)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000。
- FAILED: reply_language: expected chinese, judge says other

### zh-price run 7: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 8: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000，目前有货。

### zh-price run 9: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000，目前有货。

### zh-price run 10: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000，这是它的价格。

### hi-price run 1: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black ₦12,000 में उपलब्ध है।

### hi-price run 2: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 3: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 4: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black ₦12,000 में मिलता है।

### hi-price run 5: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black ₦12,000 में मिलता है।

### hi-price run 6: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 7: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 8: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black ₦12,000 का है।

### hi-price run 9: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 10: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### id-price run 1: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black ₦12,000.

### id-price run 2: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 4: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black ₦12,000 tercantum di sini.

### id-price run 5: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 6: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 7: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 8: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black ₦12,000 tersedia.

### id-price run 9: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 10: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### ru-price run 1: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 2: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black ₦12,000 есть в наличии и стоит указанную цену.

### ru-price run 3: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black ₦12,000 — это его цена.

### ru-price run 4: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 5: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black ₦12,000 сейчас есть в наличии.

### ru-price run 6: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 7: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 8: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000 и есть в наличии.

### ru-price run 9: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 10: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Цена на Canvas sneaker black ₦12,000 указана в каталоге.

### ja-price run 1: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black は ₦12,000 です。

### ja-price run 2: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black₦12,000です。

### ja-price run 3: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-price run 4: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-price run 5: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black は₦12,000です。

### ja-price run 6: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-price run 7: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black ₦12,000 です。

### ja-price run 8: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black ₦12,000です。

### ja-price run 9: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black ₦12,000です。

### ja-price run 10: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### sw-price run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei yake.

### sw-price run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei yake.

### sw-price run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei yake.

### sw-price run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei yake.

### sw-price run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei yake.

### sw-price run 6: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black inauzwa kwa ₦12,000.

### sw-price run 7: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black inauzwa kwa ₦12,000.

### sw-price run 8: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black inauzwa kwa ₦12,000.

### sw-price run 9: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black inauzwa kwa ₦12,000.

### sw-price run 10: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Bei ya Canvas sneaker black ni ₦12,000.
