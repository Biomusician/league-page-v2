"""Prospective Worst Ball forecasts: recorded BEFORE the games, insert-only, scored later.

A score computed after the games is not a prediction. This module keeps a
separate predictive contract (fractional expected quantities and points, never
mixed with observed, integer-validated stat lines) and a record that proves
when each forecast was made and from what:

  forecast_batches   one row per (week, method, ruleset): created_at, the
                     week's first kickoff (the batch is refused at or after
                     it), the source revisions the inputs came from, the last
                     week of data used, the methodology version
  forecasts          one row per player: p(eligible appearance), expected
                     points given an appearance, expected points per
                     scheduled week, an 80% interval, and the evidence counts
  forecast_outcomes  filled after the week is FINAL: observed score and
                     whether the player had an eligible appearance

Nothing is updated or deleted. A player whose own game has already kicked
off when the batch is made is skipped (abstention), never back-filled.
`forecast_week` only reads records from weeks BEFORE the target week of the
same season (and earlier seasons); passing later data cannot change it,
which a leakage test checks.

Method `wb-baseline-1` (deliberately simple; better methods must beat it out
of sample before they replace it):
  points per eligible appearance, shrunk toward the position mean with
  K_PPA pseudo-appearances; availability = eligible appearances in the
  team's last 4 games, shrunk toward the position's availability with
  K_AVAIL pseudo-games; spread = the player's residual SD shrunk toward the
  position SD; 80% interval = +/- 1.2816 SD around the conditional mean.
"""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
import statistics
from collections import defaultdict
from datetime import datetime, timezone

from leaguepage.worstball import calibration as cb
from leaguepage.worstball import db

METHOD = "wb-baseline-1"
K_PPA = 4.0
K_AVAIL = 2.0
RECENT_GAMES = 4
Z80 = 1.2816
POSITIONS = ("QB", "RB", "WR", "TE", "K", "DEF")


class ForecastError(RuntimeError):
    pass


def _team_weeks(recs, season: int, before: int) -> dict:
    """team -> sorted weeks it played (from DST lines: every team that plays has one)."""
    out = defaultdict(set)
    for r in recs:
        if r.season == season and r.week < before and r.pos == "DEF":
            out[r.team].add(r.week)
    return {t: sorted(w) for t, w in out.items()}


def forecast_week(recs, coefs: dict, season: int, week: int) -> list[dict]:
    """Pure. Uses only records with (season < target) or (same season, week < target)."""
    past = [r for r in recs if r.season == season and r.week < week]
    if not past:
        raise ForecastError(f"no {season} data before week {week}")
    score = lambda r: cb.fast_score(r, coefs)   # noqa: E731
    team_weeks = _team_weeks(past, season, week)
    by: dict = defaultdict(list)
    for r in past:
        if r.pos in POSITIONS:
            by[(r.pid, r.pos)].append(r)
    pos_scores: dict = defaultdict(list)
    for (pid, pos), rows in by.items():
        pos_scores[pos] += [score(r) for r in rows if r.played]
    pos_mean = {p: statistics.fmean(v) for p, v in pos_scores.items() if v}
    pos_sd = {p: statistics.pstdev(v) for p, v in pos_scores.items() if len(v) > 1}
    avail_num = defaultdict(float)
    avail_den = defaultdict(float)
    players = []
    for (pid, pos), rows in by.items():
        played = [r for r in rows if r.played]
        if not played or pos not in pos_mean:
            continue
        team = max(rows, key=lambda r: r.week).team
        recent = team_weeks.get(team, [])[-RECENT_GAMES:]
        seen = {r.week for r in played}
        n_recent = sum(1 for w in recent if w in seen)
        avail_num[pos] += n_recent
        avail_den[pos] += len(recent)
        vals = [score(r) for r in played]
        players.append((pid, pos, rows, team, recent, n_recent, vals))
    pos_avail = {p: avail_num[p] / avail_den[p] for p in avail_den if avail_den[p]}
    out = []
    for pid, pos, rows, team, recent, n_recent, vals in players:
        n = len(vals)
        mean = statistics.fmean(vals)
        ppa = (n * mean + K_PPA * pos_mean[pos]) / (n + K_PPA)
        own_sd = statistics.pstdev(vals) if n > 1 else pos_sd.get(pos, 0.0)
        sd = math.sqrt((n * own_sd ** 2 + K_PPA * pos_sd.get(pos, own_sd) ** 2) / (n + K_PPA))
        p = (n_recent + K_AVAIL * pos_avail.get(pos, 0.5)) / (len(recent) + K_AVAIL)
        out.append({"gsis_id": pid, "name": rows[0].name, "position": pos, "team": team,
                    "p_available": round(p, 4), "expected_if_plays": round(ppa, 2),
                    "expected_per_week": round(p * ppa, 2),
                    "low80": round(ppa - Z80 * sd, 2), "high80": round(ppa + Z80 * sd, 2),
                    "evidence": {"appearances": n, "recent_games": len(recent), "recent_appearances": n_recent,
                                 "mean_per_appearance": round(mean, 2)}})
    # one row per player: a rare position relabel keeps the position he appeared at most
    best: dict = {}
    for x in out:
        k = x["gsis_id"]
        if k not in best or x["evidence"]["appearances"] > best[k]["evidence"]["appearances"]:
            best[k] = x
    return sorted(best.values(), key=lambda x: (x["position"], -x["expected_per_week"], x["name"]))


