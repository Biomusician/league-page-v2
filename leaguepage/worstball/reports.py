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
from leaguepage.worstball import products as pr
from leaguepage.worstball import standings as sdg
from leaguepage.worstball import stats as st
from leaguepage.worstball.rules import CATEGORIES, CATEGORY_LABELS

REPORTS_DIR = WB_DATA_DIR / "reports"
ZERO = Decimal(0)
STATUS_WORDS = {"FINAL": "FINAL", "CORRECTED": "FINAL (CORRECTED)", "PROVISIONAL": "PROVISIONAL",
                "DATA_COMPLETE": "COMPLETE, SETTLING",
                "INCOMPLETE": "INCOMPLETE", "IN_PROGRESS": "IN PROGRESS", "SCHEDULED": "SCHEDULED"}


class ReconciliationError(AssertionError):
    pass


# League Page's own source and publication trees. Worst Ball output never goes there.
PROTECTED = ("editorial", "published", "archive", "refdata", "site", "dist", "templates", "static")


def safe_output_path(path: Path) -> Path:
    from leaguepage.config import REPO_ROOT
    resolved = Path(path).resolve()
    for name in PROTECTED:
        root = (REPO_ROOT / name).resolve()
        if resolved == root or root in resolved.parents:
            raise ValueError(f"refusing to write Worst Ball output under {name}/")
    if resolved == (REPO_ROOT / "data" / "league.sqlite3").resolve():
        raise ValueError("refusing to write over League Page's database")
    return resolved


def d2(x: Decimal | None) -> str:
    return "n/a" if x is None else f"{x:.2f}"


def signed(x: Decimal) -> str:
    # zero (and -0.00) prints as 0.00: every product shows a score the same way
    return f"+{x:.2f}" if x > 0 else f"{x:.2f}" if x < 0 else "0.00"


def team_slugs(teams: dict) -> dict:
    """roster_id -> file slug, unique even when two names slug alike."""
    base = {rid: slug(t["name"]) for rid, t in teams.items()}
    counts: dict = {}
    for b in base.values():
        counts[b] = counts.get(b, 0) + 1
    return {rid: (b if counts[b] == 1 else f"{b}-{rid}") for rid, b in base.items()}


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
        bits.append(f"{v['rush_attempts']} for {v['rush_yards']} rush" + (f" {v['rush_tds']} TD" if v["rush_tds"] else ""))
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
                                 # runs stored before a category existed simply have 0 in it
                                 "categories": {**{c: ZERO for c in CATEGORIES},
                                                **{k: Decimal(v) for k, v in json.loads(t["categories_json"]).items()}},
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
            "positions": tuple(p["positions"].split(",")) if p["positions"] else (),
            "opponent": line.get("opponent", ""),
            "participation": p["participation"], "reason": p["participation_reason"],
            "total": None if p["total"] is None else Decimal(p["total"]), "score_status": p["score_status"],
            "contributions": _contribs(p), "stat_line": stat_text(values, position) if values else "",
            "missing": sorted(k for k, s in line.get("status", {}).items() if s != st.OK),
            "half_ppr": conv, "team_name": teams[p["roster_id"]]["name"], "values": values,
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
    results = comp.season_results(con, cid, through_week=week, regular_weeks=config.get("regular_season_weeks"))
    names = {str(t["roster_id"]): t["name"] for t in teams.values()}
    rec = sdg.compute_standings(results, median_game=config.get("median_game", False))
    view["standings"] = [{"team": names.get(k, k), **_record(rec[k])} for k in sdg.seed_order(rec)]
    view["week_statuses"] = comp.week_statuses(con, cid)
    view["revisions"] = {}
    for r in con.execute(
            "SELECT r.run_id, r.status, r.created_at, t.roster_id, t.points, t.result FROM score_runs r "
            "JOIN team_results t ON t.run_id=r.run_id WHERE r.competition_id=? AND r.week=? ORDER BY r.run_id",
            (cid, week)):
        view["revisions"].setdefault(r["roster_id"], []).append(
            {"run_id": r["run_id"], "status": r["status"], "created_at": r["created_at"],
             "points": Decimal(r["points"]), "result": r["result"]})
    starters = [s for t in teams.values() for s in t["starters"] if not s["vacant"]]
    view["awards"] = aw.weekly_awards(starters, list(teams.values()))
    view["hall_of_shame"] = aw.hall_of_shame(history(con, cid, week))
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


