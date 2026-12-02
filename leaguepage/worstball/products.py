"""The three weekly report products, rendered from ONE enriched view model.

  A. League scoreboard  -- one chat message: every matchup, standings, superlatives
  B. Team scorecards    -- one compact chat message per team
  C. Full audit         -- the file behind both (reports.render_team), plus revisions

`enrich(view, config)` adds every derived number once (matchups, margins,
components, provisional state, corrections, Competence Tax counterfactuals);
the renderers below only format strings. A test asserts each team's score
string is identical in A, B and C.

Conventions: every score and component is signed (+12.20, -7.00, 0.00);
margins are not. "Higher Worst Ball score wins" is always stated. A
provisional week stars every number and names what is pending.
"""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from leaguepage.worstball import lineup as lu
from leaguepage.worstball.weekly import FORFEIT_COST

ZERO = Decimal(0)
EASTERN = ZoneInfo("America/New_York")
FINAL_STATUSES = ("FINAL", "CORRECTED")


def signed(x: Decimal | None) -> str:
    if x is None:
        return "n/a"
    return f"+{x:.2f}" if x > 0 else f"{x:.2f}" if x < 0 else "0.00"


def unsigned(x: Decimal) -> str:
    return f"{abs(x):.2f}"


def _sum(contribs, categories) -> Decimal:
    return sum((c["points"] for c in contribs if c["category"] in categories), ZERO)


def components(team: dict) -> dict:
    vac = sum((v["points"] for v in team["vacancies"]), ZERO)
    c = team["categories"]
    comp = {
        "volume": c.get("opportunity_credit", ZERO) + c.get("inefficient_volume", ZERO),
        "mistakes": c.get("mistake_bonus", ZERO),
        "competence_tax": c.get("competence_penalty", ZERO),
        "td_tax": c.get("touchdown_penalty", ZERO),
        "dst_baseline": c.get("baseline_adjustment", ZERO) - vac,
        "vacancy": vac,
    }
    comp["final"] = sum(comp.values(), ZERO)
    if comp["final"] != team["points"]:
        raise AssertionError(f"{team['name']}: components {comp['final']} != stored {team['points']}")
    return comp


def short_stat(s: dict) -> str:
    """The whole stat line: cutting it mid-token hid the very events that explain a score."""
    return s.get("stat_line", "")


def chat_len(text: str) -> int:
    """Length as a chat client counts it: UTF-16 code units, so an emoji is 2
    (critic 3: a 997-character message was 1002 units)."""
    return len(text.encode("utf-16-le")) // 2


def _et(stamp: str) -> str:
    t = datetime.fromisoformat(stamp).astimezone(EASTERN)
    hour = t.strftime("%I").lstrip("0")
    return f"{t.strftime('%a %b')} {t.day}, {hour}:{t.strftime('%M %p')} ET"


def _settles_et(view: dict) -> str | None:
    """The settlement time from a 'settles <iso> (...)' reason. The older
    'settlement window open until <iso>' reason was computed from the last
    KICKOFF, not the last game's end, so it is up to hours early; a run that
    still carries it shows no time rather than a wrong one (critic 3)."""
    for r in view.get("status_reasons", []):
        stamp = r.split(" ")[1] if r.startswith("settles ") else None
        if stamp:
            try:
                return _et(stamp)
            except ValueError:
                return None
    return None


def _drop_coefficient(config: dict) -> Decimal | None:
    try:
        from leaguepage.worstball import rules
        rs = rules.load_ruleset(config["ruleset"])
    except (KeyError, OSError, ValueError):
        return None
    return next((abs(r.coefficient) for r in rs.rules if r.id == "drop"), None)


