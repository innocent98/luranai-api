"""Does the customer ask for a human? One phrase table for Nigerian Pidgin, Yoruba, Hausa and Igbo.

`RAGService.should_escalate` (every chat channel) and `RAGService.is_explicit_human_request` (voice)
both decide through `RAGService._matches_human_request`, which asks this module for the non-English
part; the English phrases stay in `RAGService._HUMAN_REQUEST_PATTERNS`. Like `app/offerings/lexicon.py`
this is a data table with its own test table (`tests/unit/test_human_request_lexicon.py`): extend it from
real misses.

A phrase needs a TALK/CONNECT verb and a PERSON noun in that order and close together, so "person wey
buy am before talk say e good", "ọmọ mi ní ènìyàn" or "mmadụ ole" do not fire. Pidgin, Yoruba, Hausa and
Igbo entries come from published usage and have NOT had a native-speaker review. Matching runs on
folded text: lower-cased, accents and dots under letters removed, apostrophes removed.
"""

import re
import unicodedata

_MAX_CHARS = 400
_EXTRA = {
    "ƙ": "k",
    "ɗ": "d",
    "ɓ": "b",
    "ʼ": "",
    "’": "",
    "'": "",
    "`": "",
    "ß": "ss",
    "ı": "i",
    "ى": "ي",
    "ـ": "",  # German sharp s; Arabic alef maqsura; tatweel
}


def fold(text: str | None, limit: int | None = _MAX_CHARS) -> str:
    """Lower-cased, accents / dots under letters / Arabic diacritics removed, apostrophes removed."""
    decomposed = unicodedata.normalize("NFKD", (text or "")[:limit].lower())
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return "".join(_EXTRA.get(c, c) for c in stripped)


# the two broad Pidgin phrases ("talk to person") are also plain English: they count as Pidgin only
# next to a Pidgin word, so an English customer keeps the English reply and confirmation line
_PIDGIN_WORD = r"^(?=.*\b(?:abeg|wan|dey|wetin|oga|una|na|sef|wahala|make\s+i)\b).*?"

_GAP = r"(?:\W+\w+){0,4}?\W+"  # up to four filler words between the verb and the noun

