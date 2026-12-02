"""Runs keep what a later recompute must not read live: the ruleset body by fingerprint."""
from __future__ import annotations

import json
import sqlite3

import pytest

from leaguepage.worstball import competition as comp
from leaguepage.worstball import db, rules


def test_registering_a_competition_stores_its_ruleset_body_forever(tmp_path):
    con = db.connect(tmp_path / "wb.sqlite3")
    rs = rules.load_ruleset("balanced_v0.2")
    cfg = {"competition_id": "c", "label": "FIXTURE", "season": 2026, "profile": "CORE", "ruleset": "balanced_v0.2",
           "vacancy": {"policy": "C", "margin": "2.00"}}
    comp.ensure_competition(con, cfg, rs)
    row = con.execute("SELECT * FROM ruleset_bodies WHERE fingerprint=?", (rs.fingerprint,)).fetchone()
    assert row["body_json"] == rs.canonical
    assert rules.ruleset_from_dict(json.loads(row["body_json"])).fingerprint == rs.fingerprint
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("UPDATE ruleset_bodies SET body_json = ?", ("{}",))
