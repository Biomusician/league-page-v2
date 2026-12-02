"""Persisting Worst Ball weeks: competitions, roster locks, score runs, corrections, standings.

Insert-only. Each scoring of a week writes a new score run only when its
content fingerprint (every scored quantity, participation state, lineup,
vacancy rule, result and the week status) differs from the week's current
run. Re-running with identical inputs writes nothing. A changed rerun of a
FINAL week is stored as CORRECTED with an itemized correction record; the
original run stays in the database untouched.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal

from leaguepage.worstball import db
from leaguepage.worstball import standings as sd
from leaguepage.worstball import weekly as wk
from leaguepage.worstball.rules import Ruleset


class CompetitionError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def fingerprint(obj) -> str:
    return hashlib.sha256(_canon(obj).encode("utf-8")).hexdigest()


# Presentation-only config keys: editing them must not lock a competition out.
COSMETIC_CONFIG_KEYS = ("name", "disclaimer", "report", "notes")


def config_fingerprint(config: dict) -> str:
    return fingerprint({k: v for k, v in config.items() if k not in COSMETIC_CONFIG_KEYS})


# --- competitions ------------------------------------------------------------

def store_ruleset_body(con, ruleset: Ruleset) -> bool:
    """Keep the exact canonical JSON a fingerprint hashes (insert-only), so a
    later edit to the file can never change what a stored run or forecast
    meant. Refuses a body that does not hash to the fingerprint; returns
    whether a new row was written."""
    import hashlib
    body = ruleset.canonical
    if not body or hashlib.sha256(body.encode("utf-8")).hexdigest() != ruleset.fingerprint:
        raise ValueError(f"{ruleset.key}: no canonical body that hashes to its fingerprint")
    with db.transaction(con):
        cur = con.execute("INSERT OR IGNORE INTO ruleset_bodies VALUES (?,?,?)",
                          (ruleset.fingerprint, ruleset.key, body))
    return cur.rowcount == 1


def ensure_competition(con, config: dict, ruleset: Ruleset, *, now: str | None = None) -> None:
    """Register once. A season's ruleset and profile can never change underneath it."""
    cid = config["competition_id"]
    store_ruleset_body(con, ruleset)
    row = con.execute("SELECT * FROM competitions WHERE competition_id=?", (cid,)).fetchone()
    if row is None:
        with db.transaction(con):
            con.execute("INSERT INTO competitions VALUES (?,?,?,?,?,?,?,?)",
                        (cid, config["label"], _canon(config), config_fingerprint(config), ruleset.key,
                         ruleset.fingerprint, config["profile"], now or _now()))
        return
    if row["ruleset_fingerprint"] != ruleset.fingerprint or row["profile"] != config["profile"]:
        raise CompetitionError(
            f"{cid} was created with {row['ruleset_key']} ({row['ruleset_fingerprint'][:12]}) / {row['profile']}; "
            f"refusing to score it with {ruleset.key} ({ruleset.fingerprint[:12]}) / {config['profile']}. "
            "Rulesets are immutable within a season: create a new competition or a new version.")
    if row["config_fingerprint"] != config_fingerprint(config):
        raise CompetitionError(f"{cid}: league config changed since the competition was created")


# --- roster locks ------------------------------------------------------------

def save_lock(con, competition_id: str, week: int, roster_id: int, players: list[dict], *, lock_time: str,
              method: str, evidence: dict, correction_reason: str = "", now: str | None = None) -> int:
    """Store a locked roster. Same content again is a no-op; different content
    needs an explicit correction reason and becomes a new version."""
    players = sorted(players, key=lambda p: p["sleeper_id"])
    fp = fingerprint({"players": players, "lock_time": lock_time, "method": method})
    latest = con.execute("SELECT version, fingerprint FROM roster_locks WHERE competition_id=? AND week=? "
                         "AND roster_id=? ORDER BY version DESC LIMIT 1", (competition_id, week, roster_id)).fetchone()
    if latest and latest["fingerprint"] == fp:
        return latest["version"]
    if latest and not correction_reason:
        raise CompetitionError(f"week {week} roster {roster_id} is already locked; a different roster needs an "
                               "audited correction reason")
    version = (latest["version"] + 1) if latest else 1
    con.execute("INSERT INTO roster_locks VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (competition_id, week, roster_id, version, _canon(players), lock_time, method, _canon(evidence),
                 fp, correction_reason or "initial lock", now or _now()))
    return version


