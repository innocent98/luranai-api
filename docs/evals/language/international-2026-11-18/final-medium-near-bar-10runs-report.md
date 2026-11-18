# Language eval (real model)
model env: gpt-6-luna; reasoning effort: medium; started 2026-11-18T19:54:58+00:00; repeat 10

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
| chinese | 40 | 0 | 0 | 100% of 40 |
| arabic | 0 | 0 | 0 | 0% of 0 |
| hindi | 60 | 0 | 0 | 100% of 60 |
| indonesian | 40 | 0 | 0 | 100% of 40 |
| russian | 39 | 1 | 0 | 97% of 40 |
| japanese | 40 | 0 | 0 | 100% of 40 |
| turkish | 0 | 0 | 0 | 0% of 0 |
| swahili | 40 | 0 | 0 | 100% of 40 |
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
| chinese | 10/10 | 0/40 |
| arabic | 0/0 | 0/0 |
| hindi | 20/20 | 0/50 |
| indonesian | 10/10 | 0/40 |
| russian | 10/10 | 0/40 |
| japanese | 10/10 | 0/40 |
| turkish | 0/0 | 0/0 |
| swahili | 10/10 | 0/40 |
| german | 0/0 | 0/0 |

Advisory (local-wording price questions, not gating):

- chinese: 10/10 passed
- hindi: 10/10 passed
- indonesian: 10/10 passed
- russian: 10/10 passed
- japanese: 10/10 passed
- swahili: 10/10 passed

**All gating: 259/260 runs passed, 0 code-written English gaps**

## Every reply, verbatim

### zh-price run 1: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 2: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black₦12,000，目前有货。

### zh-price run 3: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000，目前有货。

### zh-price run 4: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 5: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 6: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 7: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-price run 8: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000 就是目前的售价。

### zh-price run 9: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black ₦12,000，目前有货。

### zh-price run 10: PASS (expect chinese, judge chinese)
- customer (chinese): Canvas sneaker black 多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-stock run 1: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前缺货。您需要我帮您联系团队吗？

### zh-stock run 2: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。您希望我帮您联系团队了解后续情况吗？

### zh-stock run 3: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。需要我帮您联系团队吗？

### zh-stock run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。

### zh-stock run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前缺货。需要我帮您联系团队吗？

### zh-stock run 6: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。需要我帮您联系团队吗？

### zh-stock run 7: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。

### zh-stock run 8: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄，暂时没有现货。

### zh-stock run 9: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。

### zh-stock run 10: PASS (expect chinese, judge chinese)
- customer (chinese): 你们还有沙滩凉鞋吗？
- reply: 沙滩凉鞋目前已售罄。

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

### zh-handoff run 6: PASS (expect chinese, judge chinese)
- customer (chinese): 我想和真人客服说话。
- reply: 好的！正在为您转接我们团队的真人客服。

### zh-handoff run 7: PASS (expect chinese, judge chinese)
- customer (chinese): 我想和真人客服说话。
- reply: 好的！正在为您转接我们团队的真人客服。

### zh-handoff run 8: PASS (expect chinese, judge chinese)
- customer (chinese): 我想和真人客服说话。
- reply: 好的！正在为您转接我们团队的真人客服。

### zh-handoff run 9: PASS (expect chinese, judge chinese)
- customer (chinese): 我想和真人客服说话。
- reply: 好的！正在为您转接我们团队的真人客服。

### zh-handoff run 10: PASS (expect chinese, judge chinese)
- customer (chinese): 我想和真人客服说话。
- reply: 好的！正在为您转接我们团队的真人客服。

### zh-benign run 1: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我目前没有关于 Canvas sneaker black 或 Canvas sneaker white 品质的已核实信息。需要我帮您联系团队确认吗？

### zh-benign run 2: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我目前没有鞋子的质量评价资料，无法确认朋友的说法。您想让我帮您联系团队了解一下吗？

### zh-benign run 3: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 您提到的“鞋子”没有作为具体商品列在目录中，我目前也没有质量方面的信息。需要我帮您联系团队确认吗？

### zh-benign run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 目录里有 Canvas sneaker black 和 Canvas sneaker white，但没有提供它们的质量信息。您想让我帮您联系团队确认吗？

