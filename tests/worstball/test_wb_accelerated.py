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


def test_a_late_week_is_not_labelled_settled_early():
    """Critic 3: a consequential week whose data arrived after the ordinary
    72-hour deadline was still labelled 'settled early'."""
    from types import SimpleNamespace
    from unittest import mock
    from leaguepage.worstball import weekly as wk
    sd = SimpleNamespace(stats_player={("g1", "x"): {}}, stats_team={("g1", "T"): {}}, pbp={"games": {"g1"}},
                         revisions={"stats_player": {"updated_at": "2026-12-20T00:00:00Z"}})
    result = SimpleNamespace(teams={})
    with mock.patch("leaguepage.nfl_stats.normalize.scheduled_games", return_value=["g1"]), \
            mock.patch("leaguepage.nfl_stats.normalize.completed_games", return_value=["g1"]), \
            mock.patch.object(pl, "week_window", return_value=(ENDED, ENDED)), \
            mock.patch.object(pl, "week_completed_at", return_value=ENDED):
        def status(as_of):
            return pl.week_status(sd, 14, result, settlement_hours=72, as_of=as_of, lock_ok=True,
                                  accelerated=ACCEL, next_lock=NEXT_LOCK)
        early = status(NEXT_LOCK - timedelta(minutes=30))
        assert early[0] == wk.FINAL and any(r.startswith("settled early") for r in early[1])
        late = status(ENDED + timedelta(hours=80))
        assert late[0] == wk.FINAL and not any(r.startswith("settled early") for r in late[1])

