"""The Liability Draft Board: a private, static Worst Ball player board. No network.

Usage:
    .venv/Scripts/python.exe scripts/draft_board_worstball.py --season 2026 --through-week 12 --ruleset candidates/balanced_v0.4_candidate

Writes data/worstball/dashboard/draft-board-<season>.html (gitignored); open
it in a browser yourself. Private research: forecasts are experimental, not
league facts (the ROADMAP rejects published projections, #31).

For every player with an eligible appearance through --through-week:
OBSERVED Worst Ball production (games, points per appearance, total), the
retrospective VALUE over replacement with its rank and within-position tier,
opportunity profile, mistake points, competence tax, and a one-line reason
built from those numbers; then, in a visually separate column group, the
EXPERIMENTAL wb-forecast-0.1 for the next week (expected points if he plays,
80% interval, availability). Definitions live in leaguepage/worstball/valuation.py.
The page's only script sorts columns and filters by position.
"""
from __future__ import annotations

import argparse
import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats import normalize as nz
from leaguepage.nfl_stats import sources as src
from leaguepage.nfl_stats.sources import WB_DATA_DIR
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import eligibility as el
from leaguepage.worstball import reports as rp
from leaguepage.worstball import rules
from leaguepage.worstball import valuation as vl
from leaguepage.worstball.forecast import ForecastError

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CSS = """body{font:13px/1.4 system-ui,sans-serif;margin:0;background:#f6f6f4;color:#1d1d1b}
header{background:#1d1d1b;color:#f6f6f4;padding:14px 24px}header small{opacity:.75}
main{padding:8px 24px 40px}section{background:#fff;border:1px solid #ddd;border-radius:6px;padding:10px 14px;
margin:12px 0;overflow-x:auto}h2{margin:4px 0 8px;font-size:16px}table{border-collapse:collapse}
td,th{padding:3px 6px;border-bottom:1px solid #eee;text-align:left;vertical-align:top;white-space:nowrap}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}td.why{white-space:normal;min-width:320px}
th[data-k]{cursor:pointer}th[data-k]:hover{text-decoration:underline}
.neg{color:#9b1c1c}.pos{color:#1c5f2b}.warn{background:#fff4d6;border:1px solid #e6c36a;padding:8px 12px;border-radius:6px}
th.g-obs,td.obs{background:#f3f7f3}th.g-val,td.val{background:#f4f3fa}
th.g-fc,td.fc{background:#eef3fb;font-style:italic;color:#2b4a7a}th.g-fc{border-top:3px dashed #2b4a7a}
td.fc.sep,th.fc.sep{border-left:3px dashed #2b4a7a}.filters button{margin:0 4px 8px 0}
.filters button.on{background:#1d1d1b;color:#fff}"""

JS = """function srt(th){var t=th.closest('table'),b=t.tBodies[0],i=th.cellIndex,d=th.dataset.d==='1'?-1:1;
th.dataset.d=d===1?'1':'0';var r=Array.prototype.slice.call(b.rows);r.sort(function(x,y){
var a=x.cells[i].dataset.v,c=y.cells[i].dataset.v;var na=parseFloat(a),nc=parseFloat(c);
if(!isNaN(na)&&!isNaN(nc))return (na-nc)*d;if(isNaN(na)&&!isNaN(nc))return 1;if(!isNaN(na)&&isNaN(nc))return -1;
return String(a).localeCompare(String(c))*d;});r.forEach(function(x){b.appendChild(x);});}
function flt(p,btn){document.querySelectorAll('#board tbody tr').forEach(function(r){
r.style.display=(p==='ALL'||r.dataset.pos===p)?'':'none';});
document.querySelectorAll('.filters button').forEach(function(b){b.className=b===btn?'on':'';});}"""


def e(x) -> str:
    return html.escape(str(x))


def f2(x, signed=True) -> str:
    if x is None:
        return "n/a"
    s = f"{x:+.2f}" if signed else f"{x:.2f}"
    cls = "neg" if s.startswith("-") else ("pos" if s.startswith("+") and signed else "")
    return f'<span class="{cls}">{e(s)}</span>'


