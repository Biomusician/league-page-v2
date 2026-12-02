"""A private, local, static Worst Ball dashboard. No network, no server, no web framework.

Usage:
    .venv/Scripts/python.exe scripts/dashboard_worstball.py --league shadow_surfeit_2026

Writes data/worstball/dashboard/<competition>/index.html (gitignored) and
opens nowhere: open the file in a browser yourself. Every number is computed
by the Python engine before the page is written; the page's only script
copies a report to the clipboard. Sections: Weekly Scoreboard, Team
Scorecards, Standings, Player Leaderboard, Hall of Shame, Scoring Lab (the
latest ruleset comparison, if one has been run), Report Center.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats.sources import WB_DATA_DIR
from leaguepage.worstball import competition as comp
from leaguepage.worstball import db
from leaguepage.worstball import pipeline as pl
from leaguepage.worstball import products as pr
from leaguepage.worstball import reports as rp

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CSS = """body{font:14px/1.45 system-ui,sans-serif;margin:0;background:#f6f6f4;color:#1d1d1b}
header{background:#1d1d1b;color:#f6f6f4;padding:14px 24px}header small{opacity:.7}
nav a{color:#f6f6f4;margin-right:14px}main{padding:8px 24px 40px;max-width:1100px}
section{background:#fff;border:1px solid #ddd;border-radius:6px;padding:12px 16px;margin:14px 0}
h2{margin:4px 0 10px;font-size:17px}table{border-collapse:collapse;width:100%}
td,th{padding:4px 8px;border-bottom:1px solid #eee;text-align:left;vertical-align:top}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}pre{white-space:pre-wrap;margin:0;font-size:13px}
.neg{color:#9b1c1c}.pos{color:#1c5f2b}.tag{font-size:12px;background:#eee;border-radius:3px;padding:1px 5px}
textarea{width:100%;height:160px;font:12px monospace}button{margin:4px 0 12px}"""
COPY_JS = ("function cp(id){const t=document.getElementById(id);t.select();"
           "navigator.clipboard.writeText(t.value);}")


def e(x) -> str:
    return html.escape(str(x))


STAR = ""   # "*" on a provisional week: every number on the page is starred


def num(x: Decimal | float | None) -> str:
    if x is None:
        return "n/a"
    s = rp.signed(Decimal(str(round(float(x), 2)) if isinstance(x, float) else str(x))) + STAR
    cls = "neg" if s.startswith("-") else ("pos" if s.startswith("+") else "")
    return f'<span class="{cls}">{e(s)}</span>'


def table(head, rows, numeric=()) -> str:
    th = "".join(f'<th class="{"n" if i in numeric else ""}">{e(h)}</th>' for i, h in enumerate(head))
    body = "".join("<tr>" + "".join(f'<td class="{"n" if i in numeric else ""}">{c}</td>' for i, c in enumerate(r))
                   + "</tr>" for r in rows)
    return f"<table><tr>{th}</tr>{body}</table>"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--league", required=True)
    ap.add_argument("--week", type=int, help="default: the latest scored week")
    a = ap.parse_args()
    cfg = pl.load_config(a.league)
    cid = cfg["competition_id"]
    con = db.connect()
    weeks = sorted(comp.week_statuses(con, cid))
    if not weeks:
        print(f"{cid}: nothing scored")
        return 1
    week = a.week or weeks[-1]
    v = pr.enrich(rp.week_view(con, cfg, week), cfg)
    global STAR
    STAR = v["star"]
    try:
        board = pr.scoreboard(v, cfg.get("report", {}).get("max_message_chars", 1000))
    except pr.OverBudget as exc:
        board = f"!! NOT READY TO POST: {exc}\n\n" + pr._scoreboard(v, 0, False)
    cards = {t["roster_id"]: pr.scorecard(v, t) for t in v["teams"].values()}
    star = v["star"]
    S = []
    S.append(("scoreboard", f"Weekly Scoreboard: week {week} ({e(v['status_block']['word'])})",
              table(["Winner", "", "Loser", "", "Margin", "Biggest hit on the loser"],
                    [[e(m["winner"]["short"]), num(m["winner"]["points"]), e(m["loser"]["short"]),
                      num(m["loser"]["points"]), e(pr.unsigned(m["margin"])) + star,
                      (e(m["biggest_hit"][1]) + " " + num(m["biggest_hit"][0])) if m["biggest_hit"] else ""]
                     for m in v["matchups"]], numeric=(1, 3, 4))
              + "<p>Higher Worst Ball score wins. Negative scores are normal.</p>"))
    comp_rows = []
    for t in sorted(v["teams"].values(), key=lambda t: t["rank_this_week"]):
        c = t["components"]
        comp_rows.append([e(t["rank_this_week"]), e(t["short"])] + [num(c[k]) for k in
                         ("volume", "mistakes", "competence_tax", "td_tax", "dst_baseline", "vacancy", "final")])
    S.append(("cards", "Team Scorecards (components reconcile to the final score)",
              table(["#", "Team", "Volume", "Mistakes", "Production", "TDs", "DST base", "Empty slots",
                     "Final"], comp_rows, numeric=(2, 3, 4, 5, 6, 7, 8))
              + "".join(f"<details><summary>{e(v['teams'][rid]['short'])}</summary><pre>{e(c)}</pre></details>"
                        for rid, c in cards.items())))
    awards = [f"<li>{e(x)}</li>" for x in v["superlatives"]]
    said = " ".join(v["superlatives"]).upper()
    for a in v["awards"]:
        if a["award"].upper() in said:          # already a superlative line: do not list it twice
            continue
        awards.append(f"<li><b>{e(a['award'].title())}</b>: {e(a['winner'])}, {e(a['detail'])}</li>")
    S.append(("funny", "What was funny this week" + (" (provisional: numbers may still move)" if star else ""),
              f"<ul>{''.join(awards)}</ul>"))
    S.append(("standings", f"Standings{star}",
              table(["#", "Team", "W-L-T", "PF", "All-play", "Streak"],
                    [[i, e(s["team"]), f"{s['wins']}-{s['losses']}-{s['ties']}", num(s["pf"]), e(s["all_play"]),
                      e(s["streak"])] for i, s in enumerate(v["standings"], 1)], numeric=(3,))))
    season = con.execute(
        "SELECT p.name, t.team_name, p.positions, COUNT(*) n, SUM(CAST(l.points AS REAL)) tot FROM week_current c "
        "JOIN lineups l ON l.run_id=c.run_id JOIN player_scores p ON p.run_id=l.run_id AND p.roster_id=l.roster_id "
        "AND p.sleeper_id=l.sleeper_id JOIN team_results t ON t.run_id=c.run_id AND t.roster_id=l.roster_id "
        "WHERE c.competition_id=? GROUP BY p.sleeper_id, t.roster_id ORDER BY tot DESC", (cid,)).fetchall()
    # season totals are not provisional numbers: never starred
    STAR, week_star = "", STAR
    blocks = []
    for pos in ("QB", "RB", "WR", "TE", "K", "DEF"):
        rows = [[e(r["name"]), e(r["team_name"].split(" (")[0]), r["n"], num(r["tot"]), num(r["tot"] / r["n"])]
                for r in season if (r["positions"] or "").split(",")[0] == pos][:5]
        if rows:
            blocks.append(f"<h3>{pos}</h3>" + table(["Player", "Team", "Starts", "Total", "Per start"], rows,
                                                    numeric=(2, 3, 4)))
    S.append(("leaders", "Who is valuable: top starters by position (season)", "".join(blocks)))
    S.append(("shame", "Hall of Shame (single starter-weeks this season)",
              table(["Week", "Player", "Team", "Score"],
                    [[h["week"], e(h["name"]), e(h["team_name"]), num(h["total"])] for h in v["hall_of_shame"]],
                    numeric=(3,))))
    STAR = week_star
    lab = sorted((WB_DATA_DIR / "backtests").glob("ruleset-compare-*/results.json"))
    if lab:
        res = json.loads(lab[-1].read_text(encoding="utf-8"))
        rows = []
        for name, r in res.items():
            cells = [e(name), f"{24 - len(r['acceptance_failures'])}/24"]
            for p in ("2022-24", "2025", "2026"):
                x = r["periods"][p]
                cells.append(f"{x['bands']['passed']}/7 &middot; {x['bands']['revised']['passed']}/3 &middot; "
                             f"{len(x['volume_criteria']['passed'])}/8")
            rows.append(cells)
        S.append(("lab", f"COMMISSIONER ONLY, research: Scoring Lab {e(lab[-1].parent.name)} "
                         f"(original bands / revised / volume criteria)",
                  table(["Ruleset", "Acceptance", "2022-24", "2025", "2026"], rows)
                  + "<p>2025 and 2026 are not clean holdouts; V1-V8 are proposed, not pre-registered. "
                    "Nothing here adopts a ruleset.</p>"))
    texts = {"scoreboard-text": board, "cards-text": "\n\n".join(cards.values())}
    # rendered from this view, never read back from files that may hold an older run
    texts["audit-text"] = "\n".join(rp.render_team(v, t) for t in v["teams"].values())
    rc = "".join(f'<h3>{e(k.replace("-text", "").title())}</h3><textarea id="{k}" readonly>{e(t)}</textarea>'
                 f'<button onclick="cp(\'{k}\')">Copy</button>' for k, t in texts.items())
    S.append(("reports", "COMMISSIONER ONLY: Report Center (copy, then paste where you choose; nothing is posted)",
              rc))
    # participant sections first, then the Commissioner's
    S.sort(key=lambda x: x[1].startswith("COMMISSIONER"))
    label = "SHADOW: not an official result" if v["label"] == "SHADOW" else v["label"]
    page = (f"<!doctype html><html><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width, initial-scale=1'><title>Worst Ball: {e(cid)} week {week}</title>"
            f"<style>{CSS}</style></head><body><header><b>WORST BALL</b> &middot; {e(v['name'])} &middot; "
            f"week {week} &middot; {e(v['ruleset'])} / {e(v['profile'])} <small>({e(label)})</small><nav>"
            + "".join(f'<a href="#{k}">{e(t.split(" (")[0].split(":")[0])}</a>' for k, t, _ in S)
            + "</nav></header><main>"
            + "".join(f'<section id="{k}"><h2>{t}</h2>{body}</section>' for k, t, body in S)
            + f"</main><script>{COPY_JS}</script></body></html>")
    out = WB_DATA_DIR / "dashboard" / cid / "index.html"
    rp.safe_output_path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
