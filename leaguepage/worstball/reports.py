"""Weekly Worst Ball reports, rendered only from the stored score run.

Every number printed comes from player_scores / lineups / team_results rows;
nothing is recomputed in prose, and `check_reconciliation` refuses to write a
team report whose displayed subtotals do not add up to the stored total.
Output goes to data/worstball/reports/<competition>/week-NN/ (gitignored).
Nothing is ever posted anywhere: league_chat.txt is a copy-ready artifact.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

from leaguepage.nfl_stats.sources import WB_DATA_DIR
from leaguepage.worstball import awards as aw
from leaguepage.worstball import competition as comp
from leaguepage.worstball import eligibility as el
from leaguepage.worstball import mirror
from leaguepage.worstball import standings as sdg
from leaguepage.worstball import stats as st
from leaguepage.worstball.rules import CATEGORIES, CATEGORY_LABELS

REPORTS_DIR = WB_DATA_DIR / "reports"
ZERO = Decimal(0)
STATUS_WORDS = {"FINAL": "FINAL", "CORRECTED": "FINAL (CORRECTED)", "PROVISIONAL": "PROVISIONAL",
                "INCOMPLETE": "INCOMPLETE", "IN_PROGRESS": "IN PROGRESS", "SCHEDULED": "SCHEDULED"}


class ReconciliationError(AssertionError):
    pass


def d2(x: Decimal | None) -> str:
    return "n/a" if x is None else f"{x:.2f}"


def signed(x: Decimal) -> str:
    return f"+{x:.2f}" if x > 0 else f"{x:.2f}"


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "team"


# --- view model ---------------------------------------------------------------

def _contribs(row) -> list[dict]:
    return [{"rule_id": c[0], "label": c[1], "quantity": c[2], "coefficient": Decimal(c[3]),
             "points": Decimal(c[4]), "category": c[5], "status": c[6], "evidence": c[7]}
            for c in json.loads(row["contributions_json"])]


def stat_text(values: dict, position: str) -> str:
    """Raw stat line in box-score shorthand, from the stored normalized values."""
    v = {k: (x or 0) for k, x in values.items()}
    if position == "DEF":
        bits = [f"{v.get('points_allowed', 0)} pts allowed", f"{v.get('net_yards_allowed', 0)} yds allowed"]
        for k, lab in (("def_sacks", "sk"), ("def_interceptions", "INT"), ("def_fumble_recoveries", "FR"),
                       ("def_safeties", "safety"), ("def_blocked_kicks", "blk"), ("def_tds", "def TD"),
                       ("st_tds", "ST TD"), ("def_conversion_returns", "conv ret")):
            if v.get(k):
                bits.append(f"{v[k]} {lab}")
        return ", ".join(bits)
    bits = []
    if v.get("pass_attempts") or v.get("sacks_taken"):
        bits.append(f"{v['pass_completions']}/{v['pass_attempts']} {v['pass_yards']} pass yds"
                    + (f" {v['pass_tds']} TD" if v["pass_tds"] else "")
                    + (f" {v['pass_interceptions']} INT" if v["pass_interceptions"] else "")
                    + (f" {v['sacks_taken']} sk" if v["sacks_taken"] else ""))
    if v.get("rush_attempts") or v.get("rush_yards"):
        bits.append(f"{v['rush_attempts']}-{v['rush_yards']} rush" + (f" {v['rush_tds']} TD" if v["rush_tds"] else ""))
    if v.get("targets") or v.get("rec_yards"):
        bits.append(f"{v['receptions']}/{v['targets']} tgt {v['rec_yards']} yds"
                    + (f" {v['rec_tds']} TD" if v["rec_tds"] else "")
                    + (f" {v['drops']} drop" if v.get("drops") else ""))
    kicks = []
    made = v.get("fg_made", 0)
    missed = sum(v.get(k, 0) for k in ("fg_missed_0_29", "fg_missed_30_39", "fg_missed_40_49",
                                       "fg_missed_50_59", "fg_missed_60_plus"))
    if made or missed or v.get("fg_blocked"):
        kicks.append(f"FG {made}/{made + missed + v.get('fg_blocked', 0)}")
    if v.get("xp_made") or v.get("xp_missed") or v.get("xp_blocked"):
        kicks.append(f"XP {v['xp_made']}/{v['xp_made'] + v['xp_missed'] + v.get('xp_blocked', 0)}")
    bits.extend(kicks)
    if v.get("fumbles"):
        bits.append(f"{v['fumbles']} fum ({v['fumbles_lost']} lost)")
    if v.get("two_pt_conversions"):
        bits.append(f"{v['two_pt_conversions']} 2pt")
    if v.get("return_tds"):
        bits.append(f"{v['return_tds']} ret TD")
    return ", ".join(bits) or "no scoring events"


def week_view(con, config: dict, week: int, ref: dict | None = None) -> dict:
    cid = config["competition_id"]
    run = comp.current_run(con, cid, week)
    if run is None:
        raise LookupError(f"{cid} week {week} has not been scored")
    rows = comp.run_rows(con, run["run_id"])
    ref = ref or mirror.load_reference()
    teams = {}
    for t in rows["teams"]:
        teams[t["roster_id"]] = {"roster_id": t["roster_id"], "name": t["team_name"], "points": Decimal(t["points"]),
                                 "opponent": t["opponent_roster_id"], "result": t["result"],
                                 "opponent_points": None if t["opponent_points"] is None
                                 else Decimal(t["opponent_points"]), "forfeit": bool(t["forfeit"]),
                                 "categories": {k: Decimal(v) for k, v in json.loads(t["categories_json"]).items()},
                                 "starters": [], "bench": [], "vacancies": []}
    players = {}
    for p in rows["players"]:
        line = json.loads(p["stat_line_json"])
        values = line.get("values", {})
        position = p["positions"].split(",")[0] if p["positions"] else ""
        conv = None
        if values and p["total"] is not None:
            sl = st.StatLine(0, week, "REG", p["game_id"] or "", st.DST if position == "DEF" else st.PLAYER,
                             p["entity_id"] or "", line.get("team", ""), line.get("opponent", ""),
                             values=values, status=line.get("status", {}))
            src = line.get("source", {})
            conv = mirror.half_ppr(sl, ref, kneels=tuple(src.get("kneels") or (0, 0)),
                                   fg_made_buckets=src.get("fg_made_buckets"))
        players[(p["roster_id"], p["sleeper_id"])] = {
            "sleeper_id": p["sleeper_id"], "name": p["name"], "position": position, "nfl_team": p["nfl_team"],
            "opponent": line.get("opponent", ""),
            "participation": p["participation"], "reason": p["participation_reason"],
            "total": None if p["total"] is None else Decimal(p["total"]), "score_status": p["score_status"],
            "contributions": _contribs(p), "stat_line": stat_text(values, position) if values else "",
            "missing": sorted(k for k, s in line.get("status", {}).items() if s != st.OK),
            "half_ppr": conv, "team_name": teams[p["roster_id"]]["name"],
        }
    for lrow in rows["lineups"]:
        t = teams[lrow["roster_id"]]
        if lrow["sleeper_id"] is None:
            t["vacancies"].append({"slot": lrow["slot"], "points": Decimal(lrow["points"]), "note": lrow["note"]})
            t["starters"].append({"slot": lrow["slot"], "vacant": True, "points": Decimal(lrow["points"]),
                                  "note": lrow["note"]})
        else:
            pl = dict(players[(lrow["roster_id"], lrow["sleeper_id"])])
            pl.update(slot=lrow["slot"], vacant=False, points=Decimal(lrow["points"]))
            t["starters"].append(pl)
    for (rid, sid), pl in sorted(players.items(), key=lambda kv: (kv[0][0], kv[1]["name"])):
        if not any(not s["vacant"] and s["sleeper_id"] == sid for s in teams[rid]["starters"]):
            teams[rid]["bench"].append(pl)
    correction = rows["correction"]
    view = {
        "competition_id": cid, "label": config["label"], "name": config.get("name", cid),
        "disclaimer": config.get("disclaimer", ""), "season": config["season"], "week": week,
        "ruleset": comp_ruleset_key(con, cid), "profile": config["profile"],
        "status": run["status"], "status_reasons": json.loads(run["status_reasons_json"]),
        "vacancy_policy": config["vacancy"], "run_id": run["run_id"], "created_at": run["created_at"],
        "source_revisions": json.loads(run["source_revisions_json"]),
        "teams": teams,
        "correction": json.loads(correction["details_json"]) if correction else None,
        "previous_status": None,
    }
    if correction:
        prev = con.execute("SELECT status FROM score_runs WHERE run_id=?", (correction["previous_run_id"],)).fetchone()
        view["previous_status"] = prev["status"] if prev else None
    results = comp.season_results(con, cid, through_week=week)
    names = {str(t["roster_id"]): t["name"] for t in teams.values()}
    rec = sdg.compute_standings(results, median_game=config.get("median_game", False))
    view["standings"] = [{"team": names.get(k, k), **_record(rec[k])} for k in sdg.seed_order(rec)]
    view["week_statuses"] = comp.week_statuses(con, cid)
    starters = [s for t in teams.values() for s in t["starters"] if not s["vacant"]]
    view["awards"] = aw.weekly_awards(starters, list(teams.values()))
    view["hall_of_shame"] = aw.hall_of_shame(history(con, cid))
    for t in teams.values():
        check_reconciliation(t)
    return view


def comp_ruleset_key(con, cid: str) -> str:
    r = con.execute("SELECT ruleset_key FROM competitions WHERE competition_id=?", (cid,)).fetchone()
    return r["ruleset_key"] if r else "?"


def _record(r: sdg.Record) -> dict:
    return {"wins": r.wins, "losses": r.losses, "ties": r.ties, "pf": r.points_for, "pa": r.points_against,
            "all_play": f"{r.all_play_wins}-{r.all_play_losses}" + (f"-{r.all_play_ties}" if r.all_play_ties else ""),
            "streak": r.streak}


def history(con, cid: str) -> list[dict]:
    rows = con.execute(
        "SELECT r.week, p.name, t.team_name, l.points FROM week_current c JOIN score_runs r ON r.run_id=c.run_id "
        "JOIN lineups l ON l.run_id=c.run_id JOIN player_scores p ON p.run_id=l.run_id AND p.roster_id=l.roster_id "
        "AND p.sleeper_id=l.sleeper_id JOIN team_results t ON t.run_id=c.run_id AND t.roster_id=l.roster_id "
        "WHERE c.competition_id=?", (cid,)).fetchall()
    return [{"week": r["week"], "name": r["name"], "team_name": r["team_name"], "total": Decimal(r["points"])}
            for r in rows]


def check_reconciliation(team: dict) -> None:
    starters_sum = sum((s["points"] for s in team["starters"]), ZERO)
    by_cat = {c: ZERO for c in CATEGORIES}
    for s in team["starters"]:
        if s["vacant"]:
            by_cat["baseline_adjustment"] += s["points"]
            continue
        if sum((c["points"] for c in s["contributions"]), ZERO) != s["points"]:
            raise ReconciliationError(f"{team['name']}: {s['name']} contributions do not sum to {s['points']}")
        for c in s["contributions"]:
            by_cat[c["category"]] += c["points"]
    if starters_sum != team["points"] or sum(by_cat.values()) != team["points"] or by_cat != team["categories"]:
        raise ReconciliationError(f"{team['name']}: displayed subtotals do not reconcile to {team['points']}")


# --- rendering ---------------------------------------------------------------

def _status_line(v: dict) -> str:
    label = "SHADOW - not an official result" if v["label"] == "SHADOW" else v["label"]
    return f"WORST BALL | {v['name']} | Week {v['week']} | {STATUS_WORDS.get(v['status'], v['status'])} | " \
           f"{v['ruleset']} / {v['profile']} | {label}"


def _matchups(v: dict) -> list[tuple]:
    seen, out = set(), []
    for t in sorted(v["teams"].values(), key=lambda t: -t["points"]):
        if t["roster_id"] in seen or t["opponent"] is None:
            continue
        o = v["teams"][t["opponent"]]
        seen |= {t["roster_id"], o["roster_id"]}
        out.append((t, o))
    return out


def chat_sections(v: dict, extended: bool = False) -> list[list[str]]:
    """Sections of whole lines. Splitting happens only between sections (or,
    for an oversized section, between lines)."""
    star = "" if v["status"] in ("FINAL", "CORRECTED") else "*"
    secs = []
    head = [_status_line(v)]
    if v["status"] not in ("FINAL", "CORRECTED"):
        head.append("* Provisional: " + "; ".join(v["status_reasons"][:3])[:300])
    secs.append(head)
    res = ["RESULTS"]
    for t, o in _matchups(v):
        if t["result"] == "T":
            res.append(f"{t['name']} {d2(t['points'])}{star} tied {o['name']} {d2(o['points'])}{star}")
        else:
            w, l = (t, o) if t["result"] == "W" else (o, t)
            why = " (forfeit: unfilled slot)" if l["forfeit"] else ""
            res.append(f"{w['name']} {d2(w['points'])}{star} def. {l['name']} {d2(l['points'])}{star}, "
                       f"by {d2(abs(w['points'] - l['points']))}{why}")
    secs.append(res)
    ordered = sorted(v["teams"].values(), key=lambda t: (-t["points"], t["name"]))
    secs.append(["HIGH / LOW", f"High: {ordered[0]['name']} {d2(ordered[0]['points'])}",
                 f"Low: {ordered[-1]['name']} {d2(ordered[-1]['points'])}"])
    stand = ["STANDINGS"]
    for i, s in enumerate(v["standings"] if extended else v["standings"][:12], 1):
        tie = f"-{s['ties']}" if s["ties"] else ""
        stand.append(f"{i}. {s['team']} {s['wins']}-{s['losses']}{tie}, PF {d2(s['pf'])}")
    secs.append(stand)
    starters = [s for t in v["teams"].values() for s in t["starters"] if not s["vacant"]]
    n = 5 if extended else 3
    best = sorted(starters, key=lambda s: (-s["points"], s["name"]))[:n]
    secs.append(["BEST PERFORMANCES"] + [f"{s['name']} ({s['nfl_team']}, {s['team_name']}) {d2(s['points'])}: "
                                         f"{s['stat_line']}" for s in best])
    worst = sorted(starters, key=lambda s: (s["points"], s["name"]))[:n]
    lines = ["BIGGEST COMPETENCE PENALTIES"]
    for s in worst:
        td = sum((c["points"] for c in s["contributions"] if c["category"] == "touchdown_penalty"), ZERO)
        comp_pen = sum((c["points"] for c in s["contributions"] if c["category"] == "competence_penalty"), ZERO)
        lines.append(f"{s['name']} ({s['team_name']}) {d2(s['points'])}: TDs {d2(td)}, production {d2(comp_pen)}")
    secs.append(lines)
    if v["awards"]:
        secs.append(["AWARDS"] + [f"{a['award']}: {a['winner']}, {a['detail']}" for a in v["awards"]])
    if v["correction"] and (v["correction"]["teams"] or v["correction"]["players"]):
        corr = ["CORRECTIONS"]
        for t in v["correction"]["teams"]:
            flip = f", result {t['old_result']} -> {t['new_result']}" if t["old_result"] != t["new_result"] else ""
            corr.append(f"{t['team']}: {t['old_points']} -> {t['new_points']}{flip}")
        secs.append(corr)
    if extended:
        secs.append(["HALL OF SHAME (season, single starter-week)"] +
                     [f"Wk {h['week']} {h['name']} ({h['team_name']}) {d2(h['total'])}" for h in v["hall_of_shame"]])
        secs.append(["SCORING: " + f"{v['ruleset']} / {v['profile']}; vacancy policy {v['vacancy_policy'].get('policy')} "
                     f"({v['vacancy_policy'].get('status', '')}); data nflverse CC-BY 4.0, charting FTN Data via "
                     f"nflverse CC-BY-SA 4.0"])
    if v["disclaimer"]:
        secs.append([v["disclaimer"]])
    return secs


def split_messages(sections: list[list[str]], max_chars: int) -> list[str]:
    """Pack whole sections into messages of at most max_chars. A section that
    alone is too long is split between lines, repeating its header. A single
    line longer than the limit is an error: never cut a line in half."""
    for sec in sections:
        for line in sec:
            if len(line) > max_chars:
                raise ValueError(f"a line is longer than the {max_chars}-character limit: {line[:60]}...")
    chunks: list[list[str]] = []
    for sec in sections:
        text = "\n".join(sec)
        if len(text) <= max_chars:
            chunks.append(sec)
            continue
        header, cur = sec[0], [sec[0]]
        for line in sec[1:]:
            if len("\n".join(cur + [line])) > max_chars:
                chunks.append(cur)
                cur = [f"{header} (cont.)", line]
            else:
                cur.append(line)
        chunks.append(cur)
    messages, cur = [], ""
    for c in chunks:
        block = "\n".join(c)
        candidate = f"{cur}\n\n{block}" if cur else block
        if len(candidate) <= max_chars:
            cur = candidate
        else:
            messages.append(cur)
            cur = block
    if cur:
        messages.append(cur)
    return messages


def render_chat(v: dict, max_chars: int, extended: bool = False) -> list[str]:
    return split_messages(chat_sections(v, extended), max_chars)


def render_team(v: dict, t: dict, md: bool = False) -> str:
    check_reconciliation(t)
    h = (lambda s: f"## {s}") if md else (lambda s: s.upper())
    star = "" if v["status"] in ("FINAL", "CORRECTED") else " (provisional)"
    opp = v["teams"].get(t["opponent"]) if t["opponent"] is not None else None
    result = {"W": "WIN", "L": "LOSS", "T": "TIE", None: "no matchup"}[t["result"]]
    out = [f"# {t['name']}" if md else t["name"].upper(),
           f"Week {v['week']} | Score status: {STATUS_WORDS.get(v['status'], v['status'])} | {v['label']}"
           f" | {v['ruleset']} / {v['profile']}"]
    if opp:
        out.append(f"Opponent: {opp['name']} ({d2(opp['points'])}) | Result: {result}"
                   + (" by forfeit (unfilled slot)" if t["forfeit"] else ""))
    out.append(f"Team score: {d2(t['points'])}{star}")
    out.append("")
    out.append(h("Starting lineup"))
    for s in t["starters"]:
        if s["vacant"]:
            out.append(f"{s['slot']:<5} VACANT  {d2(s['points'])}  ({s['note']})")
            continue
        out.append(f"{s['slot']:<5} {s['name']} ({s['nfl_team']}{' vs ' + s['opponent'] if s['opponent'] else ''})"
                   f"  {d2(s['points'])}")
        out.append(f"      {s['stat_line']}")
        for c in s["contributions"]:
            if c["quantity"]:
                out.append(f"      {c['label']}: {c['quantity']} x {c['coefficient']} = {signed(c['points'])}"
                           f"  [{CATEGORY_LABELS[c['category']]}]")
        if s["missing"]:
            out.append(f"      awaiting: {', '.join(s['missing'])}")
    out.append("")
    out.append(h("Bench"))
    for b in t["bench"]:
        if b["participation"] == el.PLAYED and b["total"] is not None:
            out.append(f"  {b['name']} ({b['position']}, {b['nfl_team']}) {d2(b['total'])}: {b['stat_line']}")
    for b in t["bench"]:
        if b["participation"] != el.PLAYED:
            label = "awaiting statistics" if b["participation"] in el.UNSETTLED_STATES else "ineligible"
            out.append(f"  {b['name']} ({b['position']}, {b['nfl_team'] or 'no team'}) {label}: {b['reason']}")
    out.append("")
    out.append(h("Lineup explanation"))
    out.extend(explain_lineup(t))
    out.append("")
    out.append(h("Team total reconciliation"))
    for c in CATEGORIES:
        label = CATEGORY_LABELS[c]
        if c == "baseline_adjustment" and t["vacancies"]:
            vac = sum((x["points"] for x in t["vacancies"]), ZERO)
            out.append(f"  {label}: {signed(t['categories'][c])} (vacancies {signed(vac)})")
        else:
            out.append(f"  {label}: {signed(t['categories'][c])}")
    out.append(f"  Final total: {d2(t['points'])}")
    return "\n".join(out) + "\n"


def explain_lineup(t: dict) -> list[str]:
    """Why this lineup: generated from the stored rows, never written freehand."""
    lines = ["The lineup is chosen automatically: fill every slot with an eligible player who played, "
             "then take the highest Worst Ball total, ties broken by a fixed player order."]
    eligible_bench = [b for b in t["bench"] if b["participation"] == el.PLAYED and b["total"] is not None]
    for s in t["starters"]:
        if s["vacant"]:
            lines.append(f"{s['slot']} is vacant: nobody eligible was left for it. {s['note']}.")
            continue
        if s["slot"] == "FLEX":
            alts = [b for b in eligible_bench if b["position"] in ("RB", "WR", "TE")]
            if alts:
                a = max(alts, key=lambda b: b["total"])
                lines.append(f"FLEX: {s['name']} {d2(s['points'])} over {a['name']} {d2(a['total'])} "
                             f"(+{d2(s['points'] - a['total'])}).")
            else:
                lines.append(f"FLEX: {s['name']} {d2(s['points'])}; no eligible RB/WR/TE left on the bench.")
        elif s["points"] < 0:
            same = [b for b in eligible_bench if b["position"] == s["position"]]
            if not same:
                lines.append(f"{s['slot']}: {s['name']} starts at {d2(s['points'])} because no other eligible "
                             f"{s['position']} played; an inactive or idle player is never a free zero.")
    return lines


def write_week(view: dict, out_dir: Path | None = None, max_chars: int = 1000) -> Path:
    out = out_dir or REPORTS_DIR / view["competition_id"] / f"week-{view['week']:02d}"
    out.mkdir(parents=True, exist_ok=True)
    short = render_chat(view, max_chars)
    extended = render_chat(view, max_chars, extended=True)
    sep = "\n\n----- next message -----\n\n"
    files = {
        "league_chat.txt": sep.join(f"[{i}/{len(short)}]\n{m}" for i, m in enumerate(short, 1)) + "\n",
        "league_chat.md": "\n\n---\n\n".join(extended) + "\n",
        "standings.txt": "\n".join(next(s for s in chat_sections(view, True) if s[0] == "STANDINGS")) + "\n",
        "awards.txt": "\n".join([f"{a['award']}: {a['winner']} -- {a['detail']}" for a in view["awards"]]
                                or ["No award qualified this week."]) + "\n",
        "score_breakdown.json": json.dumps(_jsonable(view), indent=1, sort_keys=True) + "\n",
    }
    if view["correction"]:
        files["corrections.txt"] = render_corrections(view)
    for t in view["teams"].values():
        files[f"team_{slug(t['name'])}.txt"] = render_team(view, t)
        files[f"team_{slug(t['name'])}.md"] = render_team(view, t, md=True)
    for name, text in files.items():
        tmp = out / (name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(out / name)
    return out


def render_corrections(v: dict) -> str:
    c = v["correction"]
    lines = [f"Week {v['week']} rescored (run {v['run_id']}, previously {v['previous_status']})."]
    for p in c["players"]:
        changes = ", ".join(f"{k} {a} -> {b}" for k, (a, b) in p["stat_changes"].items()) or "participation"
        lines.append(f"{p['name']}: {p['old_total']} -> {p['new_total']} ({changes})")
    for lch in c["lineups"]:
        lines.append(f"Lineup changed for roster {lch['roster_id']}: {lch['old']} -> {lch['new']}")
    for t in c["teams"]:
        lines.append(f"{t['team']}: {t['old_points']} -> {t['new_points']}, {t['old_result']} -> {t['new_result']}")
    return "\n".join(lines) + "\n"


def _jsonable(obj):
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return obj
