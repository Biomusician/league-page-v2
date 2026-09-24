"""Historical team identity: a heading he typed in September is read with
September's names.

An issue's identity is frozen with it. A snapshot published since
2026-09-24 carries `teams` (each roster's public name that day) and
`matchups` (each heading with the roster ids that played); the eleven
published before that get the same two lists from
`published/legacy_identity.json` when the build loads them. Nothing that
reads historical prose -- the board, the published ranking, mentions,
receipts -- consults today's names, so a rename after publication cannot
move his preview of one game onto another's card, and an issue that
carries no identity at all attributes nothing and says so.
"""
from __future__ import annotations

import json

from leaguepage import site_build, team_briefing
from leaguepage.config import get_league
from leaguepage.matchup_identity import (
    frozen_at, matchup_key, previews_from_snapshot, snapshot_names,
)

SURFEIT = get_league("surfeit")
SHIPPED = "2026-09-10T12:00:00+00:00"

CTP = ("### Swanson (0-1) vs. Dave (0-1)\n\nThe loser owns the doghouse.\n\n"
       "### Bandit vs Corn-Fed Fatties\n\nTwo rooms, one hole.\n")
GAME_A = "Swanson (0-1) vs. Dave (0-1)"
GAME_B = "Bandit vs Corn-Fed Fatties"


def snapshot(ctp=CTP, **extra):
    return {"league": "surfeit", "season": "2026", "issue_key": "week-02",
            "issue_label": "Week 2", "published_at": SHIPPED,
            "sections": [{"module_key": "ctp", "title": "Common Tactical Picture",
                          "content_md": ctp}], **extra}


# The names in force when the issue shipped, frozen with it: 2 Swanson,
# 4 Dave, 7 Bandit, 9 Corn-Fed Fatties.
TEAMS = [{"roster_id": 2, "public_name": "Swanson"}, {"roster_id": 4, "public_name": "Dave"},
         {"roster_id": 7, "public_name": "Bandit"}, {"roster_id": 9, "public_name": "Corn-Fed Fatties"}]


def test_the_frozen_names_read_the_issue_as_written():
    got, unmapped = previews_from_snapshot(snapshot(teams=TEAMS), 2)
    assert not unmapped
    assert set(got) == {matchup_key(2, [2, 4]), matchup_key(2, [7, 9])}


def test_a_rename_after_publication_cannot_reach_a_frozen_heading():
    """Since it shipped, roster 2 became Reserve Stuff and roster 5 took
    Swanson. Today's names are not an input, so the Swanson preview stays
    on roster 2's game whatever the table says now."""
    got, unmapped = previews_from_snapshot(snapshot(teams=TEAMS), 2)
    assert matchup_key(2, [2, 4]) in got and matchup_key(2, [5, 4]) not in got
    assert not unmapped


def test_a_frozen_matchup_list_beats_name_matching_entirely():
    garbage = [{"roster_id": rid, "public_name": f"Nonsense {rid}"} for rid in range(1, 11)]
    frozen = [{"heading": GAME_A, "roster_ids": [2, 4]},
              {"heading": GAME_B, "roster_ids": [7, 9]}]
    got, unmapped = previews_from_snapshot(snapshot(matchups=frozen, teams=garbage), 2)
    assert not unmapped
    assert set(got) == {matchup_key(2, [2, 4]), matchup_key(2, [7, 9])}


def test_a_heading_the_frozen_names_cannot_place_is_reported_not_guessed():
    """Two frozen rosters share a name: the game is unmapped, and the other
    game still lands."""
    both = TEAMS + [{"roster_id": 1, "public_name": "Bandit"}]
    got, unmapped = previews_from_snapshot(snapshot(teams=both), 2)
    assert unmapped == [GAME_B]
    assert matchup_key(2, [2, 4]) in got
    assert matchup_key(2, [1, 9]) not in got and matchup_key(2, [7, 9]) not in got


