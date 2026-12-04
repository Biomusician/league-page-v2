"""The draft-prep board: one private, self-contained HTML page plus a CSV.

The page carries no external assets and makes no network request; every
string on it is HTML-escaped (player names, flags and provenance come from
outside data). Numbers are expected values with their uncertainty printed
beside them, and the footer says exactly which ruleset, league format,
snapshots, weights and code produced them, so a board can be traced back
after the draft.

Every write goes through reports.safe_output_path: a board never lands in
League Page's editorial or publication trees.
"""
from __future__ import annotations

import csv
import html
from datetime import datetime, timezone
from pathlib import Path

from leaguepage.nfl_stats.sources import WB_DATA_DIR
from leaguepage.worstball.draftprep import model as m
from leaguepage.worstball.draftprep.model import POSITIONS, ValuedPlayer
from leaguepage.worstball.reports import safe_output_path, slug

BOARDS_DIR = WB_DATA_DIR / "draftprep" / "boards"
BANNER = "PRIVATE draft-prep board. Expected values, not facts"

PROJECTION_SOURCES = (m.SRC_SLEEPER_SEASON, m.SRC_SLEEPER_WEEK)
CSV_COLUMNS = ("rank", "tier", "pos_rank", "pos_tier", "key", "name", "pos", "team", "ppg", "ppg_sd",
               "games", "total", "value", "value_sd", "replacement", "adp", "ecr",
               "proj_share", "hist_share", "prior_share", "flags")


def esc(x) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def source_mix(p: m.ProjPlayer) -> dict:
    """Share of the player's expected stats that came from projection, own
    history, and position prior. A blended stat counts half to each side;
    derived stats are left out (they just repeat their inputs). Counts stats,
    not points: it says where the line came from, not which part mattered."""
    counted = {k: v for k, v in (p.sources or {}).items() if v != m.SRC_DERIVED}
    n = len(counted)
    if not n:
        return {"proj": 0.0, "hist": 0.0, "prior": 0.0}
    proj = sum(1.0 for v in counted.values() if v in PROJECTION_SOURCES)
    hist = sum(1.0 for v in counted.values() if v == m.SRC_HISTORY)
    blend = sum(1.0 for v in counted.values() if v == m.SRC_BLEND)
    prior = sum(1.0 for v in counted.values() if v == m.SRC_POSITION)
    return {"proj": (proj + blend / 2) / n, "hist": (hist + blend / 2) / n, "prior": prior / n}


def mix_text(p: m.ProjPlayer) -> str:
    mx = source_mix(p)
    if not any(mx.values()):
        return "n/a"
    return f"proj {mx['proj']:.0%} · hist {mx['hist']:.0%} · prior {mx['prior']:.0%}"


def _ordered(valued: list[ValuedPlayer]) -> list[ValuedPlayer]:
    # assign() already set rank; fall back to value order for an unranked list
    return sorted(valued, key=lambda v: (v.rank if v.rank > 0 else 10 ** 9, -v.value,
                                         v.player.name, v.player.key))


def _default_path(meta: dict | None, ext: str) -> Path:
    key = (meta or {}).get("ruleset_key") or "board"
    return BOARDS_DIR / f"board-{slug(str(key))}.{ext}"


def _csv_cell(x) -> str:
    # a name or flag starting with = + - @ would run as a formula in a spreadsheet
    s = "" if x is None else str(x)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


def _f(x, nd: int = 2) -> str:
    return "" if x is None else f"{float(x):.{nd}f}"


def render_csv(valued: list[ValuedPlayer], path: Path | None = None, meta: dict | None = None) -> Path:
    """Write the board as CSV (one row per player, board order). Returns the path."""
    out = safe_output_path(Path(path) if path else _default_path(meta, "csv"))
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(CSV_COLUMNS)
        for v in _ordered(valued):
            p = v.player
            mx = source_mix(p)
            w.writerow([v.rank, v.tier, v.pos_rank, v.pos_tier, _csv_cell(p.key), _csv_cell(p.name), p.pos,
                        _csv_cell(p.team), _f(v.ppg), _f(v.ppg_sd), _f(p.games, 1), _f(v.total, 1),
                        _f(v.value, 3), _f(v.value_sd, 3), _f(v.replacement), _f(p.adp, 1),
                        "" if p.ecr is None else p.ecr, _f(mx["proj"]), _f(mx["hist"]), _f(mx["prior"]),
                        _csv_cell("; ".join(str(f) for f in (p.flags or [])))])
    return out


# --- HTML -------------------------------------------------------------------------

