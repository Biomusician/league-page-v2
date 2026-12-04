"""Worst Ball draft prep: snapshot projections, build a tiered board, backtest it.

RUNBOOK (private; the board is the Commissioner's drafting aid, not a league fact)

  1. Snapshot projections (the ONLY network step; one polite request per call):
       .venv/Scripts/python.exe scripts/draft_prep_worstball.py fetch --season 2027
       .venv/Scripts/python.exe scripts/draft_prep_worstball.py fetch --season 2026 --week 1
     Each call writes an immutable, sha256-stamped file under
     data/worstball/draftprep/snapshots/sleeper_proj/<season>[_w<week>]/. Re-run
     `fetch --season 2027` every few days in August: Sleeper serves gp/ADP
     placeholders until Rotowire's season projections land, and the board
     refuses to build on placeholders.

  2. Build the board (offline):
       .venv/Scripts/python.exe scripts/draft_prep_worstball.py board --season 2027 \
           --ruleset candidates/clear_v0.6_candidate --source season
     Reads the latest snapshot at or before --as-of (default now), history from
     every cached nflverse season before --season, blends, values against
     config/worstball/<--config>.json (default official_sample: 12 teams,
     QB RB RB WR WR TE FLEX K DST) and tiers. Writes
     data/worstball/draftprep/boards/board-<ruleset>-<season>-<source>.{html,csv}
     (or --out DIR). --source week1 builds from a season's week-1 weekly
     projection instead: the backtest's honest preseason proxy for past seasons.
     Weights and per-position ppg SDs come from config/worstball/draftprep/weights.json.

  3. Backtest and refit the weights (offline after the week-1 fetches):
       .venv/Scripts/python.exe scripts/draft_prep_worstball.py backtest --seasons 2023-2026 \
           --ruleset candidates/clear_v0.6_candidate --fit
     Rebuilds each season's preseason board from its week-1 projection and
     history strictly before it, grades it against realised VALUE and against
     baselines (projection only, history only, Sleeper ADP, half-PPR points,
     last season's VALUE). --fit chooses the blend weights by leave-one-season-
     out and rewrites weights.json; without --fit it grades the current
     weights. A JSON report goes to data/worstball/draftprep/backtests/.

Before the 2027 draft: fetch 2027 season rows 1-3 weeks before week 1, check the
board's flags column (unresolved identities, gp capped, placeholders), and
read the source mix: a player who is mostly "prior" is mostly a guess.
Also run `fetch --season 2027 --week 1` in draft week, BEFORE the first
kickoff: every past week-1 set was saved after its games, so a pre-kickoff
2027 set is the first one that can grade the week-1 proxy without doubt.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats.sources import WB_DATA_DIR
from leaguepage.worstball import reports as rp
from leaguepage.worstball.draftprep import backtest as bt
from leaguepage.worstball.draftprep import blend as bl
from leaguepage.worstball.draftprep import board as bd
from leaguepage.worstball.draftprep import history as hi
from leaguepage.worstball.draftprep import pipeline as pl
from leaguepage.worstball.draftprep import sources as so
from leaguepage.worstball.draftprep import tiers as tr
from leaguepage.worstball.draftprep.model import POSITIONS

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BACKTESTS_DIR = WB_DATA_DIR / "draftprep" / "backtests"


def slug(text: str) -> str:
    return "".join(c if c.isalnum() or c in ".-" else "-" for c in text.split("/")[-1]).strip("-")


def parse_seasons(text: str) -> list[int]:
    out = []
    for part in text.split(","):
        if "-" in part:
            a, b = part.split("-")
            out += list(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return sorted(set(out))


# --- fetch ----------------------------------------------------------------------------

def cmd_fetch(args) -> int:
    from leaguepage.sleeper import SleeperClient
    try:
        snap = so.fetch_projections(SleeperClient(), args.season, args.week)
    except LookupError as e:
        print(f"nothing saved: {e}")
        return 1
    meta = snap["meta"]
    rows = snap["payload"]
    real = sum(1 for r in rows if "pts_half_ppr" in (r.get("stats") or {}))
    print(f"saved {meta['path']}")
    print(f"  rows {meta['n_rows']}, with projected points {real}, sha256 {meta['sha256'][:12]}")
    if real < pl.MIN_PROJECTED:
        print(f"  note: fewer than {pl.MIN_PROJECTED} rows carry projections; this is still a placeholder set")
    return 0


# --- board ----------------------------------------------------------------------------

def cmd_board(args) -> int:
    ruleset = pl.load_ruleset(args.ruleset)
    league = pl.load_league(args.config)
    weights = bl.load_weights(args.weights)
    history = pl.history_before(args.season)
    try:
        pre, meta = pl.load_preseason(args.season, source=args.source, as_of=args.as_of, history=history)
    except pl.PlaceholderProjections as e:
        print(f"no board: {e}")
        return 2
    except LookupError as e:
        print(f"no board: {e}\n  run: fetch --season {args.season}"
              + (" --week 1" if args.source == "week1" else ""))
        return 2
    valued = pl.build_board(pre.players, history, ruleset, league, weights, season=args.season,
                            min_sep=args.min_sep)
    notes = [f"Projection: {pre.source}; identity {meta['identity_method']}; "
             f"{meta['n_projected']} of {meta['n_players']} players carry projected stats.",
             f"History: nflverse seasons {sorted({h.season for h in history})} (all before {args.season}).",
             f"Weights: {'fitted' if weights.get('fitted') else 'NOT fitted (hand-set placeholders)'}; "
             f"ECR: {meta['ecr']}. ADP: {meta['adp']}."]
    fitted_on = ((weights.get("provenance") or {}).get("ruleset") or {}).get("key")
    if weights.get("fitted") and fitted_on and fitted_on != ruleset.key:
        notes.append(f"Weights and SDs were fitted under {fitted_on}, not {ruleset.key}.")
    notes.append(f"Tiers break only where neighbouring tier means are at least {args.min_sep:g} combined "
                 f"player SDs apart; one big tier means the model cannot honestly separate those players.")
    if args.source == "week1":
        notes.append("Built from a WEEK-1 weekly projection (the backtest proxy), not season projections.")
    pool = meta.get("pool") or {}
    if pool.get("added_absent"):
        notes.append(f"Snapshot taken after week 1: added last season's regulars the week-1 set left out "
                     f"{pool['added_absent']} (valued from history alone).")
    if pool.get("positions_from_history"):
        notes.append(f"{len(pool['positions_from_history'])} positions taken from the last charted season, "
                     f"not Sleeper's current metadata.")
    if pre.last_modified:
        notes.append(f"Newest projection row last modified {pre.last_modified}.")
    board_meta = {"title": f"Worst Ball draft prep {args.season} - {ruleset.key}",
                  "ruleset_key": ruleset.key, "ruleset_fingerprint": ruleset.fingerprint,
                  "league_config": args.config,
                  "snapshots": [{"kind": meta["kind"], "retrieved_at": meta["retrieved_at"],
                                 "sha256": meta["sha256"]}],
                  "weights_version": weights.get("version"), "notes": notes}
    out_dir = Path(args.out) if args.out else bd.BOARDS_DIR
    stem = f"board-{slug(ruleset.key)}-{args.season}-{args.source}"
    html_path = bd.render_html(valued, board_meta, rp.safe_output_path(out_dir / f"{stem}.html"))
    csv_path = bd.render_csv(valued, rp.safe_output_path(out_dir / f"{stem}.csv"), board_meta)
    print(f"wrote {html_path}\nwrote {csv_path}")
    print_board_summary(valued)
    return 0


def print_board_summary(valued: list, top: int = 15) -> None:
    print(f"\n{len(valued)} players. Top {top} overall:")
    for v in valued[:top]:
        print(f"  {v.rank:>3} T{v.tier:<2} {v.player.pos:<3} {v.player.name:<24} {v.player.team:<4} "
              f"ppg {v.ppg:6.2f}  games {v.player.games:4.1f}  VALUE {v.value:6.2f}")
    sizes: dict = {}
    for v in valued:
        sizes[v.tier] = sizes.get(v.tier, 0) + 1
    print("overall tier sizes:", dict(sorted(sizes.items())))
    for pos in POSITIONS:
        pv = [v for v in valued if v.player.pos == pos]
        ps: dict = {}
        for v in pv:
            ps[v.pos_tier] = ps.get(v.pos_tier, 0) + 1
        best = ", ".join(f"{v.player.name} ({v.value:.2f})" for v in pv[:3])
        print(f"  {pos:<3} n={len(pv):<3} tiers {dict(sorted(ps.items()))}  top: {best}")


# --- backtest -------------------------------------------------------------------------

def _fmt(x) -> str:
    return "  n/a" if x is None else f"{x:+.2f}"


def print_backtest(results: list[dict], pooled: dict) -> None:
    methods = ["board", "projection_only", "history_only", "adp", "half_ppr", "last_season_value"]
    cols = list(POSITIONS) + ["mean_pos"]
    tables = (("spearman_common", "mean_pos_spearman_common",
               "Spearman over the widened preseason pool (week-1 projected + last season's regulars absent at "
               "week 1; the fit objective)"),
              ("spearman_common_w1", "mean_pos_spearman_common_w1",
               "Spearman over the week-1 projected players only (pool cleaned by week-1 depth charts and "
               "inactives: optimistic, shown for comparison)"),
              ("spearman", "mean_pos_spearman", "Spearman over the union of top-depth by method and by outcome "
                                                "(Berkson-biased low; comparative only)"),
              ("spearman_board_top", None, "Spearman over each method's own top-depth"),
              ("precision", None, "Top-N precision (N = league starters at the position)"))
    for key, mean_key, label in tables:
        print(f"\n{label}")
        for res in results + [None]:
            tag = "pooled" if res is None else f"{res['season']} ({res.get('basis', '')})"
            print(f"  {tag}")
            print("    " + f"{'method':<18}" + "".join(f"{c:>9}" for c in cols))
            for m in methods:
                if res is None:
                    src = pooled.get(m)
                    row = [None if not src else (src.get(c) or {}).get(key) for c in POSITIONS]
                    row.append(None if not src or not mean_key else (src.get(mean_key) or {}).get("value"))
                else:
                    src = res["board"] if m == "board" else (res["baselines"] or {}).get(m)
                    row = [None if not src else (src.get(c) or {}).get(key) for c in POSITIONS]
                    row.append(None if not src or not mean_key else src.get(mean_key))
                print("    " + f"{m:<18}" + "".join(f"{_fmt(x):>9}" for x in row))
    print("\nWeeks 2+ only (realised VALUE without week 1, which a post-kickoff week-1 row may know): "
          "mean_pos spearman_common")
    names = ["board", "projection_only", "history_only", "adp", "half_ppr", "last_season_value"]
    print("    " + f"{'season':<10}" + "".join(f"{m[:16]:>18}" for m in names))
    for res in results:
        w2 = res.get("weeks_2plus") or {}
        print("    " + f"{res['season']:<10}" + "".join(
            f"{_fmt((w2.get(m) or {}).get('mean_pos_spearman_common')):>18}" for m in names))
    print("\nTier separation sensitivity (board): violations / testable adjacent pairs, overall tiers")
    for res in results:
        ts = res.get("tier_sensitivity") or {}
        print(f"  {res['season']}: " + "; ".join(f"min_sep {k}: {v['violations']}/{v['pairs']} "
                                                  f"({v['overall_tiers']} tiers)" for k, v in ts.items()))
    print("\nTiers (board): violations / adjacent pairs")
    for res in results:
        b = res["board"]
        pos = ", ".join(f"{p} {b['tiers_pos'][p]['n_violations']}/{b['tiers_pos'][p]['pairs']}" for p in POSITIONS)
        o = b["tiers_overall"]
        print(f"  {res['season']}: overall {o['n_violations']}/{o['pairs']}; {pos}")
    print("\nppg calibration (board top-depth, >= 4 apps): mean error (realised - predicted), MAE, within 1 SD")
    for res in results:
        c = res["board"]["calibration"]
        print(f"  {res['season']}: " + "; ".join(
            f"{p} {c[p]['mean_error']}/{c[p]['mae']}/{c[p]['within_1sd']}" for p in list(POSITIONS) + ["overall"]))


def cmd_backtest(args) -> int:
    seasons = parse_seasons(args.seasons)
    ruleset = pl.load_ruleset(args.ruleset)
    bt.check_rule_ids(ruleset)
    league = pl.load_league(args.config)
    full = hi.load_history(pl.HISTORY_SEASONS)
    allow_late = set(parse_seasons(args.allow_late)) if args.allow_late else set()
    inputs: dict = {}
    for s in seasons:
        hist = hi.before(full, s)
        try:
            pre, meta = pl.load_preseason(s, source="week1", history=hist)
        except LookupError as e:
            print(f"cannot backtest {s}: {e}")
            return 2
        undated = pre.cutoff is None or not pre.last_modified
        late = not undated and pre.last_modified > pre.cutoff
        if undated or late:
            why = (f"its week-1 rows cannot be dated against week 1 (cutoff {pre.cutoff}, newest row "
                   f"{pre.last_modified})" if undated else
                   f"its week-1 rows were last modified {pre.last_modified}, after {pre.cutoff}")
            if s not in allow_late:
                print(f"cannot backtest {s}: {why}. Check them for a revision, then pass --allow-late {s} to accept.")
                return 2
            pre.source += f" (LATE/UNDATED: {why}; accepted by --allow-late)"
            pre.allow_late = True
        inputs[s] = (pre, hist)
        pool = meta.get("pool") or {}
        print(f"{s}: {meta['n_projected']} projected players + {len(pre.added)} absent regulars added "
              f"{pool.get('added_absent', {})}, {len(hist)} history records "
              f"(seasons {sorted({h.season for h in hist})}), newest row {pre.last_modified}"
              + (f" (after week-1 kickoff {pre.kickoff[:10]})" if pre.kickoff and pre.last_modified
                 and pre.last_modified[:19] >= pre.kickoff[:19] else ""))
        for name, was, now in pool.get("positions_from_history", []):
            print(f"   position as of {s - 1}: {name} {was} -> {now}")
    recs = bt.load_realised_recs(sorted(set(seasons) | {s - 1 for s in seasons}))
    report: dict = {"ruleset": {"key": ruleset.key, "fingerprint": ruleset.fingerprint}, "seasons": seasons,
                    "league_config": args.config, "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "sources": {str(s): inputs[s][0].source for s in seasons}}
    if args.fit:
        groups = tuple(args.groups.split(","))
        fit = bt.fit_weights(seasons, lambda s: inputs[s], recs, ruleset, league, groups=groups)
        results = [fit["metrics"][str(s)] for s in seasons]
        report["fit"] = {k: v for k, v in fit.items() if k not in ("metrics", "metrics_in_sample")}
        report["in_sample"] = {"basis": "final weights and pooled SD, both fitted on these seasons",
                               "per_season": fit["metrics_in_sample"],
                               "pooled": bt.pooled(list(fit["metrics_in_sample"].values()))}
        print(f"\nfitted weights {fit['weights']} (objective {fit['objective_value']}, "
              f"LOSO held-out mean {fit['loso_mean_held_out']})")
        for x in fit["loso"]:
            print(f"  held out {x['held_out']}: weights {x['weights']} held-out {x['held_out_mean_pos_spearman']} "
                  f"train {x['train_mean_pos_spearman']}")
        print(f"ppg SD {fit['ppg_sd']} ({fit['ppg_sd_basis']}; n {fit['n_residuals']})")
        print("board mean_pos_spearman_common, held out vs IN-SAMPLE (final weights): " + "; ".join(
            f"{s} {fit['metrics'][str(s)]['board'].get('mean_pos_spearman_common')} vs "
            f"{fit['metrics_in_sample'][str(s)]['board'].get('mean_pos_spearman_common')}" for s in seasons))
        print("Per-season tables below are HELD OUT (each season: its LOSO weights, SD from the other seasons).")
        if args.write:
            bt.write_weights(rp.safe_output_path(Path(args.weights)), fit)
            print(f"wrote {args.weights}")
    else:
        weights = bl.load_weights(args.weights)
        sd = weights.get("uncertainty")
        fitted_on = set(weights.get("seasons") or [])
        results = []
        for s in seasons:
            res = bt.backtest_season(s, inputs[s][0], inputs[s][1], recs, ruleset, league, weights, ppg_sd=sd)
            res["in_sample"] = s in fitted_on
            res["basis"] = ("IN-SAMPLE: weights.json was fitted on this season" if s in fitted_on
                            else "out of sample for weights.json")
            results.append(res)
        report["weights"] = {"version": weights.get("version"), "groups": weights.get("groups"),
                             "uncertainty": sd, "fitted_on": sorted(fitted_on)}
        overlap = sorted(fitted_on & set(seasons))
        if overlap:
            print(f"\nIN-SAMPLE: weights.json was fitted on {overlap}; those seasons' grades are optimistic. "
                  f"Use --fit for held-out grades.")
    pooled = bt.pooled(results)
    report["per_season"] = results
    report["pooled"] = pooled
    print_backtest(results, pooled)
    out = Path(args.out) if args.out else BACKTESTS_DIR / (
        f"backtest-{slug(ruleset.key)}-{seasons[0]}-{seasons[-1]}{'-fit' if args.fit else ''}.json")
    out = rp.safe_output_path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=str) + "\n", encoding="utf-8")
    print(f"\nwrote {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="snapshot Sleeper projections (network)")
    f.add_argument("--season", type=int, required=True)
    f.add_argument("--week", type=int, help="a weekly projection; omit for season rows")
    b = sub.add_parser("board", help="build the board (offline)")
    b.add_argument("--season", type=int, required=True)
    b.add_argument("--ruleset", required=True)
    b.add_argument("--config", default="official_sample")
    b.add_argument("--as-of", dest="as_of", help="ISO time with zone; latest snapshot at or before it")
    b.add_argument("--source", choices=sorted(pl.SOURCES), default="season")
    b.add_argument("--weights", default=str(bl.WEIGHTS_PATH))
    b.add_argument("--out", help="output directory (default data/worstball/draftprep/boards)")
    b.add_argument("--min-sep", dest="min_sep", type=float, default=tr.MIN_SEPARATION,
                   help="tier breaks need tier means this many combined player SDs apart (default %(default)s)")
    t = sub.add_parser("backtest", help="grade past preseason boards; --fit refits weights.json")
    t.add_argument("--seasons", default="2023-2026")
    t.add_argument("--ruleset", required=True)
    t.add_argument("--config", default="official_sample")
    t.add_argument("--fit", action="store_true")
    t.add_argument("--no-write", dest="write", action="store_false", help="with --fit: do not rewrite weights.json")
    t.add_argument("--allow-late", dest="allow_late",
                   help="seasons whose week-1 rows may carry a last_modified after week 1 (e.g. 2025)")
    t.add_argument("--groups", default=",".join(bt.WEIGHT_GROUPS), help="blend groups the fit searches")
    t.add_argument("--weights", default=str(bl.WEIGHTS_PATH))
    t.add_argument("--out", help="JSON report path")
    args = ap.parse_args(argv)
    return {"fetch": cmd_fetch, "board": cmd_board, "backtest": cmd_backtest}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