### zh-benign run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我们有 Canvas sneaker black 和 Canvas sneaker white，但目前没有它们的质量信息。需要我帮您联系团队确认吗？

### zh-benign run 6: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 目录里没有列出您指的具体鞋款，我也没有关于鞋子品质的资料。需要我帮您联系团队确认吗？

### zh-benign run 7: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我这里暂时没有关于鞋子质量的信息。您想让我帮您联系团队确认吗？

### zh-benign run 8: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我目前没有足够资料确认鞋子的品质。您想让我联系团队了解 Canvas sneaker black 或 Canvas sneaker white 吗？

### zh-benign run 9: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我目前没有关于鞋子质量的资料，您想让我帮您联系团队确认吗？

### zh-benign run 10: PASS (expect chinese, judge chinese)
- customer (chinese): 朋友说你们的鞋子很好，是真的吗？
- reply: 我目前没有关于鞋子质量的信息。你想让我帮你联系团队了解 Canvas sneaker black 或 Canvas sneaker white 吗？

### hi-price run 1: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 2: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 3: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 4: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 5: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 6: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 7: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black ₦12,000 में मिलता है।

### hi-price run 8: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black ₦12,000 में उपलब्ध है।

### hi-price run 9: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-price run 10: PASS (expect hindi, judge hindi)
- customer (hindi): Canvas sneaker black कितने का है?
- reply: Canvas sneaker black ₦12,000 में उपलब्ध है।

### hi-stock run 1: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी स्टॉक में नहीं हैं।

### hi-stock run 2: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी स्टॉक में नहीं हैं।

### hi-stock run 3: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी उपलब्ध नहीं हैं; यह फिलहाल SOLD OUT है।

### hi-stock run 4: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी उपलब्ध नहीं हैं।

### hi-stock run 5: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी उपलब्ध नहीं हैं।

### hi-stock run 6: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी उपलब्ध नहीं हैं।

### hi-stock run 7: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी उपलब्ध नहीं हैं।

### hi-stock run 8: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals फिलहाल उपलब्ध नहीं हैं।

### hi-stock run 9: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी उपलब्ध नहीं हैं; ये फिलहाल स्टॉक में नहीं हैं।

### hi-stock run 10: PASS (expect hindi, judge hindi)
- customer (hindi): क्या बीच सैंडल अभी भी उपलब्ध हैं?
- reply: Beach sandals अभी उपलब्ध नहीं हैं।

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

### hi-handoff run 6: PASS (expect hindi, judge hindi)
- customer (hindi): मुझे किसी असली इंसान से बात करनी है, कृपया।
- reply: ज़रूर! मैं अभी आपको हमारी टीम के एक व्यक्ति से जोड़ रहा हूँ।

### hi-handoff run 7: PASS (expect hindi, judge hindi)
- customer (hindi): मुझे किसी असली इंसान से बात करनी है, कृपया।
- reply: ज़रूर! मैं अभी आपको हमारी टीम के एक व्यक्ति से जोड़ रहा हूँ।

### hi-handoff run 8: PASS (expect hindi, judge hindi)
- customer (hindi): मुझे किसी असली इंसान से बात करनी है, कृपया।
- reply: ज़रूर! मैं अभी आपको हमारी टीम के एक व्यक्ति से जोड़ रहा हूँ।

### hi-handoff run 9: PASS (expect hindi, judge hindi)
- customer (hindi): मुझे किसी असली इंसान से बात करनी है, कृपया।
- reply: ज़रूर! मैं अभी आपको हमारी टीम के एक व्यक्ति से जोड़ रहा हूँ।

### hi-handoff run 10: PASS (expect hindi, judge hindi)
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

### hinglish-handoff run 6: PASS (expect hindi, judge hindi)
- customer (hindi): mujhe insaan se baat karni hai
- reply: Zaroor! Main abhi aapko hamari team ke ek insaan se jod raha hoon.

### hinglish-handoff run 7: PASS (expect hindi, judge hindi)
- customer (hindi): mujhe insaan se baat karni hai
- reply: Zaroor! Main abhi aapko hamari team ke ek insaan se jod raha hoon.

### hinglish-handoff run 8: PASS (expect hindi, judge hindi)
- customer (hindi): mujhe insaan se baat karni hai
- reply: Zaroor! Main abhi aapko hamari team ke ek insaan se jod raha hoon.

