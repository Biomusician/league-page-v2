"""Scoring-candidate laboratory: excitement, clarity and gradeability metrics.

The frozen evaluation framework (evaluation.py, approved 2026-12-02) decides
whether a ruleset plays as Worst Ball should. This module measures three
things the framework does not, so candidates can be compared on them:

  excitement    how often a matchup is still open late, how often the
                favourite loses, how much of a score comes from swing events
  clarity       how many rules a manager has to hold in their head, how
                round the numbers are, how many lines explain a typical score
  gradeability  whether a score is final when the box score is (no charted
                stats), and whether the controlled comparisons still hold

Nothing here is gating and nothing here is pinned by the framework. Every
candidate is a coefficient vector over Balanced v0.4's rule ids, so the
population's per-rule quantities (calibration.load_population with Balanced
v0.4) score any candidate exactly by the linear fast path.
"""
from __future__ import annotations

import datetime as dt
import random
import statistics
from collections import defaultdict
from decimal import Decimal

from leaguepage.worstball import acceptance
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import lineup as lu
from leaguepage.worstball import rules
from leaguepage.worstball import vacancy as vc

# Stats whose quantity is the sum or difference of other scored stats. A
# ruleset that scores both sides of one of these says the same thing twice
# (a pass attempt is a completion or an incompletion), which a manager has to
# net out in their head.
OVERLAPS = (
    ("pass_attempt", ("pass_completion", "pass_incompletion")),
    ("target", ("reception", "target_no_catch")),
    ("fumble", ("fumble_lost",)),
    ("target_no_catch", ("drop", "target_uncatchable", "target_catchable_miss")),
    ("fg_made", ("fg_made_0_29", "fg_made_30_39", "fg_made_40_49", "fg_made_50_59", "fg_made_60_plus")),
)
YARD_RULES = frozenset({"pass_yard", "rush_yard", "rec_yard", "dst_yards_allowed", "dst_points_allowed"})
# rules that count something other than a discrete play: never a swing event
NOT_EVENTS = YARD_RULES | {"dst_baseline"}
SWING = 3.0          # a single event worth at least this many points is a swing event
EARLY_CUTOFF = (6, 13 * 60 + 30)   # Sunday, before 1:30 pm ET kickoffs end the "early" window


def nonzero(ruleset: rules.Ruleset) -> list:
    return [r for r in ruleset.rules if r.coefficient != 0]


YARD_UNITS = (2, 4, 5, 8, 10, 20, 25, 50, 100)


def nice(rule: rules.Rule) -> bool:
    """Half points per event. A yard (or point-allowed) rule is nice when it
    reads as half points per unit, or 1-3 whole points per 2, 4, 5, 8, 10,
    20, 25, 50 or 100 units."""
    c = abs(rule.coefficient)
    if rule.id in YARD_RULES:
        return (c * 2) % 1 == 0 or any((c * n) % 1 == 0 and 1 <= c * n <= 3 for n in YARD_UNITS)
    return (c * 2) % 1 == 0


def clarity(ruleset: rules.Ruleset, recs=None) -> dict:
    nz = nonzero(ruleset)
    ids = {r.id for r in nz}
    overlaps = [a for a, parts in OVERLAPS if a in ids and any(p in ids for p in parts)]
    out = {
        "rules": len(nz),
        "player_rules": sum(1 for r in nz if r.entity == "player"),
        "dst_rules": sum(1 for r in nz if r.entity == "dst"),
        "offense_rules": sum(1 for r in nz if r.entity == "player" and not r.id.startswith(("fg_", "xp_"))),
        "kicker_rules": sum(1 for r in nz if r.id.startswith(("fg_", "xp_"))),
        "charted_rules": sum(1 for r in nz if r.tier != "CORE"),
        "nice_share": sum(1 for r in nz if nice(r)) / len(nz),
        "not_nice": sorted(r.id for r in nz if not nice(r)),
        "distinct_values": len({abs(r.coefficient) for r in nz}),
        "overlapping_rules": overlaps,
    }
    if recs is not None:
        c = cb.coefs(ruleset)
        terms = defaultdict(list)
        for pm in cb.pools(recs).values():
            for pos, rows in pm.items():
                for r in rows:
                    terms[pos].append(sum(1 for k, v in r.q.items() if v and c.get(k)))
        out["terms_per_line"] = {p: round(statistics.fmean(v), 2) for p, v in terms.items()}
    return out


def gradeability(ruleset: rules.Ruleset) -> dict:
    charted = [r.id for r in nonzero(ruleset) if r.tier != "CORE"]
    fails = {p: [f"{x['group']}: {x['check']}" for x in acceptance.failures(ruleset, p)]
             for p in ("CHARTED", "CORE")}
    return {"charted_rules": charted, "final_at_box_score": not charted,
            "acceptance_failures": fails}


