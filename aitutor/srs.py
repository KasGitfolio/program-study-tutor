"""SM-2 spaced repetition scheduler (Anki-style four-button variant).

Pure functions only, so the scheduling rules are easy to unit-test.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

RATINGS = ("again", "hard", "good", "easy")

MIN_EASE = 1.3
DEFAULT_EASE = 2.5
RELEARN_MINUTES = 10
MAX_INTERVAL_DAYS = 3650


@dataclass(frozen=True)
class CardState:
    ease: float = DEFAULT_EASE
    interval_days: float = 0.0
    repetitions: int = 0
    lapses: int = 0


def schedule(state: CardState, rating: str, now: datetime) -> tuple[CardState, datetime]:
    """Return the new card state and its next due time after a review."""
    if rating not in RATINGS:
        raise ValueError(f"rating must be one of {RATINGS}, got {rating!r}")

    if rating == "again":
        new = replace(
            state,
            ease=max(MIN_EASE, state.ease - 0.20),
            interval_days=0.0,
            repetitions=0,
            lapses=state.lapses + 1,
        )
        return new, now + timedelta(minutes=RELEARN_MINUTES)

    if rating == "hard":
        ease = max(MIN_EASE, state.ease - 0.15)
        interval = 1.0 if state.repetitions == 0 else max(1.0, state.interval_days * 1.2)
    elif rating == "good":
        ease = state.ease
        if state.repetitions == 0:
            interval = 1.0
        elif state.repetitions == 1:
            interval = 6.0
        else:
            interval = state.interval_days * state.ease
    else:  # easy
        ease = state.ease + 0.15
        if state.repetitions == 0:
            interval = 4.0
        elif state.repetitions == 1:
            interval = 6.0 * 1.3
        else:
            interval = state.interval_days * state.ease * 1.3

    interval = round(min(MAX_INTERVAL_DAYS, interval), 2)
    new = replace(state, ease=round(ease, 3), interval_days=interval, repetitions=state.repetitions + 1)
    return new, now + timedelta(days=interval)


def retention_estimate(ratings: list[str]) -> float | None:
    """Share of reviews answered successfully (hard/good/easy). None if no data."""
    if not ratings:
        return None
    ok = sum(1 for r in ratings if r != "again")
    return ok / len(ratings)
