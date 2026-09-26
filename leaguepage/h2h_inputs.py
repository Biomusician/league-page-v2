"""The head-to-head model's inputs, read from synced data.

`h2h_model` is pure: two team dicts and a context in, a probability out.
This module builds those from Storage with the product's own primitives
(team_analytics' preseason lineup values and greedy fill, completed-week
scores, Sleeper's injury vocabulary, the NFL schedule for byes) and reads
the season's fitted constants from `refdata/h2h/constants_<season>.json`,
which `scripts/derive_h2h_constants.py` writes with its provenance.

Nothing public reads this, and neither does any authoring packet. The
stage is private (see h2h_model.STAGE): the one surface is the
Commissioner's forecast ledger under data/h2h/, written by
`scripts/h2h_forecast.py`.
"""
from __future__ import annotations

import datetime as dt
import json
import statistics
from pathlib import Path

from leaguepage import h2h_model
from leaguepage.config import REPO_ROOT, League
from leaguepage.draft_value import SKILL_POSITIONS
from leaguepage.matchup_analysis import COMPLETE, IN_PROGRESS, week_states, weekly_scores
from leaguepage.matchup_identity import matchup_key
from leaguepage.nfl_schedule import teams_on_bye
from leaguepage.sleeper import OUT_STATUSES
from leaguepage.storage import Storage
from leaguepage.team_analytics import (_fill_lineup, league_positions, lineup_slots,
                                       player_values)

H2H_DIR = REPO_ROOT / "refdata" / "h2h"
MAX_SCAN_WEEK = 18


def constants_path(season: str | int, base_dir: Path | None = None) -> Path:
    return (base_dir or H2H_DIR) / f"constants_{season}.json"


def load_constants(season: str | int, league_slug: str,
                   base_dir: Path | None = None) -> dict | None:
    """This league's fitted constants, or None when none are on file.
    Absent constants make the model abstain; nothing is invented."""
    path = constants_path(season, base_dir)
    if not path.exists():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if doc.get("model_version") != h2h_model.MODEL_VERSION:
        return None
    ctx = (doc.get("constants") or {}).get(league_slug)
    if not ctx:
        return None
    return dict(ctx, constants_source=doc.get("derived_from") or ctx.get("constants_source"))


# ------------------------------------------------------------ lineups

def lineup_value(values: dict, slots: list[str], positions: list[str],
                 pids: list[str]) -> tuple[float, int, int]:
    """(sum of lineup values via team_analytics' greedy fill, starters
    filled, starters with a reference rank)."""
    by_pos: dict[str, list[dict]] = {}
    for pid in pids:
        pv = values.get(pid)
        if pv and pv["position"] in positions:
            by_pos.setdefault(pv["position"], []).append(pv)
    for lst in by_pos.values():
        lst.sort(key=lambda p: -p["value"])
    used = _fill_lineup(slots, {k: list(v) for k, v in by_pos.items()})
    players = [p for lst in used.values() for p in lst]
    return (sum(p["value"] for p in players), len(players),
            sum(1 for p in players if p["value"] > 0))


def unavailable_players(storage: Storage, roster: dict,
                        byes: set[str] | None) -> dict[str, str]:
    """player_id -> why he is unavailable this week (a Sleeper designation
    in OUT_STATUSES, or 'bye'). Questionable counts as available: there is
    no history of designations to fit a play rate to, so the model does
    not pretend to know one."""
    out: dict[str, str] = {}
    for pid in roster.get("players") or []:
        p = storage.get_player(pid) or {}
        status = (p.get("injury_status") or "").strip()
        if status in OUT_STATUSES:
            out[pid] = status
        elif byes and (p.get("team") or "") in byes:
            out[pid] = "bye"
    return out


# ------------------------------------------------------------ bundle

