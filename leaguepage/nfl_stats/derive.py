"""Play-by-play and charting derivations that the weekly stat files cannot give.

One streaming pass per season file produces compact per-game tables:

- kneel-downs per rusher-game (count and yards), which nflverse's player
  stats include in carries and rushing yards and Worst Ball excludes;
- individual kick/punt return TDs per player-game (stats_player has no such
  column; `special_teams_tds` also counts blocked-kick returns);
- every scoring play, classified, so DST points allowed can exclude points
  scored against a team's own offense (verified to reproduce every final
  score, 2025 and 2026, recon C);
- every real target (game, play, receiver, completed?) so a charted drop
  can be tied to a specific target and charting completeness can be tested;
- kicker participation (any kickoff, FG, XP or punt attempt).

Derived tables are cached as JSON keyed by the source file's sha256, so a
changed upstream file is re-derived and an unchanged one never is.
"""
from __future__ import annotations

import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path

csv.field_size_limit(1 << 30)

SCRIMMAGE = {"pass", "run", "qb_kneel", "qb_spike"}
SPECIAL = {"kickoff", "punt", "field_goal", "extra_point"}
DERIVE_VERSION = "2"   # bump when the derivation logic changes


def open_csv(path: Path):
    path = Path(path)
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    return open(path, encoding="utf-8", newline="")


def iter_rows(path: Path, required: tuple = ()):
    with open_csv(path) as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in required if c not in (reader.fieldnames or [])]
        if missing:
            # A provider rename must stop the pipeline, not zero a stat.
            raise KeyError(f"{Path(path).name}: missing columns {missing}")
        yield from reader


def _int(v: str) -> int:
    return int(float(v)) if v not in ("", "NA") else 0


def derive_pbp(path: Path, required: tuple = ()) -> dict:
    kneels: dict = defaultdict(lambda: [0, 0])
    return_tds: dict = defaultdict(int)
    targets: dict = defaultdict(list)                # game -> [[play_id, receiver, complete]]
    scoring: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))  # game -> team -> cat -> pts
    td_counts: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))  # game -> team -> cat -> n
    kickers: dict = defaultdict(set)
    games: dict = {}
    last_td_cat: dict = {}
    for p in iter_rows(path, required):
        gid = p["game_id"]
        if gid not in games:
            games[gid] = {"season_type": p["season_type"], "week": _int(p["week"]),
                          "home": p["home_team"], "away": p["away_team"], "plays": 0}
        games[gid]["plays"] += 1
        pt, pos, de = p["play_type"], p["posteam"], p["defteam"]

        if p["qb_kneel"] == "1" and p["rush_attempt"] == "1" and p["rusher_player_id"]:
            k = kneels[f"{gid}|{p['rusher_player_id']}"]
            k[0] += 1
            k[1] += _int(p["yards_gained"])

        if p["return_touchdown"] == "1" and p["fumble"] != "1":
            returners = {p["punt_returner_player_id"], p["kickoff_returner_player_id"],
                         p["lateral_punt_returner_player_id"], p["lateral_kickoff_returner_player_id"]} - {"", "NA"}
            if p["td_player_id"] in returners:
                return_tds[f"{gid}|{p['td_player_id']}"] += 1

        if (pt == "pass" and p["receiver_player_id"] not in ("", "NA") and p["pass_attempt"] == "1"
                and p["two_point_attempt"] != "1" and p["sack"] != "1"):
            targets[gid].append([p["play_id"], p["receiver_player_id"], p["complete_pass"] == "1"])

        if pt in SPECIAL | {"kickoff"}:
            kid = p.get("kicker_player_id") or ""
            if kid not in ("", "NA"):
                kickers[gid].add(kid)

        # scoring plays, keyed by the team that scored
        team_cat = scoring[gid]
        if p["touchdown"] == "1" and p["td_team"]:
            s = p["td_team"]
            if pt in SCRIMMAGE:
                cat = "off_td" if s == pos else "def_td"
            elif pt in SPECIAL:
                cat = "st_td"
            else:
                cat = "other_td"
            last_td_cat[(gid, s)] = cat
            team_cat[s][cat] += 6
            td_counts[gid][s][cat] += 1
        if pt == "field_goal" and p["field_goal_result"] == "made":
            team_cat[pos]["fg"] += 3
        if p["extra_point_result"] == "good":
            team_cat[pos]["conv_after_" + last_td_cat.get((gid, pos), "unknown")] += 1
        if p["two_point_conv_result"] == "success":
            team_cat[pos]["conv_after_" + last_td_cat.get((gid, pos), "unknown")] += 2
        if p["defensive_two_point_conv"] == "1":
            team_cat[de]["def_conv"] += 2
            td_counts[gid][de]["def_conv"] += 1
        if p["safety"] == "1":
            # A penalty safety is a no_play row; it is still against the offense.
            if pt in SCRIMMAGE or pt == "no_play":
                team_cat[de]["safety_vs_offense"] += 2
            else:
                team_cat[de]["safety_st"] += 2
    return {
        "derive_version": DERIVE_VERSION,
        "games": games,
        "kneels": dict(kneels),
        "return_tds": dict(return_tds),
        "targets": dict(targets),
        "scoring": {g: {t: dict(c) for t, c in teams.items()} for g, teams in scoring.items()},
        "td_counts": {g: {t: dict(c) for t, c in teams.items()} for g, teams in td_counts.items()},
        "kickers": {g: sorted(k) for g, k in kickers.items()},
    }


