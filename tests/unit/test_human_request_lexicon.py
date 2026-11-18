"""The non-English "I want a human" phrase table (`app/services/human_request_lexicon.py`) and the
two decisions built on it: `RAGService.should_escalate` and `is_explicit_human_request` (voice).
Yoruba, Hausa, Igbo and Pidgin phrases are not native-reviewed."""

from types import SimpleNamespace

import pytest

from app.db.models.conversation import EscalationAction
from app.services.human_request_lexicon import (
    HANDOFF_CONFIRMATION,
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
    assert set(HANDOFF_CONFIRMATION) == {"pidgin", "yoruba", "hausa", "igbo"}
    assert all(HANDOFF_CONFIRMATION.values())