def history(con, cid: str, through_week: int) -> list[dict]:
    """Starter-weeks of this competition up to and including `through_week`:
    a week's report must never mention a later week."""
    rows = con.execute(
        "SELECT r.week, p.name, t.team_name, l.points FROM week_current c JOIN score_runs r ON r.run_id=c.run_id "
        "JOIN lineups l ON l.run_id=c.run_id JOIN player_scores p ON p.run_id=l.run_id AND p.roster_id=l.roster_id "
        "AND p.sleeper_id=l.sleeper_id JOIN team_results t ON t.run_id=c.run_id AND t.roster_id=l.roster_id "
        "WHERE c.competition_id=? AND r.week<=?", (cid, through_week)).fetchall()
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


def _final(v: dict) -> bool:
    return v["status"] in ("FINAL", "CORRECTED")


def _star(v: dict) -> str:
    return "" if _final(v) else "*"


def _wlt(s: dict) -> str:
    return f"{s['wins']}-{s['losses']}" + (f"-{s['ties']}" if s["ties"] else "")


def _result_line(v: dict, t: dict, o: dict, drag: bool) -> str:
    star = _star(v)
    if t["result"] == "T":
        return f"{t['name']} {signed(t['points'])}{star} tied {o['name']} {signed(o['points'])}{star}"
    w, l = (t, o) if t["result"] == "W" else (o, t)
    line = (f"{w['name']} {signed(w['points'])}{star} beat {l['name']} {signed(l['points'])}{star}, "
            f"by {d2(abs(w['points'] - l['points']))}{star}")
    if l["forfeit"]:
        line += " (forfeit: unfilled slot)"
    elif drag:
        worst = min((s for s in l["starters"] if not s["vacant"]), key=lambda s: (s["points"], s["name"]),
                    default=None)
        if worst is not None:
            line += f" (drag: {worst['name']} {signed(worst['points'])}{star})"
    return line


def _starters(v: dict) -> list[dict]:
    return [s for t in v["teams"].values() for s in t["starters"] if not s["vacant"]]


def mirror_line(v: dict) -> str | None:
    """The starter whose conventional half-PPR score most exceeds his Worst Ball score."""
    rows = [s for s in _starters(v) if s.get("half_ppr") is not None]
    if not rows:
        return None
    s = max(rows, key=lambda s: (s["half_ppr"] - s["points"], s["name"]))
    return (f"MIRROR: {s['name']} ({s['team_name']}) scored {d2(s['half_ppr'])} in normal half-PPR "
            f"and {d2(s['points'])} here.")


def chat_sections(v: dict, extended: bool = False) -> list[list[str]]:
    """Sections of whole lines. Splitting happens only between sections (or,
    for an oversized section, between lines). The short version is meant to
    be one group-chat message; the extended one keeps everything."""
    return extended_sections(v) if extended else short_sections(v)


def short_sections(v: dict) -> list[list[str]]:
    label = " (SHADOW: not an official result)" if v["label"] == "SHADOW" else ""
    head = [f"WORST BALL WEEK {v['week']}: {STATUS_WORDS.get(v['status'], v['status'])}{label}"]
    if not _final(v):
        head.append("* provisional: " + "; ".join(v["status_reasons"][:2])[:200])
    secs = [head, [_result_line(v, t, o, drag=True) for t, o in _matchups(v)]]
    m = mirror_line(v)
    if m:
        secs.append([m])
    picks, used = [], set()
    for a in v["awards"]:
        if a["award"] in ("MOST VALUABLE LIABILITY", "ACCIDENTAL COMPETENCE", "THE BUTTERFINGER AWARD",
                          "WIDE LEFT", "THE BRICK WALL") and a["winner"] not in used and len(picks) < 3:
            picks.append(f"{a['award']}: {a['winner']}, {a['detail']}")
            used.add(a["winner"])
    if picks:
        secs.append(picks)
    st_rows = v["standings"]
    if st_rows:
        top = [f"{i}. {s['team']} {_wlt(s)}" for i, s in enumerate(st_rows[:3], 1)]
        last = st_rows[-1]
        secs.append([("STANDINGS" + _star(v) + ": ") + ", ".join(top)
                     + f" ... {len(st_rows)}. {last['team']} {_wlt(last)}"])
    if v["correction"] and v["correction"]["result_flips"]:
        secs.append(["CORRECTION: " + "; ".join(f"{t['team']} {t['old_result']} -> {t['new_result']}"
                                                for t in v["correction"]["result_flips"])])
    return secs