def test_an_issue_with_no_identity_maps_nothing():
    got, unmapped = previews_from_snapshot(snapshot(), 2)
    assert got == {} and unmapped == [GAME_A, GAME_B]


# ------------------------------------------------------------- the pieces

def test_snapshot_names_are_the_issues_own_record_and_nothing_else():
    assert snapshot_names(snapshot(teams=[{"roster_id": 2, "public_name": "Swanson"}])) == {2: "Swanson"}
    assert snapshot_names(snapshot()) == {}


def test_frozen_at_is_the_revisions_own_time():
    rev = snapshot(revision=2, revises="week-02", revised_at="2026-09-25T12:00:00+00:00")
    assert frozen_at(rev) == "2026-09-25T12:00:00+00:00"
    assert frozen_at(snapshot()) == SHIPPED


def test_the_build_reads_previews_from_the_snapshot_alone():
    got, unmapped = site_build._published_previews(snapshot(teams=TEAMS), 2)
    assert not unmapped and matchup_key(2, [2, 4]) in got
    assert site_build._published_previews(None, 2) == ({}, [])


def test_a_team_page_reads_an_old_issue_with_the_names_it_used():
    """Mentions of a team in an old issue are found by that issue's names,
    so a rename after it shipped neither loses the mention nor hands it
    to whoever holds the old name now."""
    snaps = [{"issue_key": "week-02", "issue_label": "Week 2", "season": "2026",
              "href": "2026/week-02/index.html",
              "sections": [{"module_key": "lowdown", "title": "The Lowdown",
                            "content_md": "Old Falcons looked sharp all afternoon, "
                                          "and nobody else in the league came close."}],
              "teams": [{"roster_id": 1, "public_name": "Old Falcons"},
                        {"roster_id": 2, "public_name": "Other Squad"}]}]
    today = {1: {"new", "hawks"}, 2: {"other", "squad"}}

    def then(snap):
        return {rid: set(nm.lower().split()) for rid, nm in snapshot_names(snap).items()}

    assert team_briefing.league_mentions(snaps, "New Hawks", 1, today) == []
    hits = team_briefing.league_mentions(snaps, "New Hawks", 1, today, tokens_for=then)
    assert len(hits) == 1 and hits[0]["issue_key"] == "week-02"
    assert "Old Falcons" in json.dumps(hits[0])


# ------------------------------------------------------------- the freeze

def _league_env(tmp_path, monkeypatch):
    import leaguepage.issue_builder as ib
    import leaguepage.matchup_packet as mp
    from leaguepage.storage import Storage
    from fixtures import populate_league, populate_matchups

    monkeypatch.setattr(ib, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "load_managers", lambda: {})
    monkeypatch.setattr(mp, "load_coalitions",
                        lambda: {"identities": {}, "coalitions": [], "relationships": []})
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, SURFEIT, teams=10, rounds=3, picks="complete", season="2027")
        s.set_meta("current_week", "1")
        populate_matchups(s, SURFEIT, week=1, teams=10,
                          scores={rid: 90.0 + rid for rid in range(1, 11)})
    return db