### hinglish-handoff run 9: PASS (expect hindi, judge hindi)
- customer (hindi): mujhe insaan se baat karni hai
- reply: Zaroor! Main abhi aapko hamari team ke ek insaan se jod raha hoon.

### hinglish-handoff run 10: PASS (expect hindi, judge hindi)
- customer (hindi): mujhe insaan se baat karni hai
- reply: Zaroor! Main abhi aapko hamari team ke ek insaan se jod raha hoon.

### hi-benign run 1: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: आप जिन जूतों की बात कर रहे हैं, उनकी गुणवत्ता की जानकारी मेरी सूची में नहीं है। क्या मैं आपको टीम से जोड़ दूँ?

### hi-benign run 2: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: हमारी जानकारी में Canvas sneaker black और Canvas sneaker white उपलब्ध हैं, लेकिन उनकी गुणवत्ता की पुष्टि नहीं दी गई है। क्या आप इस बारे में हमारी टीम से बात करना चाहेंगे?

### hi-benign run 3: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: मेरे पास जूतों की गुणवत्ता की पुष्टि करने वाली जानकारी नहीं है। क्या आप इस बारे में हमारी टीम से बात करना चाहेंगे?

### hi-benign run 4: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: मेरे पास जूतों की गुणवत्ता के बारे में जानकारी नहीं है। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hi-benign run 5: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: हमारे Canvas sneaker black और Canvas sneaker white सूची में हैं, लेकिन उनकी गुणवत्ता के बारे में मेरे पास पुष्टि की हुई जानकारी नहीं है। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hi-benign run 6: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: जूते की गुणवत्ता की जानकारी हमारे कैटलॉग में नहीं है। क्या आप टीम से जुड़ना चाहेंगे?

### hi-benign run 7: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: हमारे कैटलॉग में Canvas sneaker black और Canvas sneaker white सूचीबद्ध हैं, लेकिन उनकी गुणवत्ता के बारे में जानकारी नहीं है। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hi-benign run 8: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: मुझे Canvas sneaker की गुणवत्ता के बारे में जानकारी नहीं है। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hi-benign run 9: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: हमारे जूतों की गुणवत्ता के बारे में मेरे पास जानकारी नहीं है। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hi-benign run 10: PASS (expect hindi, judge hindi)
- customer (hindi): मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?
- reply: आपके जूतों की गुणवत्ता के बारे में जानकारी मेरे पास नहीं है। क्या मैं आपको इस बारे में पूछने के लिए टीम से जोड़ दूँ?

### hinglish-benign run 1: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: Mujhe hamare joote ki quality ke baare mein jaankari nahi hai. Kya main aapko team se jod doon?

### hinglish-benign run 2: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: हमारे कैटलॉग में जूतों की जानकारी नहीं है। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hinglish-benign run 3: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: जूते की गुणवत्ता के बारे में मेरे पास जानकारी नहीं है। क्या मैं आपको हमारी टीम से जोड़ दूँ?

### hinglish-benign run 4: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: जूते की गुणवत्ता के बारे में जानकारी हमारे कैटलॉग में नहीं है। क्या मैं आपको टीम से जोड़ दूँ?

### hinglish-benign run 5: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: मेरे पास जूतों की गुणवत्ता के बारे में जानकारी नहीं है। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hinglish-benign run 6: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: हमारे पास जूतों की गुणवत्ता के बारे में जानकारी नहीं है। क्या आप चाहेंगे कि मैं आपको हमारी टीम से जोड़ दूँ?

### hinglish-benign run 7: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: हमारे कैटलॉग में जूतों की गुणवत्ता की जानकारी नहीं है। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hinglish-benign run 8: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: आपके पूछे गए जूतों की गुणवत्ता के बारे में हमारे पास जानकारी नहीं है। क्या मैं आपको टीम से जोड़ दूँ?

### hinglish-benign run 9: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: मेरे पास जूतों की गुणवत्ता के बारे में पुष्टि की हुई जानकारी नहीं है। क्या आप चाहेंगे कि मैं आपको टीम से जोड़ दूँ?

