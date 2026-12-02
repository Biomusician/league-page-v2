"""Historical calibration of Worst Ball scoring against conventional half-PPR.

Method (recon F, written down before any tuning; docs/worstball/CALIBRATION.md):

Population. Every regular-season player-game with a stats row, scored by the
real engine, plus every DST team-game. Fantasy-relevant starters are chosen
by OPPORTUNITY, not outcome: each week the usage pool is QB top 32 by
dropbacks+carries, RB top 48 by carries+targets, WR top 72 and TE top 36 by
targets, every K with an attempt, every DST.

Hindsight positional balance (labelled HINDSIGHT). In a 12-team league each
week starts the best 12 QB, 24 RB, 24 WR, 12 TE, 12 K, 12 DST from the pool,
then FLEX = the next best 12 RB/WR/TE. Replacement = the best pool player at
the position not started. VOR = score - replacement, summed per position.

No hindsight. A simulated snake draft per season ranks players by their
PREVIOUS season's Worst Ball points per game (so 2022 only trains), teams
start automatic optimal lineups each week from players who actually played,
and team-level spread, matchup margins and predictability are measured on
games the draft could not see.

Exactness. The engine's per-rule quantities are extracted once per line;
any ruleset's score is then sum(coefficient x quantity). For the baseline
and every candidate this fast path is asserted equal to the engine on every
line before any metric is reported.
"""
from __future__ import annotations

import math
import random
import statistics
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from leaguepage.nfl_stats import normalize as nz
from leaguepage.worstball import eligibility as el
from leaguepage.worstball import mirror, rules, scoring
from leaguepage.worstball import stats as st
from leaguepage.worstball import vacancy as vc

POSITIONS = ("QB", "RB", "WR", "TE", "K", "DEF")
SLOTS_12 = {"QB": 12, "RB": 24, "WR": 24, "TE": 12, "K": 12, "DEF": 12}
FLEX_N = 12
POS_MAP = {"FB": "RB", "HB": "RB"}


@dataclass
class Rec:
    season: int
    week: int
    pos: str
    pid: str
    name: str
    team: str
    q: dict            # rule_id -> quantity (None if missing)
    half_ppr: float
    usage: int
    played: bool
    complete: bool


def load_population(seasons: list[int], ruleset: rules.Ruleset, profile: str = "CHARTED") -> list[Rec]:
    ref = mirror.load_reference()
    out = []
    schedule = nz.load_schedule()
    for season in seasons:
        sd = nz.load_season(season, charted=profile != "CORE", schedule=schedule)
        weeks = sorted({int(r["week"]) for r in sd.schedule.values() if r["game_type"] == "REG"
                        and r["home_score"] not in ("", "NA")})
        for w in weeks:
            for line in nz.week_player_lines(sd, w) + nz.week_dst_lines(sd, w):
                s = scoring.score_line(line, ruleset, profile)
                if s.status == scoring.INVALID:
                    continue
                pos = "DEF" if line.entity_type == st.DST else POS_MAP.get(line.position, line.position)
                if pos not in POSITIONS:
                    continue
                q = {c.rule_id: c.quantity for c in s.contributions}
                conv = mirror.half_ppr(line, ref, kneels=tuple(line.source.get("kneels") or (0, 0)),
                                       fg_made_buckets=line.source.get("fg_made_buckets"))
                usage = vc.usage(line, pos) if pos in vc.POOL_SIZES else 1
                played = True if pos == "DEF" else el.had_opportunity(line)
                out.append(Rec(season, w, pos, line.entity_id, line.name, line.team, q, float(conv), usage, played,
                               s.status == scoring.COMPLETE))
    return out


def coefs(ruleset: rules.Ruleset) -> dict[str, float]:
    return {r.id: float(r.coefficient) for r in ruleset.rules}


def fast_score(rec: Rec, c: dict[str, float]) -> float:
    return sum(c.get(k, 0.0) * (v or 0) for k, v in rec.q.items())