def derive_ftn(path: Path, required: tuple = ()) -> dict:
    """Per game: charted plays, drop plays, and the evidence for the completeness test."""
    games: dict = {}
    for r in iter_rows(path, required):
        gid = r["nflverse_game_id"]
        g = games.setdefault(gid, {"rows": 0, "box_nonzero": 0, "plays": {}, "date_pulled": ""})
        g["rows"] += 1
        if _int(r.get("n_defense_box", "0")) > 0:
            g["box_nonzero"] += 1
        # play_id -> [is_drop, is_catchable]
        g["plays"][r["nflverse_play_id"]] = [r["is_drop"] == "TRUE", r.get("is_catchable_ball") == "TRUE"]
        g["date_pulled"] = max(g["date_pulled"], r.get("date_pulled", ""))
    return {"derive_version": DERIVE_VERSION, "games": games}


def cached(kind: str, path: Path, sha256: str, cache_dir: Path, required: tuple = ()) -> dict:
    """Derive once per (file sha, derivation version)."""
    out = cache_dir / f"{kind}_{Path(path).name.split('.')[0]}_{sha256[:16]}_v{DERIVE_VERSION}.json"
    if out.exists():
        with open(out, encoding="utf-8") as fh:
            return json.load(fh)
    data = derive_pbp(path, required) if kind == "pbp" else derive_ftn(path, required)
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))
    tmp.replace(out)
    for old in cache_dir.glob(f"{kind}_{Path(path).name.split('.')[0]}_*.json"):
        if old != out:
            old.unlink(missing_ok=True)
    return data


# --- charting completeness (recon B) ----------------------------------------

def game_charting_complete(pbp_game_targets: list, ftn_game: dict | None) -> tuple[bool, str]:
    """A game counts as charted only when FTN plainly charted it.

    FTN writes is_drop FALSE on every play by default, so a row with FALSE is
    not proof of "no drop". 2024_07_BAL_TB has FTN rows with no catchable
    balls at all. Required: rows exist, every target joins, >=80% of
    completions marked catchable, >=50% of rows with a box count.
    """
    if not ftn_game or not ftn_game["rows"]:
        return False, "no FTN rows for this game"
    plays = ftn_game["plays"]
    missing = [t for t in pbp_game_targets if t[0] not in plays]
    if missing:
        return False, f"{len(missing)} targets have no FTN row"
    completions = [t for t in pbp_game_targets if t[2]]
    if completions:
        catchable = sum(1 for t in completions if plays[t[0]][1])
        if catchable < 0.8 * len(completions):
            return False, f"only {catchable}/{len(completions)} completions marked catchable"
    if ftn_game["box_nonzero"] < 0.5 * ftn_game["rows"]:
        return False, "most FTN rows carry no box count"
    return True, "charted"


def drops_by_receiver(pbp_game_targets: list, ftn_game: dict) -> dict:
    """Drops on real, uncompleted targets only; a flag on a completion or a
    play with no target is not a receiver's drop."""
    out: dict = defaultdict(int)
    for play_id, receiver, complete in pbp_game_targets:
        flag = ftn_game["plays"].get(play_id)
        if flag and flag[0] and not complete:
            out[receiver] += 1
    return dict(out)