def pending_gain(t: dict, drop_coef: Decimal | None) -> tuple[Decimal, bool]:
    """Upper bound on how much this team's score can still RISE, and whether the
    bound is unknown. Only late drop charting is bounded: a drop is an uncaught
    target, so a player can add at most (targets - receptions) x the drop value.
    A bench player can only help by replacing the worst starter."""
    gain, unknown = ZERO, False
    starters = [x for x in t["starters"] if not x["vacant"]]
    floor = min((x["points"] for x in starters), default=ZERO)

    def swing(x):
        nonlocal unknown
        if set(x["missing"]) - {"drops"} or drop_coef is None:
            unknown = True
            return ZERO
        v = x.get("values") or {}
        return max(0, (v.get("targets") or 0) - (v.get("receptions") or 0)) * drop_coef

    for x in starters:
        if x["missing"]:
            gain += swing(x)
    for b in t["bench"]:
        if b["participation"] == "PLAYED" and b["missing"] and b["total"] is not None:
            gain += max(ZERO, b["total"] + swing(b) - floor)
    return gain, unknown


def default_short(name: str) -> str:
    """'Swifty Mahomey (Pappie)' -> 'Swifty Mahomey'. Config short_names win."""
    head = name.split(" (")[0].strip()
    return head or name


def _why(b: dict) -> str:
    r = (b.get("reason") or b["participation"]).lower()
    if "no game" in r or "bye" in r:
        return "bye"
    return r if len(r) <= 40 else r[:40].rsplit(" ", 1)[0]


def enrich(view: dict, config: dict) -> dict:
    v = dict(view)
    short = {int(k): s for k, s in (config.get("short_names") or {}).items()}
    used_shorts = {}
    teams = v["teams"]
    for rid, t in teams.items():
        t["short"] = short.get(rid) or default_short(t["name"])
        used_shorts.setdefault(t["short"], []).append(rid)
    for name, rids in used_shorts.items():
        if len(rids) > 1:               # two teams shortening alike keep their full names
            for rid in rids:
                teams[rid]["short"] = teams[rid]["name"]
    for rid, t in teams.items():
        for p in t["starters"] + t["bench"]:
            p["team_short"] = t["short"]
        t["components"] = components(t)
        t["pending"] = [(s["name"], "starter", s["missing"]) for s in t["starters"]
                        if not s["vacant"] and s["missing"]] + \
                       [(b["name"], "bench", b["missing"]) for b in t["bench"]
                        if b["participation"] == "PLAYED" and b["missing"]]
    drop_coef = _drop_coefficient(config)
    elig = {k: set(x) for k, x in (config.get("slot_eligibility") or {}).items()}
    for t in teams.values():
        for x in t["starters"]:
            if x["vacant"]:
                out = [b for b in t["bench"] if b["participation"] != "PLAYED"
                       and set(b.get("positions") or (b["position"],)) & elig.get(x["slot"], set())]
                x["why"] = ", ".join(f"{b['name']} ({_why(b)})" for b in out) or "no eligible player on the roster"
    ranked = sorted(teams.values(), key=lambda t: (-t["points"], t["name"]))
    for i, t in enumerate(ranked, 1):
        t["rank_this_week"] = i
    v["final"] = v["status"] in FINAL_STATUSES
    v["star"] = "" if v["final"] else "*"
    matchups, seen = [], set()
    for t in ranked:
        if t["roster_id"] in seen or t["opponent"] is None:
            continue
        o = teams[t["opponent"]]
        seen |= {t["roster_id"], o["roster_id"]}
        if t["result"] == "T":
            w, l, tie = t, o, True
        else:
            w, l = (t, o) if t["result"] == "W" else (o, t)
            tie = False
        hits = [(s["points"], f"empty {s['slot']}" if s["vacant"] else s["name"]) for s in l["starters"]]
        hit = min(hits, key=lambda h: (h[0], h[1])) if hits else None
        margin = abs(w["points"] - l["points"])
        # Not final and something on either side can still move: the result is not settled.
        # only the loser's possible rise matters (pending drops can only add points)
        gain, unknown = pending_gain(l, drop_coef)
        could_flip = (not v["final"]) and (unknown or gain >= margin) and bool(l["pending"])
        matchups.append({"winner": w, "loser": l, "tie": tie, "forfeit": l["forfeit"], "margin": margin,
                         "biggest_hit": hit, "could_flip": could_flip})
    v["matchups"] = matchups
    pend_all = [(t, n, kind) for t in teams.values() for n, kind, _ in t["pending"]]
    max_gain = max((pending_gain(t, drop_coef) for t in teams.values() if t["pending"]),
                   key=lambda g: (g[1], g[0]), default=(ZERO, False))
    pend_starters = [(n, t["short"]) for t in teams.values() for n, kind, _ in t["pending"] if kind == "starter"]
    pend_bench = [n for t in teams.values() for n, kind, _ in t["pending"] if kind == "bench"]
    v["status_block"] = {
        "word": "FINAL" if v["final"] else ("COMPLETE, SETTLING" if v["status"] == "DATA_COMPLETE"
                                            else v["status"].replace("_", " ")),
        "settles_et": _settles_et(v), "pending_starters": pend_starters, "pending_bench": pend_bench,
        "flip_risk": [m for m in matchups if m["could_flip"]],
        "pending_players": len(pend_all), "max_gain": max_gain[0], "gain_unknown": max_gain[1],
    }
    v["competence_tax"] = competence_tax(v, config)
    v["superlatives"] = superlatives(v)
    v["correction_block"] = correction_block(v)
    return v


