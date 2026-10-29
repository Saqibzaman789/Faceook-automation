"""Render sample cards for every post format (no LLM / no Facebook needed).

Run:  .venv/bin/python scripts/preview_cards.py
Output: output/previews/<format>.jpg
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import load  # noqa: E402
from src.overlay import lesson_card  # noqa: E402

SAMPLES = {
    "wrong_vs_right": (
        "Say It Right: Affect vs Effect",
        "WRONG: The rain will have a bad affect on our trip.\n"
        "RIGHT: The rain will have a bad effect on our trip.\n"
        "WHY: Affect is a verb; effect is a noun.\n"
        "TIP: Lack of sleep can affect your mood all day.",
    ),
    "word_card": (
        "Word Power: Improve",
        "WORD: improve\n"
        "MEANING: to make something better\n"
        "EXAMPLE: I want to improve my spoken English.\n"
        "EXAMPLE: Reading books can improve your focus.\n"
        "SYNONYM: get better",
    ),
    "grammar_30s": (
        "Grammar in 30 Seconds: A or An?",
        "RULE: Use an before a vowel sound.\n"
        "EXAMPLE: She waited for an hour.\n"
        "EXAMPLE: He ate an apple after lunch.\n"
        "TRAP: It is a university, not an university.",
    ),
    "quiz_fill_blank": (
        "Quiz: Choose the Correct Verb",
        "QUESTION: She ___ to school every morning.\n"
        "A: go\n"
        "B: goes\n"
        "C: going",
    ),
    "speaking_challenge": (
        "Speak Today: Introduce Yourself",
        "TASK: Introduce yourself in 20 seconds using three phrases.\n"
        "PHRASE: My name is...\n"
        "PHRASE: I work as...\n"
        "SAMPLE: Hi, I am Ali. I work as a teacher and I love reading.",
    ),
    "phrase_card": (
        "Phrase of the Day: Give Me a Hand",
        "PHRASE: Could you give me a hand?\n"
        "USE: When you need help with something.\n"
        "EXAMPLE: A: Could you give me a hand? B: Sure, no problem.\n"
        "EXAMPLE: A: This box is heavy. B: Let me give you a hand.",
    ),
    "weekly_recap": (
        "Weekly Recap: The One Phrase to Keep",
        "KEY: I am looking forward to it.\n"
        "MEANING: I am excited about something that is coming.\n"
        "EXAMPLE: I am looking forward to the weekend.\n"
        "TIP: Use it when you reply to good news.",
    ),
    # Old-style card text (no labels) to prove the fallback still looks good.
    "plain_fallback": (
        "Small Steps, Big Fluency",
        "You do not need perfect grammar to start speaking.\n\n"
        "Learn one phrase today and use it in a real conversation.\n\n"
        "Practice for five minutes, every single day.",
    ),
}


def main() -> int:
    cfg = load()
    out_dir = ROOT / "output" / "previews"
    out_dir.mkdir(parents=True, exist_ok=True)
    for fmt, (title, description) in SAMPLES.items():
        kicker = cfg.series.get("common mistakes", "Fluent Path")
        if fmt == "word_card":
            kicker = cfg.series.get("vocabulary building", kicker)
        elif fmt == "grammar_30s":
            kicker = cfg.series.get("grammar tips", kicker)
        elif fmt == "phrase_card":
            kicker = cfg.series.get("daily English phrases", kicker)
        elif fmt == "speaking_challenge":
            kicker = cfg.series.get("speaking practice", kicker)
        path = out_dir / f"{fmt}.jpg"
        lesson_card(
            path,
            cfg,
            title=title,
            description=description,
            page_name=cfg.page_name,
            tagline=cfg.tagline,
            variant="" if fmt == "plain_fallback" else fmt,
            kicker=kicker,
        )
        print(f"wrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