def verify_fast_path(recs: list[Rec], ruleset: rules.Ruleset) -> int:
    """The float fast path must equal exact Decimal arithmetic on every line.
    This checks the arithmetic, not the engine: it relies on the engine being
    linear (each contribution is quantity x coefficient, which scoring.py and
    its tests guarantee) and on the records' quantities coming from the engine."""
    c = {r.id: r.coefficient for r in ruleset.rules}
    bad = 0
    for r in recs:
        exact = sum((c[k] * (v or 0) for k, v in r.q.items() if k in c), Decimal(0))
        if abs(float(exact) - fast_score(r, coefs(ruleset))) > 0.005:
            bad += 1
    return bad


def pools(recs: list[Rec]) -> dict:
    """(season, week) -> pos -> [Rec] usage pool of players who played."""
    by = defaultdict(lambda: defaultdict(list))
    for r in recs:
        if r.played:
            by[(r.season, r.week)][r.pos].append(r)
    out = {}
    for key, posmap in by.items():
        out[key] = {}
        for pos, rows in posmap.items():
            if pos in vc.POOL_SIZES:
                rows = sorted(rows, key=lambda r: (-r.usage, r.pid))[:vc.POOL_SIZES[pos]]
            out[key][pos] = rows
    return out


def _mean(x):
    return statistics.fmean(x) if x else float("nan")


