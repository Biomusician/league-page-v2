"""The three report products: one view model, identical numbers, length budgets,
provisional marking, corrections, and Competence Tax counterfactuals."""
from __future__ import annotations

import re
from decimal import Decimal

import wb_golden as g
from leaguepage.worstball import competition as comp
from leaguepage.worstball import db, products as pr, reports, rules
from leaguepage.worstball import eligibility as el
from leaguepage.worstball import stats as st
from leaguepage.worstball import weekly as wk

RS = rules.load_ruleset("balanced_v0.2")
D = Decimal
CONFIG = {"competition_id": "golden", "label": "SHADOW", "name": "Golden League", "season": 2026,
          "profile": "CHARTED", "ruleset": "balanced_v0.2", "vacancy": {"policy": "C", "margin": "2.00"},
          "disclaimer": "Fixture data.", "short_names": {"1": "Goldens"}}
POOL = {"QB": (D("-20.90"), "x"), "RB": (D("3.10"), "x"), "WR": (D("-8.70"), "x"), "TE": (D("-3.25"), "x"),
        "K": (D("11.00"), "x"), "DEF": (D("14.60"), "x")}
NAMES = {1: "Golden Liabilities (Owner)", 2: "Opposition"}


def scored(tmp_path, status=wk.FINAL, reasons=()):
    con = db.connect(tmp_path / "wb.sqlite3")
    comp.ensure_competition(con, CONFIG, RS)
    w = wk.compute_week(5, {1: g.team_a(), 2: g.team_b()}, [(1, 2)], RS, "CHARTED", g.SLOTS, g.ELIG,
                        CONFIG["vacancy"], POOL)
    comp.record_week(con, "golden", w, status=status, reasons=list(reasons), source_revisions={}, names=NAMES)
    return con


def enriched(con, config=CONFIG):
    return pr.enrich(reports.week_view(con, config, 5), config)


def test_every_team_score_string_is_identical_across_all_three_products(tmp_path):
    con = scored(tmp_path)
    v = enriched(con)
    board = pr.scoreboard(v)
    for t in v["teams"].values():
        score = pr.signed(t["points"])
        assert f"{t['short']} {score}" in board
        card = pr.scorecard(v, t)
        assert card.startswith(f"{t['short'].upper()} {score}")
        assert f"Final {score}" in card
        audit = reports.render_team(v, t)
        assert f"Team score: {score}" in audit and f"Final {score}" in audit


def test_components_reconcile_and_volume_combines_both_volume_categories(tmp_path):
    v = enriched(scored(tmp_path))
    for t in v["teams"].values():
        c = t["components"]
        assert c["final"] == t["points"]
        assert c["volume"] == t["categories"]["opportunity_credit"] + t["categories"]["inefficient_volume"]


def test_scoreboard_states_the_direction_and_uses_short_names(tmp_path):
    v = enriched(scored(tmp_path))
    board = pr.scoreboard(v)
    assert "Higher Worst Ball score wins. Negative scores are normal." in board
    assert "Goldens" in board and "(Owner)" not in board
    assert " beat " in board and " def. " not in board
    assert "shadow league, not official" in board.splitlines()[0]


def test_default_short_name_drops_the_parenthetical_but_never_collides():
    assert pr.default_short("Swifty Mahomey (Pappie)") == "Swifty Mahomey"
    assert pr.default_short("Gary") == "Gary"


def test_scoreboard_never_exceeds_its_budget_and_keeps_results(tmp_path):
    v = enriched(scored(tmp_path))
    full = pr.scoreboard(v, 10_000)
    tight = pr.scoreboard(v, len(full) - 1)
    assert len(tight) < len(full)
    assert "STANDINGS" in tight and " beat " in tight


def test_provisional_week_stars_every_number_and_names_what_is_pending(tmp_path):
    v = enriched(scored(tmp_path, status=wk.PROVISIONAL, reasons=["drops pending"]))
    board = pr.scoreboard(v)
    assert "PROVISIONAL" in board.splitlines()[0]
    for m in re.finditer(r"[+-]\d+\.\d\d(\*?)", board.split("STANDINGS")[0]):
        assert m.group(1) == "*", m.group(0)
    assert "STANDINGS*" in board


