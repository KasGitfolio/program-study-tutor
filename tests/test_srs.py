from datetime import datetime, timedelta, timezone

import pytest

from aitutor.srs import MIN_EASE, CardState, retention_estimate, schedule

NOW = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)


def test_new_card_good_goes_to_one_day_then_six():
    s, due = schedule(CardState(), "good", NOW)
    assert s.interval_days == 1 and s.repetitions == 1 and due == NOW + timedelta(days=1)
    s, due = schedule(s, "good", NOW)
    assert s.interval_days == 6 and s.repetitions == 2
    s, _ = schedule(s, "good", NOW)
    assert s.interval_days == pytest.approx(6 * 2.5)


def test_again_resets_and_relearns_in_minutes():
    s = CardState(ease=2.5, interval_days=15, repetitions=3)
    s2, due = schedule(s, "again", NOW)
    assert s2.repetitions == 0 and s2.interval_days == 0 and s2.lapses == 1
    assert s2.ease == pytest.approx(2.3)
    assert due - NOW == timedelta(minutes=10)


def test_ease_never_below_minimum():
    s = CardState(ease=1.35)
    for _ in range(5):
        s, _ = schedule(s, "again", NOW)
    assert s.ease == MIN_EASE
    s, _ = schedule(s, "hard", NOW)
    assert s.ease == MIN_EASE


def test_easy_beats_good_beats_hard():
    s = CardState(ease=2.5, interval_days=10, repetitions=3)
    hard = schedule(s, "hard", NOW)[0].interval_days
    good = schedule(s, "good", NOW)[0].interval_days
    easy = schedule(s, "easy", NOW)[0].interval_days
    assert hard < good < easy
    assert schedule(s, "easy", NOW)[0].ease > s.ease


def test_new_card_easy_is_four_days():
    s, due = schedule(CardState(), "easy", NOW)
    assert s.interval_days == 4 and due == NOW + timedelta(days=4)


def test_interval_capped():
    s = CardState(ease=3.0, interval_days=3000, repetitions=10)
    assert schedule(s, "easy", NOW)[0].interval_days == 3650


def test_invalid_rating():
    with pytest.raises(ValueError):
        schedule(CardState(), "meh", NOW)


def test_retention_estimate():
    assert retention_estimate([]) is None
    assert retention_estimate(["good", "again", "easy", "hard"]) == 0.75
