"""Season features: Employment Premium, Liability Wire, Mirror categories,
the ruleset-aware record book, the Competence Tax Receipt. Synthetic only."""
from __future__ import annotations

from decimal import Decimal

import pytest

import wb_golden as g
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import competition as comp
from leaguepage.worstball import db, features, rules
from leaguepage.worstball import weekly as wk

RS = rules.load_ruleset("balanced_v0.2")
SCORE = lambda r: r.q["pts"]          # noqa: E731  synthetic: the score is stored directly


def rec(pid, week, pos, pts, played=True, usage=10, team="AAA", hp=0.0, season=2026):
    return cb.Rec(season, week, pos, pid, pid.upper(), team, {"pts": pts}, hp, usage, played, True)


def defense(week, team="AAA"):
    return rec(f"dst-{team}", week, "DEF", 0.0, team=team)


def test_employment_premium_counts_only_weeks_above_the_backup_and_absences_cost_nothing():
    recs = [defense(w) for w in (1, 2, 3, 4)]
    # backup level each week = median of the two RBs who played
    recs += [rec("steady", w, "RB", 2.0) for w in (1, 2, 3, 4)]
    recs += [rec("star", 1, "RB", 10.0), rec("star", 4, "RB", 10.0)]          # misses weeks 2 and 3
    recs += [rec("filler", w, "RB", 0.0) for w in (2, 3)]
    ep = {x["pid"]: x for x in features.employment_premium(recs, SCORE, 2026, min_pool_games=1)}
    assert ep["star"]["games"] == 2 and ep["star"]["scheduled"] == 4
    assert ep["star"]["ep"] == pytest.approx(2 * (10.0 - 6.0))     # median of {10, 2} = 6
    assert ep["steady"]["ep"] == pytest.approx(2 * (2.0 - 1.0))    # weeks 2-3: median of {2, 0} = 1
    assert ep["star"]["exposure"] > 0 and ep["steady"]["exposure"] == 0
    # a player who stops appearing keeps missing scheduled weeks
    recs2 = recs + [defense(5)] + [rec("steady", 5, "RB", 2.0), rec("filler", 5, "RB", 0.0)]
    gone = {x["pid"]: x for x in features.employment_premium(recs2, SCORE, 2026, min_pool_games=1)}["star"]
    assert gone["scheduled"] == 5 and gone["games"] == 2


def test_liability_wire_skips_rostered_players_and_keeps_availability_separate():
    recs = [rec("free", w, "QB", 8.0) for w in (1, 2)] + [rec("free", 3, "QB", 0.0, played=False)]
    recs += [rec("owned", w, "QB", 20.0) for w in (1, 2, 3)]
    wire = features.liability_wire(recs, SCORE, 2026, 3, rostered={"owned"}, starter_mean={"QB": -3.0})
    assert [w["name"] for w in wire] == ["FREE"]
    assert wire[0]["par"] == pytest.approx(22.0) and wire[0]["latest_week"] == "no opportunity"


def test_mirror_categories_find_sabotage_stars():
    recs = []
    for i in range(12):                    # 12 WRs: half-PPR order is the reverse of Worst Ball order
        recs += [rec(f"wr{i}", w, "WR", float(i), hp=float(12 - i), usage=20) for w in range(1, 7)]
    cats = features.mirror_categories(recs, SCORE, 2026)
    assert {x["name"] for x in cats["sabotage_stars"]} == {"WR0", "WR1", "WR2"}
    assert "WR11" in {x["name"] for x in cats["worst_ball_not_ppr"]}


def test_record_books_from_different_rulesets_are_never_merged():
    a = features.record_book([rec("x", 1, "RB", 5.0)], SCORE, RS)
    other = rules.load_ruleset(str(rules.RULES_DIR / "candidates" / "balanced_v0.4_candidate.json"))
    b = features.record_book([rec("y", 2, "RB", 9.0)], SCORE, other)
    with pytest.raises(features.RecordBookError):
        features.merge_books(a, b)
    same = features.record_book([rec("y", 2, "RB", 9.0)], SCORE, RS)
    assert features.merge_books(a, same)["records"]["RB high"]["name"] == "Y"


def test_competence_tax_receipt_reconciles_to_stored_categories(tmp_path):
    con = db.connect(tmp_path / "wb.sqlite3")
    cfg = {"competition_id": "golden", "label": "FIXTURE", "season": 2026, "profile": "CHARTED",
           "ruleset": "balanced_v0.2", "vacancy": {"policy": "C", "margin": "2.00"}}
    comp.ensure_competition(con, cfg, RS)
    pool = {p: (Decimal("-20"), "x") for p in ("QB", "RB", "WR", "TE", "K", "DEF")}
    w = wk.compute_week(5, {1: g.team_a(), 2: g.team_b()}, [(1, 2)], RS, "CHARTED", g.SLOTS, g.ELIG,
                        cfg["vacancy"], pool)
    comp.record_week(con, "golden", w, status=wk.FINAL, reasons=[], source_revisions={}, names={1: "A", 2: "B"})
    receipt = {t["team"]: t for t in features.competence_tax_receipt(con, "golden", 5)}
    cats = w.teams[1].categories
    assert receipt["A"]["competence"] == cats["competence_penalty"]
    assert receipt["A"]["td"] == cats["touchdown_penalty"]
    assert sum((x[1] for x in receipt["A"]["starters"]), Decimal(0)) <= 0
