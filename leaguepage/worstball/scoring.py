"""The Worst Ball scoring engine: one pure function over a stat line and a ruleset.

`score_line` never reads a file, a clock or a database. The same line, ruleset
and profile always give the same `PlayerScore`, down to the order of the
contributions, which is the order of the rules in the ruleset file.

Arithmetic is exact. Quantities are integers and coefficients are decimals with
at most `ruleset.precision` places, so every product and every sum is exact at
that precision and nothing is ever rounded: a contribution, a category subtotal
and a team total are all the same exact numbers, and they always reconcile.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from leaguepage.worstball import stats as st
from leaguepage.worstball.rules import CATEGORIES, Ruleset

COMPLETE = "COMPLETE"        # every rule's stat is known
INCOMPLETE = "INCOMPLETE"    # at least one stat is missing; score is provisional
INVALID = "INVALID"          # the line failed validation; no score at all

ZERO = Decimal(0)


@dataclass(frozen=True)
class Contribution:
    rule_id: str
    stat: str
    label: str
    quantity: int | None        # None when the stat is not available
    coefficient: Decimal
    points: Decimal
    category: str
    evidence: str               # source field or derivation + source fingerprint
    status: str                 # the stat's completeness status


@dataclass(frozen=True)
class PlayerScore:
    entity_type: str
    entity_id: str
    game_id: str
    ruleset_key: str
    ruleset_fingerprint: str
    profile: str
    total: Decimal | None
    status: str
    contributions: tuple
    problems: tuple

    def by_category(self) -> dict[str, Decimal]:
        out = {c: ZERO for c in CATEGORIES}
        for c in self.contributions:
            out[c.category] += c.points
        return out

    def counted(self) -> tuple:
        """Contributions that moved the score (nonzero quantity), for display."""
        return tuple(c for c in self.contributions if c.quantity)


def score_line(line: st.StatLine, ruleset: Ruleset, profile: str) -> PlayerScore:
    problems = st.validate(line)
    common = dict(entity_type=line.entity_type, entity_id=line.entity_id, game_id=line.game_id,
                  ruleset_key=ruleset.key, ruleset_fingerprint=ruleset.fingerprint, profile=profile)
    if problems:
        return PlayerScore(total=None, status=INVALID, contributions=(), problems=tuple(problems), **common)

    contributions = []
    complete = True
    for rule in ruleset.rules_for(line.entity_type, profile):
        value, status = st.stat_value(line, rule.stat)
        if status == st.OK:
            points = rule.coefficient * value
        else:
            # A missing stat earns nothing and blocks finality. It is never
            # read as zero events.
            points = ZERO
            complete = False
        contributions.append(Contribution(
            rule_id=rule.id, stat=rule.stat, label=rule.label, quantity=value,
            coefficient=rule.coefficient, points=points, category=rule.category,
            evidence=st.evidence_for(line, rule.stat), status=status,
        ))
    total = sum((c.points for c in contributions), ZERO)
    _assert_exact(total, ruleset.precision)
    return PlayerScore(total=total, status=COMPLETE if complete else INCOMPLETE,
                       contributions=tuple(contributions), problems=(), **common)


def _assert_exact(value: Decimal, precision: int) -> None:
    quantum = Decimal(1).scaleb(-precision)
    if value.quantize(quantum) != value:
        raise ArithmeticError(f"{value} is not exact at {precision} places")


def fmt(value: Decimal | None, places: int = 2) -> str:
    """Fixed-point text for a score. Exact values only, so this never rounds."""
    if value is None:
        return "n/a"
    q = value.quantize(Decimal(1).scaleb(-places))
    if q != value:
        raise ArithmeticError(f"{value} would be rounded for display")
    return f"{q:.{places}f}"
