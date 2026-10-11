from src.topics import is_duplicate, most_similar, normalize, token_overlap


def test_normalize_drops_stopwords_and_short_tokens():
    assert normalize("The Power of SABR in daily life") == {"power", "sabr", "life"}


def test_identical_topics_overlap_one():
    assert token_overlap("patience pays off", "patience pays off") == 1.0


def test_unrelated_topics_low_overlap():
    assert token_overlap("morning gratitude", "coding in python") < 0.3


def test_is_duplicate_flags_rephrase():
    recent = ["the power of patience in hard times"]
    assert is_duplicate("power of patience during hard times", recent) is True


def test_is_duplicate_allows_fresh_topic():
    recent = ["the power of patience", "money saving tips"]
    assert is_duplicate("kindness to parents", recent) is False


def test_most_similar_returns_best_match():
    recent = ["gratitude every morning", "saving money wisely"]
    prev, score = most_similar("morning gratitude practice", recent)
    assert prev == "gratitude every morning"
    assert score >= 0.6


def test_empty_topic_never_duplicate():
    assert token_overlap("", "anything here") == 0.0
    assert is_duplicate("", ["anything here"]) is False