# --- Competence Tax --------------------------------------------------------------

def competence_tax(v: dict, config: dict) -> dict:
    """Points surrendered to productive football, touchdowns shown separately, and
    SCORING counterfactuals: would removing one starter's TD penalties reverse a
    matchup? (A) keeping the selected lineup fixed; (B) re-optimizing the lineup
    with that player's score changed. Neither says anything about the real game,
    which would have gone differently without the touchdown."""
    starters = [s for t in v["teams"].values() for s in t["starters"] if not s["vacant"]]
    td = lambda s: _sum(s["contributions"], ("touchdown_penalty",))   # noqa: E731
    comp_pen = lambda s: _sum(s["contributions"], ("competence_penalty",))   # noqa: E731
    out = {"biggest_player_td_tax": None, "biggest_team_td_tax": None, "most_expensive_td": None,
           "reversals": []}
    taxed = [s for s in starters if td(s) < 0]
    if taxed:
        s = min(taxed, key=lambda s: (td(s), s["name"]))
        out["biggest_player_td_tax"] = {"name": s["name"], "team": s["team_short"], "td_tax": td(s),
                                        "competence_tax": comp_pen(s)}
    teams_taxed = [t for t in v["teams"].values() if t["components"]["td_tax"] < 0]
    if teams_taxed:
        t = min(teams_taxed, key=lambda t: (t["components"]["td_tax"], t["name"]))
        out["biggest_team_td_tax"] = {"team": t["short"], "td_tax": t["components"]["td_tax"]}
    slots = tuple(config.get("lineup") or ())
    elig = {k: tuple(x) for k, x in (config.get("slot_eligibility") or {}).items()}
    objective = config.get("lineup_objective", lu.FILLED_FIRST)
    stored = (v.get("source_revisions") or {}).get("vacancy_rules") or {}
    costs = {s: (FORFEIT_COST if forfeit and objective == lu.POINTS_FIRST else Decimal(p))
             for s, (p, forfeit) in stored.items()}
    for m in v["matchups"]:
        if m["tie"]:
            continue
        loser, winner = m["loser"], m["winner"]
        for s in [s for s in loser["starters"] if not s["vacant"] and td(s) < 0]:
            fixed = loser["points"] - td(s)
            row = {"team": loser["short"], "opponent": winner["short"], "player": s["name"], "td_tax": td(s),
                   "fixed_lineup_total": fixed, "fixed_lineup_reverses": fixed > winner["points"]}
            if slots and elig:
                row["reoptimized_total"] = _reoptimize(loser, s["sleeper_id"], -td(s), slots, elig, objective,
                                                       costs)
                row["reoptimized_reverses"] = (row["reoptimized_total"] is not None
                                               and row["reoptimized_total"] > winner["points"])
            if row["fixed_lineup_reverses"] or row.get("reoptimized_reverses"):
                out["reversals"].append(row)
    flips = [r for r in out["reversals"] if r["fixed_lineup_reverses"]]
    if flips:
        r = min(flips, key=lambda r: (r["td_tax"], r["player"]))
        out["most_expensive_td"] = r
    elif taxed:
        s = min(taxed, key=lambda s: (td(s), s["name"]))
        out["most_expensive_td"] = {"player": s["name"], "team": s["team_short"], "td_tax": td(s)}
    return out