def load_locks(con, competition_id: str, week: int) -> dict[int, dict]:
    out = {}
    for r in con.execute("SELECT * FROM roster_locks WHERE competition_id=? AND week=? ORDER BY roster_id, version",
                         (competition_id, week)):
        out[r["roster_id"]] = {"players": json.loads(r["players_json"]), "lock_time": r["lock_time"],
                               "method": r["method"], "version": r["version"], "fingerprint": r["fingerprint"],
                               "evidence": json.loads(r["evidence_json"])}
    return out


# --- score runs --------------------------------------------------------------

def week_snapshot(result: wk.WeekResult, status: str, names: dict | None = None) -> dict:
    """Every number and state that defines the week's outcome, as plain data."""
    teams = {}
    for rid, t in sorted(result.teams.items()):
        teams[str(rid)] = {
            "total": str(t.total),
            "lineup": [[slot, sid, str(t.scores[sid].total) if sid else None]
                       for slot, sid in zip(t.lineup.slots, t.lineup.starters)],
            "vacancies": [[i, str(r.points)] for i, r in t.vacancies],
            "players": {sid: {"state": pw.participation.state,
                              "total": None if sid not in t.scores or t.scores[sid].total is None
                              else str(t.scores[sid].total),
                              "q": {c.rule_id: c.quantity for c in t.scores[sid].contributions}
                              if sid in t.scores else {}}
                        for sid, pw in sorted(t.players.items())},
        }
    return {"status": status, "teams": teams,
            "results": {str(k): {kk: str(vv) if isinstance(vv, Decimal) else vv for kk, vv in v.items()}
                        for k, v in sorted(result.results.items())},
            # only rules a vacancy actually used: an unrostered player's correction
            # that moves an unused pool minimum changes nothing
            "vacancy_rules": {s: str(r.points) for s, r in sorted(result.vacancy_rules.items())
                              if any(t.lineup.slots[i] == s for t in result.teams.values() for i, _ in t.vacancies)}}


def current_run(con, competition_id: str, week: int):
    return con.execute("SELECT r.* FROM week_current c JOIN score_runs r ON r.run_id=c.run_id "
                       "WHERE c.competition_id=? AND c.week=?", (competition_id, week)).fetchone()


def record_week(con, competition_id: str, result: wk.WeekResult, *, status: str, reasons: list[str],
                source_revisions: dict, names: dict, now: str | None = None) -> tuple[int, bool]:
    """Persist the week. Returns (run_id, created). Identical content -> (existing run, False)."""
    snap = week_snapshot(result, status)
    fp = fingerprint(snap)
    con.execute("BEGIN IMMEDIATE")      # read the current run under the write lock
    try:
        prev = current_run(con, competition_id, result.week)
        if prev is not None and prev["content_fingerprint"] == fp:
            con.execute("ROLLBACK")
            return prev["run_id"], False
        stored_status = status
        if prev is not None and prev["status"] in (wk.FINAL, wk.CORRECTED) and status == wk.FINAL:
            stored_status = wk.CORRECTED
        if prev is not None and prev["status"] in (wk.FINAL, wk.CORRECTED) and status != wk.FINAL:
            # A final week that loses source coverage is not silently downgraded.
            raise CompetitionError(f"week {result.week} is {prev['status']}; new data is only {status}. "
                                   "Resolve the coverage gap before rescoring a finished week.")
        run_id = _insert_run(con, competition_id, result, fp, stored_status, prev, reasons, source_revisions,
                             names, now)
        if prev is not None:
            details = diff_runs(con, prev["run_id"], run_id)
            if prev["status"] in (wk.FINAL, wk.CORRECTED) and not (details["players"] or details["lineups"]
                                                                   or details["teams"]):
                raise CompetitionError("internal: a FINAL week changed fingerprint with no itemized change")
            if details["players"] or details["lineups"] or details["teams"]:
                con.execute("INSERT INTO corrections VALUES (?,?,?)", (run_id, prev["run_id"], _canon(details)))
        con.execute("INSERT OR REPLACE INTO week_current VALUES (?,?,?)", (competition_id, result.week, run_id))
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")
    return run_id, True


