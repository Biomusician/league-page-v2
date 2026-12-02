"""Worst Ball player VALUE (retrospective) and the wb-forecast-0.1 forecaster.

Private research (tranche-3 Specialist D; scratch report D_forecast.md). The
ROADMAP rejects published projections (#31); nothing here is a league fact
and nothing here writes score tables. Points are the linear fast path
(`calibration.fast_score`), which tests hold to the engine.

VALUE (retrospective, what a season-long roster spot was worth):
  appearance       an eligible appearance (`Rec.played`)
  PPA              Worst Ball points per appearance
  scheduled weeks  every week from week 1 in which his team played, so a
                   late call-up's early weeks count as misses (DST: its games)
  shrunk PPA       (n*PPA + k*mu) / (n + k), k and mu per position: k is
                   within-player per-game variance / between-player variance
                   of true PPA (method of moments, `fit_prior`), mu the mean of
                   usage-pool appearances. K_PTS are the study's 2022-24 values.
  reliability      n / (n + k): the share of the shrunk number from his games
  replacement R    draft-style, but from the season's REALISED points and usage
                   (so VALUE is retrospective, never a pre-draft number): rank regulars (usage pool
                   in at least half the weeks) by shrunk PPA, fill 12-team
                   starters plus 12 FLEX greedily, R = mean of the next 3
  VALUE            (appearances / scheduled weeks) x (shrunk PPA - R), per
                   scheduled week; a missed week is worth 0 because you start
                   the replacement

wb-forecast-0.1 (next week, per player; `forecast_week_v01`):
  1. season weights 1 / 0.5 / 0.25 (this season, last, two back; older 0)
  2. PPA_hat = (sum w*pts + k*base) / (sum w + k); base = mean usage-pool
     appearance at the position, last season + this season to date
  3. DST uses the same shrunk path (the environment model needs opponents,
     which Recs do not carry; see the report)
  4. availability = (appeared + 5*base_rate) / (n + 5) from a table keyed by
     (played his team's last game, appearances in its last 3, roster status
     the previous week), fitted ONLY on the two seasons before the target
  5. 80% interval = PPA_hat + [q10, q90] of residuals (actual - PPA_hat) from
     rolling forecasts over the same two earlier seasons
Only records strictly before (season, week) are read; a leakage test proves
that later records and later roster statuses cannot change a forecast.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass

from leaguepage.worstball import calibration as cb
from leaguepage.worstball.forecast import ForecastError

METHOD = "wb-forecast-0.1"
POSITIONS = cb.POSITIONS
SLOTS = cb.SLOTS_12
FLEX_POS = ("RB", "WR", "TE")
REPLACEMENT_DEPTH = 3
# EB prior strength in games, 2022-24 usage-pool player-seasons under balanced v0.4 (study defaults)
K_PTS = {"QB": 7.1, "RB": 23.4, "WR": 26.5, "TE": 104.6, "K": 20.3, "DEF": 29.0}
SEASON_W = (1.0, 0.5, 0.25)
HISTORY_SEASONS = 4          # a target's fit seasons (two back) need their own two seasons of history
AVAIL_M = 5.0
MIN_RESIDUALS = 30
AVAIL_STATUSES = ("ACT", "INA", "RES")
# Fallbacks used ONLY when the records hold no earlier season to fit on; fitted on 2022-24 in the
# study, so they are earlier than any 2025+ target. Evidence says when a fallback was used.
DEFAULT_AVAIL_BASE = 0.731
DEFAULT_AVAIL_TABLE = {
    (True, 3, "ACT"): (5424, 5982), (True, 2, "ACT"): (1214, 1498), (True, 1, "ACT"): (856, 1110),
    (True, 3, "OTHER"): (441, 466), (True, 2, "OTHER"): (47, 61), (True, 1, "OTHER"): (19, 35),
    (False, 2, "ACT"): (170, 287), (False, 1, "ACT"): (202, 443), (False, 0, "ACT"): (96, 334),
    (False, 2, "INA"): (106, 254), (False, 1, "INA"): (73, 246), (False, 0, "INA"): (63, 224),
    (False, 2, "RES"): (1, 82), (False, 1, "RES"): (1, 121), (False, 0, "RES"): (32, 448),
    (False, 2, "OTHER"): (24, 61), (False, 1, "OTHER"): (30, 129), (False, 0, "OTHER"): (38, 312),
}
DEFAULT_RESID_Q = {
    "QB": {"q10": -11.4, "q25": -5.3, "q75": 5.4, "q90": 10.5},
    "RB": {"q10": -8.1, "q25": -2.6, "q75": 4.0, "q90": 7.4},
    "WR": {"q10": -7.2, "q25": -2.8, "q75": 3.3, "q90": 6.2},
    "TE": {"q10": -5.0, "q25": -1.7, "q75": 2.3, "q90": 4.3},
    "K": {"q10": -3.0, "q25": -1.7, "q75": 1.3, "q90": 3.5},
    "DEF": {"q10": -5.7, "q25": -2.8, "q75": 3.3, "q90": 5.6},
}
FG_MISS = ("fg_miss_0_29", "fg_miss_30_39", "fg_miss_40_49", "fg_miss_50_59", "fg_miss_60_plus")


class ValuationError(RuntimeError):
    pass


def _pool_keys(recs) -> set:
    """(season, week, pid, pos) for every usage-pool appearance."""
    return {(s, w, r.pid, pos) for (s, w), pm in cb.pools(recs).items() for pos, rows in pm.items() for r in rows}


# --- priors ----------------------------------------------------------------------

def fit_prior(recs, coefs: dict, seasons, min_apps: int = 4) -> dict:
    """pos -> {"k", "mu", "player_seasons"} by method of moments over usage-pool
    player-seasons with at least `min_apps` appearances."""
    groups: dict = defaultdict(list)
    for (s, w), pm in cb.pools([r for r in recs if r.season in set(seasons)]).items():
        for pos, rows in pm.items():
            for r in rows:
                groups[(pos, r.pid, s)].append(cb.fast_score(r, coefs))
    out = {}
    for pos in POSITIONS:
        g = [v for (p, _, _), v in groups.items() if p == pos and len(v) >= min_apps]
        if len(g) < 2:
            continue
        within = sum(sum((x - statistics.fmean(v)) ** 2 for x in v) for v in g) / sum(len(v) - 1 for v in g)
        tau2 = statistics.pvariance([statistics.fmean(v) for v in g]) - statistics.fmean([within / len(v) for v in g])
        out[pos] = {"k": within / max(tau2, 1e-6), "mu": statistics.fmean([x for v in g for x in v]),
                    "player_seasons": len(g)}
    return out


def default_prior(recs, coefs: dict, seasons) -> dict:
    """The study's k (K_PTS) with mu = mean usage-pool appearance over `seasons` in `recs`."""
    pts: dict = defaultdict(list)
    for (s, w), pm in cb.pools([r for r in recs if r.season in set(seasons)]).items():
        for pos, rows in pm.items():
            pts[pos] += [cb.fast_score(r, coefs) for r in rows]
    return {pos: {"k": K_PTS[pos], "mu": statistics.fmean(pts[pos]) if pts[pos] else 0.0, "player_seasons": None}
            for pos in POSITIONS}


