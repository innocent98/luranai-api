"""The non-English "I want a human" phrase table (`app/services/human_request_lexicon.py`) and the
two decisions built on it: `RAGService.should_escalate` and `is_explicit_human_request` (voice).
Yoruba, Hausa, Igbo and Pidgin phrases are not native-reviewed."""

from types import SimpleNamespace

import pytest

from app.db.models.conversation import EscalationAction
from app.services.human_request_lexicon import (
    HANDOFF_CONFIRMATION,
    handoff_confirmation,
    fold,
    human_request_language,
)
from app.services.rag_service import RAGService

ASKS = [
    # Pidgin, incl. code-mixed
    ("I wan talk to person", "pidgin"),
    ("Abeg, I wan talk to real person, no be robot.", "pidgin"),
    ("abeg give me human", "pidgin"),
    ("Abeg connect me to somebody wey fit help", "pidgin"),
    ("I wan speak with agent abeg", "pidgin"),
    ("make I talk to oga abeg", "pidgin"),
    ("this one no be bot abeg", "pidgin"),
    ("i no want robot", "pidgin"),
    # Yoruba
    ("Mo fẹ́ bá ènìyàn gidi sọ̀rọ̀, jọ̀ọ́.", "yoruba"),
    ("mo fe ba osise soro", "yoruba"),
    ("Ẹ so mi pọ̀ mọ́ òṣìṣẹ́ yín", "yoruba"),
    ("Mo nilo oluranlowo", "yoruba"),
    # Hausa
    ("Ina so in yi magana da mutum na gaske, don Allah.", "hausa"),
    ("Ina son magana da ma'aikaci", "hausa"),
    ("Ka hada ni da wani mutum", "hausa"),
    ("don Allah ina bukatar mutum na gaske", "hausa"),
    # Igbo
    ("Achọrọ m ikwu okwu na mmadụ n'ezie, biko.", "igbo"),
    ("Biko jikọọ m na onye ọrụ", "igbo"),
    ("achoro m ikwu okwu na onye oru", "igbo"),
    ("Ọ bụ mmadụ n'ezie ka m chọrọ", "igbo"),
    # Spanish
    ("Quiero hablar con una persona real, por favor.", "spanish"),
    ("¿Me pueden pasar con un agente humano?", "spanish"),
    ("necesito hablar con alguien", "spanish"),
    ("Por favor, conéctame con un asesor", "spanish"),
    # French
    ("Je voudrais parler à une vraie personne, s'il vous plaît.", "french"),
    ("Pouvez-vous me passer un conseiller ?", "french"),
    ("je veux parler avec un humain", "french"),
    ("Mettez-moi en relation avec le service client", "french"),
    # Portuguese (Brazil, Portugal)
    ("Quero falar com uma pessoa de verdade, por favor.", "portuguese"),
    ("Gostaria de falar com um assistente humano, por favor.", "portuguese"),
    ("Pode transferir-me para um atendente?", "portuguese"),
    ("Preciso de falar com uma pessoa a sério", "portuguese"),
    # German
    ("Ich möchte bitte mit einem echten Menschen sprechen.", "german"),
    ("Verbinden Sie mich mit einem Mitarbeiter", "german"),
    ("kann ich mit jemandem sprechen?", "german"),
    ("Ich will einen menschlichen Mitarbeiter", "german"),
    # Swahili
    ("Nataka kuzungumza na mtu halisi, tafadhali.", "swahili"),
    ("Naomba kuwasiliana na mhudumu", "swahili"),
    ("Nahitaji huduma kwa wateja", "swahili"),
    # Chinese (no spaces)
    ("我想和真人客服说话。", "chinese"),
    ("转人工", "chinese"),
    ("请帮我转接人工客服", "chinese"),
    ("我要跟工作人员沟通", "chinese"),
    ("我想联系客服", "chinese"),
    # Arabic, with and without diacritics
    ("أريد التحدث مع شخص حقيقي من فضلك.", "arabic"),
    ("اريد التحدث مع موظف", "arabic"),
    ("أُرِيدُ التَّحَدُّثَ مَعَ مُوَظَّفٍ", "arabic"),
    ("هل يمكنني التواصل مع خدمة العملاء؟", "arabic"),
    ("حولني إلى شخص حقيقي", "arabic"),
    # Hindi (Devanagari) and Hinglish (Latin script)
    ("मुझे किसी असली इंसान से बात करनी है, कृपया।", "hindi"),
    ("मैं एजेंट से बात करना चाहता हूँ", "hindi"),
    ("कस्टमर केयर से बात कराइए", "hindi"),
    ("mujhe insaan se baat karni hai", "hinglish"),
    ("Mujhe kisi agent se baat karni hai please", "hinglish"),
    ("please connect me to a real insaan", "hinglish"),
    # Indonesian
    ("Saya ingin bicara dengan orang sungguhan, tolong.", "indonesian"),
    ("Tolong hubungkan saya dengan petugas", "indonesian"),
    ("Saya mau bicara sama manusia asli", "indonesian"),
    # Russian
    ("Я хочу поговорить с живым человеком, пожалуйста.", "russian"),
    ("Соедините меня с оператором", "russian"),
    ("Можно связаться с сотрудником?", "russian"),
    # Japanese
    ("人間のスタッフと話したいのですが。", "japanese"),
    ("オペレーターにつないでください", "japanese"),
    ("担当者と話したいです", "japanese"),
    ("本物の人と話したいです。", "japanese"),
    # Turkish
    ("Gerçek bir insanla konuşmak istiyorum, lütfen.", "turkish"),
    ("Beni bir temsilciye bağlayın", "turkish"),
    ("Müşteri hizmetleriyle görüşmek istiyorum", "turkish"),
]