def _insert_run(con, competition_id, result, fp, stored_status, prev, reasons, source_revisions, names, now) -> int:
    if True:   # body kept at its original indentation
        cur = con.execute(
            "INSERT INTO score_runs (competition_id, week, content_fingerprint, status, status_reasons_json, "
            "source_revisions_json, vacancy_rules_json, supersedes_run_id, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (competition_id, result.week, fp, stored_status, _canon(reasons), _canon(source_revisions),
             _canon({s: {"points": str(r.points), "forfeit": r.forfeit, "explanation": r.explanation}
                     for s, r in result.vacancy_rules.items()}),
             prev["run_id"] if prev else None, now or _now()))
        run_id = cur.lastrowid
        for rid, t in sorted(result.teams.items()):
            for sid, pw in sorted(t.players.items()):
                s = t.scores.get(sid)
                line = pw.line
                con.execute("INSERT INTO player_scores VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    run_id, rid, sid, line.entity_id if line else None, pw.name, ",".join(pw.positions),
                    pw.nfl_team, line.game_id if line else None, pw.participation.state,
                    pw.participation.reason, None if s is None or s.total is None else str(s.total),
                    s.status if s else None,
                    _canon([[c.rule_id, c.label, c.quantity, str(c.coefficient), str(c.points), c.category,
                             c.status, c.evidence] for c in s.contributions] if s else []),
                    _canon({"values": line.values, "status": line.status, "team": line.team,
                            "opponent": line.opponent, "source": {k: v for k, v in line.source.items()
                                                                  if k != "fields"}} if line else {}),
                    line.source.get("fingerprint") if line else None))
            vac = dict(t.vacancies)
            for i, (slot, sid) in enumerate(zip(t.lineup.slots, t.lineup.starters)):
                if sid is None:
                    rule = vac[i]
                    con.execute("INSERT INTO lineups VALUES (?,?,?,?,?,?,?)",
                                (run_id, rid, i, slot, None, str(rule.points), rule.explanation))
                else:
                    con.execute("INSERT INTO lineups VALUES (?,?,?,?,?,?,?)",
                                (run_id, rid, i, slot, sid, str(t.scores[sid].total), ""))
            r = result.results[rid]
            con.execute("INSERT INTO team_results VALUES (?,?,?,?,?,?,?,?,?)", (
                run_id, rid, names.get(rid, f"Roster {rid}"), r["opponent"], str(r["points"]),
                None if r["opponent_points"] is None else str(r["opponent_points"]), r["result"],
                int(t.forfeit), _canon({k: str(v) for k, v in t.categories.items()})))
    return run_id