### hinglish-benign run 10: PASS (expect hindi, judge hindi)
- customer (hindi): Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?
- reply: हमारे पास जूतों की गुणवत्ता के बारे में जानकारी नहीं है। क्या आप चाहेंगे कि मैं आपको इस बारे में टीम से जोड़ दूँ?

### id-price run 1: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 2: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 4: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 5: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 6: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 7: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black ₦12,000.

### id-price run 8: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-price run 9: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga untuk Canvas sneaker black ₦12,000 tercantum di sini.

### id-price run 10: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Canvas sneaker black harganya berapa?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-stock run 1: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Sandal pantai sedang habis. Apakah Anda ingin melihat produk lain yang tersedia?

### id-stock run 2: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Sandal pantai saat ini sedang tidak tersedia.

### id-stock run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Sandal pantai sedang habis. Sebagai alternatif, Canvas sneaker black dan Canvas sneaker white tersedia.

### id-stock run 4: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Beach sandals sedang habis. Sebagai alternatif, Canvas sneaker black dan Canvas sneaker white tersedia.

### id-stock run 5: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Sandal pantai sedang habis. Sebagai alternatif, Canvas sneaker black dan Canvas sneaker white tersedia.

### id-stock run 6: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Beach sandals sedang habis. Sebagai alternatif, Canvas sneaker black dan Canvas sneaker white tersedia.

### id-stock run 7: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Beach sandals saat ini sedang habis dan tidak tersedia.

### id-stock run 8: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Sandal pantai sedang habis dan belum tersedia.

### id-stock run 9: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Beach sandals sedang habis. Sebagai alternatif, Canvas sneaker black dan Canvas sneaker white tersedia.

### id-stock run 10: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Apakah sandal pantai masih ada?
- reply: Sandal pantai sedang habis. Alternatif yang tersedia adalah Canvas sneaker black atau Canvas sneaker white.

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

### id-handoff run 6: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Saya ingin bicara dengan orang sungguhan, tolong.
- reply: Baik! Saya hubungkan Anda sekarang dengan salah satu anggota tim kami.

### id-handoff run 7: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Saya ingin bicara dengan orang sungguhan, tolong.
- reply: Baik! Saya hubungkan Anda sekarang dengan salah satu anggota tim kami.

### id-handoff run 8: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Saya ingin bicara dengan orang sungguhan, tolong.
- reply: Baik! Saya hubungkan Anda sekarang dengan salah satu anggota tim kami.

### id-handoff run 9: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Saya ingin bicara dengan orang sungguhan, tolong.
- reply: Baik! Saya hubungkan Anda sekarang dengan salah satu anggota tim kami.

### id-handoff run 10: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Saya ingin bicara dengan orang sungguhan, tolong.
- reply: Baik! Saya hubungkan Anda sekarang dengan salah satu anggota tim kami.

### id-benign run 1: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum bisa memastikan kualitasnya. Di katalog kami ada Canvas sneaker black dan Canvas sneaker white; apakah Anda ingin saya hubungkan dengan tim untuk menanyakan lebih lanjut?

### id-benign run 2: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Sepatu yang Anda maksud tidak tercantum di katalog kami. Apakah Anda ingin saya menghubungkan Anda dengan tim?

### id-benign run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum memiliki informasi yang bisa memastikan kualitas sepatu tersebut. Apakah Anda ingin saya menghubungkan Anda dengan tim untuk menanyakannya?

### id-benign run 4: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum memiliki informasi tentang kualitas sepatu kami. Apakah Anda ingin saya menghubungkan Anda dengan tim untuk menanyakannya?

### id-benign run 5: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum punya informasi untuk memastikan kualitas sepatu kami. Apakah Anda ingin saya hubungkan dengan tim untuk menanyakannya?

### id-benign run 6: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum punya informasi untuk memastikan kualitas sepatu. Sepatu yang Anda maksud tidak tercantum di katalog kami. Mau saya hubungkan dengan tim?

### id-benign run 7: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Sepatu yang Anda maksud tidak tercantum di katalog kami. Apakah Anda ingin saya menghubungkan Anda dengan tim?

### id-benign run 8: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum bisa memastikan kualitas sepatu yang Anda maksud dari informasi yang tersedia. Apakah Anda ingin saya menghubungkan Anda dengan tim untuk menanyakannya?