def league_bundle(storage: Storage, league: League, week: int) -> dict | None:
    """Everything one week's probabilities need, computed once per league.

    None when the league has no data. `teams` maps roster_id to the team
    dict `h2h_model.win_probability` reads, built pre-kickoff: completed
    weeks only on the observed side, today's designations on the prior."""
    data = storage.get_league(league.league_id) or {}
    if not data:
        return None
    season = str(data.get("season") or "")
    rosters = storage.get_rosters(league.league_id)
    if not rosters:
        return None
    # The preseason stage on purpose: the in-season blend would mix observed
    # points into the prior and count the same evidence twice.
    values, _stage = player_values(storage, league, weeks_played=0, rosters=rosters)
    slots, positions = lineup_slots(data), league_positions(data)
    scores = weekly_scores(storage, league.league_id, MAX_SCAN_WEEK)
    completed = sorted({wk for rows in scores.values() for wk, _ in rows})
    team_weeks = {rid: {wk: pts for wk, pts in rows} for rid, rows in scores.items()}
    week_means = {wk: statistics.mean(team_weeks[r][wk] for r in team_weeks
                                      if wk in team_weeks[r]) for wk in completed}

    # who started in each completed week, for the observed-side adjustment
    started: dict[tuple[int, str], int] = {}
    for wk in completed:
        for row in storage.get_matchups(league.league_id, wk):
            if row.get("matchup_id") is None:
                continue
            for pid in row.get("starters") or []:
                if pid and pid != "0":
                    started[(row["roster_id"], pid)] = started.get((row["roster_id"], pid), 0) + 1
    started_share = ({k: n / len(completed) for k, n in started.items()}
                     if completed else {})

    byes = teams_on_bye(season, week) if season else None
    teams: dict[int, dict] = {}
    for r in rosters:
        rid = r["roster_id"]
        pids = list(r.get("players") or [])
        unavailable = unavailable_players(storage, r, byes)
        avail_pids = [p for p in pids if p not in unavailable]
        x_full, _n_full, _ = lineup_value(values, slots, positions, pids)
        x_avail, n_avail, rated = lineup_value(values, slots, positions, avail_pids)
        # marginal lineup value of each unavailable player, times the share
        # of completed weeks he started for this roster
        l_obs = 0.0
        detail = []
        for pid, why in unavailable.items():
            x_without, _, _ = lineup_value(values, slots, positions,
                                           [p for p in pids if p != pid])
            marginal = max(0.0, x_full - x_without)
            share = started_share.get((rid, pid), 0.0)
            l_obs += marginal * share
            if marginal > 0 or share > 0:
                detail.append({"player": (values.get(pid) or {}).get("name", pid),
                               "why": why, "marginal_value": round(marginal, 1),
                               "started_share": round(share, 2)})
        hist = scores.get(rid, [])
        teams[rid] = {
            "id": rid,
            "observed_scores": [pts for _, pts in hist],
            "week_means": [week_means[wk] for wk, _ in hist],
            "prior_value_available": x_avail, "prior_value_full": x_full,
            "prior_coverage": (rated / n_avail) if n_avail else 0.0,
            "observed_lineup_loss": l_obs,
            "unavailable": detail,
        }
    return {"season": season, "week": int(week), "completed_weeks": completed,
            "teams": teams, "team_weeks": team_weeks, "week_means": week_means,
            "values": values, "slots": slots, "positions": positions,
            "prior_full": {rid: t["prior_value_full"] for rid, t in teams.items()},
            "states": week_states(storage, league.league_id, MAX_SCAN_WEEK)}


# ------------------------------------------------------------ constants

def starter_pairs(storage: Storage, league: League, bundle: dict) -> list[tuple[float, float]]:
    """(lineup value, points) per QB/RB/WR/TE starter-week over the completed
    weeks: what beta is fitted on. Kickers and defenses sit at the bottom
    of every reference board and score a flat number, which is the
    intercept's job, not the slope's."""
    values = bundle["values"]
    pairs: list[tuple[float, float]] = []
    for wk in bundle["completed_weeks"]:
        for row in storage.get_matchups(league.league_id, wk):
            if row.get("matchup_id") is None:
                continue
            starters = row.get("starters") or []
            # Sleeper writes starters_points beside starters; a row without
            # it (older syncs, fixtures) still carries every player's points.
            sp = row.get("starters_points") or []
            pp = row.get("players_points") or {}
            for i, pid in enumerate(starters):
                if not pid or pid == "0":
                    continue
                pts = sp[i] if i < len(sp) else pp.get(pid)
                if pts is None:
                    continue
                p = storage.get_player(pid) or {}
                if (p.get("position") or "").upper() not in SKILL_POSITIONS:
                    continue
                v = (values.get(pid) or {}).get("value")
                pairs.append((float(v or 0.0), float(pts or 0.0)))
    return pairs


def derive_league_constants(storage: Storage, league: League, week: int) -> dict | None:
    """beta, sigma2, tau2 and the league level for one league, from its
    completed weeks. None until two completed weeks exist (sigma2 needs a
    second week to have any degrees of freedom)."""
    bundle = league_bundle(storage, league, week)
    if not bundle or len(bundle["completed_weeks"]) < 2:
        return None
    fit = h2h_model.fit_player_beta(starter_pairs(storage, league, bundle))
    if fit["beta"] is None:
        return None
    derived = h2h_model.derive_constants(bundle["team_weeks"], bundle["prior_full"],
                                         fit["beta"])
    if derived.get("sigma2") is None:
        return None
    return {"beta": fit["beta"], "beta_fit": fit,
            "sigma2": derived["sigma2"], "df_sigma": derived["df_sigma"],
            "tau2": derived["tau2"], "df_tau": derived["df_tau"],
            "var_between": derived["var_between"], "tau2_noise": derived["tau2_noise"],
            "league_mean": derived["league_mean"],
            "prior_intercept": derived["prior_intercept"],
            "weeks": bundle["completed_weeks"]}


