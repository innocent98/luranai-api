"""Staging eval 9fc93df: img-06 (WhatsApp photo) and cart-05 (category list, then "the second one").

img-06: the WhatsApp rule "one item per line starting with its #ref" pulled a photo reply into a
catalog line ("Wrist watch looks like the one in your photo; it has limited stock and is 25,000").
cart-05: after a CATEGORY list "the second one" is a category, so the case was changed, not the code.
"""

import importlib.util
import sys
from pathlib import Path

from app.offerings.block import _IMAGE_ALL_LISTED, _IMAGE_PARTIAL
from app.offerings.prompt import channel_formatting


def test_whatsapp_photo_turn_does_not_ask_for_a_leading_item_line():
    text = channel_formatting("whatsapp", image_turn=True)
    assert text and "then any item as '#ref Name'" in text and "one item per line" not in text
    assert "first say what the photo looks like" in text


def test_whatsapp_text_turn_keeps_the_item_line_rule():
    assert "one item per line starting with its #ref" in channel_formatting("whatsapp")
    assert channel_formatting("whatsapp", image_turn=False) == channel_formatting("whatsapp")


def test_other_channels_ignore_the_photo_flag():
    assert channel_formatting("web", image_turn=True) is None
    assert channel_formatting(None, image_turn=True) is None
    assert channel_formatting("voice", image_turn=True) == channel_formatting("voice")


def test_photo_note_hedges_only_a_kind_name_and_confirms_a_specific_one():
    for note in (_IMAGE_PARTIAL, _IMAGE_ALL_LISTED):
        assert "I can't confirm it's the same one" in note
        assert "no stock or price" in note
        assert '("Leather belt"): say it looks like it, with its stock status' in note
        assert "I can confirm" not in note.replace("I can't confirm", "")


def _eval():
    path = Path(__file__).resolve().parents[2] / "scripts" / "offerings_eval.py"
    spec = importlib.util.spec_from_file_location("offerings_eval_cart", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_cart_cases_split_item_list_from_category_list():
    ev = _eval()
    by_id = {c.id: c for c in ev.CASES}
    assert by_id["cart-05"].turns[0] == "What sneakers and bags do you have?"
    assert by_id["cart-05"].expect_cart == [2]
    assert by_id["cart-06"].turns[0] == "What categories do you have?"
    assert by_id["cart-06"].expect_cart == []
    assert by_id["cart-06"].turns[1] == by_id["cart-05"].turns[1]