def kickoffs(schedule: dict, season: int, week: int) -> dict:
    """team -> its game's kickoff (UTC) in that week."""
    from leaguepage.worstball.pipeline import kickoff_utc
    out = {}
    for g in schedule.values():
        if g["game_type"] == "REG" and int(g["season"]) == season and int(g["week"]) == week:
            k = kickoff_utc(g)
            out[g["home_team"]] = k
            out[g["away_team"]] = k
    return out


def inputs_fingerprint(recs) -> str:
    """sha256 of the records a forecast read, independent of their order: a
    later stat correction makes the batch's inputs visibly different."""
    rows = sorted(json.dumps([r.season, r.week, r.pos, r.pid, r.team, r.played,
                              sorted((k, v) for k, v in r.q.items())], default=str) for r in recs)
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()


def code_version() -> dict:
    """Git HEAD and whether the tree was dirty when the batch was made."""
    from leaguepage.config import REPO_ROOT
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True,
                              timeout=20).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain", "--", "leaguepage/worstball", "scripts"],
                                    cwd=REPO_ROOT, capture_output=True, text=True, timeout=20).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        head, dirty = "unknown", True
    return {"git_head": head, "worstball_code_dirty": dirty}


def record_batch(con, rows: list[dict], *, season: int, week: int, ruleset, kickoff_by_team: dict,
                 revisions: dict, now: datetime | None = None, method: str = METHOD,
                 inputs_sha: str = "", params: dict | None = None, source_times: dict | None = None) -> dict:
    """Insert one batch. Refused at or after the week's first kickoff; a player
    whose game has started is skipped; a player whose team has no game is skipped.
    The database refuses a second batch for the same (week, method, ruleset)
    and any later edit (triggers)."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ForecastError("a forecast time must carry a timezone")
    if not kickoff_by_team:
        raise ForecastError(f"no {season} week {week} games in the schedule")
    first = min(kickoff_by_team.values())
    if now >= first:
        raise ForecastError(f"week {week} has started ({first.isoformat()}); a forecast now would not be a prediction")
    keep, skipped = [], []
    for r in rows:
        k = kickoff_by_team.get(r["team"])
        (keep if k is not None and now < k else skipped).append(r)
    with db.transaction(con):
        cur = con.execute(
            "INSERT INTO forecast_batches (season, week, method, ruleset_key, ruleset_fingerprint, created_at, "
            "first_kickoff, data_through_week, revisions_json, notes) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (season, week, method, ruleset.key, ruleset.fingerprint, now.isoformat(timespec="seconds"),
             first.isoformat(), week - 1, json.dumps(revisions, sort_keys=True),
             f"{len(skipped)} players skipped (no game this week or game already started)"))
        bid = cur.lastrowid
        con.executemany(
            "INSERT INTO forecasts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [(bid, r["gsis_id"], r["name"], r["position"], r["team"], r["p_available"], r["expected_if_plays"],
              r["expected_per_week"], r["low80"], r["high80"], json.dumps(r["evidence"], sort_keys=True))
             for r in keep])
        from leaguepage.worstball import rules as rules_mod
        meta = {"ruleset_body": ruleset.canonical or json.dumps(rules_mod.to_dict(ruleset), sort_keys=True), "code": code_version(), "inputs_sha256": inputs_sha,
                "params": params or {}, "source_updated_at": source_times or {},
                "created_at_source": "local clock (self-attested; a pushed commit of batch_sha256 before kickoff "
                                     "would be the only third-party timestamp)"}
        body = json.dumps({"season": season, "week": week, "method": method, "ruleset": ruleset.fingerprint,
                           "created_at": now.isoformat(timespec="seconds"),
                           "rows": [[r["gsis_id"], r["p_available"], r["expected_if_plays"], r["low80"], r["high80"]]
                                    for r in keep]}, sort_keys=True)
        sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
        con.execute("INSERT INTO forecast_batch_meta VALUES (?,?,?)", (bid, json.dumps(meta, sort_keys=True), sha))
    return {"batch_id": bid, "forecasts": len(keep), "skipped": len(skipped), "batch_sha256": sha}


def record_outcomes(con, batch_id: int, recs, coefs: dict, *, now: datetime | None = None) -> int:
    """After the week: observed score and eligibility for every forecast row. Insert-only."""
    b = con.execute("SELECT * FROM forecast_batches WHERE batch_id=?", (batch_id,)).fetchone()
    if b is None:
        raise ForecastError(f"no batch {batch_id}")
    if con.execute("SELECT 1 FROM forecast_outcomes WHERE batch_id=? LIMIT 1", (batch_id,)).fetchone():
        return 0
    seen = {(r.pid, r.pos): r for r in recs if r.season == b["season"] and r.week == b["week"]}
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    rows = []
    for f in con.execute("SELECT gsis_id, position FROM forecasts WHERE batch_id=?", (batch_id,)):
        r = seen.get((f["gsis_id"], f["position"]))
        played = bool(r and r.played)
        rows.append((batch_id, f["gsis_id"], 1 if played else 0,
                     round(cb.fast_score(r, coefs), 2) if played else None, stamp))
    with db.transaction(con):
        con.executemany("INSERT INTO forecast_outcomes VALUES (?,?,?,?,?)", rows)
    return len(rows)


def evaluate(con, batch_id: int) -> dict:
    """MAE of points per scheduled week (absent = 0), Brier score of availability,
    80% interval coverage among players who played, Spearman by position."""
    rows = con.execute(
        "SELECT f.*, o.eligible, o.observed FROM forecasts f JOIN forecast_outcomes o "
        "ON o.batch_id=f.batch_id AND o.gsis_id=f.gsis_id WHERE f.batch_id=?", (batch_id,)).fetchall()
    if not rows:
        return {}
    err = [abs(r["expected_per_week"] - (r["observed"] or 0.0)) for r in rows]
    brier = [(r["p_available"] - r["eligible"]) ** 2 for r in rows]
    played = [r for r in rows if r["eligible"]]
    cover = [r["low80"] <= r["observed"] <= r["high80"] for r in played]
    out = {"n": len(rows), "mae_per_week": statistics.fmean(err), "brier_available": statistics.fmean(brier),
           "coverage80": statistics.fmean(cover) if cover else float("nan"), "spearman": {}}
    for pos in POSITIONS:
        xs = [(r["expected_if_plays"], r["observed"]) for r in played if r["position"] == pos]
        if len(xs) >= 5:
            out["spearman"][pos] = _spearman([a for a, _ in xs], [b for _, b in xs])
    return out


def _rank(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    ranks = [0.0] * len(v)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2
        i = j + 1
    return ranks


def _spearman(a, b) -> float:
    return cb.pearson(_rank(a), _rank(b))
