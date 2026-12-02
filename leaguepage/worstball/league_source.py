"""The one read path from Worst Ball into League Page's Sleeper data.

Opens data/league.sqlite3 read-only (`mode=ro`), so Worst Ball cannot write
to it even by accident. It returns roster membership, pairings, league shape,
Sleeper player metadata, transactions and commissioner-confirmed public team
names. It never returns Sleeper points: Worst Ball decides its own results,
and a test pins that no function here hands back a points field.

Sleeper owner/user ids stay inside this module; callers key teams by
roster_id and public name only.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from leaguepage.config import DB_PATH

_POINT_KEYS = {"points", "custom_points", "starters_points", "players_points", "fpts", "fpts_against",
               "fpts_decimal", "fpts_against_decimal", "ppts", "ppts_decimal"}


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    if not Path(path).exists():
        raise FileNotFoundError(f"{path} not found; run scripts/sync.py first")
    uri = "file:" + str(Path(path)).replace("\\", "/") + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    return con


def find_league(con, slug_size: int | None = None, season: str = "", league_id: str = "") -> str:
    if league_id:
        return league_id
    rows = con.execute("SELECT league_id, season, data FROM leagues WHERE season=?", (season,)).fetchall()
    hits = [r["league_id"] for r in rows if slug_size is None
            or json.loads(r["data"]).get("total_rosters") == slug_size]
    if len(hits) != 1:
        raise LookupError(f"expected one league for season {season} size {slug_size}, found {len(hits)}")
    return hits[0]


def league_shape(con, league_id: str) -> dict:
    row = con.execute("SELECT season, data FROM leagues WHERE league_id=?", (league_id,)).fetchone()
    if row is None:
        raise LookupError(f"league {league_id} not synced")
    d = json.loads(row["data"])
    s = d.get("settings") or {}
    return {
        "season": int(row["season"]),
        "total_rosters": d.get("total_rosters"),
        "roster_positions": list(d.get("roster_positions") or []),
        "playoff_week_start": s.get("playoff_week_start"),
        "waiver_type": s.get("waiver_type"),
        "median_game": bool(s.get("league_average_match")),
    }


def week_rosters(con, league_id: str, week: int) -> dict[int, dict]:
    """roster_id -> {matchup_id, players, fetched_at} from Sleeper's weekly matchup record.

    Recon D: for a finished week these arrays are Sleeper's own record of the
    roster that week (every week-to-week change reconciles to a transaction),
    not the roster at fetch time. A week fetched before it was played holds
    a preseason roster and must not be used as a lock.
    """
    out = {}
    for r in con.execute("SELECT roster_id, matchup_id, data, fetched_at FROM matchups "
                         "WHERE league_id=? AND week=? ORDER BY roster_id", (league_id, week)):
        d = json.loads(r["data"])
        out[r["roster_id"]] = {"matchup_id": r["matchup_id"], "players": list(d.get("players") or []),
                               "fetched_at": r["fetched_at"]}
    return out


def pairings(con, league_id: str, week: int) -> list[tuple[int, int]]:
    by_mid: dict = {}
    for rid, info in week_rosters(con, league_id, week).items():
        if info["matchup_id"] is not None:
            by_mid.setdefault(info["matchup_id"], []).append(rid)
    pairs = []
    for mid, rids in sorted(by_mid.items()):
        if len(rids) != 2:
            raise ValueError(f"week {week} matchup {mid} has {len(rids)} rosters")
        pairs.append(tuple(sorted(rids)))
    return pairs


def transactions(con, league_id: str) -> list[dict]:
    """Completed adds/drops/trades with timestamps, roster ids and players. No user ids."""
    out = []
    for r in con.execute("SELECT data FROM transactions WHERE league_id=?", (league_id,)):
        t = json.loads(r["data"])
        if t.get("status") != "complete":
            continue
        out.append({
            "transaction_id": t.get("transaction_id"), "type": t.get("type"), "leg": t.get("leg"),
            "status_updated": t.get("status_updated"), "created": t.get("created"),
            "adds": dict(t.get("adds") or {}), "drops": dict(t.get("drops") or {}),
        })
    return sorted(out, key=lambda t: (t["status_updated"] or 0, t["transaction_id"] or ""))


def public_team_names(con, league_slug: str, roster_ids: list[int]) -> dict[int, str]:
    """Commissioner-confirmed public names; a neutral placeholder otherwise. Never a handle."""
    names = {r["roster_id"]: r["public_name"] for r in
             con.execute("SELECT roster_id, public_name FROM team_names WHERE league_slug=?", (league_slug,))}
    return {rid: names.get(rid) or f"Roster {rid}" for rid in roster_ids}


def sleeper_players(con, player_ids: list[str] | None = None) -> dict[str, dict]:
    """Sleeper player id -> the metadata identity resolution and eligibility need."""
    sql = "SELECT player_id, data FROM players"
    rows = con.execute(sql).fetchall() if player_ids is None else [
        r for pid in player_ids for r in con.execute(sql + " WHERE player_id=?", (pid,))]
    out = {}
    for r in rows:
        d = json.loads(r["data"])
        out[r["player_id"]] = {
            "name": d.get("full_name") or " ".join(x for x in (d.get("first_name"), d.get("last_name")) if x),
            "position": d.get("position"),
            "fantasy_positions": list(d.get("fantasy_positions") or ([d["position"]] if d.get("position") else [])),
            "team": d.get("team"),
            "gsis_id": (d.get("gsis_id") or "").strip() or None,
            "rotowire_id": d.get("rotowire_id"),
            "sportradar_id": d.get("sportradar_id"),
            "birth_date": d.get("birth_date"),
            "status": d.get("status"),
            "injury_status": d.get("injury_status"),
        }
    return out


def assert_no_points(obj) -> None:
    """Raise if a structure carries a Sleeper points field (used by tests)."""
    if isinstance(obj, dict):
        bad = _POINT_KEYS & set(obj)
        if bad:
            raise AssertionError(f"Sleeper points leaked: {sorted(bad)}")
        for v in obj.values():
            assert_no_points(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            assert_no_points(v)
