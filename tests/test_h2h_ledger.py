"""The model's private ledger: forecasts written once before kickoff, scored
once the week is over, summarised against a coin flip. Nothing public
reads it, the packets never carry it, the CTP header stays empty."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from leaguepage import h2h_inputs, h2h_model
from leaguepage.config import get_league
from leaguepage.storage import Storage

from season import populate_season, synthetic_adp

DISCO = get_league("disco")
SEASON = "2027"


@pytest.fixture
def world(tmp_path, monkeypatch):
    import leaguepage.adp as adp_mod
    import leaguepage.team_analytics as ta_mod
    board = synthetic_adp(12)
    monkeypatch.setattr(adp_mod, "load_adp_for_league", lambda league, *a, **k: board)
    monkeypatch.setattr(ta_mod, "load_adp_for_league", lambda league, *a, **k: board)
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_season(s, DISCO, teams=12, weeks_played=3, current_week=4, season=SEASON, seed=5)
        doc = h2h_inputs.derive_season_constants(s, [DISCO], 4)
    base = tmp_path / "refdata_h2h"
    base.mkdir()
    h2h_inputs.constants_path(SEASON, base).write_text(json.dumps(doc), encoding="utf-8")
    return db, base, tmp_path / "data" / "h2h" / "forecasts.json"


def test_forecasts_are_written_once_and_scored_when_the_week_is_over(world, monkeypatch):
    db, base, path = world
    with Storage(db) as s:
        led = h2h_inputs.forecast_ledger_update(s, [DISCO], 4, path, base_dir=base)
        assert len(led["forecasts"]) == 6
        assert led["summary"]["scored"] == 0 and led["summary"]["pending"] == 6
        first = json.loads(path.read_text(encoding="utf-8"))
        # play week 4 and score
        populate_season(s, DISCO, teams=12, weeks_played=4, current_week=5, season=SEASON, seed=5)
        led2 = h2h_inputs.forecast_ledger_update(s, [DISCO], 5, path, base_dir=base)
    scored = [f for f in led2["forecasts"].values() if f["week"] == 4]
    assert all(f["outcome"] is not None for f in scored)
    # the week-4 forecasts kept the numbers they were made with
    for lid, f in first["forecasts"].items():
        assert led2["forecasts"][lid]["p_a"] == f["p_a"]
    s4 = led2["summary"]
    assert s4["scored"] == 6 and 0 <= s4["brier"] <= 1 and s4["coin_flip_brier"] == 0.25
    assert sum(r["games"] for r in s4["by_band"].values()) == 6


def test_the_model_never_reaches_a_public_or_authoring_surface():
    root = Path(__file__).resolve().parent.parent
    for rel in ("leaguepage/site_build.py", "leaguepage/matchup_packet.py",
                "leaguepage/issue_builder.py", "leaguepage/matchup_research.py",
                "leaguepage/command_brief.py", "leaguepage/publish.py"):
        src = (root / rel).read_text(encoding="utf-8")
        assert "h2h_model" not in src and "h2h_inputs" not in src, rel
    assert h2h_model.STAGE == h2h_model.STAGE_PRIVATE
    # and the constants file, when it exists, says so
    for p in (root / "refdata" / "h2h").glob("constants_*.json"):
        assert json.loads(p.read_text(encoding="utf-8"))["stage"] == h2h_model.STAGE_PRIVATE


def test_a_forecast_waits_for_the_week_before_and_constants_fitted_through_it(world):
    """Week 4's eleven forecasts were recorded while week 3 was still being
    played: a forecast on half its evidence."""
    db, base, path = world
    with Storage(db) as s:
        early = h2h_inputs.week_odds(s, DISCO, 5, base_dir=base)
        assert early and all(r["status"] == "abstain" and "week 4 has not finished" in r["reason"]
                             for r in early.values())
        populate_season(s, DISCO, teams=12, weeks_played=4, current_week=5, season=SEASON, seed=5)
        stale = h2h_inputs.week_odds(s, DISCO, 5, base_dir=base)
        assert all(r["status"] == "abstain" and "fitted through week 3" in r["reason"]
                   for r in stale.values())
        led = h2h_inputs.forecast_ledger_update(s, [DISCO], 5, path, base_dir=base)
    assert not [f for f in led["forecasts"].values() if f["week"] == 5]


def test_the_site_audit_refuses_a_page_carrying_the_model():
    """The last gate if a ledger line ever reaches a template: the public
    build refuses any page with the model's version or stage on it."""
    from leaguepage.privacy import ALWAYS_FORBIDDEN

    ok = h2h_model.win_probability(
        {"id": 1, "name": "A", "observed_scores": [120, 110], "week_means": [115, 115],
         "prior_value_available": 2000.0, "prior_coverage": 1.0},
        {"id": 2, "name": "B", "observed_scores": [100, 105], "week_means": [115, 115],
         "prior_value_available": 1800.0, "prior_coverage": 1.0},
        {"beta": 0.06, "sigma2": 400.0, "tau2": 250.0, "df_pool": 20,
         "league_mean": 115.0, "prior_intercept": 5.0})
    line = h2h_model.describe(ok, "A", "B")
    assert any(marker in line for marker in ALWAYS_FORBIDDEN)
    assert h2h_model.MODEL_VERSION.startswith("h2h-normal-shrink")
    assert h2h_model.STAGE_PRIVATE in ALWAYS_FORBIDDEN
