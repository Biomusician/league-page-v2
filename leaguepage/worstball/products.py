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
    """At most ~40 characters of the raw line, from the same normalized values."""
    return s.get("stat_line", "")[:48]


def _et(stamp: str) -> str:
    t = datetime.fromisoformat(stamp).astimezone(EASTERN)
    hour = t.strftime("%I").lstrip("0")
    return f"{t.strftime('%a %b')} {t.day}, {hour}:{t.strftime('%M %p')} ET"


def _settles_et(view: dict) -> str | None:
    for r in view.get("status_reasons", []):
        if r.startswith("settles "):
            try:
                return _et(r.split(" ")[1])
            except ValueError:
                return None
    return None


def default_short(name: str) -> str:
    """'Swifty Mahomey (Pappie)' -> 'Swifty Mahomey'. Config short_names win."""
    head = name.split(" (")[0].strip()
    return head or name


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
        could_flip = (not v["final"]) and bool(w["pending"] or l["pending"])
        matchups.append({"winner": w, "loser": l, "tie": tie, "forfeit": l["forfeit"], "margin": margin,
                         "biggest_hit": hit, "could_flip": could_flip})
    v["matchups"] = matchups
    pend_starters = [(n, t["short"]) for t in teams.values() for n, kind, _ in t["pending"] if kind == "starter"]
    pend_bench = [n for t in teams.values() for n, kind, _ in t["pending"] if kind == "bench"]
    v["status_block"] = {
        "word": "FINAL" if v["final"] else ("COMPLETE, SETTLING" if v["status"] == "DATA_COMPLETE"
                                            else v["status"].replace("_", " ")),
        "settles_et": _settles_et(v), "pending_starters": pend_starters, "pending_bench": pend_bench,
        "flip_risk": [m for m in matchups if m["could_flip"]],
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


def superlatives(v: dict) -> list[str]:
    star = v["star"]
    starters = [s for t in v["teams"].values() for s in t["starters"] if not s["vacant"]]
    lines, used = [], set()
    if starters:
        top = max(starters, key=lambda s: (s["points"], s["name"]))
        lines.append(f"Top starter: {top['name']} ({top['team_short']}) {signed(top['points'])}{star}")
        used.add(top["name"])
    ct = v["competence_tax"]
    if ct["reversals"]:
        r = ct["reversals"][0]
        how = "with the lineup as played" if r["fixed_lineup_reverses"] else "after re-optimizing the lineup"
        lines.append(f"TD tax decided it: without {r['player']}'s {signed(r['td_tax'])} in TD penalties, "
                     f"{r['team']} would have beaten {r['opponent']} {how} (a scoring counterfactual)")
    if starters:
        mirror = [s for s in starters if s.get("half_ppr") is not None]
        if mirror:
            worst = min(mirror, key=lambda s: (s["points"] - s["half_ppr"], s["name"]))
            if worst["name"] not in used:
                lines.append(f"Costliest starter: {worst['name']} ({worst['team_short']}) {signed(worst['points'])}"
                             f"{star} ({worst['half_ppr']:.2f} in half-PPR)")
                used.add(worst["name"])
    if not ct["reversals"] and ct["biggest_player_td_tax"]:
        b = ct["biggest_player_td_tax"]
        lines.append(f"Biggest TD tax: {b['name']} ({b['team']}) {signed(b['td_tax'])}{star}")
    for a in v.get("awards", []):
        if a["award"] in ("THE BUTTERFINGER AWARD", "WIDE LEFT", "THE FUMBLE DIVIDEND") and len(lines) < 5:
            name = a["winner"].split(" (")[0]
            if name not in used:
                who = a["winner"]
                for t in v["teams"].values():
                    who = who.replace(f"({t['name']})", f"({t['short']})")
                lines.append(f"{a['award'].title().replace('The ', '')}: {who}, {a['detail']}")
                used.add(name)
    vac = [(t, x) for t in v["teams"].values() for x in t["vacancies"]]
    if vac and len(lines) < 5:
        t, x = min(vac, key=lambda tx: (tx[1]["points"], tx[0]["name"]))
        lines.append(f"Vacancy: {t['short']} {x['slot']} empty, {signed(x['points'])}")
    if star:
        lines = [star_numbers(x) for x in lines]
    return lines[:5]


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
        if len(text) <= max_chars:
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
        lines.append(pend + (". Results could still change." if ps else ". Results can't change; scores can."))
    lines.append("")
    short_of = {t["name"]: t["short"] for t in v["teams"].values()}
    st_parts = [f"{i} {short_of.get(s['team'], s['team'])} {s['wins']}-{s['losses']}" + (f"-{s['ties']}" if s["ties"] else "")
                for i, s in enumerate(v["standings"], 1)]
    lines.append(f"STANDINGS{star}: " + " | ".join(st_parts))
    lines.append("")
    lines.extend(v["superlatives"][:n_superlatives])
    return "\n".join(lines).rstrip() + "\n"


def scorecard(v: dict, t: dict) -> str:
    star = v["star"]
    sb = v["status_block"]
    opp = v["teams"].get(t["opponent"]) if t["opponent"] is not None else None
    head = f"{t['short'].upper()} {signed(t['points'])}{star} | Wk {v['week']} {sb['word']}"
    if opp:
        res = {"W": "W", "L": "L", "T": "T"}.get(t["result"], "-")
        head += (f" | {res} vs {opp['short']} {signed(opp['points'])}{star}, "
                 f"by {unsigned(t['points'] - opp['points'])}{star}")
    lines = [head]
    for s in t["starters"]:
        if s["vacant"]:
            lines.append(f"{s['slot']} VACANT {signed(s['points'])}{star} | {s['note']}")
        else:
            lines.append(f"{s['slot']} {s['name']} {signed(s['points'])}{star} | {short_stat(s)}")
    if t["pending"]:
        lines.append("Pending: " + "; ".join(f"{n} {', '.join(m)} ({k})" for n, k, m in t["pending"]))
    c = {k: signed(x) + star for k, x in t["components"].items()}
    lines.append(f"Volume {c['volume']} | Mistakes {c['mistakes']} | Competence tax {c['competence_tax']} | "
                 f"TD tax {c['td_tax']} | DST baseline {c['dst_baseline']} | Vacancy {c['vacancy']} | "
                 f"Final {c['final']}")
    return "\n".join(lines) + "\n"