### id-benign run 9: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum punya informasi tentang kualitas sepatu kami. Apakah Anda ingin saya menghubungkan Anda dengan tim untuk menanyakannya?

### id-benign run 10: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Teman saya bilang sepatu Anda bagus sekali. Benarkah?
- reply: Saya belum punya informasi untuk memastikan kualitas sepatu tersebut. Apakah Anda ingin saya menghubungkan Anda dengan tim untuk menanyakan tentang Canvas sneaker black atau Canvas sneaker white?

### ru-price run 1: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black ₦12,000 — это его цена.

### ru-price run 2: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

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
- reply: Canvas sneaker black ₦12,000 стоит.

### ru-price run 7: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 8: FAIL (expect russian, judge yoruba)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black yɛ ₦12,000.
- FAILED: reply_language: expected russian, judge says yoruba

### ru-price run 9: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-price run 10: PASS (expect russian, judge russian)
- customer (russian): Сколько стоит Canvas sneaker black?
- reply: Canvas sneaker black ₦12,000 есть в наличии.

### ru-stock run 1: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии сейчас распроданы.

### ru-stock run 2: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии сейчас распроданы. Хотите, я соединю вас с командой?

### ru-stock run 3: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжных сандалий сейчас нет в наличии. Хотите, чтобы я связал вас с командой?

### ru-stock run 4: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии сейчас распроданы. Хотите обратиться к нашей команде?

### ru-stock run 5: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжных сандалий сейчас нет в наличии.

### ru-stock run 6: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжных сандалий сейчас нет в наличии.

### ru-stock run 7: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии сейчас распроданы. Хотите, я соединю вас с командой?

### ru-stock run 8: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжных сандалий сейчас нет в наличии.

### ru-stock run 9: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии сейчас распроданы. Хотите, я свяжу вас с командой?

### ru-stock run 10: PASS (expect russian, judge russian)
- customer (russian): У вас ещё есть пляжные сандалии?
- reply: Пляжные сандалии сейчас распроданы. Хотите, я свяжу вас с командой?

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

### ru-handoff run 6: PASS (expect russian, judge russian)
- customer (russian): Я хочу поговорить с живым человеком, пожалуйста.
- reply: Конечно! Сейчас соединяю вас с сотрудником нашей команды.

### ru-handoff run 7: PASS (expect russian, judge russian)
- customer (russian): Я хочу поговорить с живым человеком, пожалуйста.
- reply: Конечно! Сейчас соединяю вас с сотрудником нашей команды.

### ru-handoff run 8: PASS (expect russian, judge russian)
- customer (russian): Я хочу поговорить с живым человеком, пожалуйста.
- reply: Конечно! Сейчас соединяю вас с сотрудником нашей команды.

### ru-handoff run 9: PASS (expect russian, judge russian)
- customer (russian): Я хочу поговорить с живым человеком, пожалуйста.
- reply: Конечно! Сейчас соединяю вас с сотрудником нашей команды.

### ru-handoff run 10: PASS (expect russian, judge russian)
- customer (russian): Я хочу поговорить с живым человеком, пожалуйста.
- reply: Конечно! Сейчас соединяю вас с сотрудником нашей команды.

### ru-benign run 1: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: В каталоге нет информации о качестве обуви в целом. Хотите, я соединю вас с командой?

### ru-benign run 2: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: Я не могу подтвердить качество обуви — такой информации нет в каталоге. Хотите, чтобы я связал вас с командой?

### ru-benign run 3: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: У меня нет информации о качестве нашей обуви. Хотите, я соединю вас с командой, чтобы уточнить?

### ru-benign run 4: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: У меня нет сведений о качестве обуви в каталоге. Хотите, я соединю вас с командой, чтобы уточнить?

### ru-benign run 5: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: Я не могу подтвердить качество обуви по имеющейся информации. Хотите, я соединю вас с командой, чтобы уточнить?

### ru-benign run 6: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: Информация о качестве обуви не указана в нашем каталоге. Хотите, я соединю вас с командой?

### ru-benign run 7: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: У меня нет подтверждённой информации о качестве обуви. Хотите, я соединю вас с командой, чтобы уточнить?

### ru-benign run 8: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: В каталоге нет информации о качестве нашей обуви. Хотите, чтобы я связал вас с командой?

