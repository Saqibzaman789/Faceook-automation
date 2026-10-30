"""Tests for the format-aware lesson card renderer."""
import pytest
from PIL import Image

from src.config import Config, FacebookConfig, ImageConfig, LLMConfig
from src.overlay import _parse_blocks, lesson_card


def _cfg(tmp_path):
    return Config(
        facebook=FacebookConfig(),
        llm=LLMConfig(),
        image=ImageConfig(),
        page_name="Fluent Path",
        tagline="Speak English with confidence.",
        brand_colors=["#1E3A8A", "#FACC15", "#FFFFFF"],
        image_size=(1080, 1350),
        overlay={"font": "assets/fonts/AvenirNext.ttc"},
        root=tmp_path,
    )


def test_parse_wrong_vs_right_labels():
    blocks = _parse_blocks(
        "WRONG: I have a bad affect on you.\n"
        "RIGHT: I have a bad effect on you.\n"
        "WHY: Affect is a verb.\n"
        "TIP: Sleep affects your mood.",
        "wrong_vs_right",
    )
    assert [b.kind for b in blocks] == ["wrong", "right", "note", "example"]


def test_parse_word_card_labels_and_old_emoji_format():
    blocks = _parse_blocks(
        "Word: improve\nMeaning: to get better\n"
        "Example 1: I want to improve.\nSynonym: get better",
        "word_card",
    )
    assert [b.kind for b in blocks] == ["bigword", "label", "example", "chip"]

    old = _parse_blocks(
        "❌ Wrong: He go to school.\n✅ Right: He goes to school.\nReason: Third person takes -s.",
        "wrong_vs_right",
    )
    assert [b.kind for b in old] == ["wrong", "right", "note"]


def test_parse_quiz_options():
    blocks = _parse_blocks("QUESTION: She ___ daily.\nA: go\nB: goes\nC: going", "quiz_fill_blank")
    assert [b.kind for b in blocks] == ["question", "option", "option", "option"]
    assert [b.label for b in blocks[1:]] == ["A", "B", "C"]


def test_plain_text_still_renders():
    blocks = _parse_blocks("Small steps matter.\n\nPractice every day.", "")
    assert blocks[0].kind == "lead"
    assert all(b.text for b in blocks)


def test_parse_product_labels():
    blocks = _parse_blocks(
        "PRODUCT: The Everyday Shirt\nPRICE: DM for price\n"
        "DETAILS: Cotton, navy, S to XL\nHOW TO ORDER: DM us",
        "product_showcase",
    )
    assert [b.kind for b in blocks] == ["bigword", "label", "label", "label"]


def test_config_card_template_overrides_builtin(tmp_path):
    from src.content import _card_template

    cfg = _cfg(tmp_path)
    cfg.card_templates = {"product_showcase": "PRODUCT: <name>\nPRICE: <price>"}
    assert _card_template("product_showcase", cfg).startswith("PRODUCT:")
    # Unknown formats still get the safe fallback.
    assert "KEY:" in _card_template("not_a_format", cfg)


@pytest.mark.parametrize(
    "fmt,description",
    [
        ("wrong_vs_right", "WRONG: I has a car.\nRIGHT: I have a car.\nWHY: Use have with I."),
        ("word_card", "WORD: improve\nMEANING: to get better\nEXAMPLE: I improve daily."),
        ("quiz_fill_blank", "QUESTION: She ___ here.\nA: work\nB: works\nC: working"),
        ("phrase_card", "PHRASE: Could you give me a hand?\nUSE: When you need help.\nEXAMPLE: A: Help? B: Sure."),
    ],
)
def test_lesson_card_renders_full_size(tmp_path, fmt, description):
    out = tmp_path / f"{fmt}.jpg"
    lesson_card(out, _cfg(tmp_path), title="A very specific, useful title",
                description=description, variant=fmt, kicker="Say It Right")
    assert out.exists()
    with Image.open(out) as im:
        assert im.size == (1080, 1350)
        assert im.mode == "RGB"
