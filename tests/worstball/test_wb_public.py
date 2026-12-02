"""The public projection: allow-listed, final weeks only, approved ruleset only, fails closed."""
from __future__ import annotations

import json

import pytest

import wb_golden as g
from leaguepage.worstball import competition as comp
from leaguepage.worstball import db, products as pr, public, reports, rules
from leaguepage.worstball import weekly as wk
from decimal import Decimal as D

RS = rules.load_ruleset("balanced_v0.2")
CONFIG = {"competition_id": "golden", "label": "OFFICIAL", "name": "Golden League", "season": 2026,
          "profile": "CHARTED", "ruleset": "balanced_v0.2", "vacancy": {"policy": "C", "margin": "2.00"},
          "ruleset_approval": {"approved_by": "commissioner", "approved_at": "2027-08-01"}}
POOL = {p: (D("-20"), "x") for p in ("QB", "RB", "WR", "TE", "K", "DEF")}


def view(tmp_path, status=wk.FINAL, config=CONFIG):
    con = db.connect(tmp_path / "wb.sqlite3")
    comp.ensure_competition(con, config, RS)
    w = wk.compute_week(5, {1: g.team_a(), 2: g.team_b()}, [(1, 2)], RS, "CHARTED", g.SLOTS, g.ELIG,
                        config["vacancy"], POOL)
    comp.record_week(con, "golden", w, status=status, reasons=[], source_revisions={},
                     names={1: "Golden Liabilities (Handle)", 2: "Opposition"})
    return pr.enrich(reports.week_view(con, config, 5), config)


def test_projection_has_no_private_fields_and_strips_handles(tmp_path):
    out = public.project_week(view(tmp_path), CONFIG)
    text = json.dumps(out)
    for bad in ("sleeper", "roster_id", "gsis", "evidence", "fingerprint", "run_id", "(Handle)"):
        assert bad not in text, bad
    assert out["teams"][0]["points"].startswith(("+", "-")) and out["attribution"].startswith("Statistics")


def test_only_final_weeks_with_an_approved_ruleset_are_public(tmp_path):
    with pytest.raises(public.NotPublishable):
        public.project_week(view(tmp_path, status=wk.PROVISIONAL), CONFIG)
    unapproved = {**CONFIG, "ruleset_approval": {}}
    with pytest.raises(public.NotPublishable):
        public.project_week(view(tmp_path / "b"), unapproved)


def test_the_guard_fails_closed_on_a_leaked_id():
    with pytest.raises(public.NotPublishable):
        public.assert_public({"teams": [{"note": "owner 123456789012345678"}]})
    with pytest.raises(public.NotPublishable):
        public.assert_public({"sleeper_id": "1"})


def test_league_page_site_build_does_not_import_worst_ball():
    from pathlib import Path
    from leaguepage.config import REPO_ROOT
    src = (REPO_ROOT / "leaguepage" / "site_build.py").read_text(encoding="utf-8")
    assert "worstball" not in src