ORDINARY = [
    "How much be the black canvas sneaker?",
    "Wetin una dey sell, and una dey fix phone?",
    "Person wey buy this sneaker before talk say e good. Na true?",
    "I wan buy am for my brother",
    "make I come collect am tomorrow",
    "Èló ni sneaker canvas dúdú náà?",
    "Ẹnìkan sọ fún mi pé bàtà yín dára. Ṣé òótọ́ ni?",
    "Kí ni ẹ ń tà, ṣé ẹ ń tún fóònù ṣe?",
    "Nawa ne farashin takalmin canvas?",
    "Wani mutum ya gaya mini takalmanku suna da kyau. Gaskiya ne?",
    "Me kuke sayarwa, kuma kuna gyaran waya?",
    "Ego ole bụ sneaker canvas ojii ahụ?",
    "Otu mmadụ gwara m na akpụkpọ ụkwụ unu dị mma. Ọ bụ eziokwu?",
    "Gịnị ka unu na-ere, ọ bụkwa unu na-arụzi ekwentị?",
    "Ị ka nwere beach sandals?",
    "Beach sandals still dey? Abi dem don finish?",
    "ok thanks",
    # international ordinary messages
    "¿Cuánto cuesta la zapatilla de lona negra?",
    "Un amigo me dijo que sus zapatillas son muy buenas. ¿Es verdad?",
    "Combien coûte la basket en toile noire ?",
    "Un ami m'a dit que vos baskets sont très bien. C'est vrai ?",
    "Quanto custa o tênis de lona preto?",
    "Um amigo disse que o tênis de vocês é muito bom. É verdade?",
    "Wie viel kostet der schwarze Canvas-Sneaker?",
    "Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?",
    "Viatu vya turubai vyeusi ni bei gani?",
    "Rafiki yangu alisema viatu vyenu ni vizuri sana. Ni kweli?",
    "黑色帆布鞋多少钱？",
    "朋友说你们的鞋子很好，是真的吗？",
    "你们的人工智能客服怎么样？",
    "请问客服电话是多少？",
    "这是真人秀的同款吗？",
    "كم سعر حذاء القماش الأسود؟",
    "मेरे दोस्त ने बताया कि आपके जूते बहुत अच्छे हैं। क्या यह सच है?",
    "Canvas sneaker black कितने का है?",
    "Mere dost ne bataya ki aapke joote bahut achhe hain. Kya yeh sach hai?",
    "Berapa harga sepatu kanvas hitam?",
    "Banyak orang bilang sepatu ini bagus. Benarkah?",
    "Друг сказал, что ваша обувь очень хорошая. Это правда?",
    "Один человек сказал мне, что кеды удобные. Сколько стоят?",
    "友達があなたの店の靴はとても良いと言っていました。本当ですか？",
    "スタッフと話した人がここの靴は良いと言っていました。",
    "黒いキャンバススニーカーはいくらですか？",
    "Bir arkadaşım ayakkabılarınızın çok iyi olduğunu söyledi. Doğru mu?",
    "İnsanlar bu ayakkabıyı çok seviyor, fiyatı ne kadar?",
    "قال لي صديق إن أحذيتكم جيدة جدا. هل هذا صحيح؟",
    "هل ما زالت لديكم صنادل الشاطئ؟",
]