def extended_sections(v: dict) -> list[list[str]]:
    star = _star(v)
    secs = []
    head = [_status_line(v)]
    if not _final(v):
        head.append("* Provisional: " + "; ".join(v["status_reasons"][:3])[:300])
    secs.append(head)
    secs.append(["RESULTS"] + [_result_line(v, t, o, drag=True) for t, o in _matchups(v)])
    ordered = sorted(v["teams"].values(), key=lambda t: (-t["points"], t["name"]))
    secs.append(["HIGH / LOW", f"High: {ordered[0]['name']} {d2(ordered[0]['points'])}{star}",
                 f"Low: {ordered[-1]['name']} {d2(ordered[-1]['points'])}{star}"])
    stand = [f"STANDINGS{star}"]
    for i, s in enumerate(v["standings"], 1):
        stand.append(f"{i}. {s['team']} {_wlt(s)}, PF {d2(s['pf'])}, all-play {s['all_play']}")
    secs.append(stand)
    starters = _starters(v)
    best = sorted(starters, key=lambda s: (-s["points"], s["name"]))[:5]
    secs.append(["BEST PERFORMANCES"] + [f"{s['name']} ({s['nfl_team']}, {s['team_name']}) {d2(s['points'])}: "
                                         f"{s['stat_line']}" for s in best])

    def penalty(s):
        return sum((c["points"] for c in s["contributions"]
                    if c["category"] in ("competence_penalty", "touchdown_penalty")), ZERO)
    worst = sorted(starters, key=lambda s: (penalty(s), s["name"]))[:5]
    lines = ["BIGGEST COMPETENCE PENALTIES (touchdowns plus productive football)"]
    for s in worst:
        td = sum((c["points"] for c in s["contributions"] if c["category"] == "touchdown_penalty"), ZERO)
        lines.append(f"{s['name']} ({s['team_name']}) {d2(penalty(s))}: touchdowns {d2(td)}, "
                     f"production {d2(penalty(s) - td)}; scored {d2(s['points'])}")
    secs.append(lines)
    m = mirror_line(v)
    if m:
        secs.append([m])
    if v["awards"]:
        secs.append([f"AWARDS{' (provisional)' if not _final(v) else ''}"]
                    + [f"{a['award']}: {a['winner']}, {a['detail']}" for a in v["awards"]])
    if v["correction"] and (v["correction"]["teams"] or v["correction"]["players"]):
        corr = ["CORRECTIONS"]
        for t in v["correction"]["teams"]:
            flip = f", result {t['old_result']} -> {t['new_result']}" if t["old_result"] != t["new_result"] else ""
            corr.append(f"{t['team']}: {t['old_points']} -> {t['new_points']}{flip}")
        secs.append(corr)
    secs.append(["HALL OF SHAME (this season through this week, single starter-week)"] +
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
            if pr.chat_len(line) > max_chars:
                raise ValueError(f"a line is longer than the {max_chars}-character limit: {line[:60]}...")
    chunks: list[list[str]] = []
    for sec in sections:
        text = "\n".join(sec)
        if pr.chat_len(text) <= max_chars:
            chunks.append(sec)
            continue
        header, cur = sec[0], [sec[0]]
        for line in sec[1:]:
            if pr.chat_len("\n".join(cur + [line])) > max_chars:
                chunks.append(cur)
                cur = [f"{header} (cont.)", line]
            else:
                cur.append(line)
        chunks.append(cur)
    messages, cur = [], ""
    for c in chunks:
        block = "\n".join(c)
        candidate = f"{cur}\n\n{block}" if cur else block
        if pr.chat_len(candidate) <= max_chars:
            cur = candidate
        else:
            messages.append(cur)
            cur = block
    if cur:
        messages.append(cur)
    return messages


PREFIX_ROOM = 12   # "[i/n]" header added after packing must fit inside the limit


def render_chat(v: dict, max_chars: int, extended: bool = False) -> list[str]:
    return split_messages(chat_sections(v, extended), max_chars - PREFIX_ROOM)


def md_escape(text: str) -> str:
    for ch in ("\\", "*", "_", "`", "#", "[", "]", "<", ">"):
        text = text.replace(ch, "\\" + ch)
    return text


def to_markdown(lines: list[str]) -> str:
    """Plain report lines as Markdown that renders as written: headings stay
    headings, every other line keeps its own line, and * or _ in names or
    provisional markers are escaped rather than turned into italics."""
    out = []
    for line in lines:
        if line.startswith("#"):
            out.append(line)
        elif not line.strip():
            out.append("")
        else:
            out.append(md_escape(line).replace("  ", "&nbsp;&nbsp;") + "  ")
    return "\n".join(out) + "\n"


def render_team(v: dict, t: dict, md: bool = False) -> str:
    check_reconciliation(t)
    h = (lambda s: f"## {s}") if md else (lambda s: s.upper())
    star = "" if v["status"] in ("FINAL", "CORRECTED") else "*"
    opp = v["teams"].get(t["opponent"]) if t["opponent"] is not None else None
    result = {"W": "WIN", "L": "LOSS", "T": "TIE", None: "no matchup"}[t["result"]]
    out = [f"# {t['name']}" if md else t["name"].upper(),
           f"Week {v['week']} | Score status: {STATUS_WORDS.get(v['status'], v['status'])} | {v['label']}"
           f" | {v['ruleset']} / {v['profile']}"]
    if opp:
        out.append(f"Opponent: {opp['name']} ({signed(opp['points'])}{star}) | Result: {result}"
                   + (" by forfeit (unfilled slot)" if t["forfeit"] else ""))
    out.append(f"Team score: {signed(t['points'])}{star}")
    out.append("Higher Worst Ball score wins. Negative scores are normal."
               + (" * = provisional: may still change." if star else ""))
    if v.get("disclaimer"):
        out.append(v["disclaimer"])
    out.append("")
    out.append(h("Starting lineup"))
    for s in t["starters"]:
        if s["vacant"]:
            out.append(f"{s['slot']:<5} VACANT  {signed(s['points'])}{star}  ({s['note']})")
            continue
        out.append(f"{s['slot']:<5} {s['name']} ({s['nfl_team']}{' vs ' + s['opponent'] if s['opponent'] else ''})"
                   f"  {signed(s['points'])}{star}")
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
            waiting = f" (awaiting: {', '.join(b['missing'])}; may still change the lineup)" if b["missing"] else ""
            out.append(f"  {b['name']} ({b['position']}, {b['nfl_team']}) {d2(b['total'])}: {b['stat_line']}{waiting}")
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
    out.append(f"  Final total: {signed(t['points'])}{star}")
    c = pr.components(t)
    out.append("")
    out.append(h("Components"))
    out.append(f"  Volume {signed(c['volume'])} | Mistakes {signed(c['mistakes'])} | Competence tax "
               f"{signed(c['competence_tax'])} | TD tax {signed(c['td_tax'])} | DST baseline "
               f"{signed(c['dst_baseline'])} | Vacancy {signed(c['vacancy'])} | Final {signed(c['final'])}{star}")
    out.append("  Volume = volume credit + inefficient volume. DST baseline excludes vacancy costs, shown apart.")
    revs = v.get("revisions", {}).get(t["roster_id"], [])
    if revs:
        out.append("")
        out.append(h("Revisions"))
        for r in revs:
            out.append(f"  run {r['run_id']} {STATUS_WORDS.get(r['status'], r['status'])} {r['created_at']}: "
                       f"{signed(r['points'])} ({r['result'] or 'no result'})")
    if md:
        return to_markdown(out)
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


def write_week(view: dict, out_dir: Path | None = None, max_chars: int = 1000, config: dict | None = None) -> Path:
    """Three products from one view: A league_chat.txt (scoreboard, one
    message), B scorecards.txt (one message per team), C team_<slug>.txt/.md
    (full audit). league_chat_extended.md keeps the long-form digest."""
    out = out_dir or REPORTS_DIR / view["competition_id"] / f"week-{view['week']:02d}"
    out.mkdir(parents=True, exist_ok=True)
    ev = pr.enrich(view, config or {})
    extended = render_chat(view, max_chars, extended=True)
    try:
        board = pr.scoreboard(ev, max_chars)
    except pr.OverBudget as e:
        # never silently over the limit: say so at the top of the copy file
        board = f"!! NOT READY TO POST: {e}\n\n" + pr._scoreboard(ev, 0, False)
    cards = [pr.scorecard(ev, t) for t in sorted(ev["teams"].values(), key=lambda t: t["name"])]
    sep = "\n\n----- next message -----\n\n"
    status = f"Week {view['week']} | {STATUS_WORDS.get(view['status'], view['status'])} | {view['label']}"
    ext_secs = chat_sections(view, True)
    files = {
        "league_chat.txt": board,
        "league_chat.md": to_markdown(board.rstrip("\n").split("\n")),
        "scorecards.txt": sep.join(c.rstrip("\n") for c in cards) + "\n",
        "awards_chat.txt": pr.awards_post(ev, max_chars),
        "scorecards.md":"\n---\n\n".join(to_markdown(c.rstrip("\n").split("\n")) for c in cards),
        "league_chat_extended.md": "\n---\n\n".join(to_markdown(m.split("\n")) for m in extended),
        "standings.txt": status + "\n" + "\n".join(next(x for x in ext_secs if x[0].startswith("STANDINGS"))) + "\n",
        "awards.txt": status + "\n" + "\n".join([f"{a['award']}: {a['winner']} -- {a['detail']}"
                                                  for a in view["awards"]] or ["No award qualified this week."]) + "\n",
        "score_breakdown.json": json.dumps(_jsonable(view), indent=1, sort_keys=True) + "\n",
    }
    if view["correction"]:
        files["corrections.txt"] = render_corrections(view)
    slugs = team_slugs(view["teams"])
    for rid, t in view["teams"].items():
        files[f"team_{slugs[rid]}.txt"] = render_team(view, t)
        files[f"team_{slugs[rid]}.md"] = render_team(view, t, md=True)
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
