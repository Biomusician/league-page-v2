"""Section-8 game-design acceptance matrix, enforced for every ruleset file and candidate."""
from __future__ import annotations

from decimal import Decimal

import pytest

from leaguepage.worstball import acceptance, rules, scoring
from leaguepage.worstball import stats as st

RULESET_FILES = sorted(p for p in rules.RULES_DIR.glob("*.json")
                       if p.name.startswith(("balanced", "volume", "disaster"))) + \
    sorted((rules.RULES_DIR / "candidates").glob("*.json"))


@pytest.mark.parametrize("path", RULESET_FILES, ids=lambda p: p.stem)
def test_every_ruleset_orders_the_controlled_comparisons_correctly(path):
    rs = rules.load_ruleset(path)
    bad = acceptance.failures(rs)
    if all(r.tier == "CORE" for r in rs.rules):
        # a box-score-only ruleset (tranche 4) scores no drops by design, so the
        # one comparison that needs charted drops cannot hold; every other must
        bad = [b for b in bad if b["check"] != "same line plus two drops scores higher"]
    assert not bad, [(b["check"], str(b["left"]), str(b["right"])) for b in bad]


@pytest.mark.parametrize("path", RULESET_FILES, ids=lambda p: p.stem)
def test_proportional_volume_scales_every_ruleset_linearly(path):
    rs = rules.load_ruleset(path)
    base = dict(pass_attempts=12, pass_completions=5, pass_yards=40, rush_attempts=9, rush_yards=25,
                targets=6, receptions=2, rec_yards=14)
    one = scoring.score_line(st.make_line(st.PLAYER, "X", base), rs, "CHARTED").total
    for k in (2, 3):
        many = scoring.score_line(st.make_line(st.PLAYER, "X", {s: v * k for s, v in base.items()}), rs,
                                  "CHARTED").total
        assert many == one * k
        if one > 0:
            assert many > one    # positive inefficient work grows with volume


@pytest.mark.parametrize("path", RULESET_FILES, ids=lambda p: p.stem)
def test_every_ruleset_keeps_the_games_signs(path):
    rs = rules.load_ruleset(path)
    base = rules.load_ruleset("balanced_v0.2")
    ids = {r.id for r in rs.rules}
    for r in rs.rules:
        if r.id == "reception" and "target" not in ids:
            # netted receiving (tranche 4): a catch carries the target's credit, so
            # it may be positive; the game's sign is that a catch pays less than
            # a target not caught
            assert r.coefficient < rs.coefficient("target_no_catch"), r.id
            continue
        if r.id in {b.id for b in base.rules}:
            assert (r.coefficient > 0) == (base.coefficient(r.id) > 0), r.id
        if r.category in ("touchdown_penalty", "competence_penalty"):
            assert r.coefficient < 0, r.id
        if r.category in ("opportunity_credit", "inefficient_volume", "mistake_bonus"):
            assert r.coefficient > 0, r.id


def test_original_v02_fixtures_still_hold_under_v02():
    rs = rules.load_ruleset("balanced_v0.2")
    line = st.make_line(st.PLAYER, "X", dict(rush_attempts=20, rush_yards=40))
    assert scoring.score_line(line, rs, "CHARTED").total == Decimal("9.00")
