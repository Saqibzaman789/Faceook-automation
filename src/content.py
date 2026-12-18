"""Prompt construction, JSON schema validation, dedupe retries, caption assembly.

The prompt is built from config.yaml so richer configs (weekly_plan, formats,
series, hook/caption rules, image rules) steer the model, while minimal configs
keep working through sensible defaults.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

from . import db
from .config import Config
from .llm.base import LLMProvider, get_llm
from .logger import get_logger
from .topics import is_duplicate, most_similar

log = get_logger("content")

# Fallback bounds (used when caption_rules.length_words is absent).
IMAGE_PROMPT_WORDS = (28, 140)
# Loose absolute guard only: the real range comes from config.yaml (v3 can ask
# for captions as short as 30 words, so don't reject them at the model layer).
CAPTION_WORDS = (20, 400)
OVERLAY_TEXT_MAX_WORDS = 10


class ContentError(Exception):
    pass


class QuizQuestion(BaseModel):
    """One question of a v3 quiz post (``questions`` array in the JSON)."""

    question_number: int | str | None = None
    question: str
    options: list[str] = Field(default_factory=list)
    correct_answer: str = ""
    correct_option: str = ""
    explanation: str = ""
    illustration_prompt: str = ""

    @field_validator("question", "correct_answer", "correct_option", "explanation",
                     "illustration_prompt", mode="before")
    @classmethod
    def _strip(cls, v):
        if isinstance(v, (int, float)):
            return str(v)
        return v.strip() if isinstance(v, str) else v

    @field_validator("options", mode="before")
    @classmethod
    def _normalise_options(cls, v):
        if isinstance(v, str):
            v = [v]
        return [str(o).strip() for o in (v or []) if str(o).strip()]


class PostContent(BaseModel):
    topic: str = Field(min_length=3, max_length=120)
    pillar: str
    image_prompt: str
    title: str = Field(max_length=70)
    hook: str = Field(max_length=120)
    caption: str
    hashtags: list[str]
    cta: str
    alt_text: str = Field(max_length=125)
    # v2 optional fields
    overlay_text: str = ""
    practice_prompt: str = ""
    series: str = ""
    format: str = ""
    # Text printed ON the image card, as ``LABEL: value`` lines. Optional so
    # older configs/providers keep working; main.py falls back to the caption.
    card_description: str = ""
    # v3 quiz posts: structured questions (used to render the quiz card).
    questions: list[QuizQuestion] = Field(default_factory=list)

    @field_validator("title", "hook", "alt_text", "topic", "overlay_text",
                     "practice_prompt", "series", "format", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("image_prompt")
    @classmethod
    def _image_prompt(cls, v: str) -> str:
        n = len(v.split())
        lo, hi = IMAGE_PROMPT_WORDS
        if not (lo <= n <= hi):
            raise ValueError(f"image_prompt must be {lo}-{hi} words (got {n})")
        return v

    @field_validator("caption")
    @classmethod
    def _caption(cls, v: str) -> str:
        n = len(v.split())
        lo, hi = CAPTION_WORDS
        if not (lo <= n <= hi):
            raise ValueError(f"caption must be {lo}-{hi} words (got {n})")
        return v

    @field_validator("hashtags", mode="before")
    @classmethod
    def _hashtags(cls, v):
        if isinstance(v, str):
            v = re.split(r"[\s,]+", v)
        out: list[str] = []
        for tag in v or []:
            tag = str(tag).strip()
            if not tag:
                continue
            if not tag.startswith("#"):
                tag = "#" + tag.lstrip("#")
            tag = "#" + re.sub(r"[^0-9A-Za-z_\u00c0-\uffff]", "", tag[1:])
            if len(tag) > 1 and tag.lower() not in [t.lower() for t in out]:
                out.append(tag)
        if not out:
            raise ValueError("hashtags is empty")
        return out


@dataclass
class FbPost:
    message: str
    first_comment: str | None = None


SCHEMA_HINT = """{
  "topic": "string, short",
  "pillar": "string, one of the pillars",
  "series": "string, the series name for today's pillar (may be empty)",
  "format": "string, today's format name (may be empty)",
  "image_prompt": "string, 40-120 words, English, ends with: no text, no watermark, no logo",
  "title": "string, max 70 chars",
  "overlay_text": "string, the key phrase or headline for the image, max 10 words (short, scannable)",
  "hook": "string, first line, max 120 chars, makes people stop scrolling",
  "caption": "string, includes the hook as first line, ends with a CTA",
  "hashtags": ["#tag1", "#tag2"],
  "cta": "string",
  "practice_prompt": "string, a short question or the answer key for the first comment",
  "alt_text": "string, max 125 chars, describes the image",
  "card_description": "string, the text printed on the image as LABEL: value lines (empty for quiz posts)",
  "questions": [
    {
      "question_number": 1,
      "question": "string",
      "options": ["option A", "option B", "option C"],
      "correct_answer": "the exact text of the correct option",
      "correct_option": "A",
      "explanation": "one short line explaining the answer",
      "illustration_prompt": "visual idea for this question"
    }
  ]
}"""


# Exact card layouts per format. The labels are parsed by src/overlay.py, so
# they must stay in UPPERCASE and each one must be followed by ': '.
_CARD_TEMPLATES: dict[str, str] = {
    "wrong_vs_right": """WRONG: <one short wrong sentence>