CSS = """
:root{--bg:#fbfbf8;--fg:#1d1d1b;--muted:#6b6b66;--line:#deded8;--band:#f1f0ea;--warn:#8a3b12;--warnbg:#fbe9dc}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--fg:#e9e8e3;--muted:#9c9b94;--line:#33332f;
--band:#20201e;--warn:#f0b48c;--warnbg:#3a2417}}
*{box-sizing:border-box}
body{margin:0;padding:16px;background:var(--bg);color:var(--fg);font:14px/1.4 system-ui,sans-serif}
.banner{background:var(--warnbg);color:var(--warn);font-weight:700;padding:10px 12px;border-radius:6px;margin-bottom:12px}
h1{font-size:20px;margin:0 0 4px}
.sub{color:var(--muted);margin:0 0 12px}
.controls{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:10px}
.controls button{font:inherit;padding:4px 10px;border:1px solid var(--line);background:var(--band);color:var(--fg);border-radius:4px;cursor:pointer}
.controls button[aria-selected=true]{background:var(--fg);color:var(--bg)}
.controls input{font:inherit;padding:4px 8px;border:1px solid var(--line);background:var(--bg);color:var(--fg);border-radius:4px}
.wrap{overflow-x:auto;max-width:100%}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:3px 8px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}
td.n,th.n{text-align:right}
tr.sep td{background:var(--band);font-weight:700;padding-top:8px}
.muted{color:var(--muted)}
.flags{color:var(--warn);white-space:normal;min-width:12em}
html.js section.tab{display:none}
html.js section.tab.on{display:block}
section.tab h2{font-size:16px;margin:16px 0 6px}
footer{margin-top:24px;color:var(--muted);font-size:12px}
footer dt{font-weight:700;margin-top:6px}
footer dd{margin:0 0 0 12px;word-break:break-all}
"""

# The script only toggles tabs and hides rows; it never reads data into markup.
SCRIPT = """
document.documentElement.className='js';
function show(id){document.querySelectorAll('section.tab').forEach(function(s){s.classList.toggle('on',s.id===id)});
document.querySelectorAll('.controls button').forEach(function(b){b.setAttribute('aria-selected',b.dataset.tab===id)})}
document.querySelectorAll('.controls button').forEach(function(b){b.addEventListener('click',function(){show(b.dataset.tab)})});
var q=document.getElementById('q');
q.addEventListener('input',function(){var t=q.value.toLowerCase();
document.querySelectorAll('tr.p').forEach(function(r){r.style.display=(!t||r.dataset.s.indexOf(t)>=0)?'':'none'})});
show('tab-all');
"""


def _has_market(valued: list[ValuedPlayer]) -> bool:
    return any(v.player.adp is not None or v.player.ecr is not None for v in valued)


def _market(p: m.ProjPlayer) -> str:
    parts = []
    if p.adp is not None:
        parts.append(f"ADP {float(p.adp):.1f}")
    if p.ecr is not None:
        parts.append(f"ECR {p.ecr}")
    return " / ".join(parts)


