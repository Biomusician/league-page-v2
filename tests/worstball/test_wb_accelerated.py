"""Accelerated settlement for consequential playoff weeks: earlier, never forced."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from leaguepage.worstball import pipeline as pl

UTC = timezone.utc
ENDED = datetime(2026, 12, 15, 4, 30, tzinfo=UTC)          # Monday night game ends (week 14)
NEXT_LOCK = datetime(2026, 12, 18, 1, 15, tzinfo=UTC)      # Thursday kickoff, week 15
ACCEL = {"enabled": True, "lock_margin_minutes": 60, "min_hours_after_end": 36}
CONFIG = {"regular_season_weeks": list(range(1, 15)), "playoffs": {"weeks": [15, 16, 17]}}


def test_consequential_weeks_are_the_seeding_week_and_all_but_the_final():
    assert pl.consequential_weeks(CONFIG) == {14, 15, 16}
    assert pl.consequential_weeks({"regular_season_weeks": [1, 2]}) == set()


def test_ordinary_deadline_without_acceleration():
    assert pl.settle_deadline(ENDED, hours=72) == (ENDED + timedelta(hours=72), False)


def test_accelerated_deadline_is_one_hour_before_the_next_lock():
    deadline, early = pl.settle_deadline(ENDED, hours=72, accelerated=ACCEL, next_lock=NEXT_LOCK)
    assert early and deadline == NEXT_LOCK - timedelta(hours=1)
    assert deadline < ENDED + timedelta(hours=72)


def test_never_earlier_than_the_floor_after_the_game_ends():
    late_game = NEXT_LOCK - timedelta(hours=20)            # e.g. a postponed game ends Wednesday night
    deadline, early = pl.settle_deadline(late_game, hours=72, accelerated=ACCEL, next_lock=NEXT_LOCK)
    assert not early and deadline == late_game + timedelta(hours=72)


def test_acceleration_never_delays_settlement():
    far_lock = ENDED + timedelta(days=10)
    deadline, early = pl.settle_deadline(ENDED, hours=72, accelerated=ACCEL, next_lock=far_lock)
    assert not early and deadline == ENDED + timedelta(hours=72)
