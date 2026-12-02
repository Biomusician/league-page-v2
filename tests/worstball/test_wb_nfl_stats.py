"""nfl_stats: fetch safety, pbp/FTN derivations, identity, normalization. Synthetic and offline."""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
from pathlib import Path

import pytest

from leaguepage.nfl_stats import derive, fetch, identity, normalize
from leaguepage.nfl_stats import sources as src
from leaguepage.worstball import rules, scoring
from leaguepage.worstball import stats as st

RS = rules.load_ruleset("balanced_v0.2")


# --- fetch ---------------------------------------------------------------

def _fake_release(files: dict, updated="2026-12-01T00:00:00Z"):
    assets = [{"name": n, "size": len(b), "updated_at": updated,
               "digest": "sha256:" + hashlib.sha256(b).hexdigest(),
               "browser_download_url": f"https://x/{n}"} for n, b in files.items()]
    return {"assets": assets}


def test_fetch_downloads_verifies_and_skips_unchanged(tmp_path):
    body = b"a,b\n1,2\n"
    calls = []

    def get_json(url):
        return _fake_release({"games.csv.gz": body})

    def download(url, dest):
        calls.append(url)
        Path(dest).write_bytes(body)

    wanted = [(src.SOURCES["schedules"], None)]
    r = fetch.sync_sources(wanted, get_json=get_json, download=download, cache_dir=tmp_path)
    assert r["changed"] == ["schedules/games.csv.gz"] and len(calls) == 1
    assert (tmp_path / "schedules" / "games.csv.gz").read_bytes() == body
    r = fetch.sync_sources(wanted, get_json=get_json, download=download, cache_dir=tmp_path)
    assert r["unchanged"] == ["schedules/games.csv.gz"] and len(calls) == 1
    rev = fetch.revision(src.SOURCES["schedules"], None, tmp_path)
    assert rev["sha256"] == hashlib.sha256(body).hexdigest()


def test_fetch_rejects_truncated_or_tampered_download_and_keeps_old_file(tmp_path):
    good = b"good-bytes"
    dest = tmp_path / "schedules" / "games.csv.gz"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"old")
    wanted = [(src.SOURCES["schedules"], None)]

    def short(url, d):
        Path(d).write_bytes(good[:3])

    with pytest.raises(fetch.FetchError):
        fetch.sync_sources(wanted, get_json=lambda u: _fake_release({"games.csv.gz": good}),
                           download=short, cache_dir=tmp_path)
    assert dest.read_bytes() == b"old" and not list(dest.parent.glob("*.part"))

    def tampered(url, d):
        Path(d).write_bytes(b"evil-bytes")   # same length, wrong digest

    with pytest.raises(fetch.FetchError):
        fetch.sync_sources(wanted, get_json=lambda u: _fake_release({"games.csv.gz": good}),
                           download=tampered, cache_dir=tmp_path)
    assert dest.read_bytes() == b"old"


def test_revision_detects_a_file_changed_behind_the_manifest(tmp_path):
    body = b"x"
    fetch.sync_sources([(src.SOURCES["schedules"], None)], get_json=lambda u: _fake_release({"games.csv.gz": body}),
                       download=lambda u, d: Path(d).write_bytes(body), cache_dir=tmp_path)
    (tmp_path / "schedules" / "games.csv.gz").write_bytes(b"y")
    with pytest.raises(fetch.FetchError):
        fetch.revision(src.SOURCES["schedules"], None, tmp_path)


# --- derive --------------------------------------------------------------

PBP_COLS = ["game_id", "play_id", "season_type", "week", "home_team", "away_team", "posteam", "defteam",
            "play_type", "qb_kneel", "rush_attempt", "rusher_player_id", "yards_gained", "touchdown", "td_team",
            "td_player_id", "return_touchdown", "punt_returner_player_id", "kickoff_returner_player_id",
            "lateral_punt_returner_player_id", "lateral_kickoff_returner_player_id", "fumble",
            "field_goal_result", "extra_point_result", "two_point_conv_result", "defensive_two_point_conv",
            "safety", "receiver_player_id", "pass_attempt", "complete_pass", "two_point_attempt", "sack",
            "kicker_player_id"]


