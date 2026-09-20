"""Who rosters this player, and what the prose has to say about it.

Outside the matchup previews every named NFL player carries his manager.
What is pinned here: ownership is resolved from the CURRENT synced rosters
by player id, the same name can belong to different managers in the two
leagues, a roster move moves the attribution with it, an unrostered player
is a free agent, a name two players answer to is reported rather than
guessed, and no Sleeper handle or roster id ever reaches the label.
"""
from __future__ import annotations

import pytest

from leaguepage import coherence, ownership
from leaguepage.config import League
from leaguepage.storage import Storage

from fixtures import add_players, populate_league

DISCO = League(slug="d-test", display_name="D TEST", league_id="D1",
               theme="disco", subtitle="x", adp_source="")
SURFEIT = League(slug="s-test", display_name="S TEST", league_id="S1",
                 theme="surfeit", subtitle="y", adp_source="")

PLAYERS = {
    "p1": ("Patrick Mahomes", "QB", 1),
    "p2": ("A.J. Brown", "WR", 2),
    "p3": ("Isaiah Likely", "TE", 3),
    "p4": ("Kenneth Walker", "RB", 4),
    "p5": ("Kenneth Walker", "WR", 5),      # the same name, a different man
    "p6": ("Bench Warmer", "RB", 600),      # rostered by nobody
}


def _league(storage, league, rosters, names=("HOP", "Juan", "Swanson")):
    populate_league(storage, league, teams=3, rounds=1, picks="none")
    add_players(storage, PLAYERS)
    storage.save_rosters(league.league_id, [
        {"roster_id": rid, "owner_id": f"u{rid}", "players": pids}
        for rid, pids in rosters.items()])
    for rid, callsign in enumerate(names, start=1):
        storage.set_public_team_name(league.slug, rid, f"Team {rid} ({callsign})")


@pytest.fixture
def two_leagues(tmp_path):
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        _league(s, DISCO, {1: ["p1", "p4"], 2: ["p2"], 3: ["p3"]})
        _league(s, SURFEIT, {1: ["p2"], 2: ["p1", "p3"], 3: []},
                names=("Bandit", "Pappie", "MJ"))
        yield s


# ------------------------------------------------------------ resolving

def test_a_player_resolves_to_the_manager_who_rosters_him(two_leagues):
    idx = ownership.roster_index(two_leagues, DISCO)
    got = ownership.by_name(idx, "Patrick Mahomes")
    assert got.state == "rostered" and got.label == "HOP" and got.roster_id == 1
    assert ownership.attributed("Patrick Mahomes", got) == "Patrick Mahomes (HOP)"
    # the id path never goes near a name
    assert ownership.by_player_id(idx, "p1").label == "HOP"


def test_the_two_leagues_answer_differently(two_leagues):
    disco = ownership.roster_index(two_leagues, DISCO)
    surfeit = ownership.roster_index(two_leagues, SURFEIT)
    assert ownership.by_name(disco, "Patrick Mahomes").label == "HOP"
    assert ownership.by_name(surfeit, "Patrick Mahomes").label == "Pappie"
    assert ownership.by_name(disco, "A.J. Brown").label == "Juan"
    assert ownership.by_name(surfeit, "A.J. Brown").label == "Bandit"


def test_an_unrostered_player_is_a_free_agent(two_leagues):
    idx = ownership.roster_index(two_leagues, DISCO)
    got = ownership.by_name(idx, "Bench Warmer")
    assert got.state == "free_agent" and got.label == ownership.FREE_AGENT
    assert ownership.attributed("Bench Warmer", got) == "Bench Warmer (free agent)"
    # and so is a name nobody in the dict answers to: no manager is invented
    assert ownership.by_name(idx, "Nobody Here").label == ownership.FREE_AGENT


def test_a_roster_move_moves_the_attribution(two_leagues):
    idx = ownership.roster_index(two_leagues, DISCO)
    assert ownership.by_name(idx, "Isaiah Likely").label == "Swanson"
    two_leagues.save_rosters(DISCO.league_id, [
        {"roster_id": 1, "owner_id": "u1", "players": ["p1", "p4", "p3"]},
        {"roster_id": 2, "owner_id": "u2", "players": ["p2"]},
        {"roster_id": 3, "owner_id": "u3", "players": []}])
    after = ownership.roster_index(two_leagues, DISCO)
    assert ownership.by_name(after, "Isaiah Likely").label == "HOP"
    # nothing was read from the previous answer
    assert ownership.by_player_id(after, "p3").roster_id == 1


def test_a_shared_name_is_reported_not_guessed(two_leagues):
    idx = ownership.roster_index(two_leagues, DISCO)
    got = ownership.by_name(idx, "Kenneth Walker")
    assert got.state == "ambiguous" and got.label is None
    assert ownership.attributed("Kenneth Walker", got) == "Kenneth Walker"
    # the id is never ambiguous
    assert ownership.by_player_id(idx, "p4").label == "HOP"