# --- retrospective VALUE -----------------------------------------------------------

def scheduled_weeks(rows, team_weeks: dict, pos: str) -> int:
    """Weeks from week 1 in which his team played. rows: all his Recs this season
    (played or not); a week without a Rec takes the team of his nearest Rec."""
    if pos == "DEF":
        return len(team_weeks.get(rows[0].team, ())) or len(rows)
    by_week = {r.week: r for r in rows}
    n = 0
    for w in sorted(set().union(*team_weeks.values())) if team_weeks else []:
        r = by_week.get(w)
        team = r.team if r else min(rows, key=lambda x: (abs(x.week - w), x.week)).team
        if (r is not None and r.played) or w in team_weeks.get(team, ()):
            n += 1
    return max(n, sum(1 for r in rows if r.played))


def replacement_levels(rows: list[dict], n_weeks: int, prior: dict) -> dict:
    """Draft-style season replacement level per position, in shrunk-PPA units."""
    reg = [r for r in rows if r["pool_apps"] >= n_weeks / 2]
    rem, started = {}, {}
    for p in POSITIONS:
        rp = sorted((r for r in reg if r["pos"] == p), key=lambda r: (-r["shrunk"], r["pid"]))
        started[p], rem[p] = rp[:SLOTS[p]], rp[SLOTS[p]:]
    flex = sorted((r for p in FLEX_POS for r in rem[p]), key=lambda r: (-r["shrunk"], r["pid"]))[:cb.FLEX_N]
    for r in flex:
        rem[r["pos"]].remove(r)
    out = {}
    for p in POSITIONS:
        if rem[p]:
            out[p] = statistics.fmean(r["shrunk"] for r in rem[p][:REPLACEMENT_DEPTH])
        elif started[p]:
            out[p] = min(r["shrunk"] for r in started[p])
        else:
            out[p] = prior.get(p, {}).get("mu", 0.0)
    return out