def write_pbp(path, plays):
    with gzip.open(path, "wt", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, PBP_COLS)
        w.writeheader()
        for i, p in enumerate(plays):
            row = {c: "" for c in PBP_COLS}
            row.update(game_id="G", play_id=str(i + 1), season_type="REG", week="1", home_team="HOM",
                       away_team="AWY", qb_kneel="0", rush_attempt="0", touchdown="0", return_touchdown="0",
                       fumble="0", safety="0", pass_attempt="0", complete_pass="0", two_point_attempt="0",
                       sack="0", defensive_two_point_conv="0")
            row.update(p)
            w.writerow(row)


def synthetic_pbp(tmp_path):
    plays = [
        dict(posteam="HOM", defteam="AWY", play_type="qb_kneel", qb_kneel="1", rush_attempt="1",
             rusher_player_id="QB1", yards_gained="-1"),
        dict(posteam="HOM", defteam="AWY", play_type="qb_kneel", qb_kneel="1", rush_attempt="1",
             rusher_player_id="QB1", yards_gained="-2"),
        # HOM offensive TD + XP
        dict(posteam="HOM", defteam="AWY", play_type="pass", touchdown="1", td_team="HOM", pass_attempt="1",
             complete_pass="1", receiver_player_id="WR1"),
        dict(posteam="HOM", defteam="AWY", play_type="extra_point", extra_point_result="good"),
        # AWY pick-six against HOM's offense + XP: not allowed by HOM's... scored BY AWY's defense
        dict(posteam="HOM", defteam="AWY", play_type="pass", touchdown="1", td_team="AWY", pass_attempt="1",
             receiver_player_id="WR1"),
        dict(posteam="AWY", defteam="HOM", play_type="extra_point", extra_point_result="good"),
        # AWY punt-return TD by a returner (special teams: counts against HOM's DST)
        dict(posteam="HOM", defteam="AWY", play_type="punt", touchdown="1", td_team="AWY", return_touchdown="1",
             td_player_id="PR1", punt_returner_player_id="PR1"),
        dict(posteam="AWY", defteam="HOM", play_type="extra_point", extra_point_result="good"),
        # AWY field goal
        dict(posteam="AWY", defteam="HOM", play_type="field_goal", field_goal_result="made",
             kicker_player_id="K1"),
        # penalty safety against AWY's offense (no_play row)
        dict(posteam="AWY", defteam="HOM", play_type="no_play", safety="1"),
        # a 2-pt pass is not a target
        dict(posteam="HOM", defteam="AWY", play_type="pass", pass_attempt="1", receiver_player_id="WR1",
             two_point_attempt="1"),
        dict(posteam="HOM", defteam="AWY", play_type="pass", pass_attempt="1", receiver_player_id="WR2"),
    ]
    path = tmp_path / "pbp.csv.gz"
    write_pbp(path, plays)
    return derive.derive_pbp(path)


def test_pbp_derivations(tmp_path):
    d = synthetic_pbp(tmp_path)
    assert d["kneels"]["G|QB1"] == [2, -3]
    assert d["return_tds"] == {"G|PR1": 1}
    assert d["scoring"]["G"]["AWY"] == {"def_td": 6, "conv_after_def_td": 1, "st_td": 6, "conv_after_st_td": 1,
                                        "fg": 3}
    assert d["scoring"]["G"]["HOM"] == {"off_td": 6, "conv_after_off_td": 1, "safety_vs_offense": 2}
    assert d["td_counts"]["G"]["AWY"] == {"def_td": 1, "st_td": 1}
    assert [t[1] for t in d["targets"]["G"]] == ["WR1", "WR1", "WR2"]   # the 2-pt try is not a target
    assert d["kickers"]["G"] == ["K1"]


