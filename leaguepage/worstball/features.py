"""Season features built only from stored or cached numbers (tranche-2 Specialist G).

  competence_tax_receipt  each team's season of points surrendered to
                          productive football, touchdowns shown apart
  employment_premium      what a player added over a typical bench option,
                          counting only weeks he beat it (lineups are picked
                          after the games, so an absent week costs nothing if
                          the roster has cover; `exposure` is what it costs
                          when it does not)
  liability_wire          unrostered players: season value, latest-week
                          availability and recent form in SEPARATE columns
  mirror_categories       the half-PPR stars Worst Ball punishes, and the
                          reverse ("rank X -> rank Y", never ADP)
  record_book             single-game records keyed by ruleset fingerprint;
                          books from two rulesets are never merged

All of it is retrospective and labelled so. Nothing here predicts.
Scores come from the linear fast path (`calibration.fast_score`), which tests
check against the engine to the cent.
"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from decimal import Decimal

from leaguepage.worstball import calibration as cb

SKILL = ("QB", "RB", "WR", "TE")


# --- Competence Tax Receipt ------------------------------------------------------

def competence_tax_receipt(con, cid: str, through_week: int) -> list[dict]:
    """Season totals from the stored current runs (shadow or official alike)."""
    teams: dict = {}
    rows = con.execute(
        "SELECT r.week, t.roster_id, t.team_name, t.categories_json FROM week_current c "
        "JOIN score_runs r ON r.run_id=c.run_id JOIN team_results t ON t.run_id=c.run_id "
        "WHERE c.competition_id=? AND r.week<=?", (cid, through_week)).fetchall()
    for r in rows:
        cats = json.loads(r["categories_json"])
        t = teams.setdefault(r["roster_id"], {"team": r["team_name"], "competence": Decimal(0), "td": Decimal(0),
                                              "weeks": 0})
        t["competence"] += Decimal(cats.get("competence_penalty", "0"))
        t["td"] += Decimal(cats.get("touchdown_penalty", "0"))
        t["weeks"] += 1
    for rid, t in teams.items():
        t["total_tax"] = t["competence"] + t["td"]
        t["starters"] = _top_taxed_starters(con, cid, rid, through_week)
    return sorted(teams.values(), key=lambda t: (t["total_tax"], t["team"]))


def _top_taxed_starters(con, cid, rid, through_week, n=3) -> list[tuple]:
    tax: dict = defaultdict(lambda: Decimal(0))
    for r in con.execute(
            "SELECT p.name, p.contributions_json FROM week_current c JOIN score_runs r ON r.run_id=c.run_id "
            "JOIN lineups l ON l.run_id=c.run_id AND l.roster_id=? JOIN player_scores p ON p.run_id=l.run_id "
            "AND p.roster_id=l.roster_id AND p.sleeper_id=l.sleeper_id WHERE c.competition_id=? AND r.week<=?",
            (rid, cid, through_week)):
        for c in json.loads(r["contributions_json"]):
            if c[5] in ("competence_penalty", "touchdown_penalty"):
                tax[r["name"]] += Decimal(c[4])
    return sorted(tax.items(), key=lambda kv: (kv[1], kv[0]))[:n]


# --- Employment Premium --------------------------------------------------------------

def _weekly(recs, score, season):
    """Backup level (median usage-pool score) and policy-C vacancy (worst who
    played, minus 2) per (week, position)."""
    pools = cb.pools([r for r in recs if r.season == season])
    backup = {(w, p): statistics.median(score(r) for r in rows)
              for (s, w), pm in pools.items() for p, rows in pm.items() if rows}
    worst: dict = {}
    for r in recs:
        if r.season == season and r.played:
            k = (r.week, r.pos)
            worst[k] = min(worst.get(k, 1e9), score(r))
    return backup, {k: v - 2.0 for k, v in worst.items()}


def employment_premium(recs, score, season: int, min_pool_games: int = 3) -> list[dict]:
    backup, vacancy = _weekly(recs, score, season)
    pool_ids = {(w, r.pid) for (s, w), pm in cb.pools([r for r in recs if r.season == season]).items()
                for rows in pm.values() for r in rows}
    team_weeks: dict = defaultdict(set)
    for r in recs:
        if r.season == season and r.pos == "DEF":
            team_weeks[r.team].add(r.week)
    by: dict = defaultdict(list)
    for r in recs:
        if r.season == season and r.pos in SKILL:
            by[(r.pid, r.pos)].append(r)
    out = []
    for (pid, pos), rows in by.items():
        if sum((r.week, pid) in pool_ids for r in rows) < min_pool_games:
            continue
        team = statistics.mode(r.team for r in rows)
        first = min(r.week for r in rows)
        # scheduled weeks: every game his (most frequent) team played from his first appearance on.
        # The population carries no roster status, so a player released or traded mid-season counts
        # as missing the rest; that overstates absence for the released, never availability.
        sched = sorted(w for w in team_weeks[team] if w >= first)
        played = {r.week: r for r in rows if r.played}
        ep = sum(max(0.0, score(r) - backup.get((w, pos), 0.0)) for w, r in played.items())
        exposure = sum(backup.get((w, pos), 0.0) - vacancy.get((w, pos), 0.0) for w in sched if w not in played)
        out.append({"pid": pid, "name": rows[0].name, "pos": pos, "team": team, "games": len(played),
                    "scheduled": len(sched), "availability": len(played) / len(sched) if sched else 0.0,
                    "ppg": statistics.fmean(score(r) for r in played.values()) if played else 0.0,
                    "ep": ep, "epv": ep / len(sched) if sched else 0.0, "exposure": exposure})
    return sorted(out, key=lambda x: (-x["ep"], x["name"]))


# --- Liability Wire --------------------------------------------------------------

def liability_wire(recs, score, season: int, through_week: int, rostered: set, starter_mean: dict,
                   per_position: int = 3) -> list[dict]:
    """rostered: gsis ids on any roster at the latest lock. starter_mean:
    position -> mean score of the league's starters this season (the bar a
    pickup must clear). Value and availability are separate columns."""
    by: dict = defaultdict(list)
    for r in recs:
        if r.season == season and r.week <= through_week and r.pid not in rostered:
            by[(r.pid, r.pos)].append(r)
    rows = []
    for (pid, pos), rs in by.items():
        played = [r for r in rs if r.played]
        if not played or pos not in starter_mean:
            continue
        last = max(rs, key=lambda r: r.week)
        recent = [score(r) for r in played if r.week > through_week - 3]
        rows.append({"name": rs[0].name, "pos": pos, "team": last.team,
                     "par": sum(score(r) - starter_mean[pos] for r in played),
                     "ppg": statistics.fmean(score(r) for r in played), "games": len(played),
                     "latest_week": "played" if last.week == through_week and last.played else
                     ("no line" if last.week < through_week else "no opportunity"),
                     "recent_ppg": statistics.fmean(recent) if recent else None})
    out = []
    for pos in ("QB", "RB", "WR", "TE", "K", "DEF"):
        out += sorted((r for r in rows if r["pos"] == pos), key=lambda r: (-r["par"], r["name"]))[:per_position]
    return out


# --- Mirror categories ------------------------------------------------------------

def mirror_categories(recs, score, season: int, min_pool_games: int = 6) -> dict:
    pools = cb.pools([r for r in recs if r.season == season])
    games: dict = defaultdict(list)
    for (s, w), pm in pools.items():
        for pos, rows in pm.items():
            if pos in SKILL:
                for r in rows:
                    games[(r.pid, pos)].append(r)
    out = {"worst_ball_not_ppr": [], "sabotage_stars": []}
    for pos in SKILL:
        players = [(pid, rows) for (pid, p), rows in games.items() if p == pos and len(rows) >= min_pool_games]
        if not players:
            continue
        wb = sorted(players, key=lambda x: -statistics.fmean(score(r) for r in x[1]))
        hp = sorted(players, key=lambda x: -statistics.fmean(r.half_ppr for r in x[1]))
        wb_rank = {pid: i + 1 for i, (pid, _) in enumerate(wb)}
        hp_rank = {pid: i + 1 for i, (pid, _) in enumerate(hp)}
        n = len(players)
        for pid, rows in players:
            item = {"name": rows[0].name, "pos": pos, "wb_rank": wb_rank[pid], "ppr_rank": hp_rank[pid], "of": n}
            if wb_rank[pid] <= n / 3 and hp_rank[pid] > n / 2:
                out["worst_ball_not_ppr"].append(item)
            if hp_rank[pid] <= n / 4 and wb_rank[pid] > 2 * n / 3:
                out["sabotage_stars"].append(item)
    for k in out:
        out[k].sort(key=lambda x: (x["pos"], x["ppr_rank"] if k == "sabotage_stars" else x["wb_rank"]))
    return out


# --- Record book -----------------------------------------------------------------

class RecordBookError(ValueError):
    pass


def record_book(recs, score, ruleset) -> dict:
    """Single-game highs and lows per position among eligible games, under ONE ruleset."""
    best: dict = {}
    for r in recs:
        if not r.played:
            continue
        s = round(score(r), 2)
        for kind, better in (("high", lambda a, b: a > b), ("low", lambda a, b: a < b)):
            k = (r.pos, kind)
            if k not in best or better(s, best[k]["score"]):
                best[k] = {"score": s, "name": r.name, "team": r.team, "season": r.season, "week": r.week}
    return {"ruleset": ruleset.key, "fingerprint": ruleset.fingerprint,
            "records": {f"{p} {k}": v for (p, k), v in sorted(best.items())}}


def merge_books(a: dict, b: dict) -> dict:
    if a["fingerprint"] != b["fingerprint"]:
        raise RecordBookError(f"records under {a['ruleset']} and {b['ruleset']} are different games; "
                              "never merge them (archive the old book, recompute the new one)")
    out = dict(a["records"])
    for k, v in b["records"].items():
        if k not in out or (v["score"] > out[k]["score"] if k.endswith("high") else v["score"] < out[k]["score"]):
            out[k] = v
    return {**a, "records": out}