def why(r: dict, cats: dict) -> str:
    """One line, every clause a number on the row."""
    parts = []
    if r["reliability"] < 0.5:
        parts.append(f"{r['apps']} appearance{'s' if r['apps'] != 1 else ''} at {r['ppa']:+.2f}/app "
                     f"shrinks to {r['shrunk']:+.2f} "
                     f"(reliability {r['reliability']:.2f})")
    else:
        parts.append(f"{r['ppa']:+.2f}/app over {r['apps']} appearances, shrunk to {r['shrunk']:+.2f}")
    parts.append(f"{r['shrunk'] - r['replacement']:+.2f} vs {r['pos']} replacement ({r['replacement']:+.2f})")
    if r["scheduled"] > r["apps"]:
        parts.append(f"no eligible appearance in {r['scheduled'] - r['apps']} of {r['scheduled']} team games "
                     f"(weeks before he joined a roster included)")
    mist = cats.get("mistake_bonus", 0.0)
    tax = cats.get("competence_penalty", 0.0) + cats.get("touchdown_penalty", 0.0)
    if r["pos"] != "DEF" and abs(mist) >= 0.05:
        parts.append(f"mistakes {mist:+.2f}/app")
    if abs(tax) >= 0.05:
        parts.append(f"competence tax {tax:+.2f}/app")
    return "; ".join(parts)


def seasons_available(season: int) -> list[int]:
    return [s for s in range(season - vl.HISTORY_SEASONS, season + 1)
            if src.local_path(src.SOURCES["stats_player"], s, src.CACHE_DIR).exists()]