def _table(rows: list[ValuedPlayer], positional: bool, market: bool) -> str:
    head = ["rank", "tier", "name", "pos", "team", "ppg", "±sd", "games", "VALUE", "replacement"]
    numeric = {"rank", "tier", "ppg", "±sd", "games", "VALUE", "replacement"}
    if market:
        head.append("ADP/ECR")
    head += ["source mix", "flags"]
    out = ["<div class=\"wrap\"><table><thead><tr>"]
    out += [f"<th class=\"{'n' if h in numeric else ''}\">{esc(h)}</th>" for h in head]
    out.append("</tr></thead><tbody>")
    last_tier = None
    for v in rows:
        p = v.player
        tier = v.pos_tier if positional else v.tier
        rank = v.pos_rank if positional else v.rank
        if tier != last_tier:
            out.append(f"<tr class=\"sep\"><td colspan=\"{len(head)}\">Tier {esc(tier)}</td></tr>")
            last_tier = tier
        search = f"{p.name} {p.team} {p.pos}".lower()
        cells = [
            f"<td class=\"n\">{esc(rank)}</td>",
            f"<td class=\"n\">{esc(tier)}</td>",
            f"<td>{esc(p.name)}</td>",
            f"<td>{esc(p.pos)}</td>",
            f"<td>{esc(p.team)}</td>",
            f"<td class=\"n\">{esc(_f(v.ppg))}</td>",
            f"<td class=\"n muted\">±{esc(_f(v.ppg_sd))}</td>",
            f"<td class=\"n\">{esc(_f(p.games, 1))}</td>",
            f"<td class=\"n\"><b>{esc(_f(v.value))}</b> <span class=\"muted\">±{esc(_f(v.value_sd))}</span></td>",
            f"<td class=\"n\">{esc(_f(v.replacement))}</td>",
        ]
        if market:
            cells.append(f"<td class=\"muted\">{esc(_market(p))}</td>")
        cells.append(f"<td class=\"muted\">{esc(mix_text(p))}</td>")
        cells.append(f"<td class=\"flags\">{esc('; '.join(str(f) for f in (p.flags or [])))}</td>")
        out.append(f"<tr class=\"p\" data-s=\"{esc(search)}\">" + "".join(cells) + "</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def _code_version(meta: dict) -> str:
    cv = meta.get("code_version")
    if cv is None:
        from leaguepage.worstball.forecast import code_version
        cv = code_version()
    if isinstance(cv, dict):
        head = str(cv.get("git_head") or "unknown")
        return head[:12] + (" (worstball tree dirty)" if cv.get("worstball_code_dirty") else "")
    return str(cv)


def _footer(meta: dict) -> str:
    snaps = meta.get("snapshots") or []
    snap_items = "".join(
        f"<dd>{esc(s.get('kind'))} · retrieved {esc(s.get('retrieved_at'))} · sha256 {esc(str(s.get('sha256') or '')[:12])}</dd>"
        for s in snaps) or "<dd>none recorded</dd>"
    fields = [
        ("Ruleset", f"{meta.get('ruleset_key') or 'unknown'} · fingerprint {str(meta.get('ruleset_fingerprint') or 'unknown')[:16]}"),
        ("League config", meta.get("league_config") or "unknown"),
        ("Weights version", meta.get("weights_version") or "unknown"),
        ("Code version", _code_version(meta)),
        ("Generated at", meta.get("generated_at") or datetime.now(timezone.utc).isoformat(timespec="seconds")),
    ]
    parts = ["<footer><dl>"]
    for label, val in fields:
        parts.append(f"<dt>{esc(label)}</dt><dd>{esc(val)}</dd>")
    parts.append(f"<dt>Snapshots</dt>{snap_items}")
    for note in meta.get("notes") or []:
        parts.append(f"<dt>Note</dt><dd>{esc(note)}</dd>")
    parts.append("</dl></footer>")
    return "".join(parts)


def render_html_text(valued: list[ValuedPlayer], meta: dict | None = None) -> str:
    """The whole page as a string (render_html writes it)."""
    meta = dict(meta or {})
    ordered = _ordered(valued)
    market = _has_market(valued)
    title = meta.get("title") or "Worst Ball draft board"
    positions = [p for p in POSITIONS if any(v.player.pos == p for v in ordered)]
    positions += sorted({v.player.pos for v in ordered} - set(POSITIONS))
    tabs = [("tab-all", "Overall")] + [(f"tab-{slug(p)}", p) for p in positions]
    parts = [
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">",
        "<meta name=\"robots\" content=\"noindex,nofollow\">",
        f"<title>{esc(title)}</title><style>{CSS}</style></head><body>",
        f"<div class=\"banner\">{esc(BANNER)}</div>",
        f"<h1>{esc(title)}</h1>",
        f"<p class=\"sub\">{esc(len(ordered))} players · ruleset {esc(meta.get('ruleset_key') or 'unknown')}"
        " · VALUE is expected points over replacement per scheduled week; ± is one SD.</p>",
        "<div class=\"controls\">",
    ]
    parts += [f"<button type=\"button\" data-tab=\"{esc(tid)}\">{esc(label)}</button>" for tid, label in tabs]
    parts.append("<input id=\"q\" type=\"search\" placeholder=\"filter name / team\" aria-label=\"filter\"></div>")
    parts.append(f"<section class=\"tab\" id=\"tab-all\"><h2>Overall</h2>{_table(ordered, False, market)}</section>")
    for pos in positions:
        rows = sorted((v for v in ordered if v.player.pos == pos),
                      key=lambda v: (v.pos_rank if v.pos_rank > 0 else 10 ** 9, -v.value, v.player.name))
        parts.append(f"<section class=\"tab\" id=\"tab-{esc(slug(pos))}\"><h2>{esc(pos)}</h2>"
                     f"{_table(rows, True, market)}</section>")
    parts.append(_footer(meta))
    parts.append(f"<script>{SCRIPT}</script></body></html>")
    return "".join(parts)


def render_html(valued: list[ValuedPlayer], meta: dict | None = None, path: Path | None = None) -> Path:
    """Write the private board page. meta keys (all optional): title,
    ruleset_key, ruleset_fingerprint, league_config, snapshots
    [{kind, retrieved_at, sha256}], weights_version, code_version (str or
    forecast.code_version() dict; looked up from git when absent),
    generated_at, notes [str]. Returns the path written."""
    out = safe_output_path(Path(path) if path else _default_path(meta, "html"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_html_text(valued, meta), encoding="utf-8")
    return out