@pytest.mark.parametrize("text,lang", ASKS)
def test_human_requests_are_found_in_their_language(text, lang):
    assert human_request_language(text) == lang


@pytest.mark.parametrize("text", ORDINARY)
def test_ordinary_messages_do_not_ask_for_a_human(text):
    assert human_request_language(text) is None
    assert not RAGService.is_explicit_human_request(text)


@pytest.mark.parametrize("text,lang", ASKS)
def test_voice_and_chat_decisions_use_the_table(text, lang):
    assert RAGService.is_explicit_human_request(text)
    config = SimpleNamespace(escalation_keywords=[])
    decision = RAGService(None).should_escalate(text, config, retrieved_chunks_count=3)
    assert decision.action == EscalationAction.AUTO_ESCALATE


def test_english_behaviour_is_unchanged():
    assert RAGService.is_explicit_human_request("I want to speak to a real person please.")
    assert not RAGService.is_explicit_human_request("thanks, that is great")
    assert human_request_language("I want to speak to a real person please.") is None


def test_igbo_okwu_is_not_swallowed_by_the_english_closing_words():
    # "okwu" contains "ok": the English satisfaction short-circuit must not eat the request
    assert RAGService.is_explicit_human_request("achoro m ikwu okwu na mmadu nezie")


def test_fold_removes_accents_dots_and_apostrophes():
    assert fold("ẹ jọ̀ọ́ ma'aikaci ƙarfe ɗaya") == "e joo maaikaci karfe daya"


def test_every_language_has_a_confirmation_line():
    langs = {lang for _, lang in ASKS}
    assert langs <= set(HANDOFF_CONFIRMATION)
    assert all(HANDOFF_CONFIRMATION.values())
    for text, _ in ASKS:
        assert handoff_confirmation(text) or human_request_language(text) is None


def test_portuguese_confirmation_follows_brazil_or_portugal_wording():
    br = handoff_confirmation("Quero falar com uma pessoa de verdade, por favor.")
    pt = handoff_confirmation("Gostaria de falar com um assistente humano, por favor.")
    assert br == HANDOFF_CONFIRMATION["portuguese"]
    assert pt == HANDOFF_CONFIRMATION["portuguese_pt"]
    assert br != pt


def test_english_and_unmatched_text_get_no_translated_line():
    assert handoff_confirmation("I want to speak to a real person please.") is None
    assert handoff_confirmation("How much is it?") is None


@pytest.mark.parametrize(
    "text",
    [
        "इंसान" + " क" * 190,
        "बात" + "क" * 395,
        "इंसान " + "क" * 390,
        "talk " + "a " * 190,
        "hablar " + "con " * 95,
        "话" * 400,
        "つ" * 400,
        "مع " * 130,
    ],
)
def test_worst_case_inputs_are_fast(text):
    # the folded text is capped at 400 characters; no pattern may backtrack badly on it
    import time

    start = time.perf_counter()
    human_request_language(text)
    assert time.perf_counter() - start < 0.5