def test_signed_formats_zero_and_negative_zero_alike():
    assert pr.signed(D("0.00")) == pr.signed(D("-0.00")) == "0.00"
    assert pr.signed(D("1.5")) == "+1.50" and pr.signed(D("-1.5")) == "-1.50"
    assert reports.signed(D("-0.00")) == "0.00"


def runner(name, carries, yards, tds=0):
    line = st.make_line(st.PLAYER, f"00-{name}", dict(rush_attempts=carries, rush_yards=yards, rush_tds=tds),
                        game_id="g")
    return wk.PlayerWeek(name, name, ("RB",), "T", line, el.Participation(el.PLAYED, "fixture", 30))


def test_td_counterfactual_fixed_and_reoptimized(tmp_path):
    con = db.connect(tmp_path / "wb.sqlite3")
    cfg = {**CONFIG, "competition_id": "td", "short_names": {}, "lineup": ["RB"], "slot_eligibility": {"RB": ["RB"]}}
    comp.ensure_competition(con, cfg, RS)
    rosters = {1: {"A": runner("A", 20, 0, tds=1), "B": runner("B", 12, 10)},     # A 10.00, B 8.20
               2: {"C": runner("C", 20, 30)}}                                    # C 11.00
    w = wk.compute_week(5, rosters, [(1, 2)], RS, "CORE", ("RB",), {"RB": ("RB",)}, cfg["vacancy"], POOL)
    comp.record_week(con, "td", w, status=wk.FINAL, reasons=[], source_revisions={}, names={1: "One", 2: "Two"})
    v = pr.enrich(reports.week_view(con, cfg, 5), cfg)
    assert v["teams"][1]["points"] == D("10.00") and v["teams"][2]["points"] == D("11.00")
    rev = v["competence_tax"]["reversals"]
    assert len(rev) == 1 and rev[0]["player"] == "A"
    assert rev[0]["fixed_lineup_total"] == D("17.00") and rev[0]["fixed_lineup_reverses"]
    assert rev[0]["reoptimized_total"] == D("17.00") and rev[0]["reoptimized_reverses"]
    assert any(s.startswith("TOUCHDOWN TRAGEDY: One lost by 1.00") and "scoring arithmetic" in s
               for s in v["superlatives"])


def test_audit_lists_every_revision_of_the_week(tmp_path):
    con = scored(tmp_path)
    w = wk.compute_week(5, {1: g.team_a(g.CORRECTED_BENCH_RB), 2: g.team_b()}, [(1, 2)], RS, "CHARTED",
                        g.SLOTS, g.ELIG, CONFIG["vacancy"], POOL)
    comp.record_week(con, "golden", w, status=wk.FINAL, reasons=[], source_revisions={}, names=NAMES)
    v = enriched(con)
    audit = reports.render_team(v, v["teams"][1])
    assert "REVISIONS" in audit
    assert audit.count("  run ") == 2
    board = pr.scoreboard(v)
    assert "RESULT CHANGED" in board and "Cause:" in board


def test_provisional_score_string_including_its_star_is_identical_in_all_three(tmp_path):
    v = enriched(scored(tmp_path, status=wk.PROVISIONAL, reasons=["drops pending"]))
    board = pr.scoreboard(v)
    for t in v["teams"].values():
        s = pr.signed(t["points"]) + "*"
        assert f"{t['short']} {s}" in board
        card = pr.scorecard(v, t)
        # scorecards star only what depends on pending data (a team with nothing pending is unstarred)
        assert card.startswith(f"{t['short'].upper()} {pr.signed(t['points'])}{'*' if t['pending'] else ''} ")
        assert f"Team score: {s}" in reports.render_team(v, t)


def test_the_scoreboard_refuses_to_exceed_its_budget(tmp_path):
    import pytest
    v = enriched(scored(tmp_path))
    with pytest.raises(pr.OverBudget):
        pr.scoreboard(v, 50)


