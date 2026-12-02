"""Source-revision fault injection: after a provider replaces a file, the week's evidence
bundle still recomputes the old score and the cache gives the new one."""
from __future__ import annotations

import csv
import gzip
import json
from pathlib import Path

from leaguepage.nfl_stats import evidence, fetch, normalize
from leaguepage.nfl_stats import sources as src
from leaguepage.worstball import eligibility as el
from leaguepage.worstball import rules, scoring

RS = rules.load_ruleset("balanced_v0.2")
SP_NUMERIC = ("completions", "attempts", "passing_yards", "passing_tds", "passing_interceptions", "sacks_suffered",
              "passing_2pt_conversions", "carries", "rushing_yards", "rushing_tds", "rushing_2pt_conversions",
              "receptions", "targets", "receiving_yards", "receiving_tds", "receiving_2pt_conversions",
              "fumbles_total", "fumbles_lost_total", "fg_made", "fg_att", "fg_missed", "fg_blocked", "pat_made",
              "pat_att", "pat_missed", "pat_blocked", "fg_missed_0_19", "fg_missed_20_29", "fg_missed_30_39",
              "fg_missed_40_49", "fg_missed_50_59", "fg_missed_60_", "fg_made_0_19", "fg_made_20_29",
              "fg_made_30_39", "fg_made_40_49", "fg_made_50_59", "fg_made_60_", "fantasy_points",
              "fantasy_points_ppr")