def season_value(recs, coefs: dict, season: int, through_week: int = 99, prior: dict | None = None) -> dict:
    """Every player with an eligible appearance in `season` up to `through_week`.
    Returns {"rows", "replacement", "prior", "weeks"}; rows sorted by VALUE, each
    carrying its played Recs under "_apps" for breakdowns."""
    cur = [r for r in recs if r.season == season and r.week <= through_week]
    if not cur:
        raise ValuationError(f"no {season} records through week {through_week}")
    prior = prior or default_prior(cur, coefs, [season])
    weeks = sorted({r.week for r in cur})
    team_weeks: dict = defaultdict(set)
    for r in cur:
        if r.pos == "DEF":
            team_weeks[r.team].add(r.week)
    pool = _pool_keys(cur)
    by: dict = defaultdict(list)
    for r in cur:
        by[(r.pid, r.pos)].append(r)
    rows = []
    for (pid, pos), rs in by.items():
        rs.sort(key=lambda r: r.week)
        apps = [r for r in rs if r.played]
        if not apps or pos not in prior:
            continue
        pts = [cb.fast_score(r, coefs) for r in apps]
        n, k, mu = len(apps), prior[pos]["k"], prior[pos]["mu"]
        ppa = statistics.fmean(pts)
        sched = scheduled_weeks(rs, team_weeks, pos)
        rows.append({"pid": pid, "name": rs[-1].name, "pos": pos, "team": rs[-1].team, "apps": n,
                     "scheduled": sched, "availability": n / sched, "ppa": ppa, "total": sum(pts),
                     "shrunk": (n * ppa + k * mu) / (n + k), "reliability": n / (n + k),
                     "pool_apps": sum((season, r.week, pid, pos) in pool for r in apps), "_apps": apps})
    repl = replacement_levels(rows, len(weeks), prior)
    for r in rows:
        r["replacement"] = repl[r["pos"]]
        r["value"] = r["availability"] * (r["shrunk"] - repl[r["pos"]])
    rows.sort(key=lambda r: (-r["value"], r["name"], r["pid"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return {"rows": rows, "replacement": repl, "prior": prior, "weeks": weeks}


def assign_tiers(rows: list[dict], gap_fraction: float = 0.1, depth: int = 36) -> None:
    """Within each position, by VALUE: a new tier starts where the drop to the
    next player is at least `gap_fraction` of the spread between the position's
    1st and 24th player. Beyond `depth`, or at or below replacement, the tier is
    "below" (nobody needs to be told apart there). Sets pos_rank and tier."""
    for pos in POSITIONS:
        pr = sorted((r for r in rows if r["pos"] == pos), key=lambda r: (-r["value"], r["name"], r["pid"]))
        if not pr:
            continue
        spread = pr[0]["value"] - pr[min(23, len(pr) - 1)]["value"]
        gap = max(gap_fraction * spread, 1e-9)
        tier = 1
        for i, r in enumerate(pr):
            r["pos_rank"] = i + 1
            if i and pr[i - 1]["value"] - r["value"] >= gap:
                tier += 1
            r["tier"] = tier if (i < depth and r["value"] > 0) else "below"


def category_per_appearance(apps, coefs: dict, cat_of: dict) -> dict:
    """category -> mean points per appearance (rule_id -> category from the ruleset)."""
    tot: dict = defaultdict(float)
    for r in apps:
        for k, v in r.q.items():
            if k in cat_of:
                tot[cat_of[k]] += coefs.get(k, 0.0) * (v or 0)
    return {c: t / len(apps) for c, t in tot.items()} if apps else {}


def _q(r, k):
    return r.q.get(k) or 0


def opportunity_profile(apps, pos: str) -> list[tuple[str, float]]:
    """(label, mean per appearance) for the volume that position is credited with."""
    if not apps:
        return []
    n = len(apps)

    def m(f):
        return sum(f(r) for r in apps) / n
    if pos == "QB":
        return [("dropbacks", m(lambda r: _q(r, "pass_attempt") + _q(r, "sack_taken"))),
                ("carries", m(lambda r: _q(r, "rush_attempt")))]
    if pos == "RB":
        return [("carries", m(lambda r: _q(r, "rush_attempt"))), ("targets", m(lambda r: _q(r, "target")))]
    if pos in ("WR", "TE"):
        return [("targets", m(lambda r: _q(r, "target"))), ("carries", m(lambda r: _q(r, "rush_attempt")))]
    if pos == "K":
        return [("FGA", m(lambda r: _q(r, "fg_made") + _q(r, "fg_blocked") + sum(_q(r, k) for k in FG_MISS))),
                ("XPA", m(lambda r: _q(r, "xp_made") + _q(r, "xp_miss") + _q(r, "xp_blocked")))]
    return [("pts allowed", m(lambda r: _q(r, "dst_points_allowed"))),
            ("yds allowed", m(lambda r: _q(r, "dst_yards_allowed")))]


# --- wb-forecast-0.1 -----------------------------------------------------------------

@dataclass
class _App:
    season: int
    week: int
    pos: str
    team: str
    pts: float
    pool: bool


def season_weight(age: int) -> float:
    return SEASON_W[age] if 0 <= age < len(SEASON_W) else 0.0


def shrunk_ppa(hist, season: int, base: float, k: float) -> tuple[float, float]:
    """(PPA_hat, weighted appearances) from appearances `hist` before the target."""
    s = w = 0.0
    for a in hist:
        x = season_weight(season - a.season)
        s += x * a.pts
        w += x
    return (s + k * base) / (w + k), w


def availability_key(last3: list, status) -> tuple:
    """last3: did he appear in each of his team's last 3 games (most recent
    first; None when the team had no such game). status: his weekly-roster
    status the previous week, or None when no roster data was supplied."""
    st = "UNKNOWN" if status is None else (status if status in AVAIL_STATUSES else "OTHER")
    seen = [x for x in last3 if x is not None]
    return (bool(seen and seen[0]), sum(1 for x in seen if x), st)


def availability_prob(key, table: dict, prior: float, m: float = AVAIL_M) -> float:
    a, n = table.get(key, (0, 0))
    return (a + m * prior) / (n + m)


def _relevant(h, season: int, pos: str) -> bool:
    """Fantasy-relevant before the week: a usage-pool appearance among his last
    3 (this season or last); every K and DST is relevant."""
    recent = [a for a in h if a.season >= season - 1][-3:]
    return bool(recent) and (pos in ("K", "DEF") or any(a.pool for a in recent))


def _bases(pool_hist: dict, season: int) -> dict:
    out = {}
    for pos, v in pool_hist.items():
        x = [p for s, p in v if s >= season - 1]
        if x:
            out[pos] = statistics.fmean(x)
    return out


def _quantiles(res: list[float]) -> dict:
    s = sorted(res)
    return {q: s[int(len(s) * x)] for q, x in (("q10", .10), ("q25", .25), ("q75", .75), ("q90", .90))}


def _collapse_status(table: dict) -> dict:
    """The default table without its status dimension (for callers with no roster data)."""
    out: dict = defaultdict(lambda: [0, 0])
    for (last, n3, _st), (a, n) in table.items():
        out[(last, n3, "UNKNOWN")][0] += a
        out[(last, n3, "UNKNOWN")][1] += n
    return {k: tuple(v) for k, v in out.items()}


def forecast_week_v01(recs, coefs: dict, season: int, week: int, *, status: dict | None = None,
                      teams_playing: set | None = None, k: dict | None = None,
                      replacement: dict | None = None) -> list[dict]:
    """Rows in `forecast.record_batch` format, method wb-forecast-0.1.

    recs: Recs of this season and earlier ones (up to HISTORY_SEASONS back);
    anything at or after (season, week) is dropped before use.
    status: (season, week, gsis) -> (roster status, team) from the weekly
    rosters; only (season', week' - 1) entries for weeks up to the target are
    read, i.e. the previous week's roster. teams_playing: teams with a game in
    the target week (the schedule, known in advance); None forecasts everyone.
    replacement: pos -> R_pos (trailing, no hindsight) adds value_per_week."""
    k = k or K_PTS
    past = [r for r in recs if (r.season, r.week) < (season, week) and r.season >= season - HISTORY_SEASONS]
    if not any(r.season == season for r in past):
        raise ForecastError(f"no {season} data before week {week}")
    fit_seasons = {season - 1, season - 2}
    by_week: dict = defaultdict(list)
    for r in past:
        by_week[(r.season, r.week)].append(r)
    hist: dict = defaultdict(list)          # pid -> [_App], oldest first
    pool_hist: dict = defaultdict(list)     # pos -> [(season, pts)]
    team_weeks: dict = defaultdict(list)    # (season, team) -> weeks played, ascending
    last_team, last_name = {}, {}
    resid: dict = defaultdict(list)
    avail_rows = []

    def team_for(pid, s, w):
        if status is not None:
            t = status.get((s, w - 1, pid), (None, None))[1]
            if t:
                return t
        return last_team[pid]

    def avail_key(pid, s, w, team):
        prev = [x for x in team_weeks[(s, team)] if x < w][-3:][::-1]
        mine = {a.week for a in hist[pid] if a.season == s}
        last3 = [x in mine for x in prev] + [None] * (3 - len(prev))
        st = None if status is None else status.get((s, w - 1, pid), ("", None))[0]
        return availability_key(last3, st)

    for (s, w) in sorted(by_week):
        rows = by_week[(s, w)]
        pool = {(r.pid, r.pos) for pm in cb.pools(rows).values() for rs in pm.values() for r in rs}
        if s in fit_seasons:
            base = _bases(pool_hist, s)
            for r in rows:
                if not r.played or r.pos not in base:
                    continue
                h = [a for a in hist.get(r.pid, ()) if a.season >= s - 2]
                if r.pos != "DEF" and not (h and _relevant(h, s, r.pos)):
                    continue
                f, _ = shrunk_ppa(h, s, base[r.pos], k[r.pos])
                resid[r.pos].append(cb.fast_score(r, coefs) - f)
            playing = {r.team for r in rows if r.pos == "DEF"}
            appeared = {r.pid for r in rows if r.played}
            for pid, h in hist.items():
                last = h[-1]
                if last.season != s or last.pos == "DEF" or not _relevant(h, s, last.pos):
                    continue
                team = team_for(pid, s, w)
                if team in playing:
                    avail_rows.append((avail_key(pid, s, w, team), pid in appeared))
        for r in rows:
            last_team[r.pid], last_name[r.pid] = r.team, r.name
            if r.played:
                hist[r.pid].append(_App(s, w, r.pos, r.team, cb.fast_score(r, coefs), (r.pid, r.pos) in pool))
                if (r.pid, r.pos) in pool:
                    pool_hist[r.pos].append((s, cb.fast_score(r, coefs)))
            if r.pos == "DEF":
                team_weeks[(s, r.team)].append(w)

    fit_label = "-".join(str(x) for x in sorted(fit_seasons))
    if avail_rows:
        table: dict = defaultdict(lambda: [0, 0])
        for key, y in avail_rows:
            table[key][0] += int(y)
            table[key][1] += 1
        table = {kk: tuple(v) for kk, v in table.items()}
        avail_base = statistics.fmean(int(y) for _, y in avail_rows)
        avail_fit = f"{fit_label} ({len(avail_rows)} rows)"
    else:
        table = DEFAULT_AVAIL_TABLE if status is not None else _collapse_status(DEFAULT_AVAIL_TABLE)
        avail_base, avail_fit = DEFAULT_AVAIL_BASE, "default (study, 2022-24)"
    quant, q_fit = {}, {}
    for pos in POSITIONS:
        if len(resid[pos]) >= MIN_RESIDUALS:
            quant[pos], q_fit[pos] = _quantiles(resid[pos]), f"{fit_label} ({len(resid[pos])} residuals)"
        else:
            quant[pos], q_fit[pos] = DEFAULT_RESID_Q[pos], "default (study, 2023-24)"

    base = _bases(pool_hist, season)
    out: dict = {}
    for pid, h in hist.items():
        last = h[-1]
        pos = last.pos
        if last.season != season or pos not in base or not _relevant(h, season, pos):
            continue
        team = team_for(pid, season, week)
        if teams_playing is not None and team not in teams_playing:
            continue
        hw = [a for a in h if a.season >= season - 2]
        ppa, wsum = shrunk_ppa(hw, season, base[pos], k[pos])
        if pos == "DEF":
            p, key, cell_n = 1.0, None, None
        else:
            key = avail_key(pid, season, week, team)
            p, cell_n = availability_prob(key, table, avail_base), table.get(key, (0, 0))[1]
        q = quant[pos]
        ev = {"method": METHOD, "appearances": sum(1 for a in h if a.season == season),
              "prior_appearances": sum(1 for a in hw if a.season < season),
              "weighted_appearances": round(wsum, 2), "reliability": round(wsum / (wsum + k[pos]), 3),
              "k": k[pos], "position_base": round(base[pos], 2),
              "availability_cell": list(key) if key else "DST: plays when its team plays",
              "availability_cell_n": cell_n, "availability_fit": avail_fit, "interval_fit": q_fit[pos],
              "low50": round(ppa + q["q25"], 2), "high50": round(ppa + q["q75"], 2)}
        if replacement and pos in replacement:
            ev["replacement"] = round(replacement[pos], 2)
            ev["value_per_week"] = round(p * (ppa - replacement[pos]), 2)
        out[pid] = {"gsis_id": pid, "name": last_name[pid], "position": pos, "team": team,
                    "p_available": round(p, 4), "expected_if_plays": round(ppa, 2),
                    "expected_per_week": round(p * ppa, 2), "low80": round(ppa + q["q10"], 2),
                    "high80": round(ppa + q["q90"], 2), "evidence": ev}
    return sorted(out.values(), key=lambda x: (x["position"], -x["expected_per_week"], x["name"]))