def test_a_retired_namesake_is_not_an_ambiguity(tmp_path):
    """Only a plausible player counts. Otherwise the two names that matter
    drown in practice-squad noise."""
    with Storage(tmp_path / "t.sqlite3") as s:
        _league(s, DISCO, {1: ["p1"], 2: [], 3: []})
        s.save_players({"p9": {"full_name": "Patrick Mahomes", "position": "QB",
                               "team": "ZZZ", "status": "Inactive"}})
        assert ownership.roster_index(s, DISCO)["ambiguous"] == set()
        s.save_players({"p8": {"full_name": "Patrick Mahomes", "position": "CB",
                               "team": "ZZZ", "status": "Active"}})
        assert ownership.roster_index(s, DISCO)["ambiguous"] == set()
        s.save_players({"p7": {"full_name": "Patrick Mahomes", "position": "QB",
                               "team": "ZZZ", "status": "Active"}})
        assert "patrick mahomes" in ownership.roster_index(s, DISCO)["ambiguous"]


# --------------------------------------------------------------- labels

def test_the_label_is_public_and_never_a_handle_or_a_roster_id(two_leagues):
    idx = ownership.roster_index(two_leagues, DISCO)
    rows = ownership.ownership_table(two_leagues, DISCO, idx)
    blob = ownership.ownership_md(DISCO, rows)
    for leak in ("Manager1", "Manager2", "u1", "owner_id", "Roster 1"):
        assert leak not in blob, leak
    assert "Patrick Mahomes, QB" in blob and "## HOP" in blob
    assert "AMBIGUOUS NAME" in blob                 # the shared name is marked


def test_a_team_with_no_callsign_keeps_its_one_public_name(tmp_path):
    with Storage(tmp_path / "t.sqlite3") as s:
        _league(s, DISCO, {1: ["p1"], 2: [], 3: []})
        s.set_public_team_name(DISCO.slug, 1, "Swanson")
        idx = ownership.roster_index(s, DISCO)
        assert ownership.by_name(idx, "Patrick Mahomes").label == "Swanson"
        assert ownership.full_label("Swanson") == "Swanson"
        assert ownership.full_label("Team 1 (HOP)") == "HOP - Team 1"


def test_a_roster_with_no_public_name_gets_no_label(tmp_path):
    """Never "Roster 5": the caller has to fail the way publication does."""
    with Storage(tmp_path / "t.sqlite3") as s:
        populate_league(s, DISCO, teams=3, rounds=1, picks="none")
        add_players(s, PLAYERS)
        s.save_rosters(DISCO.league_id, [{"roster_id": 1, "owner_id": None,
                                          "players": ["p1"]}])
        idx = ownership.roster_index(s, DISCO)
        got = ownership.by_name(idx, "Patrick Mahomes")
        assert got.state == "unknown_roster" and got.label is None


# ------------------------------------------------------------------ QA

def _cctx(**over):
    base = {"players": {"Patrick Mahomes": {"rid": 1, "position": "QB", "status": None},
                        "Isaiah Likely": {"rid": 3, "position": "TE", "status": None}},
            "owner_labels": {1: "HOP", 2: "Juan", 3: "Swanson"},
            "ambiguous_players": set(),
            "public_names": {1: "Team 1 (HOP)", 2: "Team 2 (Juan)", 3: "Team 3 (Swanson)"},
            "callsigns": {"HOP": 1, "Juan": 2, "Swanson": 3}}
    base.update(over)
    return base


def _sec(key, text):
    return {"module_key": key, "title": key, "content_md": text}


def titles(findings):
    return [f["title"] for f in findings]


def test_an_unattributed_player_outside_ctp_is_flagged_with_the_fix():
    fs = coherence.missing_owner_attribution(
        [_sec("tracks", "Patrick Mahomes threw for four scores.")], _cctx())
    assert titles(fs) == ["Player named without the manager who rosters him"]
    assert fs[0]["suggestion"] == "Patrick Mahomes (HOP)"
    assert fs[0]["severity"] == "warning"


def test_the_previews_are_exempt_and_one_attribution_is_enough():
    quiet = [
        _sec("ctp", "Patrick Mahomes was the difference."),
        _sec("lowdown", "Patrick Mahomes (HOP) threw for four. Later Patrick "
                        "Mahomes did it again, and Isaiah Likely (Swanson) helped."),
    ]
    assert coherence.missing_owner_attribution(quiet, _cctx()) == []


def test_an_ambiguous_name_is_flagged_instead_of_attributed():
    cctx = _cctx(players={"Kenneth Walker": {"rid": 1, "position": "RB",
                                             "status": None, "candidates": [1]}},
                 ambiguous_players={"kenneth walker"})
    fs = coherence.missing_owner_attribution([_sec("fades", "Kenneth Walker is done.")], cctx)
    assert titles(fs) == ["Two rostered players share this name"]
    assert fs[0].get("suggestion") is None          # no owner is guessed


def test_a_rostered_player_called_a_free_agent_is_flagged():
    fs = coherence.free_agent_mislabelled(
        [_sec("tracks", "Isaiah Likely, TE (free agent) is worth a claim.")], _cctx())
    assert titles(fs) == ["A rostered player is called a free agent"]
    assert fs[0]["suggestion"] == "Isaiah Likely (Swanson)"


def test_the_wrong_owner_still_wins_over_the_missing_owner_check():
    """One finding per problem: a wrong callsign is a wrong-roster finding,
    not also a missing-attribution one."""
    fs = coherence.check([_sec("tracks", "Patrick Mahomes, QB (Juan) threw for four.")],
                         _cctx())
    assert "Player attributed to the wrong roster" in titles(fs)
    assert "Player named without the manager who rosters him" not in titles(fs)


def test_the_guard_says_nothing_without_a_league_to_check_against():
    assert coherence.missing_owner_attribution([_sec("tracks", "Anyone at all.")], {}) == []