def _write(path: Path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    opener = (lambda: gzip.open(path, "wt", encoding="utf-8", newline="")) if path.suffix == ".gz" else \
        (lambda: open(path, "w", encoding="utf-8", newline=""))
    with opener() as fh:
        w = csv.DictWriter(fh, fields)
        w.writeheader()
        for r in rows:
            w.writerow({f: r.get(f, "") for f in fields})


def _manifest(cache: Path):
    m = {}
    for p in cache.rglob("*"):
        if p.is_file() and p.name != "manifest.json":
            key = f"{p.parent.name}/{p.name}"
            m[key] = {"tag": p.parent.name, "asset": p.name, "size": p.stat().st_size, "sha256": fetch.sha256_file(p),
                      "updated_at": "2026-09-15T00:00:00Z", "fetched_at": "2026-09-15T01:00:00Z", "license": "x"}
    (cache / "manifest.json").write_text(json.dumps(m), encoding="utf-8")


def mini_cache(cache: Path, interceptions: int = 1):
    S = src.SOURCES
    qb = {f: "0" for f in SP_NUMERIC}
    qb.update(player_id="00-QB", player_display_name="Test Quarterback", position="QB", season="2026", week="1",
              season_type="REG", game_id="2026_01_AWY_HOM", team="HOM", opponent_team="AWY", attempts="30",
              completions="15", passing_yards="150", passing_interceptions=str(interceptions), sacks_suffered="2")
    _write(cache / "stats_player" / "stats_player_week_2026.csv.gz", S["stats_player"].required_columns, [qb])
    team = {f: "0" for f in S["stats_team"].required_columns}
    team.update(season="2026", week="1", season_type="REG", game_id="2026_01_AWY_HOM")
    _write(cache / "stats_team" / "stats_team_week_2026.csv.gz", S["stats_team"].required_columns,
           [dict(team, team="HOM", opponent_team="AWY"), dict(team, team="AWY", opponent_team="HOM")])
    cols = list(S["pbp"].required_columns) + ["home_team", "away_team", "lateral_rush"]
    base = {c: "0" for c in cols}
    base.update(game_id="2026_01_AWY_HOM", season_type="REG", week="1", home_team="HOM", away_team="AWY",
                posteam="HOM", defteam="AWY", play_type="pass", td_team="", td_player_id="", rusher_player_id="",
                receiver_player_id="", passer_player_id="00-QB", kicker_player_id="", punt_returner_player_id="",
                kickoff_returner_player_id="", lateral_punt_returner_player_id="",
                lateral_kickoff_returner_player_id="", field_goal_result="", extra_point_result="",
                two_point_conv_result="")
    plays = [dict(base, play_id=str(i + 1), pass_attempt="1") for i in range(30)]
    _write(cache / "pbp" / "play_by_play_2026.csv.gz", cols, plays)
    _write(cache / "ftn_charting" / "ftn_charting_2026.csv", list(S["ftn_charting"].required_columns), [])
    _write(cache / "snap_counts" / "snap_counts_2026.csv.gz", S["snap_counts"].required_columns,
           [dict(game_id="2026_01_AWY_HOM", season="2026", game_type="REG", week="1", pfr_player_id="QbXx00",
                 position="QB", team="HOM", offense_snaps="60", defense_snaps="0", st_snaps="0")])
    _write(cache / "weekly_rosters" / "roster_weekly_2026.csv", S["weekly_rosters"].required_columns,
           [dict(season="2026", team="HOM", position="QB", status="ACT", gsis_id="00-QB", pfr_id="QbXx00",
                 sleeper_id="999", week="1", game_type="REG")])
    _write(cache / "players" / "players.csv.gz", S["players"].required_columns,
           [dict(gsis_id="00-QB", display_name="Test Quarterback", pfr_id="QbXx00", position="QB")])
    _write(cache / "schedules" / "games.csv.gz", S["schedules"].required_columns,
           [dict(game_id="2026_01_AWY_HOM", season="2026", game_type="REG", week="1", gameday="2026-09-13",
                 gametime="13:00", away_team="AWY", away_score="0", home_team="HOM", home_score="0")])
    _manifest(cache)


def qb_total(cache_dir: Path) -> scoring.PlayerScore:
    sd = normalize.load_season(2026, charted=False, cache_dir=cache_dir)
    line = normalize.player_line(sd, "2026_01_AWY_HOM", "00-QB")
    return scoring.score_line(line, RS, "CORE")


def test_replaced_source_revision_still_recomputes_old_and_new_scores(tmp_path):
    cache, ev_dir = tmp_path / "cache", tmp_path / "evidence"
    mini_cache(cache, interceptions=1)
    old = qb_total(cache)
    bundle = evidence.build_bundle(2026, 1, charted=False, cache_dir=cache, evidence_dir=ev_dir)
    old_full_sha = bundle["files"]["stats_player"]["source_sha256"]

    # the provider corrects the stat: one more interception, file replaced, manifest updated
    mini_cache(cache, interceptions=2)
    new = qb_total(cache)
    assert new.total - old.total == 4 + 0       # one more INT; attempts unchanged

    bdir = evidence.bundle_cache_dir(2026, 1, bundle["bundle_id"], ev_dir)
    again = qb_total(bdir)
    assert again.total == old.total
    assert [(c.rule_id, c.quantity, c.points) for c in again.contributions] == \
        [(c.rule_id, c.quantity, c.points) for c in old.contributions]
    manifest = json.loads((bdir / "manifest.json").read_text(encoding="utf-8"))
    entry = manifest["stats_player/stats_player_week_2026.csv.gz"]
    assert entry["source_sha256"] == old_full_sha != fetch.sha256_file(
        cache / "stats_player" / "stats_player_week_2026.csv.gz")
    # participation evidence travels with the bundle too
    assert el.load_participation(2026, cache_dir=bdir).snaps


def test_identical_week_is_not_stored_twice(tmp_path):
    cache, ev_dir = tmp_path / "cache", tmp_path / "evidence"
    mini_cache(cache)
    a = evidence.build_bundle(2026, 1, charted=False, cache_dir=cache, evidence_dir=ev_dir)
    b = evidence.build_bundle(2026, 1, charted=False, cache_dir=cache, evidence_dir=ev_dir)
    assert a["bundle_id"] == b["bundle_id"]
    assert len([p for p in (ev_dir / "2026" / "week-01").iterdir()]) == 1


def test_a_tampered_bundle_is_refused(tmp_path):
    cache, ev_dir = tmp_path / "cache", tmp_path / "evidence"
    mini_cache(cache)
    b = evidence.build_bundle(2026, 1, charted=False, cache_dir=cache, evidence_dir=ev_dir)
    bdir = evidence.bundle_cache_dir(2026, 1, b["bundle_id"], ev_dir)
    with gzip.open(bdir / "stats_player" / "stats_player_week_2026.csv.gz", "at", encoding="utf-8") as fh:
        fh.write("")
    (bdir / "stats_player" / "stats_player_week_2026.csv.gz").write_bytes(b"tampered")
    import pytest
    with pytest.raises(fetch.FetchError):
        qb_total(bdir)