def diff_runs(con, old_id: int, new_id: int) -> dict:
    """What changed between two runs of a week, item by item."""
    def players(run):
        return {(r["roster_id"], r["sleeper_id"]): r for r in
                con.execute("SELECT * FROM player_scores WHERE run_id=?", (run,))}

    def lineups(run):
        out: dict = {}
        for r in con.execute("SELECT * FROM lineups WHERE run_id=? ORDER BY roster_id, slot_index", (run,)):
            out.setdefault(r["roster_id"], []).append((r["slot"], r["sleeper_id"]))
        return out

    def teams(run):
        return {r["roster_id"]: r for r in con.execute("SELECT * FROM team_results WHERE run_id=?", (run,))}

    # Itemize exactly what the content fingerprint covers: totals,
    # participation, every contribution quantity, lineups, points, results and
    # opponents. A correction that changes stats but nets to the same score is
    # still a correction (follow-up critic).
    po, pn = players(old_id), players(new_id)
    changed_players = []
    for key in sorted(set(po) | set(pn)):
        a, b = po.get(key), pn.get(key)
        qa = {c[0]: c[2] for c in json.loads(a["contributions_json"])} if a else {}
        qb = {c[0]: c[2] for c in json.loads(b["contributions_json"])} if b else {}
        if (a is None or b is None or a["total"] != b["total"] or a["participation"] != b["participation"]
                or qa != qb):
            changed_players.append({
                "roster_id": key[0], "sleeper_id": key[1], "name": (b or a)["name"],
                "old_total": a["total"] if a else None, "new_total": b["total"] if b else None,
                "old_state": a["participation"] if a else None, "new_state": b["participation"] if b else None,
                "stat_changes": {k: [qa.get(k), qb.get(k)] for k in sorted(set(qa) | set(qb)) if qa.get(k) != qb.get(k)},
            })
    lo, ln = lineups(old_id), lineups(new_id)
    lineup_changes = []
    for rid in sorted(set(lo) | set(ln)):
        if lo.get(rid) != ln.get(rid):
            lineup_changes.append({"roster_id": rid, "old": lo.get(rid), "new": ln.get(rid)})
    to, tn = teams(old_id), teams(new_id)
    team_changes = []
    for rid in sorted(set(to) | set(tn)):
        a, b = to.get(rid), tn.get(rid)
        if (a is None or b is None or a["points"] != b["points"] or a["result"] != b["result"]
                or a["opponent_roster_id"] != b["opponent_roster_id"]
                or a["opponent_points"] != b["opponent_points"]):
            team_changes.append({"roster_id": rid, "team": (b or a)["team_name"],
                                 "old_opponent": a["opponent_roster_id"] if a else None,
                                 "new_opponent": b["opponent_roster_id"] if b else None,
                                 "old_points": a["points"] if a else None, "new_points": b["points"] if b else None,
                                 "old_result": a["result"] if a else None, "new_result": b["result"] if b else None})
    return {"players": changed_players, "lineups": lineup_changes, "teams": team_changes,
            "result_flips": [t for t in team_changes if t["old_result"] != t["new_result"]]}


# --- reading back -----------------------------------------------------------

def run_rows(con, run_id: int) -> dict:
    run = con.execute("SELECT * FROM score_runs WHERE run_id=?", (run_id,)).fetchone()
    return {
        "run": run,
        "players": con.execute("SELECT * FROM player_scores WHERE run_id=? ORDER BY roster_id, sleeper_id",
                               (run_id,)).fetchall(),
        "lineups": con.execute("SELECT * FROM lineups WHERE run_id=? ORDER BY roster_id, slot_index",
                               (run_id,)).fetchall(),
        "teams": con.execute("SELECT * FROM team_results WHERE run_id=? ORDER BY roster_id", (run_id,)).fetchall(),
        "correction": con.execute("SELECT * FROM corrections WHERE run_id=?", (run_id,)).fetchone(),
    }


COUNTED_STATUSES = (wk.FINAL, wk.CORRECTED, wk.PROVISIONAL, wk.DATA_COMPLETE)


def season_results(con, competition_id: str, through_week: int | None = None,
                   regular_weeks: list[int] | None = None) -> list[sd.GameResult]:
    """Regular-season results from each week's CURRENT run. Weeks in progress,
    incomplete or scheduled do not count; nor do weeks outside the configured
    regular season (playoff weeks are a bracket, not a record)."""
    rows = con.execute(
        "SELECT r.week, r.status, t.* FROM week_current c JOIN score_runs r ON r.run_id=c.run_id "
        "JOIN team_results t ON t.run_id=c.run_id WHERE c.competition_id=? ORDER BY r.week, t.roster_id",
        (competition_id,)).fetchall()
    out = []
    for r in rows:
        if through_week is not None and r["week"] > through_week:
            continue
        if regular_weeks is not None and r["week"] not in regular_weeks:
            continue
        if r["status"] not in COUNTED_STATUSES:
            continue
        out.append(sd.GameResult(r["week"], str(r["roster_id"]),
                                 None if r["opponent_roster_id"] is None else str(r["opponent_roster_id"]),
                                 Decimal(r["points"]),
                                 None if r["opponent_points"] is None else Decimal(r["opponent_points"]),
                                 forced_result=r["result"], forfeit=bool(r["forfeit"])))  # the stored result is authoritative (forfeits)
    return out


def week_statuses(con, competition_id: str) -> dict[int, str]:
    return {r["week"]: r["status"] for r in con.execute(
        "SELECT r.week, r.status FROM week_current c JOIN score_runs r ON r.run_id=c.run_id "
        "WHERE c.competition_id=?", (competition_id,))}
