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
METHODS = ("wb-baseline-1", "wb-forecast-0.1")     # the only methods a batch may name
ALPHA80 = 0.2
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
        dirty = bool(subprocess.run(["git", "status", "--porcelain", "--", "leaguepage/worstball",
                                     "leaguepage/nfl_stats", "config/worstball", "scripts"],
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
    if method not in METHODS:
        raise ForecastError(f"unknown forecast method {method!r}")
    if not ruleset.canonical:
        raise ForecastError("the ruleset has no canonical body; load it with rules.load_ruleset")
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
        meta = {"ruleset_body": ruleset.canonical, "code": code_version(), "inputs_sha256": inputs_sha,
                "sha_version": 2,
                "params": params or {}, "source_updated_at": source_times or {},
                "created_at_source": "local clock (self-attested; a pushed commit of batch_sha256 before kickoff "
                                     "would be the only third-party timestamp)"}
        con.execute("INSERT INTO forecast_batch_meta VALUES (?,?,?)",
                    (bid, json.dumps(meta, sort_keys=True), batch_digest(con, bid, 2)))
    return {"batch_id": bid, "forecasts": len(keep), "skipped": len(skipped),
            "batch_sha256": batch_digest(con, bid, 2)}


def batch_digest(con, batch_id: int, version: int = 2) -> str:
    """sha256 of a batch as stored. Version 1 (batches 4-6) covers id, p,
    expected-if-plays and the interval; version 2 covers every forecast field,
    evidence included, so any later edit of a stored row changes it."""
    b = con.execute("SELECT * FROM forecast_batches WHERE batch_id=?", (batch_id,)).fetchone()
    rows = con.execute("SELECT * FROM forecasts WHERE batch_id=? ORDER BY rowid", (batch_id,)).fetchall()
    if version == 1:
        body = {"season": b["season"], "week": b["week"], "method": b["method"], "ruleset": b["ruleset_fingerprint"],
                "created_at": b["created_at"],
                "rows": [[r["gsis_id"], r["p_available"], r["expected_if_plays"], r["low80"], r["high80"]]
                         for r in rows]}
    else:
        body = {"batch": {k: b[k] for k in b.keys()},
                "rows": [[r[k] for k in r.keys()] for r in sorted(rows, key=lambda r: r["gsis_id"])]}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()


def verify_batch(con, batch_id: int) -> str:
    """'ok', or why the stored batch no longer matches its recorded digest."""
    m = con.execute("SELECT * FROM forecast_batch_meta WHERE batch_id=?", (batch_id,)).fetchone()
    if m is None:
        return "no meta row (recorded before digests; see FORECAST_PROTOCOL.md for its pinned v2 digest)"
    version = json.loads(m["meta_json"]).get("sha_version", 1)
    return "ok" if batch_digest(con, batch_id, version) == m["batch_sha256"] else "DIGEST MISMATCH"


def stored_ruleset(con, batch_id: int):
    """The ruleset a batch was made under, from its stored body (meta row, else
    the ruleset_bodies table), verified against the batch's fingerprint.
    Never a file on disk: a later edit of a candidate file must not change how
    an old batch is judged."""
    from leaguepage.worstball import rules as rules_mod
    b = con.execute("SELECT ruleset_fingerprint FROM forecast_batches WHERE batch_id=?", (batch_id,)).fetchone()
    m = con.execute("SELECT meta_json FROM forecast_batch_meta WHERE batch_id=?", (batch_id,)).fetchone()
    text = json.loads(m["meta_json"]).get("ruleset_body") if m else None
    if not text:
        row = con.execute("SELECT body_json FROM ruleset_bodies WHERE fingerprint=?", (b["ruleset_fingerprint"],)).fetchone()
        text = row["body_json"] if row else None
    if not text:
        return None
    rs = rules_mod.ruleset_from_dict(json.loads(text))
    if rs.fingerprint != b["ruleset_fingerprint"]:
        raise ForecastError(f"batch {batch_id}: stored ruleset body does not hash to its fingerprint")
    return rs


def outcome_ready(sd, week: int, recs, gsis_ids, *, now: datetime, settlement_hours: int = 72) -> list[str]:
    """Why outcomes may NOT be recorded yet ([] = ready). The protocol says
    'after the week is FINAL': every game final with source rows, the stat
    file newer than the last game's end, the settlement window over, and every
    forecast player who has a stat row this week scorable. An outcome is
    written once and never revised, so anything short of that waits."""
    from datetime import timedelta
    from leaguepage.nfl_stats import normalize as nz
    from leaguepage.worstball import pipeline as pl
    scheduled = nz.scheduled_games(sd, week)
    completed = nz.completed_games(sd, week)
    why = []
    if not scheduled or len(completed) < len(scheduled):
        return [f"{len(completed)}/{len(scheduled)} games final"]
    stat_games = {g for g, _ in sd.stats_player}
    for g in completed:
        if g not in stat_games or g not in sd.pbp["games"]:
            why.append(f"{g}: source rows missing")
    ended = pl.week_completed_at(sd, week)
    if ended is None:
        return why + ["no completion time for the week's last game"]
    if now < ended + timedelta(hours=settlement_hours):
        why.append(f"not FINAL before {(ended + timedelta(hours=settlement_hours)).isoformat(timespec='minutes')}")
    ts = sd.revisions["stats_player"]["updated_at"]
    if datetime.fromisoformat(ts.replace("Z", "+00:00")) < ended:
        why.append("stat file predates the end of the week")
    have_row = {gsis for (g, gsis) in sd.stats_player if g in set(scheduled)}
    scored = {r.pid for r in recs if r.season == sd.season and r.week == week}
    unscorable = sorted(g for g in gsis_ids if g in have_row and g not in scored)
    if unscorable:
        why.append(f"{len(unscorable)} forecast players have a stat row but no scorable line "
                   f"(INVALID or incomplete), e.g. {unscorable[0]}")
    incomplete = sorted(r.pid for r in recs if r.season == sd.season and r.week == week and r.played
                        and not r.complete and r.pid in set(gsis_ids))
    if incomplete:
        why.append(f"{len(incomplete)} forecast players' lines are incomplete (charting), e.g. {incomplete[0]}")
    return why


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


def reference(recs, season: int, week: int) -> dict:
    """The protocol's benchmark, from the same inputs a forecast reads (same
    season, weeks before the target): per position, the mean points per
    eligible appearance and the share of team games with an eligible
    appearance among players who appeared at least once. The reference
    forecast is that mean given an appearance, and mean x share per week."""
    past = [r for r in recs if r.season == season and r.week < week]
    team_weeks = _team_weeks(past, season, week)
    pts: dict = defaultdict(list)
    seen: dict = defaultdict(set)
    team_of: dict = {}
    for r in past:
        if r.pos in POSITIONS and r.played:
            pts[r.pos].append(r)
            seen[(r.pid, r.pos)].add(r.week)
            team_of[(r.pid, r.pos)] = r.team
    out = {}
    for pos in POSITIONS:
        keys = [k for k in seen if k[1] == pos]
        games = sum(len(team_weeks.get(team_of[k], [])) for k in keys)
        out[pos] = {"recs": pts[pos], "share": (sum(len(seen[k]) for k in keys) / games) if games else 0.0}
    return out


def evaluate(con, batch_id: int, ref: dict | None = None, only: set | None = None) -> dict:
    """The pre-registered measures (FORECAST_PROTOCOL.md) for one batch.
    ref: position -> {"mean": points per appearance, "share": availability}
    (reference() with coefficients applied); only: restrict to these GSIS ids
    (the comparison of two methods on the players both cover)."""
    rows = con.execute(
        "SELECT f.*, o.eligible, o.observed FROM forecasts f JOIN forecast_outcomes o "
        "ON o.batch_id=f.batch_id AND o.gsis_id=f.gsis_id WHERE f.batch_id=?", (batch_id,)).fetchall()
    if only is not None:
        rows = [r for r in rows if r["gsis_id"] in only]
    if not rows:
        return {}
    out = {"n": len(rows), "availability": {}, "given_appearance": {}, "per_week": {}, "spearman": {}}
    base = {p: statistics.fmean(r["eligible"] for r in rows if r["position"] == p)
            for p in POSITIONS if any(r["position"] == p for r in rows)}
    brier = statistics.fmean((r["p_available"] - r["eligible"]) ** 2 for r in rows)
    brier_base = statistics.fmean((base[r["position"]] - r["eligible"]) ** 2 for r in rows)
    out["availability"] = {"brier": brier, "brier_position_base_rate": brier_base,
                           "skill_vs_base_rate": 1 - brier / brier_base if brier_base else float("nan"),
                           "base_rate_note": "the evaluated week's own rate per position (climatology)"}
    played = [r for r in rows if r["eligible"]]
    if played:
        err = [r["observed"] - r["expected_if_plays"] for r in played]
        def iscore(r):
            lo, hi, y = r["low80"], r["high80"], r["observed"]
            return (hi - lo) + (2 / ALPHA80) * max(0.0, lo - y) + (2 / ALPHA80) * max(0.0, y - hi)
        g = {"n": len(played), "mse": statistics.fmean(e * e for e in err),
             "mae": statistics.fmean(abs(e) for e in err),
             "coverage80": statistics.fmean(r["low80"] <= r["observed"] <= r["high80"] for r in played),
             "interval_score80": statistics.fmean(iscore(r) for r in played)}
        if ref:
            ref_err = [r["observed"] - ref[r["position"]]["mean"] for r in played if r["position"] in ref]
            g["mse_reference"] = statistics.fmean(e * e for e in ref_err) if ref_err else float("nan")
            g["skill_vs_reference"] = 1 - g["mse"] / g["mse_reference"] if ref_err else float("nan")
        out["given_appearance"] = g
    obs = [r["observed"] or 0.0 for r in rows]
    w = {"mae": statistics.fmean(abs(r["expected_per_week"] - y) for r, y in zip(rows, obs))}
    if ref:
        w["mae_reference"] = statistics.fmean(abs(ref[r["position"]]["mean"] * ref[r["position"]]["share"] - y)
                                              for r, y in zip(rows, obs) if r["position"] in ref)
    out["per_week"] = w
    for pos in POSITIONS:
        xs = [(r["expected_if_plays"], r["observed"]) for r in played if r["position"] == pos]
        if len(xs) >= 5:
            out["spearman"][pos] = _spearman([a for a, _ in xs], [b for _, b in xs])
    return out


def week_clustered(values: list[float], n: int = 1000, seed: int = 20261202) -> dict:
    """Mean of a per-week measure with a week-block bootstrap 80% interval. The
    protocol makes no relative-skill claim before 4 weeks."""
    import random
    xs = [v for v in values if v == v]
    if len(xs) < 2:
        return {"weeks": len(xs), "mean": xs[0] if xs else float("nan"), "interval": None,
                "claim": "none (fewer than 4 weeks)"}
    rng = random.Random(seed)
    means = sorted(statistics.fmean(rng.choice(xs) for _ in xs) for _ in range(n))
    return {"weeks": len(xs), "mean": statistics.fmean(xs),
            "interval": (means[int(0.1 * (n - 1))], means[int(0.9 * (n - 1))]),
            "claim": "allowed" if len(xs) >= 4 else "none (fewer than 4 weeks)"}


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