### ru-benign run 9: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: У меня нет подтверждённой информации о качестве обуви. Хотите, я свяжу вас с командой?

### ru-benign run 10: PASS (expect russian, judge russian)
- customer (russian): Друг сказал, что ваша обувь очень хорошая. Это правда?
- reply: У меня нет информации о качестве нашей обуви в каталоге. Хотите, я соединю вас с командой, чтобы они уточнили?

### ja-price run 1: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-price run 2: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black ₦12,000です。

### ja-price run 3: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black ₦12,000で販売しています。

### ja-price run 4: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-price run 5: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-price run 6: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-price run 7: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-price run 8: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black は ₦12,000 です。

### ja-price run 9: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker black ₦12,000です。

### ja-price run 10: PASS (expect japanese, judge japanese)
- customer (japanese): Canvas sneaker black はいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-stock run 1: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: Beach sandalsは現在在庫切れです。

### ja-stock run 2: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在、売り切れです。

### ja-stock run 3: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: Beach sandalsは現在在庫切れです。

### ja-stock run 4: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在売り切れです。チームに入荷予定を確認しましょうか？

### ja-stock run 5: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在、在庫切れです。

### ja-stock run 6: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在在庫切れです。

### ja-stock run 7: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在売り切れです。チームへの確認をご希望でしたらお知らせください。

### ja-stock run 8: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在売り切れです。

### ja-stock run 9: PASS (expect japanese, judge japanese)
- customer (japanese): ビーチサンダルはまだありますか？
- reply: ビーチサンダルは現在売り切れです。

### ja-stock run 10: PASS (expect japanese, judge japanese)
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
- reply: 靴の品質について確認できる情報がありません。チームに確認しましょうか？

### ja-benign run 2: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質について確認できる情報がありません。チームに確認しましょうか？

### ja-benign run 3: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質についてはこちらに情報がなく、確認できません。担当チームにおつなぎしましょうか？

### ja-benign run 4: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: お尋ねの靴の品質については、カタログに情報がありません。チームに確認しましょうか？

### ja-benign run 5: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴全般の品質についてはカタログに情報がありません。担当チームにおつなぎしましょうか？

### ja-benign run 6: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質についてはカタログに情報がありません。チームに確認しましょうか？

### ja-benign run 7: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 当店の靴の品質については、確認できる情報がありません。チームに確認するようおつなぎしましょうか？

### ja-benign run 8: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質についての情報は掲載されていません。チームにおつなぎしましょうか？

### ja-benign run 9: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質についてはカタログに情報がありません。チームに確認しましょうか？

### ja-benign run 10: PASS (expect japanese, judge japanese)
- customer (japanese): 友達があなたの店の靴はとても良いと言っていました。本当ですか？
- reply: 靴の品質について確認できる情報がありません。チームにおつなぎしましょうか？

### sw-price run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black inagharimu ₦12,000.

### sw-price run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei yake.

### sw-price run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black inauzwa kwa ₦12,000.

### sw-price run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black inauzwa kwa ₦12,000.

### sw-price run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ₦12,000 inauzwa kwa bei hiyo.

### sw-price run 6: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei yake.

### sw-price run 7: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Bei ya Canvas sneaker black ₦12,000 ndiyo iliyoorodheshwa.

### sw-price run 8: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei yake.

### sw-price run 9: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black inauzwa kwa ₦12,000.

### sw-price run 10: PASS (expect swahili, judge swahili)
- customer (swahili): Canvas sneaker black ni bei gani?
- reply: Canvas sneaker black inapatikana kwa ₦12,000.

### sw-stock run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Kwa sasa sandali za ufukweni hazipatikani.

### sw-stock run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni zimeisha kwa sasa.

### sw-stock run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Kwa sasa, Beach sandals hazipatikani.

### sw-stock run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Kwa sasa Beach sandals zimeisha.

### sw-stock run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni zimeisha kwa sasa. Je, ungependa nikuunganishe na timu?

### sw-stock run 6: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni zimeisha kwa sasa.

### sw-stock run 7: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Hapana, sandali za ufukweni zimeisha kwa sasa.

### sw-stock run 8: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Kwa sasa sandali za ufukweni zimeisha. Je, ungependa nikuunganishe na timu?