# (language, regex on folded text)
HUMAN_REQUEST: list[tuple[str, str]] = [
    # Nigerian Pidgin, including code-mixed forms ("I wan talk to person", "abeg give me human")
    (
        "pidgin",
        rf"{_PIDGIN_WORD}\b(?:talk|speak|chat|reason)\b{_GAP}(?:to|with|wit)\b{_GAP}(?:a\s+|one\s+)?"
        r"(?:real\s+)?(?:person|persin|human|somebody|somebodi|oga|madam|staff|agent|owner)\b",
    ),
    (
        "pidgin",
        rf"{_PIDGIN_WORD}\b(?:give|connect|put|carry|link)\s+me\b{_GAP}(?:to\s+|with\s+|through\s+to\s+)?"
        r"(?:a\s+|one\s+|any\s+)?(?:real\s+)?(?:human|person|persin|somebody|agent|staff)\b",
    ),
    (
        "pidgin",
        r"\bno\s+be\s+(?:a\s+)?(?:robot|bot|machine)\b|\bi\s+no\s+want\s+(?:robot|bot|ai)\b",
    ),
    (
        "pidgin",
        r"\b(?:i|we)\s+(?:wan|want)\s+(?:a\s+|one\s+)?(?:real\s+)?(?:human|person|persin)\b",
    ),
    # Yoruba ("mo fẹ́ bá ènìyàn gidi sọ̀rọ̀", "ẹ so mi pọ̀ mọ́ òṣìṣẹ́")
    ("yoruba", r"\bba\s+(?:eniyan|osise|oluranlowo|eda)\b"),
    ("yoruba", r"\b(?:eniyan|osise)\s+(?:gidi|tooto|kan)\b"),
    ("yoruba", r"\boluranlowo\b"),
    (
        "yoruba",
        r"\bso\s+mi\s+po\b(?:\W+\w+){0,3}?\W+(?:eniyan|osise|oluranlowo)\b",
    ),
    # Hausa ("ina so in yi magana da mutum na gaske", "ka hada ni da ma'aikaci")
    (
        "hausa",
        rf"\bmagana\s+da\b{_GAP}(?:wani\s+)?(?:mutum|dan\s+adam|maaikaci|wakili|jami|ma\s+aikaci)\w*",
    ),
    ("hausa", r"\bmutum\s+na\s+gaske\b"),
    (
        "hausa",
        rf"\bhada\s*ni\b{_GAP}(?:da\s+)?(?:wani\s+)?(?:mutum|maaikaci|wakili|dan\s+adam)\w*",
    ),
    # Igbo ("achọrọ m ikwu okwu na mmadụ n'ezie", "jikọọ m na onye ọrụ")
    ("igbo", r"\bikwu\s+okwu\b(?:\W+\w+){0,3}?\W+(?:mmadu|onye\s+oru|onye)\b"),
    ("igbo", r"\bmmadu\s+nezie\b|\bmmadu\s+di\s+ndu\b"),
    (
        "igbo",
        r"\bjiko+\s+m\b(?:\W+\w+){0,3}?\W+(?:mmadu|onye\s+oru|onye)\b",
    ),
    ("igbo", r"\bonye\s+oru\b(?:\W+\w+){0,3}?\W+(?:kwuo|kwuru)\b"),
    # Spanish ("quiero hablar con una persona real", "pásame con un agente humano")
    (
        "spanish",
        rf"\b(?:hablar|conversar|comunicar(?:me)?|comunica(?:me)?|pasar(?:me)?|pasa(?:me)?|poner(?:me)?|pon(?:me)?|conectar(?:me)?|conecta(?:me)?|contactar)\b{_GAP}"
        r"(?:con|a)\b(?:\W+\w+){0,2}?\W+(?:persona|humano|agente|representante|asesor|asesora|operador|"
        r"operadora|alguien|ejecutivo|empleado|supervisor)\b",
    ),
    (
        "spanish",
        r"\b(?:agente|asesor|operador)\s+humano\b|\bser\s+humano\b|\bpersona\s+de\s+verdad\b",
    ),
    # French ("je voudrais parler à une vraie personne", "passez-moi un conseiller")
    (
        "french",
        rf"\b(?:parler|discuter|echanger|contacter|joindre|transferer|passer|mettre|mettez|mets|mise)\b{_GAP}"
        r"(?:a|avec|au|aux|vers|en\s+relation\s+avec)\b(?:\W+\w+){0,3}?\W+(?:personne|humain|agent|"
        r"conseiller|conseillere|representant|representante|quelquun|operateur|operatrice|responsable|"
        r"service\s+client)\b",
    ),
    (
        "french",
        r"\b(?:passer|passez|passe|donner|donnez|donne)\b(?:\W+\w+){0,3}?\W+(?:conseiller|conseillere|agent|humain|"
        r"personne|responsable|representant|representante)\b",
    ),
    ("french", r"\b(?:agent|conseiller)\s+humain\b|\bvraie?\s+personne\b|\bhumain\s+reel\b"),
    # Portuguese, Brazil and Portugal ("quero falar com uma pessoa de verdade", "falar com um assistente humano")
    (
        "portuguese",
        rf"\b(?:falar|conversar|ligar|contactar|contatar|passar|transferir|encaminhar|atendido)\b{_GAP}"
        r"(?:com|para|por|a)\b(?:\W+\w+){0,2}?\W+(?:pessoa|humano|atendente|agente|representante|"
        r"assistente|alguem|funcionario|funcionaria|gerente|vendedor|operador|operadora)\b",
    ),
    (
        "portuguese",
        r"\b(?:atendente|assistente|agente)\s+humano\b|\bpessoa\s+(?:de\s+verdade|real|a\s+serio)\b",
    ),
    # German ("ich möchte mit einem echten Menschen sprechen", "verbinden Sie mich mit einem Mitarbeiter")
    (
        "german",
        rf"\b(?:sprechen|reden|sprich|spreche|verbinden|verbindung|weiterleiten|kontaktieren)\b{_GAP}"
        r"(?:mit|zu|an)\b(?:\W+\w+){0,2}?\W+(?:mensch|menschen|person|mitarbeiter|mitarbeiterin|berater|"
        r"beraterin|agent|agenten|kundenservice|jemand|jemandem)\b",
    ),
    (
        "german",
        r"\bmit\b(?:\W+\w+){0,3}?\W+(?:mensch|menschen|person|mitarbeiter|mitarbeiterin|berater|beraterin|"
        r"agenten|jemandem)\b(?:\W+\w+){0,3}?\W+(?:sprechen|reden|verbunden|verbinden)\b",
    ),
    ("german", r"\b(?:echten?|menschlichen?)\s+(?:menschen|mitarbeiter|berater|agenten)\b"),
    # Swahili ("nataka kuzungumza na mtu halisi")
    (
        "swahili",
        rf"\b(?:kuzungumza|kuongea|kuwasiliana|nizungumze|niongee|kusema|nisemezane|ungani?unganishe)\b{_GAP}"
        r"(?:na|kwa)\b(?:\W+\w+){0,2}?\W+(?:mtu|binadamu|mhudumu|wakala|afisa|mwakilishi|mfanyakazi|"
        r"meneja|msaidizi)\b",
    ),
    ("swahili", r"\bmtu\s+halisi\b|\bhuduma\s+kwa\s+wateja\b"),
    # Chinese (no spaces, so no \b; "人工智能" = AI is not a request)
    (
        "chinese",
        r"转人工|人工客服|人工服务|找人工|真人客服|真人服务|真人对话|转接人工|转接客服|转客服",
    ),
    (
        "chinese",
        r"(?:和|跟|与|找|联系|联络|转接|转)(?:一下|一个|个)?(?:真人|客服|人工|工作人员|负责人|销售|经理)"
        r"(?!电话|热线|邮箱|智能)",
    ),
    ("chinese", r"(?:想|要|希望|需要).{0,4}(?:真人|人工)(?!智能)"),
    # Arabic, with or without diacritics (folded away; "أريد التحدث مع شخص حقيقي")
    (
        "arabic",
        r"(?:التحدث|الكلام|اتحدث|اتكلم|اكلم|كلم|التواصل|اتواصل|تواصل|حولني|حوليني|وصلني|توصيلي)"
        r"(?:\W+\w+){0,3}?\W+(?:مع|الى|ب|لي|بـ)?\W*(?:\w+\W+){0,2}?"
        r"(?:شخص|انسان|بشري|موظف|ممثل|وكيل|مسوول|مسول|خدمه\s+العملاء|خدمة\s+العملاء)",
    ),
    (
        "arabic",
        r"(?:اريد|احتاج|ابغى|ابي|بدي|عايز|اود)\W+(?:\w+\W+){0,2}?(?:شخص|انسان|موظف)\s+(?:حقيقي|بشري)",
    ),
    (
        "arabic",
        r"(?:موظف|ممثل|وكيل)\s+(?:خدمه|خدمة)\s+(?:العملاء|الزبائن)|خدمه\s+العملاء|خدمة\s+العملاء",
    ),
    # Hindi, Devanagari (no \\b: vowel signs are not word characters; "मुझे असली इंसान से बात करनी है")
    (
        "hindi",
        r"(?:इंसान|इनसान|व्यक्ति|आदमी|एजेंट|प्रतिनिधि|कर्मचारी|कस्टमर\s*केयर|ग्राहक\s*सेवा|मनुष्य)"
        r"(?:\s+\S+){0,3}?\s*(?:से|को)(?:\s+\S+){0,3}?\s*(?:बात|संपर्क|मिल|कनेक्ट|जुड़)",
    ),
    ("hindi", r"(?:असली|सच्चे|वास्तविक)\s+(?:इंसान|इनसान|व्यक्ति|आदमी)"),
    (
        "hindi",
        r"(?:बात|संपर्क|कनेक्ट)(?:\s+\S+){0,3}?\s*(?:इंसान|एजेंट|प्रतिनिधि|कर्मचारी|कस्टमर\s*केयर)",
    ),
    # Hinglish, Hindi in Latin script ("mujhe insaan se baat karni hai")
    (
        "hinglish",
        r"\b(?:insaan|insan|aadmi|admi|banda|vyakti|agent|representative|human|manushya|customer\s+care)\b"
        r"(?:\W+\w+){0,3}?\W+(?:se|ko)\b(?:\W+\w+){0,3}?\W+(?:baat|baatcheet|connect|milna|milwa\w*|jod\w*)",
    ),
    (
        "hinglish",
        r"\b(?:baat|baatcheet|connect|jod\w*)\b(?:\W+\w+){0,4}?\W+(?:insaan|insan|aadmi|agent|human|"
        r"representative|customer\s+care)\b",
    ),
    ("hinglish", r"\b(?:asli|sachche?)\s+(?:insaan|insan|aadmi)\b"),
    # Indonesian ("saya ingin bicara dengan orang sungguhan")
    (
        "indonesian",
        rf"\b(?:bicara|berbicara|bercakap|ngobrol|hubungi|menghubungi|hubungkan|sambungkan|berkomunikasi)\b{_GAP}"
        r"(?:dengan|sama|ke|pada|kepada)\b(?:\W+\w+){0,2}?\W+(?:orang|manusia|agen|staf|petugas|staff|"
        r"karyawan|cs|customer\s+service|operator|manajer|seseorang)\b",
    ),
    ("indonesian", r"\b(?:manusia|orang)\s+(?:asli|sungguhan|nyata)\b|\blayanan\s+pelanggan\b"),
    # Russian ("я хочу поговорить с живым человеком", "соедините меня с оператором")
    (
        "russian",
        rf"\b(?:поговорить|говорить|связаться|соедин\w*|переключ\w*|позвать|пообщаться|общаться|переведите|перевест\w*)\b{_GAP}"
        r"(?:с|со|на)?\W*(?:\w+\W+){0,2}?(?:человек\w*|оператор\w*|сотрудник\w*|менеджер\w*|консультант\w*|"
        r"агент\w*|специалист\w*|живым|живого|живой)",
    ),
    (
        "russian",
        r"\b(?:живой|живого|живым|настоящий|настоящего|настоящим)\s+(?:человек\w*|оператор\w*|сотрудник\w*)",
    ),
    # Japanese (no spaces; a request needs "want to talk / connect me", not just a staff noun)
    (
        "japanese",
        r"(?:人間|オペレーター|担当者|スタッフ|係員|責任者|カスタマーサポート|サポート担当|本物の人|実在の人|有人)"
        r"(?:の?(?:スタッフ|担当者|オペレーター))?(?:と|に|へ|を)?.{0,6}?"
        r"(?:話したい|話せ|話をしたい|話がしたい|話させ|つないで|繋いで|つなげ|繋げ|つなぐ|連絡したい|取り次|お願い)",
    ),
    (
        "japanese",
        r"(?:話|つな|繋).{0,8}(?:人間|オペレーター|担当者)(?:に|と|へ).{0,4}(?:したい|お願い|ください|いただ)",
    ),
    # Turkish ("gerçek bir insanla konuşmak istiyorum", "beni temsilciye bağlayın")
    (
        "turkish",
        r"\b(?:insan|temsilci|yetkili|operator|gorevli|canli\s+destek|musteri\s+hizmetleri)\w*\b"
        r"(?:\W+\w+){0,3}?\W+(?:konus|gorus|baglay|bagla|aktar|ulas|iletisim)\w*",
    ),
    (
        "turkish",
        r"\b(?:konus|gorus|baglay|aktar|ulas)\w*\b(?:\W+\w+){0,3}?\W+(?:gercek\s+)?(?:bir\s+)?"
        r"(?:insan|temsilci|yetkili|operator|gorevli|canli\s+destek|musteri\s+hizmetleri)\w*",
    ),
]