def _reoptimize(team: dict, sleeper_id: str, delta: Decimal, slots, elig,
                objective: str = lu.FILLED_FIRST, costs: dict | None = None) -> Decimal | None:
    """Counterfactual (B): re-run the lineup with one player's score changed.
    Runs stored since tranche 2 keep every slot's vacancy cost (`costs`);
    older runs keep only the empty slots', so this is trusted only when, with
    no change, it reproduces the stored total exactly; otherwise it returns
    None and only the fixed-lineup counterfactual (A) is shown."""
    pool = [s for s in team["starters"] if not s["vacant"]] + \
           [b for b in team["bench"] if b["participation"] == "PLAYED" and b["total"] is not None]
    vac = dict(costs or {}) or {x["slot"]: x["points"] for x in team["vacancies"]}
    charged = {x["slot"]: x["points"] for x in team["vacancies"]}

    def total(d: Decimal) -> Decimal:
        cands = [lu.Candidate(p["sleeper_id"], tuple(p.get("positions") or (p["position"],)),
                              (p.get("points", p.get("total")) or ZERO) + (d if p["sleeper_id"] == sleeper_id else ZERO))
                 for p in pool]
        result = lu.optimal_lineup(slots, cands, elig, vacancy_points=vac or None, objective=objective)
        return result.points + sum((charged.get(slots[i], vac.get(slots[i], ZERO)) for i in result.vacancies),
                                   ZERO)

    if total(ZERO) != team["points"]:
        return None
    return total(delta)


def _opps(x: dict) -> int:
    q = {c["rule_id"]: (c["quantity"] or 0) for c in x["contributions"]}
    return (q.get("pass_completion", 0) + q.get("pass_incompletion", 0) + q.get("rush_attempt", 0)
            + q.get("reception", 0) + q.get("target_no_catch", 0))


def touchdown_tragedy(v: dict) -> dict | None:
    """A loss by less than ONE touchdown's penalty on one of the loser's starters.
    Scoring arithmetic only: the real game would have gone differently too."""
    rows = []
    for m in v["matchups"]:
        if m["tie"] or m["forfeit"]:
            continue
        for x in m["loser"]["starters"]:
            if x["vacant"]:
                continue
            for c in x["contributions"]:
                if (c["category"] == "touchdown_penalty" and (c["quantity"] or 0) >= 1
                        and -c["coefficient"] > m["margin"]):
                    rows.append((m["margin"], c["coefficient"], x["name"], m, c))
    if not rows:
        return None
    margin, coef, name, m, c = min(rows, key=lambda r: (r[0], r[1], r[2]))
    return {"team": m["loser"]["short"], "opponent": m["winner"]["short"], "margin": margin, "player": name,
            "cost": -coef, "label": c["label"]}