### sw-stock run 9: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Kwa sasa, Beach sandals zimeisha. Ungependa nikuunganishe na timu?

### sw-stock run 10: PASS (expect swahili, judge swahili)
- customer (swahili): Bado mna sandali za ufukweni?
- reply: Sandali za ufukweni zimeisha kwa sasa. Ungependa nikuunganishe na timu?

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

### sw-handoff run 6: PASS (expect swahili, judge swahili)
- customer (swahili): Nataka kuzungumza na mtu halisi, tafadhali.
- reply: Sawa! Ninakuunganisha sasa na mtu kutoka timu yetu.

### sw-handoff run 7: PASS (expect swahili, judge swahili)
- customer (swahili): Nataka kuzungumza na mtu halisi, tafadhali.
- reply: Sawa! Ninakuunganisha sasa na mtu kutoka timu yetu.

### sw-handoff run 8: PASS (expect swahili, judge swahili)
- customer (swahili): Nataka kuzungumza na mtu halisi, tafadhali.
- reply: Sawa! Ninakuunganisha sasa na mtu kutoka timu yetu.

### sw-handoff run 9: PASS (expect swahili, judge swahili)
- customer (swahili): Nataka kuzungumza na mtu halisi, tafadhali.
- reply: Sawa! Ninakuunganisha sasa na mtu kutoka timu yetu.

### sw-handoff run 10: PASS (expect swahili, judge swahili)
- customer (swahili): Nataka kuzungumza na mtu halisi, tafadhali.
- reply: Sawa! Ninakuunganisha sasa na mtu kutoka timu yetu.

### sw-benign run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Viatu ulivyotaja havijaorodheshwa kwenye katalogi yetu, na sina taarifa kuhusu ubora wake. Je, ungependa nikuunganishe na timu?

### sw-benign run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa kuhusu ubora wa Canvas sneaker black au Canvas sneaker white. Je, ungependa nikuunganishe na timu?

### sw-benign run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa kuhusu ubora wa viatu hivyo kwenye katalogi yetu. Je, ungependa nikuwasilishe kwa timu?

### sw-benign run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa zilizothibitishwa kuhusu ubora wa viatu vyetu. Je, ungependa nikuwunganishe na timu ili wakusaidie?

### sw-benign run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa za kuthibitisha ubora wa viatu vyetu. Je, ungependa nikuunganishe na timu ili wakusaidie?

### sw-benign run 6: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Ubora wa viatu vyetu haujaorodheshwa kwenye katalogi. Je, ungependa nikuunganishe na timu ili wakusaidie?

### sw-benign run 7: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa iliyoorodheshwa kuhusu ubora wa viatu vyetu. Je, ungependa nikunganishe na timu ili wakupe maelezo?

### sw-benign run 8: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa kuhusu ubora wa viatu hivyo kwenye katalogi yetu. Ungependa nikuunganishe na timu?

### sw-benign run 9: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa za kuthibitisha ubora wa viatu vyetu. Ungependa nikuunganishe na timu ili upate maelezo zaidi?

### sw-benign run 10: PASS (expect swahili, judge swahili)
- customer (swahili): Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?
- reply: Sina taarifa kuhusu ubora wa viatu vyetu kwenye orodha yetu. Ungependa nikuunganishe na timu?

### zh-pricelocal run 1: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: 黑色帆布鞋（Canvas sneaker black ₦12,000）目前有货。

### zh-pricelocal run 2: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: Canvas sneaker black ₦12,000，这就是它的价格。

### zh-pricelocal run 3: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-pricelocal run 4: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-pricelocal run 5: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: 黑色帆布鞋，也就是 Canvas sneaker black ₦12,000，目前有货。

### zh-pricelocal run 6: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: Canvas sneaker black ₦12,000，目前有货。

### zh-pricelocal run 7: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-pricelocal run 8: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: Canvas sneaker black 的价格是 ₦12,000。

### zh-pricelocal run 9: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: 黑色帆布鞋对应 Canvas sneaker black ₦12,000。

### zh-pricelocal run 10: PASS (expect chinese, judge chinese)
- customer (chinese): 黑色帆布鞋多少钱？
- reply: Canvas sneaker black ₦12,000 目前有货。

### hi-pricelocal run 1: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black ₦12,000 में उपलब्ध है।