def test_star_numbers_marks_every_unstarred_figure_once():
    assert pr.star_numbers("PIT -21.80* (28.00 in half-PPR), +5.00 from 2 kicks") == \
        "PIT -21.80* (28.00* in half-PPR), +5.00* from 2 kicks"


def test_reoptimized_counterfactual_is_withheld_when_it_cannot_reproduce_the_stored_lineup():
    team = {"points": D("-9.17"), "vacancies": [],
            "starters": [{"vacant": False, "sleeper_id": "a", "position": "RB", "positions": ("RB",),
                          "points": D("-20.00"), "slot": "RB"}],
            "bench": []}
    # with no vacancy cost known for RB, an empty slot looks free, so the stored total is not reproduced
    assert pr._reoptimize(team, "a", D("5"), ("RB",), {"RB": ("RB",)}, "points_first") is None


def test_reoptimized_counterfactual_uses_stored_vacancy_costs_when_present():
    team = {"points": D("-20.00"), "vacancies": [],
            "starters": [{"vacant": False, "sleeper_id": "a", "position": "RB", "positions": ("RB",),
                          "points": D("-20.00"), "slot": "RB"}],
            "bench": []}
    got = pr._reoptimize(team, "a", D("5"), ("RB",), {"RB": ("RB",)}, "points_first", {"RB": D("-31.00")})
    assert got == D("-15.00")


def _player(name, pts, contribs, pos="WR", half=None, **kw):
    return {"name": name, "points": D(pts), "total": D(pts), "position": pos, "vacant": False, "team_short": "T",
            "contributions": contribs, "half_ppr": half, "participation": "PLAYED", "missing": [], "stat_line": "",
            **kw}


def C(rule, q, coef, cat):
    return {"rule_id": rule, "label": rule.replace("_", " ").title(), "quantity": q, "coefficient": D(coef),
            "points": D(coef) * q, "category": cat}


def test_perfect_failure_needs_volume_and_no_competent_play():
    clean = _player("Clank", "8.75", [C("target_no_catch", 7, "1.25", "inefficient_volume")])
    tainted = _player("Mixed", "9.00", [C("target_no_catch", 8, "1.25", "inefficient_volume"),
                                        C("reception", 1, "-1.00", "competence_penalty")])
    tiny = _player("Tiny", "2.50", [C("target_no_catch", 2, "1.25", "inefficient_volume")])
    v = {"teams": {1: {"starters": [clean, tainted, tiny], "bench": []}}}
    assert pr.perfect_failure(v)["name"] == "Clank"


def test_too_good_to_start_and_touchdown_tragedy_are_deterministic():
    bench = [_player("Star", "-48.69", [], pos="RB", half=D("45.70")),
             _player("Fine", "-5.00", [], pos="RB", half=D("12.00"))]
    v = {"teams": {1: {"short": "Kats", "starters": [], "bench": bench}}}
    assert pr.too_good_to_start(v)["name"] == "Star"
    loser = {"short": "Gary", "starters": [_player("Cousins", "1.00", [C("pass_td", 1, "-6.00", "touchdown_penalty")])]}
    m = {"tie": False, "forfeit": False, "margin": D("5.14"), "loser": loser, "winner": {"short": "Kats"}}
    assert pr.touchdown_tragedy({"matchups": [m]})["cost"] == D("6.00")
    m["margin"] = D("6.00")                      # not strictly greater: no tragedy
    assert pr.touchdown_tragedy({"matchups": [m]}) is None


def test_pending_drops_are_bounded_by_uncaught_targets():
    caught_all = _player("Sure Hands", "3.00", [], values={"targets": 6, "receptions": 6})
    caught_all["missing"] = ["drops"]
    t = {"starters": [caught_all], "bench": []}
    assert pr.pending_gain(t, D("2.00")) == (D("0.00"), False)
    caught_all["values"] = {"targets": 7, "receptions": 5}
    assert pr.pending_gain(t, D("2.00")) == (D("4.00"), False)
    caught_all["missing"] = ["drops", "fumbles"]           # anything else pending: no bound
    assert pr.pending_gain(t, D("2.00"))[1] is True