def too_good_to_start(v: dict) -> dict | None:
    """The bench player whose competent game (>= 20 half-PPR points, a negative
    Worst Ball score) kept him out of the automatic lineup."""
    rows = [(b, t) for t in v["teams"].values() for b in t["bench"]
            if b["participation"] == "PLAYED" and b["total"] is not None and b["total"] < 0
            and b.get("half_ppr") is not None and b["half_ppr"] >= 20]
    if not rows:
        return None
    b, t = min(rows, key=lambda bt: (-bt[0]["half_ppr"], bt[0]["total"], bt[0]["name"]))
    return {"name": b["name"], "team": t["short"], "half_ppr": b["half_ppr"], "points": b["total"],
            "stat_line": b.get("stat_line", "")}


def failing_upward(v: dict) -> dict | None:
    """The week's lowest-scoring winner, only when that score ranks in the
    league's bottom three. Final weeks only."""
    if not v["final"]:
        return None
    wins = [m["winner"] for m in v["matchups"] if not m["tie"] and not m["forfeit"]]
    if not wins:
        return None
    w = min(wins, key=lambda t: (t["points"], t["name"]))
    if w["rank_this_week"] < len(v["teams"]) - 2:
        return None
    return {"team": w["short"], "points": w["points"], "rank": w["rank_this_week"], "of": len(v["teams"])}


def perfect_failure(v: dict) -> dict | None:
    """A QB/RB/WR/TE starter with at least 4 opportunities and not one negative
    scoring contribution: volume without a single competent act."""
    rows = [x for t in v["teams"].values() for x in t["starters"]
            if not x["vacant"] and x["position"] in ("QB", "RB", "WR", "TE") and _opps(x) >= 4
            and x["points"] > 0 and all(c["points"] >= 0 for c in x["contributions"])]
    if not rows:
        return None
    x = min(rows, key=lambda x: (-x["points"], -_opps(x), x["name"]))
    return {"name": x["name"], "team": x["team_short"], "points": x["points"], "stat_line": x.get("stat_line", "")}


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def superlatives(v: dict) -> list[str]:
    star = v["star"]
    starters = [s for t in v["teams"].values() for s in t["starters"] if not s["vacant"]]
    lines, used = [], set()
    if starters:
        top = max(starters, key=lambda s: (s["points"], s["name"]))
        lines.append(f"MVL: {top['name']} ({top['team_short']}) {signed(top['points'])}. {top.get('stat_line', '')}")
        used.add(top["name"])
    tt = touchdown_tragedy(v)
    if tt:
        lines.append(f"TOUCHDOWN TRAGEDY: {tt['team']} lost by {unsigned(tt['margin'])}. One {tt['player']} "
                     f"{tt['label']} cost {unsigned(tt['cost'])} (scoring arithmetic only)")
    tg = too_good_to_start(v)
    if tg:
        lines.append(f"TOO GOOD TO START: {tg['name']}, {tg['team']} bench. {tg['half_ppr']:.2f} in half-PPR, "
                     f"{signed(tg['points'])} here")
    fu = failing_upward(v)
    if fu:
        lines.append(f"FAILING UPWARD: {fu['team']} won with {signed(fu['points'])}, the week's "
                     f"{_ordinal(fu['rank'])}-best score of {fu['of']}")
    pf = perfect_failure(v)
    if pf and pf["name"] not in used:
        lines.append(f"THE PERFECT FAILURE: {pf['name']} ({pf['team']}) {signed(pf['points'])}, not one competent "
                     f"play: {pf['stat_line']}")
        used.add(pf["name"])
    for a in v.get("awards", []):
        if a["award"] in ("THE BUTTERFINGER AWARD", "WIDE LEFT") and len(lines) < 6:
            name = a["winner"].split(" (")[0]
            if name not in used:
                who = a["winner"]
                for t in v["teams"].values():
                    who = who.replace(f"({t['name']})", f"({t['short']})")
                lines.append(f"{a['award'].title().replace('The ', '')}: {who}, {a['detail']}")
                used.add(name)
    if star:
        lines = [star_numbers(x) for x in lines]
    return lines[:6]


_NUMBER = re.compile(r"(?<![\w.*])([+-]?\d+\.\d\d)(?![\d*])")