def _fold_pattern(rx: str) -> str:
    """Fold only the non-ASCII letters of a pattern, so `\\W` stays `\\W`."""
    return "".join(c if c.isascii() else fold(c, None) for c in rx)


_COMPILED = [(lang, re.compile(_fold_pattern(rx), re.IGNORECASE)) for lang, rx in HUMAN_REQUEST]


def human_request_language(text: str | None) -> str | None:
    """The language of the first phrase that asks for a human ("pidgin", "yoruba", "hausa",
    "igbo"), or None. English phrases are not here: see `RAGService._HUMAN_REQUEST_PATTERNS`."""
    folded = fold(text)
    for lang, rx in _COMPILED:
        if rx.search(folded):
            return lang
    return None


# What the customer is told when the request opens an escalation (the English line stays in chat.py).
# Short, plain wording; NOT native-reviewed.
HANDOFF_CONFIRMATION = {
    "pidgin": "Oya! I dey connect you with person from our team now.",
    "yoruba": "Ó dára! Mo ń so yín pọ̀ mọ́ ẹnìkan nínú ẹgbẹ́ wa báyìí.",
    "hausa": "To! Ina haɗa ka da wani daga cikin ƙungiyarmu yanzu.",
    "igbo": "Ọ dị mma! Ana m ejikọta gị na otu onye n'ime ndị otu anyị ugbu a.",
    "spanish": "¡Claro! Le conecto ahora con una persona de nuestro equipo.",
    "french": "Bien sûr ! Je vous mets en relation avec une personne de notre équipe.",
    "portuguese": "Claro! Estou ligando você agora a uma pessoa da nossa equipe.",
    "portuguese_pt": "Com certeza! Vou encaminhar já a sua conversa para uma pessoa da nossa equipa.",
    "german": "Gerne! Ich verbinde Sie jetzt mit einem Mitarbeiter unseres Teams.",
    "swahili": "Sawa! Ninakuunganisha sasa na mtu kutoka timu yetu.",
    "chinese": "好的！正在为您转接我们团队的真人客服。",
    "arabic": "بالتأكيد! سأقوم بتوصيلك الآن بأحد أعضاء فريقنا.",
    "hindi": "ज़रूर! मैं अभी आपको हमारी टीम के एक व्यक्ति से जोड़ रहा हूँ।",
    "hinglish": "Zaroor! Main abhi aapko hamari team ke ek insaan se jod raha hoon.",
    "indonesian": "Baik! Saya hubungkan Anda sekarang dengan salah satu anggota tim kami.",
    "russian": "Конечно! Сейчас соединяю вас с сотрудником нашей команды.",
    "japanese": "かしこまりました。ただいま担当スタッフにおつなぎします。",
    "turkish": "Elbette! Sizi şimdi ekibimizden biriyle bağlıyorum.",
}

_PT_BR_WORDS = re.compile(r"\b(?:voce|voces|pra|tenis|atendente|quero)\b")


def handoff_confirmation(text: str | None) -> str | None:
    """The confirmation line in the language of the phrase that asked for a human, or None (English
    and anything unmatched keep chat.py's original line). Portuguese: the Brazilian wording when the
    message has a Brazilian marker (você, pra, quero, atendente, tênis), else the Portugal wording.
    """
    lang = human_request_language(text)
    if lang == "portuguese" and not _PT_BR_WORDS.search(fold(text)):
        lang = "portuguese_pt"
    return HANDOFF_CONFIRMATION.get(lang or "")
