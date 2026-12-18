"""Tests for the v3 quiz configuration (structured questions -> card text)."""
from src.config import Config, FacebookConfig, ImageConfig, LLMConfig
from src.content import (
    PostContent, QuizQuestion, _apply_quiz_randomization, _build_quiz_card,
    _card_template, _finalize_content,
)
from src.overlay import _parse_blocks


def make_cfg(**over) -> Config:
    cfg = Config(
        facebook=FacebookConfig(),
        llm=LLMConfig(),
        image=ImageConfig(),
        quiz={
            "enabled": True,
            "questions_per_post": 5,
            "options_per_question": 3,
            "option_labels": ["A", "B", "C"],
            "show_correct_answer": True,
        },
    )
    for key, value in over.items():
        setattr(cfg, key, value)
    return cfg


def test_series_for_maps_v3_display_names():
    cfg = make_cfg(
        series={
            "synonyms": "Synonym Quiz",
            "grammar": "Grammar Quiz",
            "fill_blanks": "Complete the Sentence",
            "daily_test": "Daily English Test",
        }
    )
    assert cfg.series_for("Synonyms Quiz") == "Synonym Quiz"
    assert cfg.series_for("Grammar Quiz") == "Grammar Quiz"
    assert cfg.series_for("Fill in the Blanks") == "Complete the Sentence"
    assert cfg.series_for("Weekly English Test") == "Daily English Test"


def test_build_quiz_card_uses_options_and_answer_key():
    cfg = make_cfg()
    questions = [
        QuizQuestion(
            question="Choose the synonym of happy.",
            options=["sad", "joyful", "angry"],
            correct_option="B",
        ),
        QuizQuestion(
            question="Which spelling is correct?",
            options=["recieve", "receive", "receeve"],
            correct_answer="receive",
        ),
    ]
    card = _build_quiz_card(questions, cfg)
    assert "QUESTION 2: Which spelling is correct?" in card
    assert "B: receive" in card
    assert "ANSWER: 1-B, 2-B" in card

    blocks = _parse_blocks(card, "multiple_choice_quiz")
    kinds = [b.kind for b in blocks]
    assert kinds.count("question") == 2
    assert kinds.count("options_line") == 2
    assert kinds.count("answer") == 1


def test_quiz_card_template_has_configured_question_count():
    cfg = make_cfg()
    template = _card_template("multiple_choice_quiz", cfg)
    assert template.count("QUESTION ") == 5
    assert template.count("\nA: ") == 5
    assert "ANSWER:" in template


def _random_cfg():
    return make_cfg(
        quiz={
            "enabled": True,
            "questions_per_post": 5,
            "options_per_question": 3,
            "option_labels": ["A", "B", "C"],
            "randomize_questions": True,
            "randomize_options": True,
            "reveal_answers_in_first_comment": True,
        },
        first_comment={"enabled": True, "content": "practice_prompt", "reveal_answers": True},
    )


def test_randomization_is_stable_and_keeps_answers_correct():
    cfg = _random_cfg()
    questions = [
        QuizQuestion(question="Q1", options=["a1", "b1", "c1"], correct_answer="b1", correct_option="B"),
        QuizQuestion(question="Q2", options=["a2", "b2", "c2"], correct_answer="c2", correct_option="C"),
        QuizQuestion(question="Q3", options=["a3", "b3", "c3"], correct_answer="a3", correct_option="A"),
    ]

    first = _apply_quiz_randomization(questions, cfg, "topic", "title")
    second = _apply_quiz_randomization(questions, cfg, "topic", "title")
    assert [q.question for q in first] == [q.question for q in second]
    assert sorted(q.question for q in first) == ["Q1", "Q2", "Q3"]

    labels = cfg.quiz_option_labels()
    for q in first:
        idx = labels.index(q.correct_option)
        assert q.options[idx] == q.correct_answer


def test_finalize_content_uses_shuffled_questions_for_card_and_answer_key():
    cfg = _random_cfg()
    content = PostContent(
        topic="Synonym practice",
        pillar="Synonyms Quiz",
        image_prompt=" ".join(["classroom"] * 40) + " no text, no watermark, no logo",
        title="Pick the right synonym",
        hook="Which word fits best?",
        caption=" ".join(["word"] * 40),
        hashtags=["#FluentPath"],
        cta="Comment your answers.",
        alt_text="A clean quiz card",
        questions=[
            QuizQuestion(
                question="Choose a synonym of happy.",
                options=["sad", "joyful", "angry"],
                correct_option="B",
                correct_answer="joyful",
                explanation="Joyful means happy.",
            )
        ],
    )

    result = _finalize_content(content, cfg, "Synonyms Quiz", "Synonym Challenge", "multiple_choice")
    q = result.questions[0]
    assert "B: joyful" in result.card_description or "A: joyful" in result.card_description \
        or "C: joyful" in result.card_description
    assert q.options[cfg.quiz_option_labels().index(q.correct_option)] == "joyful"
    assert "joyful" in result.practice_prompt
