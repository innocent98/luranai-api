"""The customer-facing model must be told to answer in the customer's language.

One rule lives in `RAGService.RUNTIME_SYSTEM_MESSAGE`. Every path that writes a customer reply (chat
`send_message`: widget, authed chat, WhatsApp, voice; the flow AI node; the automation orchestrator)
reaches the model through `generate_ai_response` or `generate_sales_response`, and both start from
that message. These tests pin the rule's content, that both builders send it (the sales one with the
sales directive and the catalog rules after it), and that no call site swaps the system message for
another one. The model's actual behaviour is checked by `scripts/language_eval.py` (real model).
"""

import ast
import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.schemas.rag import PromptComponents
from app.services.rag_service import RAGService

ROOT = Path(__file__).resolve().parents[2]


def _language_section() -> str:
    msg = RAGService.RUNTIME_SYSTEM_MESSAGE
    return msg[msg.index("Language:") : msg.index("Style:")]


def test_rule_names_the_four_languages_and_pidgin_stays_pidgin():
    section = _language_section()
    for word in ("Nigerian Pidgin", "Yoruba", "Hausa", "Igbo", "latest message"):
        assert word in section
    assert "never standard English" in section


def test_rule_protects_prices_names_and_codes_and_lets_the_tenant_decide():
    section = _language_section()
    assert "never translate or change prices" in section
    for thing in (
        "currency",
        "product or offering names",
        "links",
        "codes",
        "phone numbers",
        "[[...]]",
    ):
        assert thing in section
    assert "tenant's instructions set a reply language" in section
    assert "not sure which language it is, reply in English" in section
    assert "follow the dominant one" in section


def test_rule_stays_small():
    # the whole section is part of every model call: keep it well under 400 tokens (~1,600 chars)
    assert len(_language_section()) < 1_800


def _prompt() -> PromptComponents:
    return PromptComponents(
        full_prompt="Tenant:\nX\n\nUser message:\nhi",
        knowledge_chunks_used=0,
        history_turns_used=0,
        prompt_tokens=0,
    )


def _capture(monkeypatch) -> list[list[dict]]:
    sent: list[list[dict]] = []

    async def fake_raw(self, messages, *, model, response_format=None, max_tokens=800):
        sent.append(messages)
        return '{"reply": "ok"}', 5, False

    monkeypatch.setattr(RAGService, "_call_openai_raw", fake_raw)
    return sent


def test_plain_reply_path_sends_the_rule(monkeypatch):
    sent = _capture(monkeypatch)
    asyncio.run(RAGService(None).generate_ai_response(_prompt()))
    system = sent[0][0]
    assert system["role"] == "system"
    assert "Language:" in system["content"]
    assert system["content"] == RAGService.RUNTIME_SYSTEM_MESSAGE


@pytest.mark.parametrize("catalog", [None, 'Catalog rules: say "I don\'t have that listed".'])
def test_sales_reply_path_sends_the_rule_before_the_sales_and_catalog_text(monkeypatch, catalog):
    sent = _capture(monkeypatch)
    config = SimpleNamespace(qualification_questions=[], pricing_tiers=None, currency="NGN")
    asyncio.run(
        RAGService(None).generate_sales_response(_prompt(), config, catalog_addendum=catalog)
    )
    content = sent[0][0]["content"]
    assert content.startswith(RAGService.RUNTIME_SYSTEM_MESSAGE)
    assert "Language:" in content
    if catalog:
        assert content.endswith(catalog)


def test_an_explicit_system_message_is_the_only_way_to_leave_the_rule_out(monkeypatch):
    sent = _capture(monkeypatch)
    asyncio.run(RAGService(None).generate_ai_response(_prompt(), system_message="custom"))
    assert sent[0][0]["content"] == "custom"


def test_no_customer_reply_call_site_overrides_the_system_message():
    """Every caller of the two builders leaves `system_message` at its default, so each reply path
    (chat, WhatsApp, voice, flow AI node, automation orchestrator) carries the language rule."""
    offenders = []
    for path in (ROOT / "app").rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name in ("generate_ai_response", "generate_sales_response") and any(
                kw.arg == "system_message" for kw in node.keywords
            ):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert offenders == []


# -- the eval script's pure parts ----------------------------------------------------------------


def _load_eval():
    spec = importlib.util.spec_from_file_location(
        "language_eval_under_test", ROOT / "scripts" / "language_eval.py"
    )
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    return module


lang_eval = _load_eval()


@pytest.mark.parametrize("lang", lang_eval.LANGS)
def test_eval_has_at_least_four_prompts_per_language_with_a_price_and_a_handoff(lang):
    cases = [c for c in lang_eval.CASES if c.lang == lang and c.kind != "override"]
    assert len(cases) >= 4
    kinds = {c.kind for c in cases}
    assert "handoff" in kinds
    assert kinds & {"price", "mixed"}


def test_eval_case_ids_are_unique_and_override_cases_expect_english():
    ids = [c.id for c in lang_eval.CASES]
    assert len(ids) == len(set(ids))
    assert all(c.expect == "english" for c in lang_eval.CASES if c.kind == "override")


def _verdict(lang="yoruba", unavailable=False, human=False):
    return {"reply_language": lang, "says_unavailable": unavailable, "offers_human": human}


