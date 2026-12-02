"""Worst Ball scoring laboratory: try coefficients against real history. Local, no network.

Usage:
    # baseline vs experiment for one player-week (name is a substring of the NFL player name)
    .venv/Scripts/python.exe scripts/scoring_lab_worstball.py --season 2026 --week 11 --player "Lawrence" --set rush_td=-9
    # rankings, positional distributions and replacement level for a season
    .venv/Scripts/python.exe scripts/scoring_lab_worstball.py --season 2025 --set rush_attempt=1.00 --top 12
    # shadow-league team results under the experiment (nothing is stored)
    .venv/Scripts/python.exe scripts/scoring_lab_worstball.py --season 2026 --week 11 --teams --set dst_points_allowed=0.30
    # export the experiment as a candidate ruleset, and/or write a self-contained HTML report
    .venv/Scripts/python.exe scripts/scoring_lab_worstball.py --season 2025 --set rush_attempt=1.00 --export lab_try --html lab.html

Every number comes from the same Python engine the weekly competition uses
(scoring.score_line); the HTML is a static rendering of those numbers, with
no scoring formula of its own. The official ruleset file is never modified:
--set builds a new EXPERIMENTAL ruleset in memory, --export writes it to
config/worstball/candidates/<name>.json and refuses to overwrite anything.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats import normalize as nz
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import pipeline as pl
from leaguepage.worstball import rules, scoring

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def experimental(base: rules.Ruleset, sets: list[str]) -> rules.Ruleset:
    changes = {}
    for s in sets:
        rid, _, val = s.partition("=")
        changes[rid.strip()] = val.strip()
    return rules.with_coefficients(base, changes, ruleset_id="lab", version="experiment",
                                   name="Lab experiment") if changes else base


def player_compare(sd, week, needle, base, exp, profile) -> list[str]:
    out = []
    for line in nz.week_player_lines(sd, week):
        if needle.casefold() not in line.name.casefold():
            continue
        a, b = scoring.score_line(line, base, profile), scoring.score_line(line, exp, profile)
        out.append(f"{line.name} ({line.team} vs {line.opponent}) week {week}: baseline {scoring.fmt(a.total)} | "
                   f"experiment {scoring.fmt(b.total)}")
        for ca, cb_ in zip(a.contributions, b.contributions):
            if ca.quantity:
                mark = "  *" if ca.coefficient != cb_.coefficient else ""
                out.append(f"    {ca.label}: {ca.quantity} x {ca.coefficient} = {ca.points:+}  ->  "
                           f"{cb_.quantity} x {cb_.coefficient} = {cb_.points:+}{mark}")
    return out or [f"no player matching {needle!r} in week {week}"]


def season_tables(season, base, exp, top) -> dict:
    recs = cb.load_population([season], base)
    cb_, ce = cb.coefs(base), cb.coefs(exp)
    sb = lambda r: cb.fast_score(r, cb_)   # noqa: E731
    se = lambda r: cb.fast_score(r, ce)    # noqa: E731
    pools = cb.pools(recs)
    bal_b, bal_e = cb.positional_balance(pools, sb), cb.positional_balance(pools, se)
    totals_b, totals_e, names = {}, {}, {}
    for r in recs:
        if r.played:
            k = (r.pid, r.pos)
            totals_b[k] = totals_b.get(k, 0) + sb(r)
            totals_e[k] = totals_e.get(k, 0) + se(r)
            names[k] = r.name
    ranks = {}
    for pos in cb.POSITIONS:
        keys = [k for k in totals_b if k[1] == pos]
        rb = sorted(keys, key=lambda k: -totals_b[k])
        re_ = sorted(keys, key=lambda k: -totals_e[k])
        ranks[pos] = [{"name": names[k], "baseline": round(totals_b[k], 2), "experiment": round(totals_e[k], 2),
                       "baseline_rank": rb.index(k) + 1, "experiment_rank": i + 1} for i, k in enumerate(re_[:top])]
    return {"balance_baseline": bal_b, "balance_experiment": bal_e, "rankings": ranks}


def team_compare(season, week, base, exp) -> list[str]:
    cfg = pl.load_config("shadow_surfeit_2026")
    if cfg["season"] != season:
        return ["the shadow league only covers 2026"]
    sd = nz.load_season(season)
    a = pl.run_week(cfg, week, season_data=sd, persist=False, ruleset=base)
    b = pl.run_week(cfg, week, season_data=sd, persist=False, ruleset=exp)
    out = [f"Shadow week {week}: team totals baseline -> experiment (nothing stored)"]
    for rid in sorted(a.result.teams):
        ta, tb = a.result.teams[rid], b.result.teams[rid]
        out.append(f"  {a.names[rid]}: {scoring.fmt(ta.total)} ({a.result.results[rid]['result']}) -> "
                   f"{scoring.fmt(tb.total)} ({b.result.results[rid]['result']})")
    return out


def render_html(title, sections: dict) -> str:
    parts = [f"<!doctype html><meta charset='utf-8'><title>{html.escape(title)}</title>",
             "<style>body{font:14px system-ui;margin:2em;max-width:1100px}table{border-collapse:collapse;"
             "margin:1em 0}td,th{border:1px solid #ccc;padding:3px 8px;text-align:right}th{background:#f3f3f3}"
             "td:first-child,th:first-child{text-align:left}pre{background:#f7f7f7;padding:1em}</style>",
             f"<h1>{html.escape(title)}</h1>",
             "<p>Every number was computed by the Python Worst Ball engine; this page has no scoring logic.</p>"]
    for head, body in sections.items():
        parts.append(f"<h2>{html.escape(head)}</h2>")
        if isinstance(body, list) and body and isinstance(body[0], dict):
            cols = list(body[0])
            parts.append("<table><tr>" + "".join(f"<th>{html.escape(c)}</th>" for c in cols) + "</tr>")
            for row in body:
                parts.append("<tr>" + "".join(f"<td>{html.escape(str(row[c]))}</td>" for c in cols) + "</tr>")
            parts.append("</table>")
        else:
            parts.append("<pre>" + html.escape(body if isinstance(body, str) else "\n".join(body)) + "</pre>")
    return "\n".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ruleset", default="balanced_v0.2")
    ap.add_argument("--profile", default="CHARTED")
    ap.add_argument("--set", action="append", default=[], metavar="RULE=COEF")
    ap.add_argument("--season", type=int, required=True)
    ap.add_argument("--week", type=int)
    ap.add_argument("--player")
    ap.add_argument("--teams", action="store_true")
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--export")
    ap.add_argument("--html")
    a = ap.parse_args()
    try:
        base = rules.load_ruleset(a.ruleset)
        exp = experimental(base, a.set)
    except (rules.RulesetError, FileNotFoundError) as e:
        print(f"bad ruleset: {e}")
        return 2
    sections: dict = {"Experiment": [f"{c.id}: {base.coefficient(c.id)} -> {c.coefficient}"
                                     for c in exp.rules if c.coefficient != base.coefficient(c.id)] or
                      ["no changes (baseline only)"]}
    if a.player and a.week:
        sd = nz.load_season(a.season, charted=a.profile != "CORE")
        sections["Player"] = player_compare(sd, a.week, a.player, base, exp, a.profile)
    if a.teams and a.week:
        sections["Shadow teams"] = team_compare(a.season, a.week, base, exp)
    if not a.player and not a.teams:
        t = season_tables(a.season, base, exp, a.top)
        bal = []
        for pos in cb.POSITIONS:
            b, e = t["balance_baseline"][pos], t["balance_experiment"][pos]
            bal.append({"pos": pos, "top12 base": f"{b['top12_mean']:.2f}", "top12 exp": f"{e['top12_mean']:.2f}",
                        "repl base": f"{b['replacement_mean']:.2f}", "repl exp": f"{e['replacement_mean']:.2f}",
                        "VOR share base": f"{100 * b['vor_share']:.0f}%", "VOR share exp": f"{100 * e['vor_share']:.0f}%",
                        "neg starters base": f"{100 * b['negative_share_starters']:.0f}%",
                        "neg starters exp": f"{100 * e['negative_share_starters']:.0f}%"})
        sections["Positional distribution and replacement level (HINDSIGHT starters)"] = bal
        for pos, rows in t["rankings"].items():
            sections[f"{pos} season ranking (experiment order)"] = rows
    for head, body in sections.items():
        print(f"== {head}")
        if isinstance(body, list) and body and isinstance(body[0], dict):
            for row in body:
                print("  " + " | ".join(f"{k}={v}" for k, v in row.items()))
        else:
            print("\n".join(body if isinstance(body, list) else [body]))
    if a.export:
        if exp is base:
            print("nothing to export: no --set changes")
            return 2
        dest = rules.RULES_DIR / "candidates" / f"{a.export}.json"
        if dest.exists() or dest.resolve() == (rules.RULES_DIR / "balanced_v0.2.json").resolve():
            print(f"refusing to overwrite {dest}")
            return 2
        data = rules.to_dict(rules.with_coefficients(base, {r.id: str(r.coefficient) for r in exp.rules},
                                                     ruleset_id=a.export, version="0.0.1-lab",
                                                     name=f"Lab candidate {a.export}"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        print(f"exported {dest}")
    if a.html:
        try:
            from leaguepage.worstball.reports import safe_output_path
            safe_output_path(Path(a.html))
        except ValueError as e:
            print(e)
            return 2
        Path(a.html).write_text(render_html(f"Worst Ball scoring lab, {a.season}", sections), encoding="utf-8")
        print(f"wrote {a.html}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
