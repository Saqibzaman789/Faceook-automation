import json

import pytest

from src.config import Config, FacebookConfig, ImageConfig, LLMConfig
from src.content import (
    ContentError,
    FbPost,
    PostContent,
    _extract_json,
    build_fb_message,
)


def make_cfg(**over) -> Config:
    cfg = Config(
        facebook=FacebookConfig(),
        llm=LLMConfig(),
        image=ImageConfig(),
        niche="test niche",
        hashtags_count=3,
        hashtags_in_comment=False,
    )
    for k, v in over.items():
        setattr(cfg, k, v)
    return cfg


VALID = {
    "topic": "Patience pays off",
    "pillar": "life lessons",
    "image_prompt": " ".join(["warm"] * 45) + " no text, no watermark, no logo",
    "title": "Sabr ka phal meetha hota hai",
    "hook": "Har mushkil ke baad asaani hai.",
    "caption": " ".join(["word"] * 70),
    "hashtags": ["#Sabr", "motivation", "#life"],
    "cta": "Share with someone who needs this.",
    "alt_text": "A calm sunrise over mountains",
}


def test_valid_schema_accepts():
    c = PostContent(**VALID)
    assert c.topic == "Patience pays off"
    assert "#Sabr" in c.hashtags
    assert "#motivation" in c.hashtags  # leading # auto-added


def test_title_too_long_rejected():
    bad = dict(VALID, title="x" * 71)
    with pytest.raises(Exception):
        PostContent(**bad)


def test_hook_too_long_rejected():
    bad = dict(VALID, hook="y" * 121)
    with pytest.raises(Exception):
        PostContent(**bad)


def test_alt_text_too_long_rejected():
    bad = dict(VALID, alt_text="z" * 126)
    with pytest.raises(Exception):
        PostContent(**bad)


def test_image_prompt_word_count_enforced():
    bad = dict(VALID, image_prompt="too short")
    with pytest.raises(Exception):
        PostContent(**bad)


def test_hashtags_from_string_and_dedupe():
    c = PostContent(**dict(VALID, hashtags="#One #one #Two"))
    assert c.hashtags == ["#One", "#Two"]


def test_extract_json_handles_fences():
    raw = "```json\n" + json.dumps(VALID) + "\n```"
    assert _extract_json(raw)["topic"] == "Patience pays off"


def test_extract_json_handles_prose_around_object():
    raw = "Sure! Here you go: " + json.dumps(VALID) + " Hope that helps."
    assert _extract_json(raw)["title"] == VALID["title"]


def test_extract_json_raises_on_garbage():
    with pytest.raises(ContentError):
        _extract_json("not json at all")


def test_build_fb_message_no_duplicate_hook_or_cta():
    caption = (
        "Har mushkil ke baad asaani hai. "
        + " ".join(["body"] * 60)
        + " Share with someone who needs this."
    )
    c = PostContent(**dict(VALID, caption=caption))
    out: FbPost = build_fb_message(c, make_cfg())
    assert out.message.count("Har mushkil ke baad asaani hai.") == 1
    assert out.message.count("Share with someone who needs this.") == 1
    assert out.message.rstrip().endswith("#Sabr #motivation #life")


def test_hashtags_in_comment_moves_tags_out_of_caption():
    c = PostContent(**VALID)
    cfg = make_cfg(hashtags_in_comment=True)
    out = build_fb_message(c, cfg)
    assert "#Sabr" not in out.message
    assert out.first_comment == "#Sabr #motivation #life"
