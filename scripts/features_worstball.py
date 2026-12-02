"""Season features for a Worst Ball competition: Competence Tax Receipt,
Employment Premium (v1 retrospective, v2 with a FORWARD availability
estimate), Unemployment Line, Liability Wire, Mirror categories, record book.
No network.

Usage:
    .venv/Scripts/python.exe scripts/features_worstball.py --league shadow_surfeit_2026 --through-week 12

Writes data/worstball/reports/<competition>/season-features-week-NN.md
(gitignored). Retrospective except the columns labelled FORWARD (fitted on
earlier seasons only) and stored forecasts, which are read, never made here.
Ownership comes from the stored roster lock and is labelled with its week.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.worstball import calibration as cb
from leaguepage.worstball import competition as comp
from leaguepage.worstball import db, features
from leaguepage.worstball import employment as em
from leaguepage.worstball import pipeline as pl
from leaguepage.worstball import reports as rp
from leaguepage.worstball import rules

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def lock_week(con, cid: str, week: int) -> int | None:
    """The latest week <= `week` with a stored roster lock."""
    r = con.execute("SELECT MAX(week) AS w FROM roster_locks WHERE competition_id=? AND week<=?",
                    (cid, week)).fetchone()
    return r["w"] if r and r["w"] is not None else None


PRIMARY_METHOD = "wb-baseline-1"


def stored_forecast(con, season: int, week: int, rs) -> tuple:
    """(batch row, gsis -> (expected per week, p available)) for the batch of
    the PRE-REGISTERED primary method (FORECAST_PROTOCOL.md: wb-baseline-1)
    for this week and ruleset, read-only; (None, {}) if none. Never the
    newest or best of several batches: that would be choosing a forecast."""
    try:
        b = con.execute("SELECT batch_id, method, created_at, data_through_week FROM forecast_batches "
                        "WHERE season=? AND week=? AND ruleset_fingerprint=? AND method=?",
                        (season, week, rs.fingerprint, PRIMARY_METHOD)).fetchone()
    except sqlite3.OperationalError:
        return None, {}
    if b is None:
        return None, {}
    rows = {r["gsis_id"]: (r["expected_per_week"], r["p_available"]) for r in con.execute(
        "SELECT gsis_id, expected_per_week, p_available FROM forecasts WHERE batch_id=?", (b["batch_id"],))}
    return b, rows


def employment_tables(cfg: dict, rs, score, recs, wk: int) -> tuple:
    """This season's player-week table and the forward table fitted on earlier seasons only."""
    season = cfg["season"]
    cur = em.season_table(season, recs, score, wk)
    prior_rows, skipped = [], []
    for s in em.available_seasons(em.FIT_FIRST_SEASON, season):
        try:
            prior_recs = cb.load_population([s], rs, cfg["profile"])
            prior_rows += em.season_table(s, prior_recs, score)
        except Exception as e:   # a season whose cache fails its provenance check is left out, and said so
            skipped.append(f"{s} ({e})")
    return cur, em.fit_forward_table(prior_rows, season), skipped


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--league", required=True)
    ap.add_argument("--through-week", type=int, required=True)
    a = ap.parse_args()
    cfg = pl.load_config(a.league)
    cid, wk = cfg["competition_id"], a.through_week
    rs = rules.load_ruleset(cfg["ruleset"])
    con = db.connect()
    run = comp.current_run(con, cid, wk)
    if run is None:
        print(f"{cid} week {wk} is not scored")
        return 1
    ident = json.loads(run["source_revisions_json"]).get("identity", {})
    # Runs recorded before the identity crosswalk was stored carry none; their player_scores rows
    # still hold the GSIS id each Sleeper id was scored as. Without this the wire excluded no one.
    for r in con.execute("SELECT DISTINCT p.sleeper_id, p.entity_id FROM player_scores p JOIN score_runs s "
                         "ON s.run_id=p.run_id WHERE s.competition_id=? AND p.entity_id IS NOT NULL", (cid,)):
        if not ident.get(r["sleeper_id"]):
            ident[r["sleeper_id"]] = r["entity_id"]
    lk_wk = lock_week(con, cid, wk)
    locks = comp.load_locks(con, cid, lk_wk) if lk_wk is not None else {}
    rostered = {ident.get(p["sleeper_id"]) for lk in locks.values() for p in lk["players"]} - {None}
    rostered |= {p["sleeper_id"] for lk in locks.values() for p in lk["players"]}   # DST ids are team codes
    team_names = {r["roster_id"]: r["team_name"] for r in con.execute(
        "SELECT roster_id, team_name FROM team_results WHERE run_id=?", (run["run_id"],))}
    owner = {}
    for rid, lk in locks.items():
        for p in lk["players"]:
            gid = ident.get(p["sleeper_id"]) or p["sleeper_id"]
            owner[gid] = team_names.get(rid, f"roster {rid}")
    lock_text = (f"week-{lk_wk} lock" + ("" if lk_wk == wk else f" (no lock stored for week {wk})")
                 if lk_wk is not None else "no stored lock")
    starters: dict = {}
    for r in con.execute(
            "SELECT p.positions, l.points FROM week_current c JOIN score_runs s ON s.run_id=c.run_id "
            "JOIN lineups l ON l.run_id=c.run_id JOIN player_scores p ON p.run_id=l.run_id "
            "AND p.roster_id=l.roster_id AND p.sleeper_id=l.sleeper_id WHERE c.competition_id=? AND s.week<=?",
            (cid, wk)):
        starters.setdefault((r["positions"] or "").split(",")[0], []).append(float(r["points"]))
    starter_mean = {p: statistics.fmean(v) for p, v in starters.items() if v}
    recs = [r for r in cb.load_population([cfg["season"]], rs, cfg["profile"]) if r.week <= wk]
    c = cb.coefs(rs)
    score = lambda r: cb.fast_score(r, c)   # noqa: E731
    sgn = lambda x: rp.signed(Decimal(str(round(x, 2))))   # noqa: E731
    L = [f"# Season features: {cfg.get('name', cid)} through week {wk}", "",
         f"Ruleset {rs.key} ({rs.fingerprint[:12]}), {cfg['profile']}. {cfg['label']}. Retrospective, not a "
         "projection, except columns labelled FORWARD and stored forecasts.",
         "", "## Competence Tax Receipt (points surrendered to productive football)", ""]
    for t in features.competence_tax_receipt(con, cid, wk):
        top = "; ".join(f"{n} {rp.signed(v)}" for n, v in t["starters"])
        L.append(f"- {t['team']}: {rp.signed(t['total_tax'])} (touchdowns {rp.signed(t['td'])}, "
                 f"production {rp.signed(t['competence'])}). Biggest: {top}")
    L += ["", "## Employment Premium (top 5 per position; value only in weeks a player beat a typical bench option)",
          "", "| Pos | Player | EP | per scheduled week | availability | ppg | exposure |", "|---|---|---|---|---|---|---|"]
    ep = features.employment_premium(recs, score, cfg["season"])
    for pos in features.SKILL:
        for x in [e for e in ep if e["pos"] == pos][:5]:
            L.append(f"| {pos} | {x['name']} ({x['team']}) | {x['ep']:.1f} | {x['epv']:.2f} | "
                     f"{x['games']}/{x['scheduled']} | {sgn(x['ppg'])} | {x['exposure']:.1f} |")
    cur, fwd, skipped = employment_tables(cfg, rs, score, recs, wk)
    fitted = (f"{fwd.fitted_on[0]}-{fwd.fitted_on[-1]}" if fwd.fitted_on else "no earlier season")
    L += ["", "## Employment Premium v2 (OBSERVED evidence and a FORWARD estimate, kept apart)", "",
          f"OBSERVED: games played over team games while on his NFL roster (weekly roster status), absences by "
          f"kind, snap share and opportunity share (QB dropbacks, RB carries, WR/TE targets) in played games, "
          f"value per game above the week's median usage-pool score. FORWARD: p = share of the next "
          f"{fwd.horizon} scheduled weeks played by players in the same state, run length and availability "
          f"bucket in {fitted} ({fwd.examples} player-origins; never this season), times the per-game value "
          f"shrunk toward the position mean with {em.SHRINK_K} games. Observed availability is not a "
          "forecast: the two are separate columns."]
    if skipped:
        L += ["", "Seasons left out of the fit: " + "; ".join(skipped)]
    L += ["", "| Pos | Player | OBSERVED played / on-roster games | INA / RES / not used / off roster | snap | "
          "opp share (last 3) | value per game | FORWARD state now | p next " + str(fwd.horizon) +
          " wks | EPV_fwd per week |", "|---|---|---|---|---|---|---|---|---|---|"]
    ep2 = em.employment_premium_v2(cur, fwd, wk)
    for pos in em.SKILL:
        ps = [e for e in ep2 if e["pos"] == pos]
        low_p = [e for e in sorted(ps, key=lambda e: -e["observed"]["epg"]) if e["forward"]["p_fwd"] < 0.5][:2]
        for x in ps[:5] + low_p:
            o, f = x["observed"], x["forward"]
            snap = f"{o['snap_share']:.2f}" if o["snap_share"] is not None else "unknown"
            starts = f", {o['verified_starts']} verified starts" if pos == "QB" else ""
            L.append(f"| {pos} | {x['name']} ({x['team']}) | {o['games']}/{o['scheduled']}{starts} | "
                     f"{o['inactive']} / {o['reserve']} / {o['not_used']} / {o['off_roster']} | {snap} | "
                     + (f"{o['opp_share']:.2f} ({o['recent_opp_share']:.2f})" if o["opp_share"] is not None
                        else "unknown")
                     + f" | {o['epg']:.2f} | {f['state']} x{f['run']} | {f['p_fwd']:.2f} | {f['epv_fwd']:.2f} |")
    L += ["", "Rows after the top five in a position are the highest value-per-game players whose FORWARD p is "
          "below 0.5."]

    rostered_gsis = {g for g in rostered if g}
    wire = features.liability_wire(recs, score, cfg["season"], wk, rostered, starter_mean)
    pid_of = {(r.name, r.pos, r.team): r.pid for r in recs}   # the wire rows carry name/pos/team, not ids
    wire_pids = {pid_of.get((x["name"], x["pos"], x["team"])) for x in wire} - {None}
    findings = em.week_findings(cur, wk, always=rostered_gsis | wire_pids)
    by_pid = {f["pid"]: f["finding"] for f in findings}

    def notable(f):
        fd = f["finding"]
        return fd.evidence.get("material") and (fd.label in (em.LBL_ROLE, em.LBL_NO_SNAPS) or (
            fd.label in (em.LBL_OFF, em.LBL_RESERVE) and fd.weeks_in_state <= 2))
    shown = [f for f in findings if f["pid"] in rostered_gsis] + \
            [f for f in findings if f["pid"] not in rostered_gsis and notable(f)]
    L += ["", f"## Unemployment Line (week {wk})", "",
          "One label per player for the week: what the roster status or the snap and opportunity numbers show, "
          "never why. ROLE REDUCTION = two straight non-neutral active games with snap share and opportunity "
          "share both under 70% of his baseline (median of his last 6 played games); games before or after an "
          "inactive/reserve week, games decided by 21+ and games with no snap row are skipped. INACTIVE is a "
          "count of weeks, not unemployment (about half come back within two games). Players on a league "
          f"roster at the {lock_text} are listed with any label; others only if established (baseline snap "
          "share 50%+) with a role finding or a new OFF ROSTER / RESERVE LIST status. The teammate named is "
          "context, not cause.", "",
          f"| Pos | Player | league roster ({lock_text}) | Label | Weeks | Evidence |", "|---|---|---|---|---|---|"]
    for f in shown:
        fd = f["finding"]
        L.append(f"| {f['pos']} | {f['name']} ({f['team']}) | {owner.get(f['pid'], 'none')} | {fd.label} | "
                 f"{fd.weeks_in_state} | {fd.explanation} |")
    if not shown:
        L.append("| | none | | | | |")

    fc_batch, fc = stored_forecast(con, cfg["season"], wk + 1, rs)
    fc_text = (f"stored forecast batch {fc_batch['batch_id']} ({fc_batch['method']}, made {fc_batch['created_at']}, "
               f"data through week {fc_batch['data_through_week']})" if fc_batch else "no forecast stored")
    L += ["", f"## Liability Wire (unrostered at the {lock_text})", "",
          f"Ownership is as of the {lock_text}; Sleeper rosters may have changed since, so this is not current "
          "ownership. Season value, latest-week availability, recent role and the week-" + str(wk + 1) +
          f" expectation are separate columns: a player can be valuable and unavailable. Expected value per "
          f"scheduled week for week {wk + 1}: {fc_text}.", "",
          f"| Pos | Player | owner ({lock_text}) | value over a league starter | ppg | games | week {wk} | "
          f"last 3 ppg | recent role (week {wk}) | expected per week, wk {wk + 1} |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for x in wire:
        pid = pid_of.get((x["name"], x["pos"], x["team"]))
        fd = by_pid.get(pid)
        role = "n/a" if x["pos"] == "DEF" else (fd.label + (f" ({fd.weeks_in_state} wk)" if fd.weeks_in_state > 1
                                                             else "") if fd else "no change found")
        if not fc_batch:
            exp = "no forecast"
        elif pid in fc:
            exp = f"{fc[pid][0]:+.2f} (p {fc[pid][1]:.2f})"
        else:
            exp = "not in forecast"
        L.append(f"| {x['pos']} | {x['name']} ({x['team']}) | {owner.get(pid, 'none')} | {sgn(x['par'])} | "
                 f"{sgn(x['ppg'])} | {x['games']} | {x['latest_week']} | "
                 f"{sgn(x['recent_ppg']) if x['recent_ppg'] is not None else 'n/a'} | {role} | {exp} |")
    mc = features.mirror_categories(recs, score, cfg["season"])
    L += ["", "## Normal Fantasy Mirror", "", "Sabotage stars (half-PPR top quarter, Worst Ball bottom third):"]
    L += [f"- {x['name']} {x['pos']}: half-PPR #{x['ppr_rank']} -> Worst Ball #{x['wb_rank']} of {x['of']}"
          for x in mc["sabotage_stars"][:8]]
    L += ["", "Worst Ball gems (Worst Ball top third, half-PPR bottom half):"]
    L += [f"- {x['name']} {x['pos']}: Worst Ball #{x['wb_rank']} vs half-PPR #{x['ppr_rank']} of {x['of']}"
          for x in mc["worst_ball_not_ppr"][:8]]
    book = features.record_book(recs, score, rs)
    L += ["", f"## Record book: every eligible NFL game this season, {book['ruleset']} ({book['fingerprint'][:12]})",
          "", "Records are kept per ruleset and never merged across rulesets.", ""]
    L += [f"- {k}: {v['name']} ({v['team']}) week {v['week']}, {sgn(v['score'])}" for k, v in book["records"].items()]
    out = rp.REPORTS_DIR / cid / f"season-features-week-{wk:02d}.md"
    rp.safe_output_path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