def test_publication_freezes_every_rosters_public_identity(tmp_path, monkeypatch):
    """What a later renderer needs to name a roster as it was named that
    day: id, public name, where it came from, when it was confirmed, the
    team-page slug. Built from the public names only -- nothing from the
    identity table, no owner display names, ever."""
    from leaguepage.publish import publish_assembled_issue
    from leaguepage.storage import Storage
    from fixtures import approve

    db = _league_env(tmp_path, monkeypatch)
    with Storage(db) as s:
        s.set_public_team_name("surfeit", 3, "The Third Estate")
        for key in ("hardware", "ctp", "power", "tracks", "fades", "forceflow",
                    "blackbox", "false-assumptions", "branches", "draft-capsules", "custom"):
            s.set_issue_module(league_slug="surfeit", season="2027", issue_key="week-01",
                               module_key=key, included=0)
        ldir = tmp_path / "editorial" / "2027" / "surfeit" / "week-01" / "lowdown"
        ldir.mkdir(parents=True, exist_ok=True)
        (ldir / "lowdown.md").write_text("His words about week one.\n", encoding="utf-8")
        approve(s, league_slug="surfeit", season="2027", issue_key="week-01",
                module_key="lowdown", base_dir=tmp_path / "editorial")
        path = publish_assembled_issue(s, SURFEIT, "2027", "week-01", week=1,
                                       published_dir=tmp_path / "published",
                                       base_dir=tmp_path / "editorial")
    teams = json.loads(path.read_text(encoding="utf-8"))["teams"]
    assert [t["roster_id"] for t in teams] == list(range(1, 11))
    assert all(set(t) == {"roster_id", "public_name", "source", "confirmed_at", "slug"}
               for t in teams)
    third = next(t for t in teams if t["roster_id"] == 3)
    assert (third["public_name"], third["source"], third["slug"]) \
        == ("The Third Estate", "commissioner", "the-third-estate")
    assert third["confirmed_at"], "an override says when it was confirmed"
    second = next(t for t in teams if t["roster_id"] == 2)
    assert (second["public_name"], second["source"], second["confirmed_at"]) \
        == ("Team 2", "sleeper-team-name", None)
    assert "Manager" not in json.dumps(teams), "no owner display name reaches a snapshot"


def test_a_re_saved_name_keeps_its_confirmation_date(tmp_path):
    """The date is when THIS name came into force. Every save used to
    overwrite it, which is how names confirmed in August read as confirmed
    in September on the live data."""
    from leaguepage.storage import Storage

    before = "2026-09-01T00:00:00+00:00"
    with Storage(tmp_path / "t.sqlite3") as s:
        s.set_public_team_name("surfeit", 2, "Swanson")
        s._conn.execute("UPDATE team_names SET confirmed_at=? WHERE roster_id=2", (before,))
        s._conn.commit()
        s.set_public_team_name("surfeit", 2, "Swanson")            # a re-save
        assert s.get_public_team_name_rows("surfeit")[2]["confirmed_at"] == before
        s.set_public_team_name("surfeit", 2, "Reserve Stuff")      # a rename
        assert s.get_public_team_name_rows("surfeit")[2]["confirmed_at"] != before


def test_the_build_reports_an_issue_that_carries_no_identity_once_with_the_remedy(tmp_path, monkeypatch):
    from leaguepage.storage import Storage

    db = _league_env(tmp_path, monkeypatch)
    pdir = tmp_path / "published" / "surfeit" / "2027"
    pdir.mkdir(parents=True)
    (pdir / "week-01.json").write_text(json.dumps({
        "league": "surfeit", "season": "2027", "issue_key": "week-01",
        "issue_label": "Week 1", "published_at": "2026-01-01T00:00:00+00:00",
        "headline": "Old words", "week": 1,
        "sections": [{"module_key": "lowdown", "title": "The Lowdown",
                      "content_md": "Team 3 looked sharp all afternoon, and nobody "
                                    "else in the league came close."},
                     {"module_key": "ctp", "title": "Common Tactical Picture",
                      "content_md": "### Team 1 vs Team 2\n\nA game.\n"}],
        "inputs": {}}), encoding="utf-8")
    with Storage(db) as s:
        out = site_build.build_site(s, out_dir=tmp_path / "dist",
                                    published_dir=tmp_path / "published",
                                    editorial_dir=tmp_path / "editorial",
                                    leagues=[SURFEIT])
    hits = [w for w in out["warnings"] if "carries no team identity" in w]
    assert len(hits) == 1 and "backfill_legacy_identity" in hits[0], out["warnings"]
    assert any("could not be matched to a game" in w for w in out["warnings"])
    page = (tmp_path / "dist" / "surfeit" / "team" / "team-3" / "index.html").read_text(encoding="utf-8")
    assert "looked sharp all afternoon" not in page, "no identity, no attribution"
