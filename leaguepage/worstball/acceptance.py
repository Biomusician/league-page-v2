"""Game-design acceptance tests (tranche 2, brief section 8): controlled comparisons
any Worst Ball ruleset must order the right way.

Each check scores two fixture stat lines with the real engine and asserts an
ordering ("left beats right"). A ruleset passes only if every check holds.
The fixtures assume no unlisted events, like the section-10 fixtures.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from leaguepage.worstball import scoring
from leaguepage.worstball import stats as st
from leaguepage.worstball.rules import Ruleset


@dataclass(frozen=True)
class Check:
    group: str
    name: str
    left: dict           # stat values (player unless dst=True)
    right: dict
    relation: str = ">"  # left > right
    dst: bool = False


def _rush(c, y, td=0):
    return dict(rush_attempts=c, rush_yards=y, rush_tds=td)


def _rec(t, r, y, td=0, drops=0):
    return dict(targets=t, receptions=r, rec_yards=y, rec_tds=td, drops=drops)


def _pass(a, c, y, td=0, i=0, sk=0):
    return dict(pass_attempts=a, pass_completions=c, pass_yards=y, pass_tds=td, pass_interceptions=i,
                sacks_taken=sk)


def _dst(pa, ya, sk=0, i=0, td=0, fr=0):
    return dict(points_allowed=pa, net_yards_allowed=ya, def_sacks=sk, def_interceptions=i, def_tds=td,
                def_fumble_recoveries=fr)


CHECKS = (
    # RUSHING
    Check("rushing", "20-40 beats 2-4 (sustained inefficient volume beats a cameo)", _rush(20, 40), _rush(2, 4)),
    Check("rushing", "20-60 beats 5-15 (same 3.0 ypc, four times the work)", _rush(20, 60), _rush(5, 15)),
    Check("rushing", "20-40 beats 20-100 (same work, less efficient)", _rush(20, 40), _rush(20, 100)),
    Check("rushing", "20-40 no TD beats 20-40 one TD", _rush(20, 40), _rush(20, 40, 1)),
    Check("rushing", "20-40 one TD beats 20-40 two TDs", _rush(20, 40, 1), _rush(20, 40, 2)),
    # RECEIVING
    Check("receiving", "9 tgt 3 rec 21 yds beats 3 tgt 1 rec 7 yds", _rec(9, 3, 21), _rec(3, 1, 7)),
    Check("receiving", "same targets and yards, fewer catches scores higher", _rec(8, 3, 40), _rec(8, 6, 40)),
    Check("receiving", "same line plus two drops scores higher", _rec(9, 3, 21, drops=2), _rec(9, 3, 21)),
    Check("receiving", "no TD beats one TD", _rec(9, 3, 21), _rec(9, 3, 21, 1)),
    Check("receiving", "one TD beats two TDs", _rec(9, 3, 21, 1), _rec(9, 3, 21, 2)),
    # PASSING
    Check("passing", "high-volume inaccurate starter beats low-volume inaccurate backup",
          _pass(44, 21, 215, 1, 1, 3), _pass(8, 4, 38, 0, 0, 1)),
    Check("passing", "high-volume inaccurate starter beats high-volume productive starter",
          _pass(44, 21, 215, 1, 1, 3), _pass(44, 31, 365, 3, 0, 1)),
    Check("passing", "same line plus two INTs scores higher", _pass(35, 20, 230, 1, 2), _pass(35, 20, 230, 1)),
    Check("passing", "same line plus two TDs scores lower", _pass(35, 20, 230, 3), _pass(35, 20, 230, 1),
          relation="<"),
    # KICKING
    Check("kicking", "missing a short FG beats missing a long FG", dict(fg_missed_0_29=1), dict(fg_missed_50_59=1)),
    Check("kicking", "unreliable kicker beats reliable kicker on the same attempts",
          dict(fg_made=2, fg_missed_30_39=1, fg_missed_40_49=1, xp_made=2, xp_missed=1),
          dict(fg_made=4, xp_made=3)),
    Check("kicking", "a meaningful miss beats a perfect high-volume day",
          dict(fg_made=3, fg_missed_30_39=1, xp_made=4), dict(fg_made=4, xp_made=4)),
    # DST
    Check("dst", "poor defense beats average defense", _dst(34, 430, 1), _dst(21, 330, 2, 1), dst=True),
    Check("dst", "average defense beats excellent defense", _dst(21, 330, 2, 1), _dst(7, 220, 5, 2, 1), dst=True),
    Check("dst", "10 more points allowed scores higher", _dst(31, 330, 2), _dst(21, 330, 2), dst=True),
    Check("dst", "100 more yards allowed scores higher", _dst(21, 430, 2), _dst(21, 330, 2), dst=True),
    Check("dst", "two more sacks score lower", _dst(21, 330, 4), _dst(21, 330, 2), relation="<", dst=True),
    Check("dst", "an interception scores lower", _dst(21, 330, 2, 1), _dst(21, 330, 2), relation="<", dst=True),
    Check("dst", "a defensive TD scores lower", _dst(21, 330, 2, 1, 1), _dst(21, 330, 2, 1), relation="<",
          dst=True),
)


def _score(values: dict, ruleset: Ruleset, profile: str, dst: bool) -> Decimal:
    line = st.make_line(st.DST if dst else st.PLAYER, "X", values)
    s = scoring.score_line(line, ruleset, profile)
    if s.status != scoring.COMPLETE:
        raise ValueError(f"fixture incomplete under {ruleset.key}: {s.problems}")
    return s.total


def evaluate(ruleset: Ruleset, profile: str = "CHARTED") -> list[dict]:
    out = []
    for c in CHECKS:
        a, b = _score(c.left, ruleset, profile, c.dst), _score(c.right, ruleset, profile, c.dst)
        ok = a > b if c.relation == ">" else a < b
        out.append({"group": c.group, "check": c.name, "left": a, "right": b, "passed": ok})
    return out


def failures(ruleset: Ruleset, profile: str = "CHARTED") -> list[dict]:
    return [r for r in evaluate(ruleset, profile) if not r["passed"]]