def _pct(x, p):
    if not x:
        return float("nan")
    s = sorted(x)
    k = (len(s) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def pearson(a, b):
    if len(a) < 3:
        return float("nan")
    ma, mb = _mean(a), _mean(b)
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va == 0 or vb == 0:
        return float("nan")
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def positional_balance(pool_by_week: dict, score) -> dict:
    """HINDSIGHT weekly starters. score: Rec -> float."""
    acc = {p: defaultdict(list) for p in POSITIONS}
    flex_comp = defaultdict(int)
    vor_sum = defaultdict(float)
    for key, posmap in pool_by_week.items():
        started = {}
        remaining = {}
        for pos in POSITIONS:
            rows = sorted(posmap.get(pos, []), key=lambda r: (-score(r), r.pid))
            n = SLOTS_12[pos]
            started[pos] = rows[:n]
            remaining[pos] = rows[n:]
            sc = [score(r) for r in rows]
            acc[pos]["top12"].extend(sc[:12])
            acc[pos]["top24"].extend(sc[:24])
            acc[pos]["pool"].extend(sc)
        flex = sorted((r for p in ("RB", "WR", "TE") for r in remaining[p]), key=lambda r: (-score(r), r.pid))[:FLEX_N]
        for r in flex:
            flex_comp[r.pos] += 1
            started[r.pos].append(r)
            remaining[r.pos].remove(r)
        for pos in POSITIONS:
            rep = score(remaining[pos][0]) if remaining[pos] else (min(score(r) for r in started[pos])
                                                                    if started[pos] else 0.0)
            acc[pos]["replacement"].append(rep)
            vor = sum(score(r) - rep for r in started[pos])
            vor_sum[pos] += vor
            acc[pos]["starter"].extend(score(r) for r in started[pos])
    total_vor = sum(vor_sum.values()) or 1.0
    flex_total = sum(flex_comp.values()) or 1
    out = {}
    for pos in POSITIONS:
        a = acc[pos]
        out[pos] = {
            "top12_mean": _mean(a["top12"]), "top12_median": _pct(a["top12"], 0.5),
            "top24_mean": _mean(a["top24"]), "pool_mean": _mean(a["pool"]),
            "pool_sd": statistics.pstdev(a["pool"]) if len(a["pool"]) > 1 else float("nan"),
            "starter_sd": statistics.pstdev(a["starter"]) if len(a["starter"]) > 1 else float("nan"),
            "replacement_mean": _mean(a["replacement"]),
            "vor_share": vor_sum[pos] / total_vor,
            "negative_share_pool": sum(1 for x in a["pool"] if x < 0) / len(a["pool"]) if a["pool"] else float("nan"),
            "negative_share_starters": sum(1 for x in a["starter"] if x < 0) / len(a["starter"])
            if a["starter"] else float("nan"),
            "max": max(a["pool"]) if a["pool"] else float("nan"),
            "min": min(a["pool"]) if a["pool"] else float("nan"),
        }
    out["FLEX"] = {p: flex_comp[p] / flex_total for p in ("RB", "WR", "TE")}
    return out


def category_shares(pool_by_week: dict, ruleset: rules.Ruleset) -> dict:
    """Variance decomposition of pool scores by category: cov(category, total)/var(total), per position."""
    cat_of = {r.id: r.category for r in ruleset.rules}
    c = coefs(ruleset)
    out = {}
    for pos in POSITIONS:
        rows = [r for pm in pool_by_week.values() for r in pm.get(pos, [])]
        if len(rows) < 3:
            continue
        totals = [fast_score(r, c) for r in rows]
        mt = _mean(totals)
        var = sum((t - mt) ** 2 for t in totals) / len(totals)
        cats = {}
        for cat in rules.CATEGORIES:
            vals = [sum(c.get(k, 0) * (v or 0) for k, v in r.q.items() if cat_of.get(k) == cat) for r in rows]
            mv = _mean(vals)
            cov = sum((x - mv) * (t - mt) for x, t in zip(vals, totals)) / len(totals)
            cats[cat] = {"mean": mv, "variance_share": cov / var if var else float("nan")}
        out[pos] = cats
    return out


def correlation_with_half_ppr(pool_by_week: dict, score) -> dict:
    out = {}
    for pos in POSITIONS:
        rows = [r for pm in pool_by_week.values() for r in pm.get(pos, [])]
        out[pos] = pearson([score(r) for r in rows], [r.half_ppr for r in rows])
    return out


def stability(recs: list[Rec], score, min_games: int = 8) -> dict:
    """Season-to-season correlation of player points per game (same player, consecutive seasons)."""
    per = defaultdict(list)
    for r in recs:
        if r.played:
            per[(r.pid, r.pos, r.season)].append(score(r))
    ppg = {k: _mean(v) for k, v in per.items() if len(v) >= min_games}
    out = {}
    for pos in POSITIONS:
        a, b = [], []
        for (pid, p, s), v in ppg.items():
            if p == pos and (pid, p, s + 1) in ppg:
                a.append(v)
                b.append(ppg[(pid, p, s + 1)])
        out[pos] = {"pairs": len(a), "r": pearson(a, b)}
    return out


# --- simulated leagues (no hindsight) -------------------------------------------

ROSTER_TEMPLATE = {"QB": 2, "RB": 5, "WR": 5, "TE": 2, "K": 1, "DEF": 1}
LINEUP = ("QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "K", "DEF")
ELIG = {"QB": ("QB",), "RB": ("RB",), "WR": ("WR",), "TE": ("TE",), "FLEX": ("RB", "WR", "TE"),
        "K": ("K",), "DEF": ("DEF",)}


def draft_board(recs: list[Rec], season: int, score, min_pool_weeks: int = 6) -> dict:
    """(pid, pos) -> prior-season Worst Ball points per game, for players who were
    in the weekly usage pool at least `min_pool_weeks` times last season. A real
    manager drafts players who will play; ranking every part-timer by ppg would
    draft backups who are then rarely eligible."""
    prior = defaultdict(list)
    for key, posmap in pools([r for r in recs if r.season == season - 1]).items():
        for pos, rows in posmap.items():
            for r in rows:
                prior[(r.pid, r.pos)].append(score(r))
    return {k: _mean(v) for k, v in prior.items() if len(v) >= min_pool_weeks}


def draft(prior_ppg: dict, n_teams: int = 12, rng: random.Random | None = None,
          board_noise: float = 0.0) -> list[list[tuple]]:
    """Snake draft by prior-season points per game, filling a fixed template.
    prior_ppg: (pid, pos) -> ppg. Ties and order are seeded for reproducibility.

    With board_noise = 0 every seed drafts the same 12 rosters (only the seat
    order is shuffled), so N simulated leagues are one draft relabelled N
    times (tranche-3 Specialist H). board_noise > 0 adds seeded Gaussian noise
    (that SD, in points per game) to every board value, so each league drafts
    distinct rosters (Specialist B used 2.0 against a board SD of about 2.6)."""
    rng = rng or random.Random(0)
    values = ({k: v + rng.gauss(0.0, board_noise) for k, v in sorted(prior_ppg.items())}
              if board_noise else prior_ppg)
    board = sorted(values.items(), key=lambda kv: (-kv[1], kv[0]))
    teams = [[] for _ in range(n_teams)]
    need = [dict(ROSTER_TEMPLATE) for _ in range(n_teams)]
    order = list(range(n_teams))
    rng.shuffle(order)
    taken = set()
    rounds = sum(ROSTER_TEMPLATE.values())
    for rnd in range(rounds):
        seq = order if rnd % 2 == 0 else list(reversed(order))
        for t in seq:
            for (pid, pos), _ in board:
                if (pid, pos) in taken or need[t].get(pos, 0) <= 0:
                    continue
                taken.add((pid, pos))
                need[t][pos] -= 1
                teams[t].append((pid, pos))
                break
    return teams


def played_minimums(players: dict, score) -> dict:
    """Policy C's input as production computes it: the worst score of anyone
    who PLAYED at each position that week (not just the usage pool)."""
    worst: dict = {}
    for (pid, pos), r in players.items():
        if r.played:
            v = round(score(r), 2)
            if pos not in worst or v < worst[pos]:
                worst[pos] = v
    return {p: (Decimal(str(v)), "") for p, v in worst.items()}


def simulate_season(recs: list[Rec], season: int, score, *, n_teams: int = 12, leagues: int = 20,
                    vacancy_policy: dict | None = None, seed: int = 1, streaming: bool = False,
                    objective: str = "filled_first", board_noise: float = 0.0) -> dict:
    """Draft on season-1 ppg, play season with automatic lineups. Returns team-week metrics.

    Vacancies cost what production charges (policy C over everyone who played,
    passed to the optimizer as in weekly.py). streaming=True fills an empty
    slot each week with the best undrafted player who played, ranked WITHOUT
    hindsight (prior-season board value, else season-to-date mean): vacancies
    otherwise dominate simulated team variance and hide what the scoring does."""
    from leaguepage.worstball import lineup as lu
    prior_ppg = draft_board(recs, season, score)
    by_week = defaultdict(dict)
    for r in recs:
        if r.season == season:
            by_week[r.week][(r.pid, r.pos)] = r
    pool_by_week = pools([r for r in recs if r.season == season])
    vacancy_policy = vacancy_policy or {"policy": "C", "margin": "2.00", "fallback": "-15.00"}
    # policy G charges one value per connected slot group, as weekly.compute_week does
    slot_pos = vc.slot_groups(ELIG) if vacancy_policy.get("policy") == "G" else ELIG
    team_scores, margins, pos_contrib, vacancies = [], [], defaultdict(list), 0
    slots_filled = 0
    rng = random.Random(seed)
    for lg in range(leagues):
        teams = draft(prior_ppg, n_teams, random.Random(seed * 1000 + lg), board_noise=board_noise)
        drafted = {key for roster in teams for key in roster}
        to_date: dict = defaultdict(list)
        for week, players in sorted(by_week.items()):
            mins = played_minimums(players, score)
            rules_v = {s: vc.vacancy_rule(s, slot_pos[s], vacancy_policy, mins) for s in set(LINEUP)}
            costs = {s: r.points for s, r in rules_v.items()}
            # every undrafted player with a line this week, ranked by prior-season board value, else
            # season-to-date mean: whether he gets an opportunity this week is NOT known to the picker
            free = sorted((k for k in players if k not in drafted),
                          key=lambda k: (-prior_ppg.get(k, _mean(to_date[k]) if to_date[k] else -1e9), k))
            week_totals = []
            for roster in teams:
                cands = []
                for pid, pos in roster:
                    r = players.get((pid, pos))
                    if r is None or not r.played:
                        continue
                    cands.append(lu.Candidate(f"{pid}|{pos}", (pos,), Decimal(str(round(score(r), 2)))))
                lineup = lu.optimal_lineup(LINEUP, cands, ELIG, vacancy_points=costs, objective=objective)
                if streaming and lineup.vacancies:
                    for i in lineup.vacancies:
                        pick = next((k for k in free if k[1] in ELIG[LINEUP[i]]), None)
                        if pick is not None:
                            free.remove(pick)
                            if players[pick].played:       # a pick who did not play leaves the slot empty
                                cands.append(lu.Candidate(f"{pick[0]}|{pick[1]}", (pick[1],),
                                                          Decimal(str(round(score(players[pick]), 2)))))
                    lineup = lu.optimal_lineup(LINEUP, cands, ELIG, vacancy_points=costs, objective=objective)
                total = float(lineup.points) + sum(float(rules_v[LINEUP[i]].points) for i in lineup.vacancies)
                vacancies += len(lineup.vacancies)
                slots_filled += lineup.filled
                for slot, sid in zip(LINEUP, lineup.starters):
                    if sid:
                        pos = sid.split("|")[1]
                        pos_contrib[pos].append(float(next(c.points for c in cands if c.player_id == sid)))
                week_totals.append(total)
            team_scores.extend(week_totals)
            for k, r in players.items():
                if r.played:
                    to_date[k].append(score(r))
            idx = list(range(n_teams))
            rng.shuffle(idx)
            for i in range(0, n_teams - 1, 2):
                margins.append(abs(week_totals[idx[i]] - week_totals[idx[i + 1]]))
    return {
        "team_week_mean": _mean(team_scores), "team_week_sd": statistics.pstdev(team_scores),
        "margin_median": _pct(margins, 0.5), "close_le1": sum(1 for m in margins if m <= 1) / len(margins),
        "close_le2": sum(1 for m in margins if m <= 2) / len(margins),
        "vacancy_rate": vacancies / (vacancies + slots_filled),
        "starter_sd_by_pos": {p: statistics.pstdev(v) for p, v in pos_contrib.items() if len(v) > 1},
    }


def predictability(recs: list[Rec], score, seasons: list[int]) -> dict:
    """Corr of a player's season-to-date average (>= 3 prior games) with his
    week-w score, for usage-pool players. No future information is used."""
    out = {}
    pool_by_week = pools(recs)
    played = defaultdict(list)
    for r in recs:
        if r.played and r.season in seasons:
            played[(r.season, r.week, r.pos)].append(r)
    for pos in POSITIONS:
        a, b = [], []
        hist = defaultdict(list)
        for key in sorted(k for k in pool_by_week if k[0] in seasons):
            season, week = key
            for r in pool_by_week[key].get(pos, []):
                h = hist[(r.pid, season)]
                if len(h) >= 3:
                    a.append(_mean(h))
                    b.append(score(r))
            for r in played[(season, week, pos)]:
                hist[(r.pid, season)].append(score(r))
        out[pos] = pearson(a, b)
    return out


def empty_roster_exploit(recs: list[Rec], season: int, score, policy: dict, n_teams: int = 12,
                         leagues: int = 10) -> float:
    """Win rate of a team that rosters only players who never play (every slot vacant)
    against normally drafted teams, under a vacancy policy."""
    from leaguepage.worstball import lineup as lu
    pool_by_week = pools([r for r in recs if r.season == season])
    prior_ppg = draft_board(recs, season, score)
    by_week = defaultdict(dict)
    for r in recs:
        if r.season == season:
            by_week[r.week][(r.pid, r.pos)] = r
    wins = games = 0
    for lg in range(leagues):
        teams = draft(prior_ppg, n_teams, random.Random(77 + lg))
        for week, players in sorted(by_week.items()):
            mins = played_minimums(players, score)
            rv = {s: vc.vacancy_rule(s, ELIG[s], policy, mins) for s in set(LINEUP)}
            empty_total = sum(float(rv[s].points) for s in LINEUP)
            forfeit = any(rv[s].forfeit for s in LINEUP)
            for roster in teams:
                cands = [lu.Candidate(f"{pid}|{pos}", (pos,), Decimal(str(round(score(players[(pid, pos)]), 2))))
                         for pid, pos in roster if (pid, pos) in players and players[(pid, pos)].played]
                lineup = lu.optimal_lineup(LINEUP, cands, ELIG, vacancy_points={s: r.points for s, r in rv.items()})
                total = float(lineup.points) + sum(float(rv[LINEUP[i]].points) for i in lineup.vacancies)
                opp_forfeit = bool(lineup.vacancies) and forfeit
                games += 1
                if not forfeit and (empty_total > total or opp_forfeit):
                    wins += 1
    return wins / games if games else float("nan")
