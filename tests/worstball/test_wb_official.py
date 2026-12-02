"""Official config validation: the sample is refused until it is real and approved."""
from __future__ import annotations

import copy
import json

import pytest

from leaguepage.worstball import official, rules
from leaguepage.worstball.rules import RULES_DIR

SAMPLE = json.loads((RULES_DIR / "official_sample.json").read_text(encoding="utf-8"))


def ready() -> dict:
    cfg = copy.deepcopy(SAMPLE)
    cfg["sleeper"]["league_id"] = "999000111222333444"
    fp = rules.load_ruleset(cfg["ruleset"]).fingerprint
    cfg["ruleset_approval"] = {"approved_by": "commissioner", "approved_at": "2027-08-01", "ruleset_fingerprint": fp}
    return cfg


def test_sample_is_not_ready_until_league_and_ruleset_approval_are_real():
    errs = official.validate(SAMPLE)
    assert any("league_id" in e for e in errs)
    assert any("approved" in e for e in errs)


def test_a_complete_config_validates():
    assert official.validate(ready()) == []


@pytest.mark.parametrize("change, needle", [
    (lambda c: c.update(lock_policy="reconstruct"), "snapshot"),
    (lambda c: c.update(lineup_objective="filled_first"), "monotone"),
    (lambda c: c["sleeper"].update(league_id="1355356729629495296"), "League Page league"),
    (lambda c: c.update(starting_stake="10"), "starting_stake"),
    (lambda c: c["ruleset_approval"].update(ruleset_fingerprint="abc"), "fingerprint"),
    (lambda c: c["playoffs"].update(weeks=[15, 16]), "playoff weeks"),
    (lambda c: c["playoffs"].update(weeks=[14, 15, 16]), "after the regular season"),
    (lambda c: c.update(regular_season_weeks=[1, 2, 4]), "no gaps"),
    (lambda c: c.update(label="SHADOW"), "OFFICIAL"),
    (lambda c: c.pop("roster"), "missing roster"),
    (lambda c: c["sleeper"].update(owners={"1": "x"}), "owners"),
    (lambda c: c["playoffs"].update(weeks=[15, 15, 16]), "consecutive"),
    (lambda c: c["playoffs"].update(weeks=[17, 16, 15]), "consecutive"),
    (lambda c: c["vacancy"].update(margin="-5.00"), "positive margin"),
    (lambda c: c["vacancy"].update(margin="0"), "positive margin"),
    (lambda c: c.update(vacancy={"policy": "B"}), "policy B"),
    (lambda c: c["slot_eligibility"].update(DST=["DST"]), "eligibility"),
    (lambda c: c.update(lineup=[]), "at least one slot"),
])
def test_each_missing_essential_is_refused(change, needle):
    cfg = ready()
    change(cfg)
    errs = official.validate(cfg)
    assert any(needle in e for e in errs), errs