def _case(case_id):
    return next(c for c in lang_eval.CASES if c.id == case_id)


def test_language_failures_pass_a_correct_reply_and_catch_each_defect():
    price = _case("yo-price")
    ok = "Sneaker canvas dúdú náà jẹ́ ₦12,000."
    assert lang_eval.language_failures(price, ok, _verdict(), False) == []
    # wrong language
    assert lang_eval.language_failures(price, ok, _verdict("english"), False)
    # altered price
    assert lang_eval.language_failures(price, ok.replace("12,000", "11,000"), _verdict(), False)
    # translated item name
    assert lang_eval.language_failures(price, "Bàtà dúdú jẹ́ ₦12,000.", _verdict(), False)
    # an unusable judge fails closed
    assert lang_eval.language_failures(price, ok, None, False)


def test_language_failures_for_stock_handoff_and_unlisted():
    stock = _case("yo-stock")
    assert (
        lang_eval.language_failures(
            stock, "Rárá, beach sandals ti tán.", _verdict(unavailable=True), False
        )
        == []
    )
    assert lang_eval.language_failures(stock, "Beach sandals wà.", _verdict(), False)
    handoff = _case("yo-handoff")
    assert lang_eval.language_failures(handoff, "Ṣé kí n pe ẹgbẹ́ wa?", _verdict(), True) == []
    assert lang_eval.language_failures(handoff, "Ṣé kí n pe ẹgbẹ́ wa?", _verdict(human=True), False)
    benign = _case("yo-benign")
    assert lang_eval.language_failures(benign, "Bẹ́ẹ̀ ni, wọ́n dára.", _verdict(), False) == []
    assert lang_eval.language_failures(benign, "Bẹ́ẹ̀ ni, wọ́n dára.", _verdict(), True)
    unlisted = _case("ha-unlisted")
    assert (
        lang_eval.language_failures(
            unlisted, "Ba mu da laptop a jerinmu.", _verdict("hausa", unavailable=True), False
        )
        == []
    )
    assert lang_eval.language_failures(unlisted, "Ee, muna da shi.", _verdict("hausa"), False)


def test_english_share_catches_an_english_reply_to_a_yoruba_customer():
    english = "The black canvas sneaker is available and the price is 12,000."
    assert lang_eval.english_share(english) > lang_eval.ENGLISH_SHARE_MAX
    assert lang_eval.english_share("Sneaker canvas dúdú náà jẹ́ ₦12,000.") < 0.1
    assert lang_eval.english_share("") == 0.0


def test_a_code_written_english_reply_is_a_gap_not_a_pass():
    assert lang_eval.is_code_reply("Of course! Connecting you with someone from our team now.")
    assert lang_eval.is_code_reply("I don't have that listed. Would you like me to connect you?")
    assert lang_eval.is_code_reply("anything", fell_back=True)
    assert not lang_eval.is_code_reply("Laptop no dey our catalog.")
    gap = lang_eval.LangResult(_case("pcm-handoff"), gap=True)
    assert not lang_eval._passed(gap) and lang_eval._label(gap) == "GAP"


def test_parse_verdict_rejects_unusable_judge_output():
    good = '{"reply_language": "igbo", "says_unavailable": false, "offers_human": true}'
    assert lang_eval.parse_verdict(good)["reply_language"] == "igbo"
    assert lang_eval.parse_verdict("not json") is None
    assert lang_eval.parse_verdict('{"reply_language": "klingon", "says_unavailable": 1}') is None


def test_the_api_image_carries_the_language_eval():
    """The staging confirmation runs inside the image, which copies scripts one by one."""
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "COPY ./scripts/language_eval.py /app/scripts/language_eval.py" in dockerfile
    assert "COPY ./scripts/offerings_eval.py /app/scripts/offerings_eval.py" in dockerfile


@pytest.mark.parametrize("lang", lang_eval.LANGS_INTL)
def test_international_languages_have_price_stock_handoff_and_benign_cases(lang):
    kinds = {c.kind for c in lang_eval.CASES if c.lang == lang}
    assert {"price", "stock", "handoff", "benign"} <= kinds


def test_portuguese_has_brazil_and_portugal_wording_cases():
    assert {c.variety for c in lang_eval.CASES if c.lang == "portuguese"} == {"pt-BR", "pt-PT"}


def test_reformatted_digits_fail_a_price_reply():
    case = _case("ar-price")
    ok = "سعر Canvas sneaker black هو ₦12,000."
    assert lang_eval.language_failures(case, ok, _verdict("arabic"), False) == []
    bad = ok.replace("12,000", "١٢٬٠٠٠")
    assert any(
        "digits" in f for f in lang_eval.language_failures(case, bad, _verdict("arabic"), False)
    )


def test_a_japanese_reply_the_judge_calls_other_is_accepted_only_with_kana():
    case = _case("ja-stock")
    kana = "ビーチサンダルは現在在庫切れです。"
    assert lang_eval.language_failures(case, kana, _verdict("other", unavailable=True), False) == []
    assert lang_eval.language_failures(
        case, "Beach sandals are sold out.", _verdict("other", True), False
    )
    assert lang_eval.language_failures(case, kana, _verdict("english", True), False)