RIGHT: <the same sentence, corrected>
WHY: <reason in max 12 words>
TIP: <one extra correct example sentence>""",
    "word_card": """WORD: <one useful everyday word>
MEANING: <simple English meaning, max 10 words>
EXAMPLE: <one natural example sentence>
EXAMPLE: <a second natural example sentence>
SYNONYM: <one simple synonym>""",
    "grammar_30s": """RULE: <the rule in one short line>
EXAMPLE: <one correct example sentence>
EXAMPLE: <a second correct example sentence>
TRAP: <the common mistake learners make>""",
    "quiz_fill_blank": """QUESTION: <one sentence with ___ for the missing word>
A: <option one>
B: <option two>
C: <option three>""",
    "speaking_challenge": """TASK: <a 20-second speaking task, max 15 words>
PHRASE: <useful phrase to use>
PHRASE: <second useful phrase>
SAMPLE: <one short sample answer>""",
    "phrase_card": """PHRASE: <one natural spoken phrase>
USE: <when to use it, max 12 words>
EXAMPLE: <short two-line dialogue, A: ... B: ...>
EXAMPLE: <a different short two-line dialogue>""",
    "weekly_recap": """KEY: <the single key phrase or word to remember>
MEANING: <what it means, max 10 words>
EXAMPLE: <one example sentence>
TIP: <one quick practice tip>""",
}

_CARD_FALLBACK = """KEY: <the key phrase to learn>
MEANING: <what it means in simple English>
EXAMPLE: <one natural example sentence>
TIP: <one short practice tip>"""


def _quiz_card_template(cfg: Config) -> str:
    """Card layout for a v3 quiz: N questions with the configured options."""
    n = cfg.quiz_questions_per_post()
    labels = cfg.quiz_option_labels()
    lines: list[str] = []
    for number in range(1, n + 1):
        lines.append(f"QUESTION {number}: <question {number}>")
        for label in labels:
            lines.append(f"{label}: <answer option {label}>")
    if cfg.show_quiz_answers():
        key = ", ".join(f"{i}-{'?'}" for i in range(1, n + 1))
        lines.append(f"ANSWER: {key}")
    return "\n".join(lines)


def _is_quiz_cfg(cfg: Config | None, format_name: str | None) -> bool:
    """True when ``cfg`` asks for the v3 structured quiz behaviour."""
    return bool(cfg and getattr(cfg, "quiz", None) and cfg.is_quiz_format(format_name))


def _card_template(format_name: str | None, cfg: Config | None = None) -> str:
    """Card layout for a format: site-specific templates win over built-ins."""
    if format_name and cfg and format_name in (cfg.card_templates or {}):
        return str(cfg.card_templates[format_name])
    if _is_quiz_cfg(cfg, format_name):
        return _quiz_card_template(cfg)
    if format_name and format_name in _CARD_TEMPLATES:
        return _CARD_TEMPLATES[format_name]
    return _CARD_FALLBACK


def _hook_max_words(cfg: Config) -> int | None:
    for rule in cfg.hook_rules or []:
        m = re.search(r"(\d+)\s*words", str(rule), re.I)
        if m:
            return int(m.group(1))
    return None


def _finalize_hashtags(tags: list[str], cfg: Config) -> list[str]:
    """Merge fixed_hashtags + model tags, dedupe, and cap at hashtags_count."""
    out: list[str] = []

    def add(tag: str) -> None:
        tag = str(tag).strip()
        if not tag:
            return
        if not tag.startswith("#"):
            tag = "#" + tag.lstrip("#")
        tag = "#" + re.sub(r"[^0-9A-Za-z_\u00c0-\uffff]", "", tag[1:])
        if len(tag) > 1 and tag.lower() not in [t.lower() for t in out]:
            out.append(tag)

    for t in cfg.fixed_hashtags or []:
        add(t)
    if cfg.hashtags_count > 0 and len(out) >= cfg.hashtags_count:
        return out[: cfg.hashtags_count]
    for t in tags or []:
        add(t)
        if cfg.hashtags_count and len(out) >= cfg.hashtags_count:
            break
    return out


def build_system_prompt(
    cfg: Config,
    recent_topics: list[str],
    pillar: str,
    series: str = "",
    format_name: str | None = None,
    structure: str = "",
    recent_titles: list[str] | None = None,
    recent_captions: list[str] | None = None,
    angle: str = "",
    recent_questions: list[str] | None = None,
) -> str:
    lines: list[str] = ["You are the social media content writer for a Facebook Page."]
    if cfg.page_name:
        lines.append(f"Page: {cfg.page_name}")
    if cfg.tagline:
        lines.append(f"Tagline: {cfg.tagline}")
    lines.append(f"Niche: {cfg.niche}")
    lines.append(f"Audience: {cfg.audience}")
    if cfg.level:
        lines.append(f"English level: {cfg.level}")
    lines.append(f"Language of caption: {cfg.language}")
    if cfg.tone:
        lines.append(f"Tone: {cfg.tone}")
    avoid = ", ".join(cfg.avoid_topics) if cfg.avoid_topics else "nothing specific"
    lines.append(f"Avoid these topics: {avoid}")
    if cfg.content_objectives:
        lines.append("Content objectives: " + ", ".join(cfg.content_objectives))
    goal = cfg.final_goal or {}
    if goal.get("brand_message"):
        lines.append(f"Brand message: {goal['brand_message']}")
    if goal.get("mission"):
        lines.append(f"Mission: {goal['mission']}")
    originality = cfg.content_originality or {}
    if originality.get("rule"):
        lines.append(f"Originality rule: {originality['rule']}")
    consistency = cfg.brand_consistency or {}
    if consistency.get("mandatory"):
        lines.append(
            "Brand consistency (mandatory): " + ", ".join(str(x) for x in consistency["mandatory"])
        )
    engagement = cfg.engagement or {}
    if engagement.get("strategies"):
        lines.append(
            "Engagement approach: " + ", ".join(str(x) for x in engagement["strategies"])
        )
    if engagement.get("avoid"):
        lines.append(
            "Never use these engagement tactics: " + ", ".join(str(x) for x in engagement["avoid"])
        )
    lines.append("")
    lines.append(f"Produce ONE post for today. Pillar: {pillar}.")
    if series:
        lines.append(f"Series name (use it in the title when natural): {series}")
    if format_name:
        lines.append(f"Format: {format_name}")
    if structure:
        lines.append(f"Format structure: {structure}")
    if angle:
        lines.append(f"Required angle for this post (follow it exactly): {angle}")
        lines.append(
            "Do NOT fall back to a generic '3 common mistakes' list; "
            "the angle above decides the content."
        )
    if cfg.roman_urdu_hint and cfg.language.lower() in {"mixed", "roman_urdu"}:
        lines.append("Add exactly ONE short Roman Urdu meaning line (no more).")
    lines.append("")
    lines.append(
        "Recent topics (do NOT repeat or paraphrase): "
        + (", ".join(recent_topics) if recent_topics else "(none yet)")
    )
    if recent_titles:
        lines.append(
            "Recent card TITLES (write a completely different one): "
            + "; ".join(t for t in recent_titles[:12])
        )
    if recent_captions:
        lines.append(
            "Recent captions (do NOT reuse their wording, examples or opening line): "
            + "; ".join(c[:80] for c in recent_captions[:8])
        )
    if recent_questions:
        lines.append(
            "Recent quiz questions (do NOT repeat or paraphrase any of them): "
            + "; ".join(q[:110] for q in recent_questions[:20])
        )
    lines.append("")
    quiz_mode = _is_quiz_cfg(cfg, format_name)
    if quiz_mode:
        n = cfg.quiz_questions_per_post()
        labels = cfg.quiz_option_labels()
        lines.append(
            f"QUIZ POST: return exactly {n} questions in the `questions` array. "
            f"Each question must have exactly {len(labels)} options labelled "
            f"{', '.join(labels)} (array order = label order), one clearly correct "
            "answer, `correct_answer` copied exactly from the options, and "
            "`correct_option` set to the matching label."
        )
        diff = (cfg.quiz or {}).get("difficulty_distribution") or {}
        if diff:
            lines.append(
                "Difficulty mix: " + ", ".join(f"{k}={v}" for k, v in diff.items()) + "."
            )
        for rule in cfg.quiz_rules():
            lines.append(f"- {rule}")
        lines.append(
            "Leave card_description EMPTY for quiz posts: the app renders the "
            "questions, options and answer key from the `questions` array."
        )
    else:
        lines.append(
            "card_description = the text printed on the image card. Write it as "
            "UPPERCASE LABEL lines in exactly this order (one line per label, no "
            "markdown, no emojis, no hashtags, no CTA):"
        )
        lines.append(_card_template(format_name, cfg))
        lines.append(
            "Keep card_description short enough to read on a phone: max 60 words "
            "in total, one idea per line. Never put the quiz answer on the card."
        )
    lines.append("")
    lines.append("Return ONLY valid JSON matching this schema, no markdown fences, no extra text:")
    lines.append(SCHEMA_HINT)
    lines.append("")

    rules: list[str] = ["Rules:"]
    rules.append(
        "- image_prompt must always be in English, visual and concrete "
        f"(subject, setting, lighting, mood, composition, style: {cfg.image_style}). "
        "It must NOT ask for any text/letters in the image."
    )
    if isinstance(cfg.image_prompt, dict):
        if cfg.image_prompt.get("layout"):
            rules.append(f"- Preferred image layout: {str(cfg.image_prompt['layout']).strip()}")
        if cfg.image_prompt.get("style"):
            rules.append(f"- Preferred image style: {str(cfg.image_prompt['style']).strip()}")
    for r in cfg.image_rules or []:
        rules.append(f"- {r}")
    if cfg.hook_patterns:
        rules.append("- Hook ideas (pick one style, adapt it): " + " | ".join(cfg.hook_patterns))
    for r in cfg.hook_rules or []:
        rules.append(f"- Hook: {r}")
    if cfg.caption_rules:
        if cfg.caption_rules.get("structure"):
            rules.append(f"- Caption structure: {cfg.caption_rules['structure']}")
        if cfg.caption_rules.get("use_emojis"):
            rules.append(f"- Emojis: {cfg.caption_rules['use_emojis']}")
    banned = cfg.banned_phrases()
    if banned:
        rules.append("- Never use these engagement-bait phrases: " + ", ".join(f'"{b}"' for b in banned))
    fixed = cfg.fixed_hashtags or []
    rules.append(
        f"- hashtags: exactly {cfg.hashtags_count} total"
        + (f" (must include {', '.join(fixed)})" if fixed else "")
        + (f". Style: {cfg.hashtag_style}" if cfg.hashtag_style else "")
    )
    rules.append("- hook is one punchy line; caption starts with the hook and ends with the CTA.")
    if quiz_mode:
        rules.append(
            "- For quiz posts, `questions` is the source of truth for the image. "
            "Never repeat the answer key in the caption; keep the caption as a short "
            "invitation to try the quiz."
        )
        rules.append(
            "- practice_prompt should be the short answer key, e.g. "
            "'Answers: 1-B, 2-A, ...' so the first comment can reveal it."
        )
    else:
        rules.append(
            "- card_description is printed on the image: use the exact UPPERCASE labels "
            "shown above, one per line, short and concrete. It must NOT repeat the hook "
            "or contain hashtags/CTA."
        )
    rules.append("- overlay_text is a short scannable phrase (max 10 words) for the image.")
    if not quiz_mode:
        rules.append(
            "- practice_prompt is a short question for the first comment "
            "(for quiz format, put the correct answer here, not in the caption)."
        )
    if cfg.cta_options:
        rules.append(
            "- CTA ideas (adapt one, do not copy all): " + " | ".join(cfg.cta_options)
        )
    if cfg.hashtag_suggestions:
        rules.append(
            "- Hashtag ideas for this page: " + " ".join(cfg.hashtag_suggestions)
        )
    rules.append(
        "- TITLE RULE: the card title must be UNIQUE for this exact post and specific, "
        "professional and memorable. NEVER write generic titles like '3 Tips', "
        "'Week Recap' or 'Tip of the day'. Make the title match today's specific post."
    )
    rules.append(
        "- FRESHNESS RULE: every post needs brand-new example sentences and wording. "
        "If a mistake/phrase was used recently, pick a different one. Do not reuse the "
        "same 3 examples or the same opening line as any recent caption."
    )
    rules.append("")

    rules.append(
        "- No false claims, no medical/financial promises, no copyrighted quotes or lyrics, "
        "no real celebrity names."
    )
    rules.extend(f"- {r}" for r in (cfg.quality.get("rules") or []))
    lines.extend(rules)
    return "\n".join(lines)


def build_user_prompt(pillar: str, format_name: str | None = None) -> str:
    if format_name:
        return f"Write today's post. Pillar: {pillar}. Format: {format_name}. Return only the JSON object."
    return f"Write today's post for the pillar: {pillar}. Return only the JSON object."


def _extract_json(raw: str) -> dict:
    """Robustly pull a JSON object out of an LLM reply (handles ``` fences)."""
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return json.loads(text[start : end + 1])
    raise ContentError(f"Could not parse JSON from model output: {text[:200]}")


def _correct_label(question: QuizQuestion, labels: list[str]) -> str:
    """Best-effort answer label (A/B/C) for a quiz question."""
    option = str(question.correct_option or "").strip().upper()
    if option in labels:
        return option
    if option.isdigit():
        idx = int(option) - 1
        if 0 <= idx < len(labels):
            return labels[idx]
    answer = str(question.correct_answer or "").strip().lower()
    if answer:
        for label, text in zip(labels, question.options):
            if str(text).strip().lower() == answer:
                return label
        for label, text in zip(labels, question.options):
            if answer and answer in str(text).strip().lower():
                return label
    return ""


def _build_quiz_card(questions: list[QuizQuestion], cfg: Config) -> str:
    """Render the structured quiz as ``LABEL: value`` lines for src/overlay.py."""
    labels = cfg.quiz_option_labels()
    limit = cfg.quiz_questions_per_post()
    lines: list[str] = []
    answers: list[str] = []
    for number, question in enumerate(questions[:limit], start=1):
        text = re.sub(r"^\s*(question\s*\d+)\s*[:\-–]\s*", "", question.question or "", flags=re.I)
        lines.append(f"QUESTION {number}: {text.strip()}")
        for label, option in zip(labels, question.options[: len(labels)]):
            lines.append(f"{label}: {str(option).strip()}")
        if cfg.show_quiz_answers():
            label = _correct_label(question, labels)
            if label:
                answers.append(f"{number}-{label}")
    if answers:
        lines.append("ANSWER: " + ", ".join(answers))
    return "\n".join(lines)


def _quiz_answer_key(questions: list[QuizQuestion], cfg: Config) -> str:
    """Build the first-comment answer key from the validated question data.

    v4 asks for an answer key with short explanations. Deriving it locally keeps
    the labels/explanations in sync with what is printed on the image.
    """
    labels = cfg.quiz_option_labels()
    lines: list[str] = []
    for number, question in enumerate(questions[: cfg.quiz_questions_per_post()], start=1):
        label = _correct_label(question, labels)
        answer = str(question.correct_answer or "").strip()
        if not answer and label and label in labels:
            idx = labels.index(label)
            answer = str(question.options[idx]).strip() if idx < len(question.options) else ""
        line = f"{number}. {label}. {answer}".rstrip()
        explanation = str(question.explanation or "").strip()
        if explanation:
            line += f" — {explanation}"
        lines.append(line)
    return "Answers:\n" + "\n".join(lines)


def _validate(content: PostContent, cfg: Config, format_name: str | None = None) -> None:
    """Config-aware checks that pydantic alone can't do."""
    lo, hi = cfg.caption_word_range()
    n = len(content.caption.split())
    if not (lo <= n <= hi):
        raise ContentError(f"caption must be {lo}-{hi} words (got {n})")

    hook_max = _hook_max_words(cfg)
    if hook_max and len(content.hook.split()) > hook_max:
        raise ContentError(f"hook must be <= {hook_max} words (got {len(content.hook.split())})")

    if content.overlay_text and len(content.overlay_text.split()) > OVERLAY_TEXT_MAX_WORDS:
        raise ContentError("overlay_text must be <= 10 words")

    if _is_quiz_cfg(cfg, format_name):
        needed = cfg.quiz_questions_per_post()
        options_needed = cfg.quiz_options_per_question()
        if len(content.questions) < needed:
            raise ContentError(
                f"questions must contain exactly {needed} items (got {len(content.questions)})"
            )
        for i, question in enumerate(content.questions[:needed], start=1):
            if len(question.options) < options_needed:
                raise ContentError(
                    f"question {i} must have {options_needed} options "
                    f"(got {len(question.options)})"
                )
            if not _correct_label(question, cfg.quiz_option_labels()):
                raise ContentError(f"question {i} has no usable correct answer")
    elif content.card_description and len(content.card_description.split()) > 120:
        raise ContentError("card_description must be <= 120 words")

    if not content.title.strip():
        raise ContentError("title is empty")

    text = f"{content.hook}\n{content.caption}".lower()
    for phrase in cfg.banned_phrases():
        if phrase.lower() in text:
            raise ContentError(f"caption contains banned phrase: {phrase!r}")


def _split_words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text, re.UNICODE) or [str(text)]


def _similar(a: str, b: str) -> float:
    """Cosine-ish overlap of word sets (cheap, Unicode-safe)."""
    wa, wb = set(_split_words(a.lower())), set(_split_words(b.lower()))
    if not wa or not wb:
        return 1.0
    return len(wa & wb) / min(len(wa), len(wb))


def _is_token_repeat(title: str, recent: list[str]) -> float:
    """Highest word-set-overlap of ``title`` against recent titles/captions."""
    best = 0.0
    for text in recent or []:
        best = max(best, _similar(title, text))
    return best


def _self_review(llm: LLMProvider, content: PostContent, cfg: Config) -> PostContent:
    """Optional second LLM pass: fix grammar/naturalness, keep the same JSON."""
    system = (
        "You are a meticulous editor. Re-check the JSON post for factual accuracy, "
        "grammar, spelling, natural wording and correct examples. Fix any issues. "
        "Keep the same keys and the same JSON schema. Return ONLY the corrected JSON, "
        "no extra text."
    )
    try:
        raw = llm.generate(system, json.dumps(content.model_dump(), ensure_ascii=False))
        fixed = PostContent(**_extract_json(raw))
        if content.questions and not fixed.questions:
            fixed = fixed.model_copy(update={"questions": content.questions})
        return fixed
    except Exception:
        return content


def _quiz_randomization_seed(*parts: str) -> int:
    """Stable seed so a stored post always renders in the same order."""
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:16], 16)


def _apply_quiz_randomization(
    questions: list[QuizQuestion], cfg: Config, *seed_parts: str
) -> list[QuizQuestion]:
    """Shuffle question/option order without ever losing the answer mapping."""
    qcfg = cfg.quiz or {}
    shuffle_q = bool(qcfg.get("randomize_questions"))
    shuffle_o = bool(qcfg.get("randomize_options"))
    if not questions or not (shuffle_q or shuffle_o):
        return list(questions)

    rng = random.Random(_quiz_randomization_seed(*seed_parts))
    ordered = list(questions)
    if shuffle_q:
        rng.shuffle(ordered)
    if not shuffle_o:
        return ordered

    labels = cfg.quiz_option_labels()
    final: list[QuizQuestion] = []
    for question in ordered:
        options = [str(o).strip() for o in question.options[: len(labels)]]
        if len(options) < 2:
            final.append(question)
            continue
        new_options = list(options)
        rng.shuffle(new_options)

        answer = str(question.correct_answer or "").strip()
        if not answer:
            old_label = str(question.correct_option or "").strip().upper()
            if old_label in labels and labels.index(old_label) < len(question.options):
                answer = str(question.options[labels.index(old_label)]).strip()
        position = -1
        if answer:
            position = next(
                (i for i, option in enumerate(new_options) if option.lower() == answer.lower()),
                -1,
            )
            if position < 0:
                position = next(
                    (i for i, option in enumerate(new_options) if answer.lower() in option.lower()),
                    -1,
                )
        # Never emit a card whose answer label no longer matches its options.
        if position < 0:
            final.append(question)
            continue

        final.append(question.model_copy(update={
            "options": new_options,
            "correct_option": labels[position],
            "correct_answer": answer or question.correct_answer,
        }))
    return final


def _finalize_content(
    content: PostContent,
    cfg: Config,
    pillar: str,
    series: str,
    format_name: str | None,
) -> PostContent:
    """Apply the site's actual pillar/format and build the quiz card text."""
    update = {
        "pillar": pillar,
        "series": series,
        "format": format_name or content.format or "",
        "hashtags": _finalize_hashtags(content.hashtags, cfg),
    }
    if _is_quiz_cfg(cfg, format_name) and content.questions:
        questions = _apply_quiz_randomization(
            content.questions, cfg, content.topic, content.title
        )
        update["questions"] = questions
        update["card_description"] = _build_quiz_card(questions, cfg)
        fc = cfg.first_comment or {}
        reveal = fc.get("reveal_answers", True) and (cfg.quiz or {}).get(
            "reveal_answers_in_first_comment", True
        )
        if fc.get("enabled") and reveal and fc.get("content") == "practice_prompt":
            update["practice_prompt"] = _quiz_answer_key(questions, cfg)
    return content.model_copy(update=update)


def _dedupe_settings(cfg: Config) -> tuple[int | None, int]:
    """Return ``(history_days, row_limit)`` from posting.duplicate_protection."""
    protection = (cfg.posting or {}).get("duplicate_protection") or {}
    if not protection.get("enabled", True):
        return None, 30
    try:
        days = max(1, int(protection.get("history_days", 30)))
    except (TypeError, ValueError):
        days = 30
    # Up to 7 posts/day in v4 configs; leave headroom for every slot in range.
    return days, max(30, days * 7 + 10)


def _recent_questions(cfg: Config, limit: int = 20) -> list[str]:
    """Question texts from recently saved drafts (quiz-level dedupe)."""
    output = Path(getattr(cfg, "root", ROOT_FALLBACK)) / "output"
    if not output.exists():
        return []
    files = sorted(
        output.glob("*/post-*.json"), key=lambda p: p.stat().st_mtime, reverse=True
    )[: max(limit * 3, limit)]
    texts: list[str] = []
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for item in data.get("questions") or []:
            question = str((item or {}).get("question") or "").strip()
            if question and question not in texts:
                texts.append(question)
            if len(texts) >= limit:
                return texts
    return texts


ROOT_FALLBACK = Path(__file__).resolve().parent.parent


def generate_content(
    cfg: Config,
    llm: LLMProvider | None = None,
    day_index: int = 0,
    max_attempts: int = 3,
    slot_index: int = 0,
) -> PostContent:
    """Generate one validated, non-duplicate post. Raises ContentError on failure."""
    llm = llm or get_llm(cfg)
    pillar, format_name = cfg.plan_for_day(day_index, slot_index)
    series = cfg.series_for(pillar)
    structure = cfg.format_structure(format_name)
    angle = cfg.format_angle(format_name, day_index // 7)
    history_days, history_limit = _dedupe_settings(cfg)
    recent = db.recent_topics(history_limit, since_days=history_days)
    recent_titles = db.recent_titles(history_limit, since_days=history_days)
    recent_captions = db.recent_captions(history_limit, since_days=history_days)
    protection = (cfg.posting or {}).get("duplicate_protection") or {}
    questions = (
        _recent_questions(cfg)
        if protection.get("check_previous_questions", True) else []
    )
    # Reject a candidate that reuses an exact recent question, not just its topic.
    recent_question_text = " ".join(questions).lower()
    system = build_system_prompt(
        cfg, recent, pillar, series, format_name, structure,
        recent_titles=recent_titles, recent_captions=recent_captions, angle=angle,
        recent_questions=questions,
    )
    user = build_user_prompt(pillar, format_name)

    attempts = max(max_attempts, int(cfg.quality.get("max_regenerations", max_attempts) or max_attempts))
    last_err: Exception | None = None
    fallback: PostContent | None = None
    for _ in range(1, attempts + 1):
        try:
            raw = llm.generate(system, user)
            data = _extract_json(raw)
            content = PostContent(**data)
            _validate(content, cfg, format_name)
        except Exception as e:
            last_err = e
            continue

        # keep a usable candidate even if the uniqueness checks fail, so we
        # never drop a scheduled slot just because the model was repetitive.
        fallback = content

        if recent_question_text and any(
            str(q.question or "").strip().lower() in recent_question_text
            for q in content.questions
        ):
            last_err = ContentError("A quiz question matches a recent draft")
            continue

        if is_duplicate(content.topic, recent):
            prev, score = most_similar(content.topic, recent)
            last_err = ContentError(
                f"Topic too similar to a recent post (score={score:.2f}): {content.topic!r} ~ {prev!r}"
            )
            continue

        title_overlap = _is_token_repeat(content.title, recent_titles)
        if title_overlap >= 0.82:
            last_err = ContentError(
                f"Card title too similar to a recent one (score={title_overlap:.2f}): {content.title!r}"
            )
            continue

        caption_overlap = _is_token_repeat(
            content.hook, [c.splitlines()[0] if c else "" for c in recent_captions]
        )
        if caption_overlap >= 0.90:
            last_err = ContentError(
                f"Opening line too similar to a recent post (score={caption_overlap:.2f}): {content.hook!r}"
            )
            continue

        if cfg.quality.get("self_review"):
            content = _self_review(llm, content, cfg)

        return _finalize_content(content, cfg, pillar, series, format_name)

    # All attempts were rejected only for being *similar* to recent posts.
    # Return the best valid candidate rather than failing the whole slot.
    if fallback is not None:
        log.warning("Using fallback content after %s similar attempts: %s", attempts, last_err)
        if cfg.quality.get("self_review"):
            fallback = _self_review(llm, fallback, cfg)
        return _finalize_content(fallback, cfg, pillar, series, format_name)

    raise ContentError(f"Content generation failed after {attempts} attempts: {last_err}")


def build_fb_message(content: PostContent, cfg: Config) -> FbPost:
    """Assemble the final caption, avoiding duplicated hook/CTA/word forms."""
    hook = content.hook.strip()
    body = content.caption.strip()
    cta = content.cta.strip()

    # The model is told to start the caption with the hook; don't repeat it.
    if body.lower().startswith(hook.lower()):
        body = body[len(hook):].lstrip(" \n-–—:")
    # Likewise, don't add the CTA twice.
    if cta and body.lower().rstrip().endswith(cta.lower()):
        body = body[: len(body) - len(cta)].rstrip()

    hashtags = " ".join(content.hashtags)
    blocks = [hook]
    if body:
        blocks.append(body)
    if cta:
        blocks.append(cta)
    message = "\n\n".join(blocks)

    first_comment = None
    fc_cfg = cfg.first_comment or {}
    if content.practice_prompt and fc_cfg.get("enabled"):
        first_comment = content.practice_prompt.strip()
        message = f"{message}\n\n{hashtags}"
    elif cfg.hashtags_in_comment:
        first_comment = hashtags
    else:
        message = f"{message}\n\n{hashtags}"
    return FbPost(message=message, first_comment=first_comment)
