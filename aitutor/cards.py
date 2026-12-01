"""Flashcard helpers: normalization and near-duplicate detection (pure functions, no DB)."""
from __future__ import annotations

import re

CARD_TYPES = ("concept", "definition", "process", "example", "fact", "comparison", "code")

# Words that carry no meaning for duplicate detection ("What is a ...", "Explain the ...").
_FILLER = set("""a an the is are was were be of to in on for and or with by as at from that this these those it its
what which who whom whose why how when where does do did can could should would will explain describe define
name list give state identify briefly main key two three difference between""".split())

DUPLICATE_THRESHOLD = 0.8


def _strip_markup(text: str) -> str:
    text = re.sub(r"```[^\n]*\n?", " ", text)  # keep code content, drop fences
    return re.sub(r"[`*_>#]", " ", text)


def _singular(w: str) -> str:
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")) else w


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_+#]+", _strip_markup(text).lower())


def norm_key(text: str) -> str:
    """Canonical form of a card question: lowercase content words (singular), filler removed, order kept."""
    words = tokens(text)
    content = [_singular(w) for w in words if w not in _FILLER]
    return " ".join(content) or " ".join(_singular(w) for w in words)


def similarity(a: str, b: str) -> float:
    """Jaccard similarity of the content-word sets of two norm keys."""
    sa, sb = set(a.split()), set(b.split())
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def is_duplicate(key: str, other: str) -> bool:
    if not key or not other:
        return False
    if key == other:
        return True
    # Short questions need an exact match; longer ones may differ slightly in wording.
    a, b = set(key.split()), set(other.split())
    small, big = (a, b) if len(a) <= len(b) else (b, a)
    if len(small) < 3:
        return False
    if similarity(key, other) >= DUPLICATE_THRESHOLD:
        return True
    # Same question with a few extra words ("... behind one interface?"): all content words contained.
    return small <= big and len(small) / len(big) >= 0.5


def find_duplicate(key: str, existing: list[tuple[int, str]]) -> int | None:
    """Return the id of the first existing (id, norm_key) that duplicates key."""
    for cid, other in existing:
        if is_duplicate(key, other):
            return cid
    return None