def _kickoffs(schedule: dict) -> dict:
    """(season, week, team) -> sortable kickoff key (day order, minutes)."""
    out = {}
    for g in schedule.values():
        if g.get("game_type") != "REG":
            continue
        try:
            season, week = int(g["season"]), int(g["week"])
            hh, mm = (int(x) for x in (g.get("gametime") or "13:00").split(":"))
        except (TypeError, ValueError):
            continue
        key = (g.get("gameday") or "", hh * 60 + mm)
        out[(season, week, g["home_team"])] = key
        out[(season, week, g["away_team"])] = key
    return out


def excitement(recs, season: int, score, schedule: dict, *, leagues: int = 24, n_teams: int = 12,
               seed: int = 1, board_noise: float = 2.0) -> dict:
    """Simulated leagues played the way evaluation.sim_checks plays them
    (distinct drafts with board noise, streaming, points_first, policy G; the
    draft seeds differ, so these are not the same leagues as C2/C3), keeping
    every starter so the matchup can be replayed slot by slot in kickoff
    order. Every scorer sees the same seeds, so rulesets compare fairly.

    late_flip       the team leading once Sunday's early games are in loses
    last_slot_flip  the team leading before the week's final kickoff loses
    lead_changes    leader changes across kickoff slots, per game
    upset           from week 4, the team with the lower season-to-date
                    average wins
    close           |margin| under 10% of the team-week SD
    swing_events    events worth >= SWING points each, per team-week
    """
    kick = _kickoffs(schedule)
    prior = cb.draft_board(recs, season, score)
    by_week = defaultdict(dict)
    for r in recs:
        if r.season == season:
            by_week[r.week][(r.pid, r.pos)] = r
    policy = {"policy": "G", "margin": "2.00", "fallback": "-60.00"}
    slot_pos = vc.slot_groups(cb.ELIG)
    games, team_scores, swing_counts, negative = [], [], [], 0
    rng_pair = random.Random(seed)
    for lg in range(leagues):
        teams = cb.draft(prior, n_teams, random.Random((seed + lg) * 1000 + lg), board_noise=board_noise)
        drafted = {k for t in teams for k in t}
        to_date: dict = defaultdict(list)
        season_avg = [[] for _ in teams]
        for week, players in sorted(by_week.items()):
            mins = cb.played_minimums(players, score)
            rules_v = {s: vc.vacancy_rule(s, slot_pos[s], policy, mins) for s in set(cb.LINEUP)}
            costs = {s: r.points for s, r in rules_v.items()}
            free = sorted((k for k in players if k not in drafted),
                          key=lambda k: (-prior.get(k, statistics.fmean(to_date[k]) if to_date[k] else -1e9), k))
            week_parts = []
            for roster in teams:
                cands, recs_by = [], {}
                for pid, pos in roster:
                    r = players.get((pid, pos))
                    if r is None or not r.played:
                        continue
                    sid = f"{pid}|{pos}"
                    recs_by[sid] = r
                    cands.append(lu.Candidate(sid, (pos,), Decimal(str(round(score(r), 2)))))
                lineup = lu.optimal_lineup(cb.LINEUP, cands, cb.ELIG, vacancy_points=costs, objective="points_first")
                if lineup.vacancies:
                    for i in lineup.vacancies:
                        pick = next((k for k in free if k[1] in cb.ELIG[cb.LINEUP[i]]), None)
                        if pick is not None:
                            free.remove(pick)
                            if players[pick].played:
                                sid = f"{pick[0]}|{pick[1]}"
                                recs_by[sid] = players[pick]
                                cands.append(lu.Candidate(sid, (pick[1],), Decimal(str(round(score(players[pick]), 2)))))
                    lineup = lu.optimal_lineup(cb.LINEUP, cands, cb.ELIG, vacancy_points=costs, objective="points_first")
                parts = []        # (kickoff key, points, expected points before kickoff)
                swings = 0
                for sid in lineup.starters:
                    if not sid:
                        continue
                    r = recs_by[sid]
                    key = (r.pid, r.pos)
                    expect = statistics.fmean(to_date[key]) if to_date[key] else prior.get(key, 0.0)
                    parts.append((kick.get((season, week, r.team), ("", 0)), round(score(r), 2), expect))
                    swings += swing_events(r, score)
                vac = sum(float(rules_v[cb.LINEUP[i]].points) for i in lineup.vacancies)
                if vac:
                    parts.append((("", -1), vac, vac))     # vacancies are known before kickoff
                week_parts.append(parts)
                swing_counts.append(swings)
            totals = [sum(p for _, p, _ in parts) for parts in week_parts]
            team_scores.extend(totals)
            negative += sum(1 for t in totals if t < 0)
            for k, r in players.items():
                if r.played:
                    to_date[k].append(score(r))
            idx = list(range(n_teams))
            rng_pair.shuffle(idx)
            for i in range(0, n_teams - 1, 2):
                a, b = idx[i], idx[i + 1]
                fav = None
                if week >= 4 and season_avg[a] and season_avg[b]:
                    ma, mb = statistics.fmean(season_avg[a]), statistics.fmean(season_avg[b])
                    fav = a if ma > mb else b if mb > ma else None
                games.append(_replay(week_parts[a], week_parts[b], totals[a], totals[b], a, b, fav))
            for t, tot in enumerate(totals):
                season_avg[t].append(tot)
    sd = statistics.pstdev(team_scores)
    decided = [g for g in games if g["final"] != 0]
    with_fav = [g for g in decided if g["fav"] is not None]
    return {
        "season": season, "leagues": leagues, "games": len(games),
        "team_week_mean": round(statistics.fmean(team_scores), 2), "team_week_sd": round(sd, 2),
        "negative_team_weeks": round(negative / len(team_scores), 3),
        "median_margin_over_sd": round(statistics.median(abs(g["margin"]) for g in games) / sd, 3),
        "close": round(sum(1 for g in games if abs(g["margin"]) < 0.1 * sd) / len(games), 3),
        "late_flip": round(sum(1 for g in decided if g["late_flip"]) / len(decided), 3),
        "last_slot_flip": round(sum(1 for g in decided if g["last_flip"]) / len(decided), 3),
        "lead_changes": round(statistics.fmean(g["changes"] for g in games), 3),
        # the same three, but "leading" means score so far plus the season-to-date
        # average of every starter still to play: a win-probability view, which
        # removes the illusion half-PPR's always-positive points create
        "late_flip_proj": round(sum(1 for g in decided if g["late_flip_p"]) / len(decided), 3),
        "last_slot_flip_proj": round(sum(1 for g in decided if g["last_flip_p"]) / len(decided), 3),
        "lead_changes_proj": round(statistics.fmean(g["changes_p"] for g in games), 3),
        "upset": round(sum(1 for g in with_fav if g["upset"]) / len(with_fav), 3) if with_fav else None,
        # None for a scorer without coefficients (half-PPR): not measured, not zero
        "swing_events_per_team_week": (round(statistics.fmean(swing_counts), 2)
                                       if getattr(score, "coefs", None) else None),
    }


