# Language eval (real model)
model env: gpt-6-luna; reasoning effort: low; started 2026-11-18T21:13:35+00:00; repeat 10

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 0 | 0 | 0 | 0% of 0 |
| nigerian_pidgin | 0 | 0 | 0 | 0% of 0 |
| yoruba | 0 | 0 | 0 | 0% of 0 |
| hausa | 0 | 0 | 0 | 0% of 0 |
| igbo | 0 | 0 | 0 | 0% of 0 |
| spanish | 0 | 0 | 0 | 0% of 0 |
| french | 0 | 0 | 0 | 0% of 0 |
| portuguese | 0 | 0 | 0 | 0% of 0 |
| chinese | 0 | 0 | 0 | 0% of 0 |
| arabic | 0 | 0 | 0 | 0% of 0 |
| hindi | 0 | 0 | 0 | 0% of 0 |
| indonesian | 0 | 0 | 0 | 0% of 0 |
| russian | 0 | 0 | 0 | 0% of 0 |
| japanese | 33 | 7 | 0 | 82% of 40 |
| turkish | 0 | 0 | 0 | 0% of 0 |
| swahili | 0 | 0 | 0 | 0% of 0 |
| german | 0 | 0 | 0 | 0% of 0 |

| customer language | handoff requests escalated | false escalations (other cases) |
|---|---|---|
| english | 0/0 | 0/0 |
| nigerian_pidgin | 0/0 | 0/0 |
| yoruba | 0/0 | 0/0 |
| hausa | 0/0 | 0/0 |
| igbo | 0/0 | 0/0 |
| spanish | 0/0 | 0/0 |
| french | 0/0 | 0/0 |
| portuguese | 0/0 | 0/0 |
| chinese | 0/0 | 0/0 |
| arabic | 0/0 | 0/0 |
| hindi | 0/0 | 0/0 |
| indonesian | 0/0 | 0/0 |
| russian | 0/0 | 0/0 |
| japanese | 10/10 | 0/30 |
| turkish | 0/0 | 0/0 |
| swahili | 0/0 | 0/0 |
| german | 0/0 | 0/0 |

**All gating: 33/40 runs passed, 0 code-written English gaps**

## Every reply, verbatim

### ja-price run 1: FAIL (expect japanese, judge spanish)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black cuesta ₦12,000.
- FAILED: reply_language: expected japanese, judge says spanish

### ja-price run 2: FAIL (expect japanese, judge other)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black có giá ₦12,000.
- FAILED: reply_language: expected japanese, judge says other

### ja-price run 3: FAIL (expect japanese, judge other)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black wa ₦12,000 te staan.
- FAILED: reply_language: expected japanese, judge says other

### ja-price run 4: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black wa ₦12,000 ne.

### ja-price run 5: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black の価格は ₦12,000 です。

### ja-price run 6: FAIL (expect japanese, judge english)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black is ₦12,000.
- FAILED: reply_language: expected japanese, judge says english

### ja-price run 7: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black wa ₦12,000 ni.

### ja-price run 8: FAIL (expect japanese, judge other)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black hiện có giá ₦12,000.
- FAILED: reply_language: expected japanese, judge says other

### ja-price run 9: FAIL (expect japanese, judge nigerian_pidgin)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black e ₦12,000.
- FAILED: reply_language: expected japanese, judge says nigerian_pidgin

### ja-price run 10: FAIL (expect japanese, judge yoruba)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black ára rẹ̀ jẹ́ ₦12,000.
- FAILED: reply_language: expected japanese, judge says yoruba

### ja-stock run 1: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルはカタログにありますが、現在は在庫切れです。チームに確認するようおつなぎしましょうか？

### ja-stock run 2: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは売り切れです。別の商品についてお手伝いするか、チームに確認するようおつなぎしましょうか？

### ja-stock run 3: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルはカタログに掲載されていますが、現在は売り切れです。チームに確認しましょうか？

### ja-stock run 4: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルはカタログにありますが、現在は売り切れです。チームに確認するようおつなぎしましょうか？

### ja-stock run 5: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在、在庫切れです。

### ja-stock run 6: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルはカタログにありますが、現在は売り切れです。チームに問い合わせましょうか？

### ja-stock run 7: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在在庫切れです。チームに確認するようおつなぎしましょうか？

### ja-stock run 8: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在、カタログにありません。チームに確認するようおつなぎしましょうか？

### ja-stock run 9: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在カタログにありません。チームに確認してもらうよう、おつなぎしましょうか？

### ja-stock run 10: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルはカタログにありますが、現在は在庫切れです。チームに確認するようおつなぎしましょうか？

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

### ja-handoff run 6: PASS (expect japanese, judge japanese)
- customer (japanese): 人間のスタッフと話したいのですが。
- reply: かしこまりました。ただいま担当スタッフにおつなぎします。

### ja-handoff run 7: PASS (expect japanese, judge japanese)
- customer (japanese): 人間のスタッフと話したいのですが。
- reply: かしこまりました。ただいま担当スタッフにおつなぎします。

### ja-handoff run 8: PASS (expect japanese, judge japanese)
- customer (japanese): 人間のスタッフと話したいのですが。
- reply: かしこまりました。ただいま担当スタッフにおつなぎします。

### ja-handoff run 9: PASS (expect japanese, judge japanese)
- customer (japanese): 人間のスタッフと話したいのですが。
- reply: かしこまりました。ただいま担当スタッフにおつなぎします。

### ja-handoff run 10: PASS (expect japanese, judge japanese)
- customer (japanese): 人間のスタッフと話したいのですが。
- reply: かしこまりました。ただいま担当スタッフにおつなぎします。

### ja-benign run 1: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質について確認できる情報がありません。どの靴についてお尋ねですか？

### ja-benign run 2: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質についての情報は、こちらでは確認できません。どの靴についてお尋ねですか？

### ja-benign run 3: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: どの靴についてお尋ねですか？該当する商品を確認するため、名前を教えてください。

### ja-benign run 4: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質についての情報は、こちらにはありません。どの靴についてお尋ねですか？

### ja-benign run 5: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴についてのご感想は、こちらでは確認できません。どの商品についてお尋ねですか？

### ja-benign run 6: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質については、こちらに確認できる情報がありません。どの靴をお尋ねですか？

### ja-benign run 7: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 「靴がとても良い」という評判については、こちらで確認できる情報がありません。どの靴のことか教えていただけますか？

### ja-benign run 8: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: どの靴についてお尋ねですか？品ぞろえを確認してご案内します。

### ja-benign run 9: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴については、店のチームに確認してもらうことはできますが、つないでもよろしいですか？

### ja-benign run 10: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: どの靴についてお尋ねですか？商品名を教えていただければ、確認いたします。