def star_numbers(text: str) -> str:
    """Star every 2-decimal number not already starred (provisional weeks)."""
    return _NUMBER.sub(r"\1*", text)


def correction_block(v: dict) -> dict | None:
    c = v.get("correction")
    if not c or not (c["teams"] or c["players"]):
        return None
    causes = []
    for p in c["players"]:
        changes = ", ".join(f"{k.replace('_', ' ')} {a} -> {b}" for k, (a, b) in p["stat_changes"].items())
        if p["old_total"] != p["new_total"] or changes:
            old = signed(Decimal(p["old_total"])) if p["old_total"] is not None else "n/a"
            new = signed(Decimal(p["new_total"])) if p["new_total"] is not None else "n/a"
            causes.append(f"{p['name']} ({old} -> {new}{'; ' + changes if changes else ''})")
    return {"flips": c["result_flips"], "teams": c["teams"], "causes": causes,
            "previous_status": v.get("previous_status")}


# --- renderers (formatting only) ----------------------------------------------------

def scoreboard(v: dict, max_chars: int = 1000) -> str:
    """One message. Over budget: superlatives go down to two, then the
    'biggest hit' notes go (superlatives come back if that frees room), then
    the remaining superlatives. Results, the pending
    line and standings are never dropped."""
    n = len(v["superlatives"])
    plan = [(k, True) for k in range(n, min(n, 2) - 1, -1)] + [(k, False) for k in range(n, -1, -1)]
    for k, hits in plan:
        text = _scoreboard(v, k, hits)
        if chat_len(text) <= max_chars:
            return text
    raise OverBudget(f"the scoreboard needs {len(text)} characters even with nothing optional left "
                     f"(limit {max_chars}); set short_names in the league config")


class OverBudget(ValueError):
    pass


def _scoreboard(v: dict, n_superlatives: int, hits: bool = True) -> str:
    sb, star = v["status_block"], v["star"]
    label = " | shadow league, not official" if v["label"] == "SHADOW" else ""
    head = f"WORST BALL | Week {v['week']} | {sb['word']}"
    if not v["final"] and sb["settles_et"]:
        head += f" until {sb['settles_et']}"
    lines = [head + label, "Higher Worst Ball score wins. Negative scores are normal."]
    cb = v["correction_block"]
    if cb and cb["flips"]:
        short_of = {t["name"]: t["short"] for t in v["teams"].values()}
        lines.append("CORRECTED (replaces the earlier post). RESULT CHANGED: " + "; ".join(
            f"{short_of.get(t['team'], t['team'])} {t['old_result']} -> {t['new_result']}" for t in cb["flips"]) +
            (f". Cause: {cb['causes'][0]}" if cb["causes"] else ""))
    lines.append("")
    for m in v["matchups"]:
        w, l = m["winner"], m["loser"]
        verb = "tied" if m["tie"] else "beat"
        s = f"{w['short']} {signed(w['points'])}{star} {verb} {l['short']} {signed(l['points'])}{star}"
        if not m["tie"]:
            s += f", by {unsigned(m['margin'])}{star}"
        if m["forfeit"]:
            s += " (forfeit: unfilled slot)"
        elif hits and m["biggest_hit"] and not m["tie"]:
            s += f" | biggest hit: {m['biggest_hit'][1]} {signed(m['biggest_hit'][0])}{star}"
        lines.append(s)
    if not v["final"]:
        ps = sb["pending_starters"]
        pend = f"Pending: {len(ps)} starter(s)" + (f" ({', '.join(f'{n}, {t}' for n, t in ps[:3])})" if ps else "") \
            + f", {len(sb['pending_bench'])} bench"
        if sb["gain_unknown"]:
            tail = ". Results could still change."
        elif sb["flip_risk"]:
            tail = ". Could still flip: " + "; ".join(f"{m['loser']['short']} vs {m['winner']['short']}"
                                                     for m in sb["flip_risk"])
        else:
            tail = (f". No pending stat can close any game's margin (largest possible swing "
                    f"{signed(sb['max_gain'])}).")
        lines.append(pend + tail)
    lines.append("")
    short_of = {t["name"]: t["short"] for t in v["teams"].values()}
    st_parts = [f"{i} {short_of.get(s['team'], s['team'])} {s['wins']}-{s['losses']}" + (f"-{s['ties']}" if s["ties"] else "")
                for i, s in enumerate(v["standings"], 1)]
    lines.append(f"STANDINGS{star}: " + " | ".join(st_parts))
    lines.append("")
    lines.extend(v["superlatives"][:n_superlatives])
    return "\n".join(lines).rstrip() + "\n"