def swing_events(r, score) -> int:
    """Count of single events worth >= SWING points under `score`'s coefficients.
    `score` is a fast_score closure; its coefficients are read through a probe."""
    coefs = getattr(score, "coefs", None)
    if not coefs:
        return 0
    return sum(int(v) for k, v in r.q.items() if v and abs(coefs.get(k, 0)) >= SWING and k not in NOT_EVENTS)


def _sign(x: float) -> int:
    return 1 if x > 0 else -1 if x < 0 else 0


def _replay(pa, pb, ta, tb, a, b, fav) -> dict:
    slots = sorted({k for k, _, _ in pa} | {k for k, _, _ in pb})
    sa = sb = 0.0
    ea = sum(e for _, _, e in pa)       # expected points still to come
    eb = sum(e for _, _, e in pb)
    raw, proj = [], []
    early_raw = early_proj = 0
    for s in slots:
        for k, p, e in pa:
            if k == s:
                sa += p
                ea -= e
        for k, p, e in pb:
            if k == s:
                sb += p
                eb -= e
        raw.append(_sign(sa - sb))
        proj.append(_sign((sa + ea) - (sb + eb)))
        if _is_early(s):
            # a tie at the cutoff keeps the last leader (a lead is not lost by being tied)
            early_raw = raw[-1] or early_raw
            early_proj = proj[-1] or early_proj
    final = _sign(ta - tb)

    def changes(seq):
        # compare each leader with the last nonzero one, so A, tie, B is one change
        n, last = 0, 0
        for x in seq:
            if x:
                n += bool(last and x != last)
                last = x
        return n

    def before_last(seq):
        lead = 0
        for x in seq[:-1]:
            lead = x or lead
        return lead

    upset = None
    if fav is not None and final:
        upset = (final == 1) != (fav == a)
    return {"margin": ta - tb, "final": final, "changes": changes(raw), "changes_p": changes(proj),
            "late_flip": bool(early_raw and early_raw != final),
            "last_flip": bool(before_last(raw) and before_last(raw) != final),
            "late_flip_p": bool(early_proj and early_proj != final),
            "last_flip_p": bool(before_last(proj) and before_last(proj) != final),
            "fav": fav, "upset": upset}


def _is_early(slot) -> bool:
    """Thursday through Sunday's 1 pm window (and vacancies, keyed first)."""
    day, minutes = slot
    if not day:
        return True

    try:
        d = dt.date.fromisoformat(day)
    except ValueError:
        return True
    wd = d.weekday()            # Mon 0 .. Sun 6
    if wd in (3, 4, 5):         # Thu, Fri, Sat
        return True
    if wd == 6:
        return minutes < EARLY_CUTOFF[1]
    return False


def scorer(coefs: dict):
    """A fast-path score function that also exposes its coefficients."""
    def score(r):
        return cb.fast_score(r, coefs)
    score.coefs = coefs
    return score


def event_share(recs, ruleset: rules.Ruleset) -> dict:
    """Share of each position's pool-score variance from discrete events
    (mistakes and touchdowns) rather than from volume and yardage."""
    shares = cb.category_shares(cb.pools(recs), ruleset)
    return {p: round(v["mistake_bonus"]["variance_share"] + v["touchdown_penalty"]["variance_share"], 3)
            for p, v in shares.items()}
