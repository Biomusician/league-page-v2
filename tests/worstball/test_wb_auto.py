"""The unattended planner: deadlines from the schedule, stage/certify windows,
rescoring and settlement, a missed lock never papered over. No network."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from leaguepage.nfl_stats import normalize as nz
from leaguepage.worstball import auto

UTC = timezone.utc


def game(gid, week, day, time):
    return {"game_id": gid, "game_type": "REG", "week": str(week), "gameday": day, "gametime": time,
            "home_score": "", "away_score": ""}


# week 1 locks on a WEDNESDAY (as 2026 did); week 2 on Thursday
SD = nz.SeasonData(2026, {}, {}, {"games": {}}, None,
                   {g["game_id"]: g for g in (game("a", 1, "2026-09-09", "20:20"), game("b", 1, "2026-09-13", "13:00"),
                                              game("c", 2, "2026-09-17", "20:15"), game("d", 2, "2026-09-20", "13:00"))},
                   {})
OFFICIAL = {"lock_policy": "snapshot", "regular_season_weeks": [1, 2], "playoffs": {"weeks": []}}
SHADOW = {"regular_season_weeks": [1, 2], "playoffs": {"weeks": []}}
W1 = datetime(2026, 9, 10, 0, 20, tzinfo=UTC)          # Wed 20:20 ET


def test_deadline_is_the_first_kickoff_even_on_a_wednesday():
    assert auto.deadlines(SD)[1] == W1


def test_stage_window_and_cutoff():
    assert auto.plan(SD, OFFICIAL, W1 - timedelta(hours=3)).stage == 1
    assert auto.plan(SD, OFFICIAL, W1 - timedelta(minutes=1)).stage is None     # too close: never capture
    assert auto.plan(SD, OFFICIAL, W1 - timedelta(hours=5)).stage is None
    assert auto.plan(SD, SHADOW, W1 - timedelta(hours=3)).stage is None          # shadow never captures


def test_certify_after_deadline_until_certified():
    p = auto.plan(SD, OFFICIAL, W1 + timedelta(minutes=30))
    assert p.certify == [1] and p.score == [1]
    p = auto.plan(SD, OFFICIAL, W1 + timedelta(minutes=30), lock_states={1: "SNAPSHOT_CERTIFIED"})
    assert p.certify == []
    assert auto.plan(SD, OFFICIAL, W1 + timedelta(minutes=10)).certify == []      # too soon after the lock


def test_every_started_week_is_rescored_and_final_weeks_settle():
    later = datetime(2026, 9, 25, tzinfo=UTC)
    p = auto.plan(SD, SHADOW, later, run_statuses={1: "FINAL", 2: "PROVISIONAL"}, official_locked=set())
    assert p.score == [1, 2] and p.settle == [1]
    p = auto.plan(SD, SHADOW, later, run_statuses={1: "FINAL"}, official_locked={1})
    assert p.settle == []


def test_a_late_run_never_stages_a_capture_for_a_passed_deadline():
    p = auto.plan(SD, OFFICIAL, W1 + timedelta(hours=6))
    assert p.stage is None and p.certify == [1]
