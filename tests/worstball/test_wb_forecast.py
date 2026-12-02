"""Prospective forecasts: no leakage, abstention after kickoff, insert-only, honest scoring."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from leaguepage.worstball import calibration as cb
from leaguepage.worstball import db, forecast as fc, rules

UTC = timezone.utc
KICK = datetime(2026, 12, 4, 1, 15, tzinfo=UTC)
COEFS = {"pts": 1.0}


def rec(pid, week, pos, pts, played=True, team="AAA"):
    return cb.Rec(2026, week, pos, pid, pid.upper(), team, {"pts": pts}, 0.0, 10, played, True)


def history():
    recs = []
    for w in range(1, 13):
        recs += [rec("dst-a", w, "DEF", 0.0), rec("dst-b", w, "DEF", 0.0, team="BBB")]
        recs.append(rec("steady", w, "RB", 4.0))
        recs.append(rec("rare", w, "RB", 30.0, played=(w == 12)))      # one big game
        recs.append(rec("other", w, "RB", -2.0, team="BBB"))
    return recs


def test_later_data_cannot_change_a_forecast():
    base = fc.forecast_week(history(), COEFS, 2026, 13)
    future = history() + [rec("steady", 13, "RB", 99.0), rec("steady", 14, "RB", -99.0)]
    assert fc.forecast_week(future, COEFS, 2026, 13) == base


def test_one_big_game_is_shrunk_and_availability_counts():
    f = {x["gsis_id"]: x for x in fc.forecast_week(history(), COEFS, 2026, 13)}
    assert f["rare"]["expected_if_plays"] < 30.0 / 2          # 1 appearance vs 4 pseudo-appearances
    assert f["rare"]["p_available"] < f["steady"]["p_available"]
    assert f["steady"]["low80"] <= f["steady"]["expected_if_plays"] <= f["steady"]["high80"]


def test_batch_refused_at_kickoff_and_started_games_abstain(tmp_path):
    con = db.connect(tmp_path / "wb.sqlite3")
    rs = rules.load_ruleset("balanced_v0.2")
    rows = fc.forecast_week(history(), COEFS, 2026, 13)
    kick = {"AAA": KICK, "BBB": KICK + timedelta(days=3)}
    with pytest.raises(fc.ForecastError):
        fc.record_batch(con, rows, season=2026, week=13, ruleset=rs, kickoff_by_team=kick, revisions={}, now=KICK)
    out = fc.record_batch(con, rows, season=2026, week=13, ruleset=rs, kickoff_by_team=kick, revisions={"x": "sha"},
                          now=KICK - timedelta(hours=1))
    assert out["forecasts"] == len(rows)
    # a batch made between AAA's kickoff and BBB's is refused outright (the week has started)
    with pytest.raises(fc.ForecastError):
        fc.record_batch(con, rows, season=2026, week=13, ruleset=rs, kickoff_by_team=kick, revisions={},
                        now=KICK + timedelta(hours=1))


def test_outcomes_are_recorded_once_and_scored(tmp_path):
    con = db.connect(tmp_path / "wb.sqlite3")
    rs = rules.load_ruleset("balanced_v0.2")
    rows = fc.forecast_week(history(), COEFS, 2026, 13)
    bid = fc.record_batch(con, rows, season=2026, week=13, ruleset=rs, kickoff_by_team={"AAA": KICK, "BBB": KICK},
                          revisions={}, now=KICK - timedelta(days=1))["batch_id"]
    week13 = [rec("steady", 13, "RB", 5.0), rec("other", 13, "RB", -1.0, team="BBB"),
              rec("rare", 13, "RB", 0.0, played=False), rec("dst-a", 13, "DEF", 0.0)]
    assert fc.record_outcomes(con, bid, week13, COEFS) == len(rows)
    assert fc.record_outcomes(con, bid, week13, COEFS) == 0              # insert-only: never rewritten
    ref = {"RB": {"mean": 1.0, "share": 0.5}, "DEF": {"mean": 0.0, "share": 1.0}}
    ev = fc.evaluate(con, bid, ref)
    assert ev["n"] == len(rows) and 0 <= ev["availability"]["brier"] <= 1
    g = ev["given_appearance"]
    assert {"mse", "mae", "coverage80", "interval_score80", "skill_vs_reference"} <= set(g)
    assert "mae_reference" in ev["per_week"]
    # restricted to a common set of players (the comparison of two methods)
    assert fc.evaluate(con, bid, ref, only={"steady"})["n"] == 1
    assert fc.verify_batch(con, bid) == "ok"
    assert fc.stored_ruleset(con, bid).fingerprint == rs.fingerprint


def test_replace_cannot_rewrite_a_forecast_and_notes_cannot_open_a_second_batch(tmp_path):
    """Critic 2: INSERT OR REPLACE skipped the delete triggers; a notes-only
    edit changed the fingerprint and let a second batch in."""
    import dataclasses
    import sqlite3
    con = db.connect(tmp_path / "wb.sqlite3")
    rs = rules.load_ruleset("balanced_v0.2")
    rows = fc.forecast_week(history(), COEFS, 2026, 13)
    kick = {"AAA": KICK, "BBB": KICK}
    bid = fc.record_batch(con, rows, season=2026, week=13, ruleset=rs, kickoff_by_team=kick, revisions={},
                          now=KICK - timedelta(days=1))["batch_id"]
    for sql in ("INSERT OR REPLACE INTO forecasts SELECT batch_id, gsis_id, name, position, team, 0.01, 99, 99, "
                "0, 0, evidence FROM forecasts WHERE batch_id=1",
                "INSERT OR REPLACE INTO forecast_batch_meta VALUES (1, '{}', 'x')"):
        with pytest.raises(sqlite3.DatabaseError):
            con.execute(sql)
    assert fc.verify_batch(con, bid) == "ok"
    renoted = dataclasses.replace(rs, fingerprint="f" * 64)       # same key, different notes -> new fingerprint
    with pytest.raises(sqlite3.IntegrityError):
        fc.record_batch(con, rows, season=2026, week=13, ruleset=renoted, kickoff_by_team=kick, revisions={},
                        now=KICK - timedelta(hours=1))
    with pytest.raises(fc.ForecastError):
        fc.record_batch(con, rows, season=2026, week=14, ruleset=rs, kickoff_by_team=kick, revisions={},
                        now=KICK - timedelta(hours=1), method="vibes")


def test_outcomes_wait_until_the_week_is_final_and_every_line_scorable():
    """Critic 2: a schedule marked final before the stat file arrived wrote
    every player 'unavailable', permanently."""
    from types import SimpleNamespace
    from unittest import mock
    ended = datetime(2026, 12, 8, 4, 15, tzinfo=UTC)
    sd = SimpleNamespace(season=2026, stats_player={("g1", "steady"): {}}, pbp={"games": {"g1"}},
                         revisions={"stats_player": {"updated_at": "2026-12-08T12:00:00Z"}})
    week13 = [rec("steady", 13, "RB", 5.0)]
    with mock.patch("leaguepage.nfl_stats.normalize.scheduled_games", return_value=["g1", "g2"]), \
            mock.patch("leaguepage.nfl_stats.normalize.completed_games", return_value=["g1", "g2"]), \
            mock.patch("leaguepage.worstball.pipeline.week_completed_at", return_value=ended):
        why = fc.outcome_ready(sd, 13, week13, ["steady"], now=ended + timedelta(hours=80))
        assert any("g2: source rows missing" in w for w in why)
        sd.stats_player[("g2", "other")] = {}
        sd.pbp["games"].add("g2")
        assert any("not FINAL" in w for w in fc.outcome_ready(sd, 13, week13, ["steady"],
                                                               now=ended + timedelta(hours=10)))
        # 'other' has a stat row but no scorable record (INVALID line): wait
        assert any("no scorable line" in w for w in fc.outcome_ready(sd, 13, week13, ["steady", "other"],
                                                                      now=ended + timedelta(hours=80)))
        assert fc.outcome_ready(sd, 13, week13, ["steady"], now=ended + timedelta(hours=80)) == []


def test_forecast_tables_refuse_edits_and_a_second_batch(tmp_path):
    import sqlite3
    con = db.connect(tmp_path / "wb.sqlite3")
    rs = rules.load_ruleset("balanced_v0.2")
    rows = fc.forecast_week(history(), COEFS, 2026, 13)
    kick = {"AAA": KICK, "BBB": KICK}
    out = fc.record_batch(con, rows, season=2026, week=13, ruleset=rs, kickoff_by_team=kick, revisions={},
                          now=KICK - timedelta(days=1), inputs_sha=fc.inputs_fingerprint(history()))
    assert len(out["batch_sha256"]) == 64
    for sql in ("UPDATE forecasts SET expected_per_week = 99", "DELETE FROM forecasts",
                "UPDATE forecast_batches SET created_at = 'x'", "DELETE FROM forecast_batch_meta"):
        with pytest.raises(sqlite3.DatabaseError):
            con.execute(sql)
    with pytest.raises(sqlite3.IntegrityError):          # one batch per (week, method, ruleset)
        fc.record_batch(con, rows, season=2026, week=13, ruleset=rs, kickoff_by_team=kick, revisions={},
                        now=KICK - timedelta(hours=1))
    meta = con.execute("SELECT meta_json FROM forecast_batch_meta").fetchone()[0]
    assert '"ruleset_body"' in meta and '"git_head"' in meta


def test_naive_time_and_input_fingerprint():
    with pytest.raises(fc.ForecastError):
        fc.record_batch(None, [], season=2026, week=13, ruleset=None, kickoff_by_team={"AAA": KICK}, revisions={},
                        now=datetime(2026, 12, 1))
    a = history()
    assert fc.inputs_fingerprint(a) == fc.inputs_fingerprint(list(reversed(a)))
    a[0] = rec("dst-a", 1, "DEF", 1.0)
    assert fc.inputs_fingerprint(a) != fc.inputs_fingerprint(history())