def derive_season_constants(storage: Storage, leagues: list[League], week: int) -> dict | None:
    """The file `refdata/h2h/constants_<season>.json` holds: one beta per
    league (lineup value means different points in a superflex league),
    sigma2 and tau2 pooled across leagues by degrees of freedom (twenty
    degrees of freedom beat ten), and each league's own level."""
    per: dict[str, dict] = {}
    season = None
    for league in leagues:
        c = derive_league_constants(storage, league, week)
        if c:
            per[league.slug] = c
            season = season or str((storage.get_league(league.league_id) or {}).get("season") or "")
    if not per:
        return None
    sigma2, df_sigma = h2h_model.pool_variance([(c["sigma2"], c["df_sigma"]) for c in per.values()])
    tau2, df_tau = h2h_model.pool_variance([(c["tau2"], c["df_tau"]) for c in per.values()])
    var_between, _ = h2h_model.pool_variance([(c["var_between"], c["df_tau"]) for c in per.values()])
    noise, _ = h2h_model.pool_variance([(c["tau2_noise"], c["df_tau"]) for c in per.values()])
    if tau2 is not None and tau2 <= 0:
        # The prior explained more than the observed spread carries after
        # noise: no between-team variance is left to weight. Abstain rather
        # than fit a negative variance.
        tau2 = None
    constants = {}
    for slug, c in per.items():
        constants[slug] = {
            "beta": c["beta"], "sigma2": sigma2, "tau2": tau2, "df_pool": df_sigma,
            "league_mean": c["league_mean"], "prior_intercept": c["prior_intercept"],
            "constants_source": f"{season} weeks {c['weeks']}, sigma2/tau2 pooled across leagues",
            "weeks": list(c["weeks"]),
        }
    return {
        "model_version": h2h_model.MODEL_VERSION,
        "stage": h2h_model.STAGE,
        "season": season,
        "derived_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "derived_from": f"{season} completed weeks, both leagues pooled for sigma2/tau2",
        "constants": constants,
        "fits": {slug: c["beta_fit"] for slug, c in per.items()},
        # The intervals are the honesty line: on twenty degrees of freedom
        # the between-team spread is known only loosely, and every share
        # moves with it. tau2's interval is the spread's chi-square interval
        # less the noise term, with sigma2 treated as known (so it is, if
        # anything, too narrow).
        "pooled": {"sigma2": sigma2, "tau2": tau2, "df_sigma": df_sigma, "df_tau": df_tau,
                   "var_between": var_between, "tau2_noise": noise,
                   "sigma2_interval": h2h_model.chi2_interval(sigma2, df_sigma),
                   "tau2_interval": h2h_model.tau2_interval(var_between, df_tau, noise)},
        "decisions": [
            "sigma2 and tau2 are pooled across both leagues by degrees of freedom; "
            "the formats differ (Disco 12-team superflex, Surfeit 10-team 1QB) and the "
            "per-league estimates differ, but neither league alone has enough weeks "
            "to carry its own",
            "beta is fitted per league on QB/RB/WR/TE starter-weeks; kickers and "
            "defenses sit at the bottom of every reference board and score a flat "
            "number, which is the intercept's job",
            "Questionable counts as available: no history of designations exists to "
            "fit a play rate to",
        ],
    }


# ------------------------------------------------------------ the ledger

def forecast_ledger_update(storage: Storage, leagues: list[League], week: int,
                           path: Path, *, base_dir: Path | None = None) -> dict:
    """The private calibration ledger: every pre-kickoff forecast the model
    made, kept, and scored once its week has finished.

    This is the only surface the model has, and it is the Commissioner's
    alone: a JSON file under data/ (gitignored). A forecast is written
    once, before kickoff, and never overwritten; when the week completes
    the outcome and the Brier contribution are filled in beside it. Over
    a season this is the out-of-sample record the public header waits
    for. Returns the ledger with a `summary` (games scored, Brier, the
    coin-flip baseline, and the favourite's hit rate by share band).
    """
    ledger = {"model_version": h2h_model.MODEL_VERSION, "forecasts": {}}
    if path.exists():
        try:
            ledger = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    forecasts: dict = ledger.setdefault("forecasts", {})
    for league in leagues:
        data = storage.get_league(league.league_id) or {}
        season = str(data.get("season") or "")
        if not season:
            continue
        median = bool((data.get("settings") or {}).get("league_average_match"))
        # record this week's forecasts, once
        for key, res in week_odds(storage, league, week, base_dir=base_dir).items():
            lid = f"{league.slug}:{season}:{key}"
            if res.get("status") != "ok" or lid in forecasts:
                continue
            forecasts[lid] = {
                "league": league.slug, "season": season, "week": int(week), "key": key,
                "roster_ids": res["roster_ids"], "p_a": res["p_a"], "display": list(res["display"]),
                "expected": [res["sides"]["a"]["expected"], res["sides"]["b"]["expected"]],
                "constants": res["constants"], "median_league": median,
                "made_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "outcome": None,
            }
        # score every unscored forecast whose week has finished
        states = week_states(storage, league.league_id, MAX_SCAN_WEEK)
        for lid, f in forecasts.items():
            if f["league"] != league.slug or f["season"] != season or f["outcome"] is not None:
                continue
            if states.get(int(f["week"])) != COMPLETE:
                continue
            rows = {r["roster_id"]: float(r.get("points") or 0)
                    for r in storage.get_matchups(league.league_id, int(f["week"]))}
            a, b = f["roster_ids"]
            if a not in rows or b not in rows:
                continue
            won = 1.0 if rows[a] > rows[b] else 0.0 if rows[a] < rows[b] else 0.5
            f["outcome"] = {"a": rows[a], "b": rows[b], "a_won": won,
                            "brier": (f["p_a"] - won) ** 2}
    ledger["summary"] = _ledger_summary(forecasts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ledger, indent=1), encoding="utf-8")
    return ledger


