"""Draft-prep sources and projections: synthetic rows only, no network, no real data files."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from leaguepage.sleeper import SleeperClient
from leaguepage.worstball.draftprep import projections as pj
from leaguepage.worstball.draftprep import sources as srcs
from leaguepage.worstball.draftprep.model import SRC_SLEEPER_SEASON, SRC_SLEEPER_WEEK


def row(pid, pos, stats, team="PHI", first="Test", last="Player", modified=1):
    return {"player_id": pid, "company": "rotowire", "category": "proj", "team": team, "last_modified": modified,
            "player": {"first_name": first, "last_name": last, "position": pos, "team": team}, "stats": stats}


# -- client ----------------------------------------------------------------


class FakeResp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body
        self.ok = status < 400
        self.content = b"x" if body is not None else b""
        self.text = ""

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, resp):
        self.resp, self.urls, self.headers = resp, [], {}

    def get(self, url, timeout=None):
        self.urls.append(url)
        return self.resp


def test_get_projections_uses_non_v1_base_and_positions():
    s = FakeSession(FakeResp(body=[{"player_id": "1"}]))
    c = SleeperClient(session=s, min_request_interval_seconds=0)
    assert c.get_projections(2025, 1, ("QB", "DEF")) == [{"player_id": "1"}]
    assert s.urls == ["https://api.sleeper.app/projections/nfl/2025/1?season_type=regular"
                      "&position[]=QB&position[]=DEF"]
    assert s.urls[0] == srcs.projections_url(c.base_url, 2025, 1, ("QB", "DEF"))
    c.get_projections(2027)
    assert s.urls[1].startswith("https://api.sleeper.app/projections/nfl/2027?season_type=regular&position[]=QB")


def test_get_projections_404_is_none():
    c = SleeperClient(session=FakeSession(FakeResp(status=404)), min_request_interval_seconds=0)
    assert c.get_projections(2030) is None


# -- snapshots -------------------------------------------------------------


def test_snapshot_round_trip_and_as_of(tmp_path):
    t1 = datetime(2026, 8, 1, 12, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 8, 20, 12, 0, tzinfo=timezone.utc)
    srcs.save_snapshot("sleeper_proj", 2026, [{"a": 1}], retrieved_at=t1, root=tmp_path, url="u1")
    srcs.save_snapshot("sleeper_proj", 2026, [{"a": 2}, {"a": 3}], retrieved_at=t2, root=tmp_path)
    assert [w for w, _ in srcs.list_snapshots("sleeper_proj", 2026, root=tmp_path)] == [t1, t2]
    latest = srcs.load_snapshot("sleeper_proj", 2026, root=tmp_path)
    assert latest["payload"] == [{"a": 2}, {"a": 3}] and latest["meta"]["n_rows"] == 2
    mid = srcs.load_snapshot("sleeper_proj", 2026, as_of="2026-08-10T00:00:00Z", root=tmp_path)
    assert mid["payload"] == [{"a": 1}] and mid["meta"]["url"] == "u1"
    assert srcs.load_snapshot("sleeper_proj", 2026, as_of=t2, root=tmp_path)["payload"][0] == {"a": 2}
    with pytest.raises(LookupError):
        srcs.load_snapshot("sleeper_proj", 2026, as_of="2026-07-01T00:00:00+00:00", root=tmp_path)
    with pytest.raises(LookupError):
        srcs.load_snapshot("sleeper_proj", 2026, week=1, root=tmp_path)   # weeks live apart from seasons
    with pytest.raises(ValueError):
        srcs.load_snapshot("sleeper_proj", 2026, as_of=datetime(2026, 9, 1), root=tmp_path)   # naive


def test_snapshot_refuses_overwrite_and_detects_tamper(tmp_path):
    t = datetime(2026, 8, 1, 12, 0, tzinfo=timezone.utc)
    path = srcs.save_snapshot("sleeper_proj", 2025, [1], week=1, retrieved_at=t, root=tmp_path)
    assert path.parent.name == "2025_w1" and path.name == "20260801T120000Z.json"
    with pytest.raises(FileExistsError):
        srcs.save_snapshot("sleeper_proj", 2025, [2], week=1, retrieved_at=t, root=tmp_path)
    assert json.loads(path.read_text(encoding="utf-8"))["payload"] == [1]
    data = json.loads(path.read_text(encoding="utf-8"))
    data["payload"] = [99]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        srcs.load_snapshot("sleeper_proj", 2025, week=1, root=tmp_path)


def test_fetch_projections_snapshots_once(tmp_path):
    class Client:
        base_url = "https://api.sleeper.app/v1"
        calls = 0

        def get_projections(self, season, week=None, positions=()):
            Client.calls += 1
            return [row("1", "QB", {"pass_att": 30})]

    t = datetime(2026, 8, 1, tzinfo=timezone.utc)
    snap = srcs.fetch_projections(Client(), 2025, 1, root=tmp_path, retrieved_at=t)
    assert Client.calls == 1 and snap["meta"]["n_rows"] == 1 and snap["meta"]["week"] == 1
    assert "/projections/nfl/2025/1?" in snap["meta"]["url"] and "/v1" not in snap["meta"]["url"]
    assert snap["meta"]["sha256"] == srcs.canonical_sha256(snap["payload"])
    with pytest.raises(FileExistsError):
        srcs.fetch_projections(Client(), 2025, 1, root=tmp_path, retrieved_at=t)


def test_fetch_projections_404_saves_nothing(tmp_path):
    class Client:
        base_url = "https://api.sleeper.app/v1"

        def get_projections(self, *a, **k):
            return None

    with pytest.raises(LookupError):
        srcs.fetch_projections(Client(), 2030, root=tmp_path)
    assert srcs.list_snapshots("sleeper_proj", 2030, root=tmp_path) == []


# -- projections -----------------------------------------------------------


def test_weekly_player_mapping():
    stats = {"pass_att": 30.0, "pass_cmp": 20.0, "pass_inc": 10.0, "pass_yd": 230.0, "pass_int": 0.7,
             "pass_sack": 2.0, "pass_td": 1.5, "rush_att": 4.0, "rush_yd": 20.0, "rush_td": 0.2,
             "fum": 0.4, "fum_lost": 0.2, "pass_2pt": 0.05, "rush_2pt": 0.01, "pts_half_ppr": 20.0,
             "cmp_pct": 66.0, "gp": 1.0, "adp_dd_ppr": 5.0}
    [p] = pj.from_sleeper([row("100", "QB", stats)], weekly=True, sleeper_to_gsis={"100": "00-0000100"},
                          season=2025)
    assert p.key == "00-0000100" and p.pos == "QB" and p.sleeper_id == "100" and p.team == "PHI"
    assert p.games == 0.0 and p.adp is None and p.flags == []
    assert p.per_game["pass_attempts"] == 30.0 and p.per_game["sacks_taken"] == 2.0
    assert p.per_game["two_pt_conversions"] == pytest.approx(0.06)
    assert p.stat("pass_incompletions") == 10.0
    assert "pts_half_ppr" not in p.per_game and "pass_inc" not in p.per_game
    assert set(p.sources.values()) == {SRC_SLEEPER_WEEK}


def test_receiver_mapping_and_returns():
    stats = {"rec_tgt": 8.0, "rec": 5.0, "rec_yd": 60.0, "rec_td": 0.4, "rec_2pt": 0.03, "pr_td": 0.02,
             "def_kr_td": 0.01, "rec_0_4": 1.0, "bonus_rec_wr": 0.2}
    [p] = pj.from_sleeper([row("200", "WR", stats)], weekly=True, sleeper_to_gsis={"200": "G2"}, season=2025)
    assert p.per_game["targets"] == 8.0 and p.stat("targets_without_reception") == 3.0
    assert p.per_game["return_tds"] == pytest.approx(0.03)
    assert "drops" not in p.per_game    # not projected: blend fills it


def test_kicker_distance_buckets():
    stats = {"fga": 2.1, "fgm": 1.8, "fgm_0_19": 0.05, "fgm_20_29": 0.45, "fgm_30_39": 0.5, "fgm_40_49": 0.5,
             "fgm_50p": 0.3, "fgmiss_20_29": 0.01, "fgmiss_30_39": 0.07, "fgmiss_40_49": 0.1, "fgmiss_50p": 0.12,
             "xpa": 3.0, "xpm": 2.9, "xpmiss": 0.1, "fgm_yds": 70.0}
    [k] = pj.from_sleeper([row("300", "K", stats)], weekly=True, sleeper_to_gsis={"300": "G3"}, season=2025)
    g = k.per_game
    assert g["fg_made"] == 1.8 and g["fg_made_0_29"] == pytest.approx(0.5) and g["fg_made_50_59"] == 0.3
    assert "fg_made_60_plus" not in g and g["fg_missed_0_29"] == 0.01 and g["fg_missed_50_59"] == 0.12
    assert g["xp_made"] == 2.9 and g["xp_missed"] == 0.1
    # a finer split, when present, wins over the 50+ bucket
    split = dict(stats, fgm_50_59=0.25, fgm_60p=0.05)
    [k2] = pj.from_sleeper([row("300", "K", split)], weekly=True, sleeper_to_gsis={"300": "G3"}, season=2025)
    assert k2.per_game["fg_made_50_59"] == 0.25 and k2.per_game["fg_made_60_plus"] == 0.05


def test_dst_mapping_and_key():
    stats = {"pts_allow": 20.0, "yds_allow": 330.0, "sack": 2.5, "int": 0.9, "fum_rec": 0.6, "safe": 0.05,
             "blk_kick": 0.06, "def_td": 0.17, "pass_int_td": 0.12, "def_fum_td": 0.06, "def_pr_td": 0.03,
             "def_kr_td": 0.01, "def_2pt": 0.01, "pts_allow_14_20": 1.0, "gp": 1.0}
    rows = [row("LAR", "DEF", stats, team="LAR", first="Los Angeles", last="Rams"),
            row("PHI", "DEF", dict(stats, st_td=0.05), first="Philadelphia", last="Eagles"),
            row("XYZ", "DEF", stats, team="XYZ")]
    out = {p.sleeper_id: p for p in pj.from_sleeper(rows, weekly=True, sleeper_to_gsis={}, season=2025)}
    la = out["LAR"]
    assert la.key == "LA" and la.team == "LA" and la.entity() == "dst"
    assert la.per_game["points_allowed"] == 20.0 and la.per_game["net_yards_allowed"] == 330.0
    assert la.per_game["def_tds"] == 0.17      # parts are not added on top
    assert la.per_game["st_tds"] == pytest.approx(0.04) and la.per_game["games_played"] == 1.0
    assert la.per_game["def_conversion_returns"] == 0.01
    assert out["PHI"].per_game["st_tds"] == 0.05 and out["PHI"].key == "PHI"
    assert out["XYZ"].key == "sleeper:XYZ" and out["XYZ"].flags


def test_season_rows_spread_totals_over_playable_games():
    # gp counts weeks (18 for a full-time starter in a 17-game season), so 540
    # attempts are 540 / 17 a game, not 540 / 18
    stats = {"gp": 18.0, "pass_att": 540.0, "pass_cmp": 360.0, "pass_int": 9.0, "adp_half_ppr": 20.0}
    hurt = {"gp": 10.0, "rush_att": 200.0, "rec_tgt": 30.0, "rec": 20.0, "adp_half_ppr": 999.0}
    out = {p.sleeper_id: p for p in pj.from_sleeper(
        [row("1", "QB", stats), row("2", "RB", hurt)], weekly=False, sleeper_to_gsis={"1": "G1", "2": "G2"},
        season=2026)}
    qb, rb = out["1"], out["2"]
    assert qb.per_game["pass_attempts"] == pytest.approx(540 / 17) and qb.games == 17.0 and qb.adp == 20.0
    assert any("capped" in f for f in qb.flags)
    assert rb.per_game["rush_attempts"] == 20.0 and rb.games == 10.0 and rb.adp is None
    assert set(rb.sources.values()) == {SRC_SLEEPER_SEASON}
    assert pj.season_games(2020) == 16


def test_unresolved_placeholders_positions_and_duplicates():
    rows = [row("9", "WR", {"rec_tgt": 5.0}),                                  # no GSIS
            row("10", "WR", {"adp_dd_ppr": 999.0}),                             # empty placeholder: dropped
            row("11", "RB", {"gp": 17.0, "adp_half_ppr": 150.0}),               # ADP only: kept, flagged
            row("12", "P", {"gp": 1.0}),                                        # not a fantasy position
            row("13", "FB", {"rush_att": 2.0}),
            row("14", "TE", {"rec_tgt": 3.0}, modified=5), row("14", "TE", {"rec_tgt": 4.0}, modified=9)]
    out = {p.sleeper_id: p for p in pj.from_sleeper(rows, weekly=True, sleeper_to_gsis={"13": "G13"},
                                                    season=2025, identity_notes={"13": "unverified id"})}
    assert set(out) == {"9", "11", "13", "14"}
    assert out["9"].key == "sleeper:9" and any("GSIS" in f for f in out["9"].flags)
    assert out["11"].per_game == {} and out["11"].adp == 150.0 and out["11"].games == 0.0
    assert out["13"].pos == "RB" and "unverified id" in out["13"].flags
    assert out["14"].per_game["targets"] == 4.0


def test_unmapped_keys_audit():
    keys = pj.unmapped_keys([row("1", "QB", {"pass_att": 1, "pts_ppr": 2, "new_key": 3})])
    assert keys == {"new_key": 1, "pts_ppr": 1}


# -- identity --------------------------------------------------------------


def test_resolve_falls_back_to_sleeper_gsis_without_roster_files(tmp_path):
    meta = {"1": {"gsis_id": "00-1"}, "2": {}}
    res = pj.resolve_sleeper_ids(["1", "2", "PHI"], 2027, sleeper_meta=meta, cache_dir=tmp_path, overrides={})
    assert res.method == "sleeper_dict_only" and res.gsis == {"1": "00-1", "2": None}
    assert "1" in res.notes and "2" not in res.notes


def test_resolve_exact_with_roster_file(tmp_path):
    path = tmp_path / "weekly_rosters" / "roster_weekly_2025.csv"
    path.parent.mkdir()
    path.write_text("season,gsis_id,sleeper_id,rotowire_id,sportradar_id\n"
                    "2025,00-1,1,NA,NA\n2025,00-2,2,NA,NA\n", encoding="utf-8")
    meta = {"1": {"gsis_id": "00-1"}, "2": {"gsis_id": "00-9"}}    # 2: sources disagree
    res = pj.resolve_sleeper_ids(["1", "2", "3"], 2027, sleeper_meta=meta, cache_dir=tmp_path, overrides={})
    assert res.method == "exact" and res.gsis == {"1": "00-1", "2": None, "3": None}
    assert "CONFLICT" in res.notes["2"]


# -- ECR -------------------------------------------------------------------


def test_ecr_exact_normalized_match(tmp_path):
    path = tmp_path / "ecr.json"
    path.write_text(json.dumps({"players": [
        {"name": "James Cook III", "position": "RB", "team": "BUF", "rank": 10},
        {"name": "Puka Nacua", "position": "WR", "team": "LAR", "rank": 4},
        {"name": "Travis Hunter", "position": "WR", "team": "JAC", "rank": 50},
        {"name": "Philadelphia Eagles", "position": "DST", "team": "PHI", "rank": 180},
        {"name": "Nobody Here", "position": "TE", "team": "FA", "rank": 300},
    ]}), encoding="utf-8")
    ranks = pj.ecr_ranks(path)
    players = pj.from_sleeper([
        row("1", "RB", {"rush_att": 1.0}, team="BUF", first="James", last="Cook"),
        row("2", "WR", {"rec_tgt": 1.0}, team="LAR", first="Puka", last="Nacua"),
        row("3", "WR", {"rec_tgt": 1.0}, team="JAX", first="Travis", last="Hunter"),
        row("PHI", "DEF", {"pts_allow": 20.0}, first="Philadelphia", last="Eagles"),
        row("5", "WR", {"rec_tgt": 1.0}, team="DAL", first="Puka", last="Nacua"),   # wrong team: no match
    ], weekly=True, sleeper_to_gsis={"1": "G1", "2": "G2", "3": "G3", "5": "G5"}, season=2026)
    misses = pj.apply_ecr(players, ranks)
    by = {p.sleeper_id: p.ecr for p in players}
    assert by == {"1": 10, "2": 4, "3": 50, "PHI": 180, "5": None}
    assert misses == [("nobody here", "TE", "")]