def build_board(recs, rs, season: int, through: int, *, status: dict | None, playing: set,
                fit_k: bool = False) -> dict:
    """Pure: Recs (this season and up to four earlier ones), the ruleset, the
    next week's teams with a game and the weekly-roster statuses -> the page
    and the rows behind it. Nothing after `through` in `season` is read."""
    coefs = cb.coefs(rs)
    cat_of = {r.id: r.category for r in rs.rules}
    recs = [r for r in recs if r.season < season or r.week <= through]     # the board is "through week N"
    seasons = sorted({r.season for r in recs})
    prior_seasons = [s for s in seasons if season - 4 <= s <= season - 2] or [season]
    prior = vl.default_prior(recs, coefs, prior_seasons)
    if fit_k:
        prior.update(vl.fit_prior(recs, coefs, prior_seasons))
    val = vl.season_value(recs, coefs, season, through, prior)
    rows = val["rows"]
    vl.assign_tiers(rows)

    # forecast for the next week (experimental)
    target = through + 1
    trailing = [s for s in seasons if season - 3 <= s < season]
    repl_trailing = None
    if trailing:
        levels = [vl.season_value(recs, coefs, s, 99, prior)["replacement"] for s in trailing]
        repl_trailing = {p: sum(x[p] for x in levels) / len(levels) for p in vl.POSITIONS}
    fc_note = ""
    fc_by: dict = {}
    if not playing:
        fc_note = f"No week {target} games in the cached schedule: no forecast."
    else:
        try:
            for f in vl.forecast_week_v01(recs, coefs, season, target, status=status, teams_playing=playing,
                                          k={p: prior[p]["k"] for p in vl.POSITIONS}, replacement=repl_trailing):
                fc_by[(f["gsis_id"], f["position"])] = f
                fc_by.setdefault((f["gsis_id"], None), f)
        except ForecastError as exc:
            fc_note = f"No forecast: {exc}"

    body = []
    for r in rows:
        cats = vl.category_per_appearance(r["_apps"], coefs, cat_of)
        opp = vl.opportunity_profile(r["_apps"], r["pos"])
        f = fc_by.get((r["pid"], r["pos"])) or fc_by.get((r["pid"], None))
        mist = cats.get("mistake_bonus", 0.0)
        tax = cats.get("competence_penalty", 0.0) + cats.get("touchdown_penalty", 0.0)
        cells = [
            ("pl", r["rank"], e(r["rank"]), "n"),
            ("pl", r["name"], e(r["name"]), ""),
            ("pl", r["pos"], e(r["pos"]), ""),
            ("pl", r["team"], e(r["team"]), ""),
            ("obs", r["apps"], e(f"{r['apps']}/{r['scheduled']}"), "n"),
            ("obs", round(r["ppa"], 4), f2(r["ppa"]), "n"),
            ("obs", round(r["total"], 4), f2(r["total"]), "n"),
            ("obs", opp[0][1] if opp else "", e(", ".join(f"{v:.1f} {k}" for k, v in opp)), ""),
            ("obs", round(mist, 4), f2(mist), "n"),
            ("obs", round(tax, 4), f2(tax), "n"),
            ("val", round(r["shrunk"], 4), f2(r["shrunk"]), "n"),
            ("val", round(r["reliability"], 4), e(f"{r['reliability']:.2f}"), "n"),
            ("val", round(r["value"], 4), f2(r["value"]), "n"),
            ("val", r["pos_rank"], e(f"{r['pos']}{r['pos_rank']}"), "n"),
            ("val", 99 if r["tier"] == "below" else r["tier"], e(r["tier"]), "n"),
            ("val", "", e(why(r, cats)), "why"),
        ]
        if f:
            cells += [("fc sep", f["expected_if_plays"], f2(f["expected_if_plays"]), "n"),
                      ("fc", f["low80"], e(f"{f['low80']:+.1f} to {f['high80']:+.1f}"), "n"),
                      ("fc", f["p_available"], e(f"{100 * f['p_available']:.0f}%"), "n"),
                      ("fc", f["expected_per_week"], f2(f["expected_per_week"]), "n")]
        else:
            label = f"bye in week {target}" if playing and r["team"] not in playing else "not forecast"
            cells += [("fc sep", "", e(label), "")] + [("fc", "", "", "")] * 3
        body.append(f'<tr data-pos="{e(r["pos"])}">' + "".join(
            f'<td class="{cls} {extra}" data-v="{e(v)}">{shown}</td>' for cls, v, shown, extra in cells) + "</tr>")

    groups = [("", 4, "Player"), ("g-obs", 6, f"Observed: {season} weeks 1-{through}"),
              ("g-val", 6, "VALUE over replacement (retrospective)"),
              ("g-fc fc sep", 4, f"Forecast (experimental): week {target}, wb-forecast-0.1")]
    heads = [("#", ""), ("Player", ""), ("Pos", ""), ("NFL team", ""),
             ("Games / sched", "obs"), ("Pts / app", "obs"), ("Total", "obs"), ("Opportunity / app", "obs"),
             ("Mistakes / app", "obs"), ("Competence tax / app", "obs"),
             ("Shrunk PPA", "val"), ("Reliability", "val"), ("VALUE / sched wk", "val"), ("Pos rank", "val"),
             ("Tier", "val"), ("Why he ranks here", "val"),
             ("Exp. pts if plays", "fc sep"), ("80% interval", "fc"), ("Availability", "fc"),
             ("Exp. pts / week", "fc")]
    thead = ("<thead><tr>" + "".join(f'<th class="{c}" colspan="{n}">{e(t)}</th>' for c, n, t in groups)
             + "</tr><tr>" + "".join(f'<th class="{c} {"g-fc" if "fc" in c else ""}" data-k="1" '
                                     f'onclick="srt(this)">{e(t)}</th>' for t, c in heads) + "</tr></thead>")
    filters = "".join(f'<button onclick="flt(\'{p}\',this)"{" class=on" if p == "ALL" else ""}>{e(p)}</button>'
                      for p in ("ALL",) + vl.POSITIONS)
    top5 = "".join(
        f"<li><b>{e(p)}</b>: " + "; ".join(f"{e(r['name'])} ({r['value']:+.2f})"
                                          for r in sorted((x for x in rows if x["pos"] == p),
                                                          key=lambda x: -x["value"])[:5]) + "</li>"
        for p in vl.POSITIONS)
    prior_line = ", ".join(f"{p} k={prior[p]['k']:.1f} mu={prior[p]['mu']:+.2f}" for p in vl.POSITIONS)
    repl_line = ", ".join(f"{p} {val['replacement'][p]:+.2f}" for p in vl.POSITIONS)
    notes = (
        "<ul>"
        f"<li><b>Observed</b> columns are what happened under {e(rs.key)}: eligible appearances, points per "
        "appearance, total, per-appearance volume, mistake points (mistake_bonus rules) and competence tax "
        "(competence_penalty + touchdown_penalty rules). Scheduled weeks count every week from week 1 in "
        "which his team played.</li>"
        f"<li><b>VALUE</b> = (appearances / scheduled weeks) x (shrunk PPA - replacement). Shrinkage toward the "
        f"position mean of {e(', '.join(map(str, prior_seasons)))} usage-pool appearances ({e(prior_line)}); "
        f"k is {'fitted by method of moments' if fit_k else 'the study constant'}. Replacement is draft-style "
        f"(regulars ranked by shrunk PPA, 12-team starters and 12 FLEX filled, mean of the next 3): {e(repl_line)}. "
        "Tiers break where the drop to the next player is at least a tenth of the position's 1st-to-24th spread; "
        "beyond 36 or at or below replacement the tier is 'below'.</li>"
        "<li><b>Forecast (experimental)</b>: wb-forecast-0.1 uses only data from before the week. Shrunk points per "
        "appearance (season weights 1 / 0.5 / 0.25), availability from a table fitted only on the two previous "
        "seasons, 80% interval from those seasons' residuals. DST uses the shrunk path, not the opponent "
        "environment model. Weekly skill-player Worst Ball points are close to unpredictable (held-out weekly "
        "Spearman about 0 to 0.1 at RB/WR/TE, 0.14-0.27 at QB): read the interval, not the point. Players outside "
        "the usage universe are 'not forecast'.</li>"
        "<li><b>VALUE does not carry over.</b> It describes the season so far and is computed from that season's "
        "realised results. Last season's Worst Ball points per game do not predict next season's value (Spearman "
        "about -0.05; kickers -0.46), and drafting by value over replacement finished last in simulated drafts. "
        "What carried over was availability and roster fit (CALIBRATION.md / GAME_DESIGN.md, tranche 3). This "
        "board is a record of the season, not a pre-draft ranking.</li></ul>")
    page = (
        f"<!doctype html><html><head><meta charset='utf-8'><title>Liability Draft Board {season}</title>"
        f"<style>{CSS}</style></head><body><header><b>LIABILITY DRAFT BOARD</b> &middot; {season} through week "
        f"{through} &middot; {e(rs.key)}<br><small>Private research; forecasts are experimental, not league facts. "
        f"Not a league ranking.</small></header><main>"
        + (f'<p class="warn">{e(fc_note)}</p>' if fc_note else "")
        + f"<section><h2>Top 5 by VALUE per position</h2><ul>{top5}</ul>{notes}</section>"
        + f'<section><h2>Board ({len(rows)} players)</h2><div class="filters">{filters}</div>'
        + f'<table id="board">{thead}<tbody>{"".join(body)}</tbody></table></section>'
        + f"</main><script>{JS}</script></body></html>")
    return {"page": page, "rows": rows, "forecasts": fc_by, "note": fc_note}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, required=True)
    ap.add_argument("--through-week", type=int, required=True)
    ap.add_argument("--ruleset", required=True)
    ap.add_argument("--fit-k", action="store_true",
                    help="fit k by method of moments on the prior seasons instead of the study's constants")
    a = ap.parse_args()
    season, through, target = a.season, a.through_week, a.through_week + 1
    rs = rules.load_ruleset(a.ruleset)
    seasons = seasons_available(season)
    if season not in seasons:
        print(f"{season} is not in the nflverse cache")
        return 1
    recs = cb.load_population(seasons, rs, "CHARTED")
    status = {}
    for s in seasons:
        for (w, gsis), v in el.load_participation(s).roster_status.items():
            if s < season or w < target:                    # the previous week's roster at the latest
                status[(s, w, gsis)] = v
    playing = {t for g in nz.load_schedule().values() if g["game_type"] == "REG" and int(g["season"]) == season
               and int(g["week"]) == target for t in (g["home_team"], g["away_team"])}
    board = build_board(recs, rs, season, through, status=status, playing=playing, fit_k=a.fit_k)
    rows, fc_by, fc_note = board["rows"], board["forecasts"], board["note"]
    out = rp.safe_output_path(WB_DATA_DIR / "dashboard" / f"draft-board-{season}.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(board["page"], encoding="utf-8")
    print(f"wrote {out}")
    print(f"{len(rows)} players; forecast rows joined: {sum(1 for r in rows if (r['pid'], r['pos']) in fc_by)}"
          + (f"; {fc_note}" if fc_note else ""))
    for p in vl.POSITIONS:
        top = sorted((x for x in rows if x["pos"] == p), key=lambda x: -x["value"])[:5]
        print(f"  {p}: " + "; ".join(f"{r['name']} {r['value']:+.2f} ({r['apps']}/{r['scheduled']}, "
                                    f"PPA {r['ppa']:+.2f}, tier {r['tier']})" for r in top))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