def test_missing_required_column_raises(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("game_id,play_id\nG,1\n", encoding="utf-8")
    with pytest.raises(KeyError):
        list(derive.iter_rows(path, ("game_id", "is_drop")))


def ftn_game(plays, rows=None, box=None):
    rows = rows if rows is not None else max(len(plays), 1)
    return {"rows": rows, "box_nonzero": rows if box is None else box, "plays": plays, "date_pulled": "x"}


def test_charting_completeness_rules():
    targets = [["1", "WR1", False], ["2", "WR1", True], ["3", "WR2", False]]
    full = {"1": [True, True], "2": [False, True], "3": [False, True]}
    assert derive.game_charting_complete(targets, ftn_game(full)) == (True, "charted")
    assert derive.game_charting_complete(targets, None)[0] is False
    assert derive.game_charting_complete(targets, ftn_game({"1": [True, True]}))[0] is False   # target missing
    shell = {"1": [False, False], "2": [False, False], "3": [False, False]}                    # no catchable balls
    assert derive.game_charting_complete(targets, ftn_game(shell))[0] is False
    assert derive.game_charting_complete(targets, ftn_game(full, box=0))[0] is False
    # a drop flag on a completion does not count
    assert derive.drops_by_receiver(targets, ftn_game({"1": [True, True], "2": [True, True], "3": [False, True]})) \
        == {"WR1": 1}


# --- identity ------------------------------------------------------------

def test_identity_agreement_conflicts_and_overrides():
    roster_index = ({"10": {"00-A": {"2026"}}, "11": {"00-B": {"2026"}}, "12": {"00-C": {"2023"}},
                     "13": {"00-C": {"2026"}}},
                    {"555": {"00-E"}}, {})
    meta = {"10": {"gsis_id": "00-A"}, "11": {"gsis_id": "00-Z"},     # 11: methods disagree
            "14": {"rotowire_id": 555}, "15": {}}
    res = identity.resolve(["10", "11", "12", "13", "14", "15"], meta, roster_index)
    assert res["10"].state == identity.RESOLVED and res["10"].gsis_id == "00-A"
    assert res["11"].state == identity.CONFLICT and res["11"].gsis_id is None
    assert res["12"].state == res["13"].state == identity.CONFLICT        # one gsis, two Sleeper ids
    assert res["14"].gsis_id == "00-E" and "third_party:rotowire_id" in res["14"].methods["00-E"]
    assert res["15"].state == identity.UNRESOLVED and not identity.usable(res["15"])
    fixed = identity.resolve(["11"], meta, roster_index,
                             {"11": {"sleeper_id": "11", "gsis_id": "00-B", "reason": "verified by birth date"}})
    assert fixed["11"].state == identity.OVERRIDDEN and identity.usable(fixed["11"])


def test_identity_has_no_name_join():
    # identical names never resolve anything by themselves
    res = identity.resolve(["20"], {"20": {"name": "Same Name"}}, ({}, {}, {}))
    assert res["20"].state == identity.UNRESOLVED


def test_dst_team_mapping():
    assert identity.dst_team("LAR") == "LA" and identity.dst_team("LV") == "LV"
    assert identity.dst_team("XYZ") is None


# --- normalize -----------------------------------------------------------

def season_data(stats_rows=None, team_rows=None, scoring_map=None, ftn=None, targets=None, home_score="17",
                away_score="10", touches=None):
    sched = {"G": {"game_id": "G", "season": "2026", "game_type": "REG", "week": "1", "home_team": "HOM",
                   "away_team": "AWY", "home_score": home_score, "away_score": away_score}}
    if touches is None:
        # by default pbp agrees with the stats rows (as it does on real 2026 data)
        touches = {f"{g}|{pid}": [int(r["carries"] or 0), int(r["targets"] or 0), int(r["attempts"] or 0)]
                   for (g, pid), r in (stats_rows or {}).items() if (r.get("carries") or "0").isdigit()}
    if scoring_map is None:
        scoring_map = {"G": {"HOM": {"off_td": 14, "fg": 3}, "AWY": {"off_td": 7, "fg": 3}}}
    pbp = {"kneels": {"G|QB1": [2, -3]}, "return_tds": {}, "targets": {"G": targets or []},
           "scoring": scoring_map, "td_counts": {}, "kickers": {}, "touches": touches}
    revs = {k: {"sha256": k * 8, "updated_at": "2026-12-02T00:00:00Z"} for k in
            ("stats_player", "stats_team", "pbp", "schedules", "ftn_charting")}
    return normalize.SeasonData(2026, stats_rows or {}, team_rows or {}, pbp, ftn, sched, revs)


def sp_row(**over):
    row = {f: "0" for f in ("attempts", "completions", "passing_yards", "passing_interceptions", "sacks_suffered",
                            "passing_tds", "rushing_tds", "targets", "receptions", "receiving_yards",
                            "receiving_tds", "fumbles_total", "fumbles_lost_total", "fg_made", "fg_blocked",
                            "pat_made", "pat_missed", "pat_blocked", "carries", "rushing_yards",
                            "passing_2pt_conversions", "rushing_2pt_conversions", "receiving_2pt_conversions",
                            "fg_missed", "fg_missed_0_19", "fg_missed_20_29", "fg_missed_30_39",
                            "fg_missed_40_49", "fg_missed_50_59", "fg_missed_60_", "fg_made_0_19",
                            "fg_made_20_29", "fg_made_30_39", "fg_made_40_49", "fg_made_50_59", "fg_made_60_")}
    row.update(team="HOM", player_display_name="Test Player", position="QB")
    row.update(over)
    return row


def test_kneels_are_subtracted_and_zero_kneel_qb_is_unaffected():
    sd = season_data({("G", "QB1"): sp_row(carries="5", rushing_yards="12")}, ftn={"games": {}})
    line = normalize.player_line(sd, "G", "QB1")
    assert (line.values["rush_attempts"], line.values["rush_yards"]) == (3, 15)
    assert line.status.get("drops") is None and line.values["drops"] == 0   # no targets, nothing to drop


def test_fg_buckets_must_reconcile_or_the_line_is_invalid():
    sd = season_data({("G", "K1"): sp_row(fg_missed="2", fg_missed_20_29="1", fg_missed_50_59="0")},
                     ftn={"games": {}})
    line = normalize.player_line(sd, "G", "K1")
    assert line.status["fg_missed_0_29"] == st.INVALID


def test_blank_scoring_field_is_null_not_zero():
    sd = season_data({("G", "RB1"): sp_row(carries="")}, ftn={"games": {}})
    line = normalize.player_line(sd, "G", "RB1")
    assert line.status["rush_attempts"] == st.NULL
    assert scoring.score_line(line, RS, "CHARTED").status == scoring.INCOMPLETE


def test_drops_follow_charting_completeness():
    targets = [["1", "WR1", False], ["2", "WR1", True]]
    stats = {("G", "WR1"): sp_row(targets="2", receptions="1", receiving_yards="9", position="WR")}
    charted = {"games": {"G": ftn_game({"1": [True, True], "2": [False, True]})}}
    line = normalize.player_line(season_data(stats, ftn=charted, targets=targets), "G", "WR1")
    assert line.values["drops"] == 1 and "drops" not in line.status
    late = normalize.player_line(season_data(stats, ftn={"games": {}}, targets=targets), "G", "WR1")
    assert late.status["drops"] == st.NOT_YET_AVAILABLE and late.values["drops"] is None
    shell = {"games": {"G": ftn_game({"1": [False, False], "2": [False, False]})}}
    bad = normalize.player_line(season_data(stats, ftn=shell, targets=targets), "G", "WR1")
    assert bad.status["drops"] == st.COVERAGE_INCOMPLETE
    core = normalize.player_line(season_data(stats, ftn=None, targets=targets), "G", "WR1")
    assert core.status["drops"] == st.NOT_APPLICABLE
    assert scoring.score_line(core, RS, "CORE").status == scoring.COMPLETE


def test_dst_points_allowed_excludes_scores_against_the_offense_and_must_reconcile():
    team_rows = {("G", t): {"passing_yards": "250", "sack_yards_lost": "-14", "rushing_yards": "100",
                            "sacks_suffered": "2", "def_interceptions": "1", "fumble_recovery_opp": "0",
                            "def_safeties": "0", "def_fg_blocks": "0", "def_pat_blocks": "0",
                            "def_punt_blocks": "1", "def_2pt_made": "0"} for t in ("HOM", "AWY")}
    scoring_map = {"G": {"AWY": {"def_td": 6, "conv_after_def_td": 1, "fg": 3}, "HOM": {"off_td": 14, "fg": 3}}}
    sd = season_data(team_rows=team_rows, scoring_map=scoring_map, ftn={"games": {}})
    hom = normalize.dst_line(sd, "G", "HOM")
    assert hom.values["points_allowed"] == 3             # AWY's pick-six and its XP are not HOM's defense's fault
    assert hom.values["net_yards_allowed"] == 250 - 14 + 100
    assert hom.values["def_sacks"] == 2 and hom.values["def_blocked_kicks"] == 1
    # a classification that does not reproduce the scoreboard is INVALID, not guessed
    off = season_data(team_rows=team_rows, scoring_map=scoring_map, ftn={"games": {}}, away_score="11")
    assert normalize.dst_line(off, "G", "HOM").status["points_allowed"] == st.INVALID


def test_dst_without_team_stats_is_not_yet_available():
    sd = season_data(ftn={"games": {}})
    line = normalize.dst_line(sd, "G", "HOM")
    assert line.status["points_allowed"] == st.NOT_YET_AVAILABLE
    assert scoring.score_line(line, RS, "CORE").status == scoring.INCOMPLETE



# --- critic 4: injected faults must never become plausible scores ---------

def test_pbp_disagreeing_with_the_stats_row_invalidates_pbp_derived_stats():
    stats = {("G", "QB1"): sp_row(carries="7", rushing_yards="12")}
    sd = season_data(stats, ftn={"games": {}}, touches={"G|QB1": [8, 0, 0]})   # truncated/duplicated pbp
    line = normalize.player_line(sd, "G", "QB1")
    assert line.status["rush_attempts"] == st.INVALID
    assert scoring.score_line(line, RS, "CORE").status == scoring.INVALID


def test_missing_stats_row_for_a_player_with_plays_is_not_a_zero_line():
    sd = season_data({}, ftn={"games": {}}, touches={"G|QB9": [2, 0, 34]})
    line = normalize.player_line(sd, "G", "QB9")
    assert line.status["pass_attempts"] == st.INVALID
    assert scoring.score_line(line, RS, "CORE").status == scoring.INVALID


def test_corrupt_value_is_invalid_under_the_stat_name():
    sd = season_data({("G", "QB1"): sp_row(sacks_suffered="2.5")}, ftn={"games": {}})
    line = normalize.player_line(sd, "G", "QB1")
    assert line.status["sacks_taken"] == st.INVALID
    assert scoring.score_line(line, RS, "CORE").status == scoring.INVALID


def test_scoring_that_does_not_reproduce_the_scoreboard_invalidates_return_and_dst_tds():
    bad = {"G": {"HOM": {"off_td": 6}, "AWY": {"off_td": 7, "fg": 3}}}      # a HOM TD play went missing
    sd = season_data({("G", "PR1"): sp_row()}, scoring_map=bad, ftn={"games": {}})
    assert normalize.player_line(sd, "G", "PR1").status["return_tds"] == st.INVALID


def test_one_blank_score_means_the_game_is_not_complete():
    sd = season_data(away_score="")
    assert normalize.completed_games(sd, 1) == []


@pytest.mark.parametrize("bad", ["1.0", "true", "Y"])
def test_unexpected_pbp_flag_encoding_raises(tmp_path, bad):
    path = tmp_path / "pbp.csv.gz"
    write_pbp(path, [dict(posteam="HOM", defteam="AWY", play_type="qb_kneel", qb_kneel=bad, rush_attempt="1",
                          rusher_player_id="QB1", yards_gained="-1")])
    with pytest.raises(ValueError):
        derive.derive_pbp(path)


def test_duplicate_play_raises(tmp_path):
    path = tmp_path / "pbp.csv.gz"
    write_pbp(path, [dict(posteam="HOM", defteam="AWY", play_type="run"), dict(posteam="HOM", defteam="AWY")])
    with open(path, "rb"):
        pass
    import gzip as gz
    rows = gz.open(path, "rt", encoding="utf-8").read().splitlines()
    rows[2] = rows[2].replace(",2,", ",1,", 1)          # second play reuses play_id 1
    with gz.open(path, "wt", encoding="utf-8", newline="") as fh:
        fh.write("\n".join(rows) + "\n")
    with pytest.raises(ValueError):
        derive.derive_pbp(path)


def test_unexpected_ftn_flag_raises(tmp_path):
    path = tmp_path / "ftn.csv"
    path.write_text("nflverse_game_id,nflverse_play_id,is_drop,is_catchable_ball,n_defense_box,date_pulled\n"
                    "G,1,true,false,6,x\n", encoding="utf-8")
    with pytest.raises(ValueError):
        derive.derive_ftn(path)


def test_file_without_a_manifest_entry_has_no_provenance(tmp_path):
    (tmp_path / "schedules").mkdir()
    (tmp_path / "schedules" / "games.csv.gz").write_bytes(b"x")
    (tmp_path / "manifest.json").write_text("{}", encoding="utf-8")
    with pytest.raises(fetch.FetchError):
        fetch.revision(src.SOURCES["schedules"], None, tmp_path)


def test_override_cannot_double_claim_a_resolved_player():
    roster_index = ({"10": {"00-A": {"2026"}}}, {}, {})
    res = identity.resolve(["10", "11"], {"10": {"gsis_id": "00-A"}}, roster_index,
                           {"11": {"sleeper_id": "11", "gsis_id": "00-A", "reason": "typo"}})
    assert res["10"].state == res["11"].state == identity.CONFLICT