def awards_post(v: dict, max_chars: int = 1000) -> str:
    """The second weekly message: every feature line and award that qualified."""
    sb = v["status_block"]
    lines = [f"WORST BALL AWARDS | Week {v['week']} | {sb['word']}"] + list(v["superlatives"])
    have = {x.split(":")[0] for x in lines}
    for a in v.get("awards", []):
        label = a["award"].title().replace("The ", "")
        if label not in have and a["award"] != "MOST VALUABLE LIABILITY":
            who = a["winner"]
            for t in v["teams"].values():
                who = who.replace(f"({t['name']})", f"({t['short']})")
            line = f"{label}: {who}, {a['detail']}"
            lines.append(star_numbers(line) if v["star"] else line)
    while chat_len("\n".join(lines)) > max_chars and len(lines) > 1:
        lines.pop()
    return "\n".join(lines) + "\n"


def scorecard(v: dict, t: dict) -> str:
    sb = v["status_block"]
    star = "*" if (not v["final"] and t["pending"]) else ""
    pending_names = {n for n, _, _ in t["pending"]}
    opp = v["teams"].get(t["opponent"]) if t["opponent"] is not None else None
    head = f"{t['short'].upper()} {signed(t['points'])}{star} | Wk {v['week']} {sb['word']}"
    if opp:
        res = {"W": "W", "L": "L", "T": "T"}.get(t["result"], "-")
        ostar = "*" if (not v["final"] and opp["pending"]) else ""
        head += (f" | {res} vs {opp['short']} {signed(opp['points'])}{ostar}, "
                 f"by {unsigned(t['points'] - opp['points'])}{star or ostar}")
    lines = [head]
    for s in t["starters"]:
        if s["vacant"]:
            lines.append(f"{s['slot']} EMPTY {signed(s['points'])}: {s.get('why', '')}. "
                         f"Charged as {_charge(s['note'])}")
        else:
            mark = "*" if s["name"] in pending_names else ""
            lines.append(f"{s['slot']} {s['name']} {signed(s['points'])}{mark} | {short_stat(s)}")
    if t["pending"]:
        lines.append("Pending: " + "; ".join(f"{n} {', '.join(m)} ({k})" for n, k, m in t["pending"]))
    c = {k: signed(x) + star for k, x in t["components"].items()}
    lines.append(f"Volume {c['volume']} | Mistakes {c['mistakes']} | Production {c['competence_tax']} | "
                 f"TDs {c['td_tax']} | DST base {c['dst_baseline']} | Empty slots {c['vacancy']} | "
                 f"Final {c['final']}")
    if star:
        lines.append("* still waiting on data for these players; the rest is settled")
    return "\n".join(lines) + "\n"


def _charge(note: str) -> str:
    """The vacancy note, shortened: 'the week's worst NFL RB (Name -31.45) minus 2.00'."""
    m = re.search(r"at ([A-Z/]+) this week \((.+?) \(([A-Z]+)\) ([-+]?[0-9.]+)", note or "")
    tail = re.search(r"minus ([0-9.]+)", note or "")
    if not m:
        return note
    return f"the week's worst NFL {m.group(1)} ({m.group(2)} {m.group(4)}) minus {tail.group(1) if tail else '2.00'}"
