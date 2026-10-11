"""Topic picking + similarity-based dedupe.

The LLM is told about recent topics, but we also enforce programmatically:
a new topic is rejected if it overlaps >= 0.7 with any recent topic.
"""
from __future__ import annotations

import re

# Very small stopword set to stop generic words from faking a match.
_STOP = {
    "the", "a", "an", "of", "to", "and", "or", "in", "on", "for", "with",
    "is", "are", "be", "your", "you", "how", "why", "what", "when", "daily",
    "today", "post", "about", "that", "this", "it", "at", "as", "by",
}

_WORD_RE = re.compile(r"[a-z0-9]+")


def normalize(text: str) -> set[str]:
    """Lowercase → words → drop stopwords → single-char tokens."""
    words = _WORD_RE.findall((text or "").lower())
    return {w for w in words if w not in _STOP and len(w) > 1}


def token_overlap(a: str, b: str) -> float:
    """Overlap coefficient: |A ∩ B| / min(|A|, |B|). 0.0 when either is empty."""
    ta, tb = normalize(a), normalize(b)
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    return inter / min(len(ta), len(tb))


def is_duplicate(topic: str, recent_topics: list[str], threshold: float = 0.7) -> bool:
    for prev in recent_topics:
        if token_overlap(topic, prev) >= threshold:
            return True
    return False


def most_similar(topic: str, recent_topics: list[str]) -> tuple[str | None, float]:
    best, score = None, 0.0
    for prev in recent_topics:
        s = token_overlap(topic, prev)
        if s > score:
            best, score = prev, s
    return best, score