def _ledger_summary(forecasts: dict) -> dict:
    scored = [f for f in forecasts.values() if f.get("outcome")]
    if not scored:
        return {"scored": 0, "pending": len(forecasts)}
    brier = sum(f["outcome"]["brier"] for f in scored) / len(scored)
    bands: dict[str, dict] = {}
    for f in scored:
        fav = max(f["p_a"], 1 - f["p_a"])
        fav_won = (f["outcome"]["a_won"] == 1.0) == (f["p_a"] >= 0.5) if f["outcome"]["a_won"] != 0.5 else None
        band = "50-59" if fav < 0.6 else "60-69" if fav < 0.7 else "70-79" if fav < 0.8 else "80+"
        row = bands.setdefault(band, {"games": 0, "favourite_won": 0})
        row["games"] += 1
        if fav_won:
            row["favourite_won"] += 1
    return {"scored": len(scored), "pending": len(forecasts) - len(scored),
            "brier": round(brier, 4), "coin_flip_brier": 0.25,
            "beats_coin_flip": brier < 0.25, "by_band": bands}


# ------------------------------------------------------------ the week

def week_odds(storage: Storage, league: League, week: int, *,
              constants: dict | None = None, base_dir: Path | None = None) -> dict[str, dict]:
    """matchup key -> the model's result for every pair in `week`.

    Pre-kickoff only. A week in progress or complete is a result, not a
    forecast: every game then abstains with that reason, so nothing ever
    reads a Sunday-afternoon number as a prediction. The week before must
    be final too, and the constants fitted through it: its scores are this
    forecast's evidence, and a week-4 number made while week 3 was still
    being played was a forecast on half its inputs."""
    bundle = league_bundle(storage, league, week)
    if not bundle:
        return {}
    ctx = constants if constants is not None else load_constants(bundle["season"], league.slug, base_dir)
    rows = [r for r in storage.get_matchups(league.league_id, week)
            if r.get("matchup_id") is not None]
    pairs: dict[int, list[dict]] = {}
    for r in rows:
        pairs.setdefault(r["matchup_id"], []).append(r)
    state = bundle["states"].get(week)
    prior_done = week <= 1 or bundle["states"].get(week - 1) == COMPLETE
    fitted = max((ctx or {}).get("weeks") or [0], default=0)
    out: dict[str, dict] = {}
    for _mid, pair in sorted(pairs.items()):
        if len(pair) != 2:
            continue
        pair.sort(key=lambda r: r["roster_id"])
        a, b = pair[0]["roster_id"], pair[1]["roster_id"]
        key = matchup_key(week, [a, b])
        if ctx is None:
            out[key] = h2h_model.abstain("no fitted constants on file for this season", {})
        elif not prior_done:
            out[key] = h2h_model.abstain(
                f"week {week - 1} has not finished: its scores are part of this "
                "forecast's evidence", ctx)
        elif ctx.get("weeks") and fitted < week - 1:
            out[key] = h2h_model.abstain(
                f"the constants are fitted through week {fitted}; rerun "
                "scripts/derive_h2h_constants.py", ctx)
        elif state in (IN_PROGRESS, COMPLETE):
            out[key] = h2h_model.abstain(
                f"week {week} is {'over' if state == COMPLETE else 'in progress'}: "
                "a result, not a forecast", ctx)
        else:
            out[key] = h2h_model.win_probability(bundle["teams"][a], bundle["teams"][b], ctx)
        out[key]["roster_ids"] = [a, b]
    return out
