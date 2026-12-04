"""One Worst Ball week, computed purely from locked rosters, stat lines and participation.

No files, no database, no clock: the persistence layer (competition.py) and
the golden fixture both call `compute_week` with plain inputs and get the
same result for the same inputs.

Team total = sum of the starters' Worst Ball totals + vacancy adjustments.
Every subtotal a report shows is a sum of these stored contributions, so the
reports reconcile to the stored total by construction.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from leaguepage.worstball import eligibility as el
from leaguepage.worstball import lineup as lu
from leaguepage.worstball import scoring
from leaguepage.worstball import stats as st
from leaguepage.worstball import vacancy as vc
from leaguepage.worstball.rules import CATEGORIES, Ruleset
from leaguepage.worstball.standings import outcome

ZERO = Decimal(0)

# Team-week score states (brief section 26)
SCHEDULED = "SCHEDULED"
IN_PROGRESS = "IN_PROGRESS"
PROVISIONAL = "PROVISIONAL"
DATA_COMPLETE = "DATA_COMPLETE"   # every source and roster record present; settlement window still open
INCOMPLETE = "INCOMPLETE"
FINAL = "FINAL"
CORRECTED = "CORRECTED"


@dataclass(frozen=True)
class PlayerWeek:
    sleeper_id: str
    name: str
    positions: tuple                 # fantasy positions at lock (QB/RB/WR/TE/K/DEF)
    nfl_team: str
    line: st.StatLine | None
    participation: el.Participation
    identity_note: str = ""


@dataclass
class TeamWeek:
    roster_id: int
    players: dict                    # sleeper_id -> PlayerWeek
    scores: dict                     # sleeper_id -> PlayerScore (only players with a line)
    lineup: lu.Lineup
    vacancies: list                  # [(slot_index, VacancyRule)]
    total: Decimal
    categories: dict                 # category -> Decimal (vacancies in baseline_adjustment)
    forfeit: bool
    provisional_reasons: list = field(default_factory=list)   # [(PROVISIONAL|INCOMPLETE, text)]

    def starter_points(self, sleeper_id: str) -> Decimal:
        return self.scores[sleeper_id].total


@dataclass
class WeekResult:
    week: int
    teams: dict                      # roster_id -> TeamWeek
    matchups: list                   # [(a, b)]
    results: dict                    # roster_id -> {"opponent", "points", "opponent_points", "result"}
    vacancy_rules: dict              # slot -> VacancyRule


def team_candidates(players: dict, scores: dict) -> list[lu.Candidate]:
    out = []
    for sid, pw in sorted(players.items()):
        if not el.eligible(pw.participation):
            continue
        s = scores.get(sid)
        if s is None or s.total is None:      # INVALID line: never a free start
            continue
        out.append(lu.Candidate(sid, tuple(pw.positions), s.total))
    return out


# Under points_first a forfeiting vacancy must never look cheaper than a start.
FORFEIT_COST = Decimal("-1000000")


def compute_team(roster_id: int, players: dict, ruleset: Ruleset, profile: str, slots: tuple,
                 slot_eligibility: dict, vacancy_rules: dict, objective: str = lu.FILLED_FIRST) -> TeamWeek:
    scores = {sid: scoring.score_line(pw.line, ruleset, profile)
              for sid, pw in players.items() if pw.line is not None}
    costs = {s: (FORFEIT_COST if r.forfeit and objective == lu.POINTS_FIRST else r.points)
             for s, r in vacancy_rules.items()}
    lineup = lu.optimal_lineup(slots, team_candidates(players, scores), slot_eligibility,
                               vacancy_points=costs, objective=objective)
    vacancies = [(i, vacancy_rules[slots[i]]) for i in lineup.vacancies]
    cats = {c: ZERO for c in CATEGORIES}
    for sid in lineup.starters:
        if sid is None:
            continue
        for c in scores[sid].contributions:
            cats[c.category] += c.points
    for _, rule in vacancies:
        cats["baseline_adjustment"] += rule.points
    # (severity, text). PROVISIONAL: a score may still move (late charting) --
    # bench players count too, since a late stat can change the lineup.
    # INCOMPLETE: something needed is missing or broken.
    reasons = []
    for sid, pw in sorted(players.items()):
        s = scores.get(sid)
        if pw.participation.state in el.UNSETTLED_STATES:
            reasons.append((INCOMPLETE, f"{pw.name}: {pw.participation.state.lower()} ({pw.participation.reason})"))
        elif s is not None and s.status == scoring.INVALID:
            reasons.append((INCOMPLETE, f"{pw.name}: invalid stat line ({'; '.join(s.problems)})"))
        elif s is not None and s.status == scoring.INCOMPLETE and el.eligible(pw.participation):
            # only the stats this ruleset scores: a late stat no rule reads changes nothing
            missing = ", ".join(sorted({c.stat for c in s.contributions if c.status != st.OK}))
            reasons.append((PROVISIONAL, f"{pw.name}: {missing} not yet available"))
    total = lineup.points + sum((r.points for _, r in vacancies), ZERO)
    assert sum(cats.values()) == total, "category subtotals must reconcile to the team total"
    return TeamWeek(roster_id, players, scores, lineup, vacancies, total, cats,
                    forfeit=any(r.forfeit for _, r in vacancies), provisional_reasons=reasons)


def compute_week(week: int, rosters: dict, pairings: list, ruleset: Ruleset, profile: str, slots: tuple,
                 slot_eligibility: dict, vacancy_policy: dict, pool_minimums: dict,
                 objective: str = lu.FILLED_FIRST) -> WeekResult:
    """rosters: roster_id -> {sleeper_id: PlayerWeek} (the locked roster)."""
    eligible = []
    for players in rosters.values():
        scores = {sid: scoring.score_line(pw.line, ruleset, profile)
                  for sid, pw in players.items() if pw.line is not None}
        eligible += [(players[c.player_id].name, c.positions, c.points) for c in team_candidates(players, scores)]
    positions = (vc.slot_groups({s: slot_eligibility[s] for s in dict.fromkeys(slots)},
                                [e[1] for e in eligible])
                 if vacancy_policy.get("policy") == "G" else {s: tuple(slot_eligibility[s]) for s in slots})
    rules = {s: vc.vacancy_rule(s, positions[s], vacancy_policy, pool_minimums)
             for s in dict.fromkeys(slots)}
    rules = vc.guard_rules(rules, positions, vacancy_policy, eligible)
    teams = {rid: compute_team(rid, players, ruleset, profile, slots, slot_eligibility, rules, objective)
             for rid, players in sorted(rosters.items())}
    results = {}
    paired = set()
    for a, b in pairings:
        if a in paired or b in paired or a == b:
            raise ValueError(f"week {week}: roster paired twice ({a}, {b})")
        paired |= {a, b}
        ta, tb = teams[a], teams[b]
        ra, rb = outcome(ta.total, tb.total), outcome(tb.total, ta.total)
        # A forfeited lineup cannot win; two forfeits both lose.
        if ta.forfeit or tb.forfeit:
            ra = "L" if ta.forfeit else "W"
            rb = "L" if tb.forfeit else "W"
        results[a] = {"opponent": b, "points": ta.total, "opponent_points": tb.total, "result": ra}
        results[b] = {"opponent": a, "points": tb.total, "opponent_points": ta.total, "result": rb}
    for rid, t in teams.items():
        if rid not in results:
            results[rid] = {"opponent": None, "points": t.total, "opponent_points": None, "result": None}
    return WeekResult(week, teams, list(pairings), results, rules)
