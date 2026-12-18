"""One-off: register the user's Car Quiz draft (post #163) and render its
9:16 cover image from the worksheet itself. Run: .venv/bin/python scripts/make_car_quiz.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import db
from src.config import load
from src.worksheet_reel import SimpleBackground, build_worksheet
from src.reels import parse_reel_questions

QUESTIONS = [
    {
        "question": "What stops the engine from overheating?",
        "options": ["Muffler", "Radiator", "Carburetor"],
        "correct_option": "B",
        "explanation": "The radiator carries heat away from the engine using coolant.",
    },
    {
        "question": "What stops the wheels from locking up?",
        "options": ["ABS", "ESC", "TPMS"],
        "correct_option": "A",
        "explanation": "ABS pulses the brakes so the wheels keep rolling instead of locking.",
    },
    {
        "question": "What creates the spark in the engine?",
        "options": ["Fuel injector", "Spark plug", "Alternator"],
        "correct_option": "B",
        "explanation": "The spark plug ignites the air-fuel mixture inside the cylinder.",
    },
]

ANSWERS = "Answers:\n1. B. Radiator — it carries heat away from the engine.\n2. A. ABS — it pulses the brakes to stop wheels locking.\n3. B. Spark plug — it ignites the air-fuel mixture."


def main() -> None:
    cfg = load()
    out_dir = ROOT / "output" / "2026-11-23"
    out_dir.mkdir(parents=True, exist_ok=True)

    existing = [p for p in db.recent_topics(50) if p == "Car Quiz"]
    if existing:
        print("Car Quiz draft already exists; skipping insert.")
        return

    record = {
        "topic": "Car Quiz",
        "pillar": "Car Quiz",
        "series": "Car Quiz",
        "format": "multiple_choice",
        "title": "Car Quiz: Can you get 3/3?",
        "hook": "Can you get 3/3?",
        "caption": (
            "Car Quiz 🚗 Can you get 3/3?\n\nComment your score!\n\n"
            "#CarQuiz #CarParts #MechanicQuiz #FluentPath #QuizTime"
        ),
        "questions": QUESTIONS,
        "hashtags": ["#CarQuiz", "#CarParts", "#MechanicQuiz", "#FluentPath", "#QuizTime"],
        "cta": "Comment your score!",
        "first_comment": ANSWERS,
        "alt_text": "A clean white car parts quiz worksheet with three numbered questions.",
    }

    post_id = db.insert_post(
        post_date="2026-11-23",
        topic=record["topic"],
        pillar=record["pillar"],
        title=record["title"],
        hook=record["hook"],
        caption=record["caption"],
        hashtags=record["hashtags"],
        alt_text=record["alt_text"],
        first_comment=ANSWERS,
        status="draft",
    )
    record["id"] = post_id

    # 9:16 cover image = first viewport of the worksheet on the simple background.
    questions = parse_reel_questions(record, cfg, count=len(QUESTIONS))
    ws = build_worksheet(questions, "Car Quiz", cfg)
    w, h = cfg.image_size
    frame = SimpleBackground(w, h).frame(0)
    crop = ws.sheet.crop((0, 0, w, h))
    frame.paste(crop, (0, 0), crop)
    image_path = out_dir / f"post-{post_id}.jpg"
    frame.convert("RGB").save(image_path, quality=92)
    record["image_path"] = str(image_path)

    (out_dir / f"post-{post_id}.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    db.update_post(post_id, image_path=str(image_path))
    print(f"Car Quiz draft created: post #{post_id}, image {image_path}")


if __name__ == "__main__":
    main()