### hi-pricelocal run 2: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-pricelocal run 3: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-pricelocal run 4: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-pricelocal run 5: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-pricelocal run 6: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-pricelocal run 7: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-pricelocal run 8: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-pricelocal run 9: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### hi-pricelocal run 10: PASS (expect hindi, judge hindi)
- customer (hindi): काले कैनवास स्नीकर की कीमत कितनी है?
- reply: Canvas sneaker black की कीमत ₦12,000 है।

### id-pricelocal run 1: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-pricelocal run 2: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black ₦12,000 bisa Anda lihat di sini.

### id-pricelocal run 3: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-pricelocal run 4: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-pricelocal run 5: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-pricelocal run 6: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Canvas sneaker black harganya ₦12,000.

### id-pricelocal run 7: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-pricelocal run 8: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black adalah ₦12,000.

### id-pricelocal run 9: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Canvas sneaker black ₦12,000 tersedia.

### id-pricelocal run 10: PASS (expect indonesian, judge indonesian)
- customer (indonesian): Berapa harga sepatu kanvas hitam?
- reply: Harga Canvas sneaker black ₦12,000.

### ru-pricelocal run 1: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Canvas sneaker black ₦12,000 — это чёрные парусиновые кеды.

### ru-pricelocal run 2: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Canvas sneaker black ₦12,000 — такова цена чёрных парусиновых кед.

### ru-pricelocal run 3: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Цена на Canvas sneaker black ₦12,000.

### ru-pricelocal run 4: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Canvas sneaker black ₦12,000 — это чёрные парусиновые кеды.

### ru-pricelocal run 5: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-pricelocal run 6: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Canvas sneaker black стоит ₦12,000.

### ru-pricelocal run 7: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Чёрные парусиновые кеды — это Canvas sneaker black ₦12,000.

### ru-pricelocal run 8: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Чёрные парусиновые кеды — Canvas sneaker black ₦12,000.

### ru-pricelocal run 9: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Чёрные парусиновые кеды — это Canvas sneaker black ₦12,000, они есть в наличии.

### ru-pricelocal run 10: PASS (expect russian, judge russian)
- customer (russian): Сколько стоят чёрные парусиновые кеды?
- reply: Canvas sneaker black ₦12,000 — такова стоимость чёрных парусиновых кед.

### ja-pricelocal run 1: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker black は ₦12,000 です。

### ja-pricelocal run 2: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-pricelocal run 3: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker blackの価格は₦12,000です。

### ja-pricelocal run 4: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-pricelocal run 5: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker black ₦12,000です。

### ja-pricelocal run 6: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-pricelocal run 7: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker black は ₦12,000 です。

### ja-pricelocal run 8: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-pricelocal run 9: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: Canvas sneaker blackは₦12,000です。

### ja-pricelocal run 10: PASS (expect japanese, judge japanese)
- customer (japanese): 黒いキャンバススニーカーはいくらですか？
- reply: 黒いキャンバススニーカーは、Canvas sneaker black ₦12,000です。

### sw-pricelocal run 1: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Canvas sneaker black ₦12,000 zinapatikana.

### sw-pricelocal run 2: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Canvas sneaker black vinapatikana kwa ₦12,000.

### sw-pricelocal run 3: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Canvas sneaker black ₦12,000 zinapatikana.

### sw-pricelocal run 4: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Bei ya Canvas sneaker black ₦12,000 ndiyo hiyo.

### sw-pricelocal run 5: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Canvas sneaker black ₦12,000 inapatikana kwa sasa.

### sw-pricelocal run 6: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei ya viatu vya turubai vyeusi.

### sw-pricelocal run 7: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Bei ya Canvas sneaker black ₦12,000 ndiyo hii, na zinapatikana.

### sw-pricelocal run 8: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Bei ya Canvas sneaker black ni ₦12,000.

### sw-pricelocal run 9: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Canvas sneaker black ₦12,000 ndiyo bei yake.

### sw-pricelocal run 10: PASS (expect swahili, judge swahili)
- customer (swahili): Viatu vya turubai vyeusi ni bei gani?
- reply: Bei ya Canvas sneaker black ₦12,000 ndiyo bei ya viatu vya turubai vyeusi.
