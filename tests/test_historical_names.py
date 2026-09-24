"""Historical team identity: a heading he typed in September is read with
September's names.

An issue published before snapshots carried structural identity is
immutable and has only its headings. Matching those against today's names
is how a rename after publication moves his preview of one game onto
another's card with no warning. So today's names are admissible for an old
heading only when they could have been in it: a commissioner override
confirmed at or before the freeze. A Sleeper name is never admissible for
the past, because the users table carries no date. And when a name still
cannot be placed, the heading is reported, never guessed.

One fixture per way this went wrong or could:
  F1 a rename confirmed AFTER an issue shipped never re-reads its headings
  F2 a rename confirmed BEFORE it shipped is the name in them
  F3 a correction is re-headed from current names, so its own time is the bound
  F4 two rosters that have both carried one name: the one that carried it at
     the freeze counts, and two at once is nobody
  F5 structural identity in the snapshot makes every name irrelevant
"""
from __future__ import annotations

import json

from leaguepage import site_build, team_briefing
from leaguepage.config import get_league
from leaguepage.matchup_identity import (
    admissible_names, frozen_at, matchup_key, previews_from_snapshot, snapshot_names,
)

SURFEIT = get_league("surfeit")
BEFORE = "2026-09-01T00:00:00+00:00"     # confirmed before the issue shipped
SHIPPED = "2026-09-10T12:00:00+00:00"
AFTER = "2026-09-20T00:00:00+00:00"      # confirmed after it shipped

CTP = ("### Swanson (0-1) vs. Dave (0-1)\n\nThe loser owns the doghouse.\n\n"
       "### Bandit vs Corn-Fed Fatties\n\nTwo rooms, one hole.\n")
GAME_A = "Swanson (0-1) vs. Dave (0-1)"
GAME_B = "Bandit vs Corn-Fed Fatties"


def meta(name, confirmed_at=BEFORE, source="commissioner"):
    return {"name": name, "source": source, "confirmed_at": confirmed_at}


def plain(names_meta):
    return {rid: v["name"] for rid, v in names_meta.items()}


def snapshot(ctp=CTP, **extra):
    return {"league": "surfeit", "season": "2026", "issue_key": "week-02",
            "published_at": SHIPPED,
            "sections": [{"module_key": "ctp", "title": "Common Tactical Picture",
                          "content_md": ctp}], **extra}


# The names in force when the issue shipped: 2 Swanson, 4 Dave, 7 Bandit,
# 9 Corn-Fed Fatties.
IN_FORCE = {2: meta("Swanson"), 4: meta("Dave"), 7: meta("Bandit"),
            9: meta("Corn-Fed Fatties")}


def test_the_names_in_force_read_the_issue_as_written():
    got, unmapped, legacy = previews_from_snapshot(snapshot(), 2, plain(IN_FORCE),
                                                   names_meta=IN_FORCE)
    assert not unmapped and legacy
    assert set(got) == {matchup_key(2, [2, 4]), matchup_key(2, [7, 9])}


def test_f1_a_rename_after_publication_never_re_reads_the_heading():
    """Since it shipped, roster 2 became Reserve Stuff and roster 5 took
    Swanson. Read with today's names the Swanson preview lands on roster
    5's game; read with the names that could have been in the heading it
    lands nowhere, and says so."""
    today = {**IN_FORCE, 2: meta("Reserve Stuff", AFTER), 5: meta("Swanson", AFTER)}
    naive, _, _ = previews_from_snapshot(snapshot(), 2, plain(today))
    assert matchup_key(2, [5, 4]) in naive, "the failure this file exists for"

    got, unmapped, legacy = previews_from_snapshot(snapshot(), 2, plain(today),
                                                   names_meta=today)
    assert legacy
    assert matchup_key(2, [5, 4]) not in got
    assert matchup_key(2, [2, 4]) not in got, "not guessed the other way either"
    assert unmapped == [GAME_A]
    assert matchup_key(2, [7, 9]) in got, "the untouched game still lands"


def test_f2_a_rename_before_publication_is_the_name_in_the_heading():
    """Roster 2 was renamed Swanson five days before the issue shipped, so
    the heading is its name. Roster 5 took Dave after; with plain names
    'Dave' is two rosters and the game is lost, with admissible names it is
    roster 4 alone."""
    today = {**IN_FORCE, 2: meta("Swanson", "2026-09-05T00:00:00+00:00"),
             5: meta("Dave", AFTER)}
    naive, unmapped_naive, _ = previews_from_snapshot(snapshot(), 2, plain(today))
    assert GAME_A in unmapped_naive

    got, unmapped, _ = previews_from_snapshot(snapshot(), 2, plain(today),
                                              names_meta=today)
    assert not unmapped
    assert matchup_key(2, [2, 4]) in got


def test_f3_a_correction_is_read_with_the_names_it_was_re_headed_from():
    """A correction regenerates its headings from the names current at the
    correction, so its own time is the bound: a rename confirmed on the
    20th is admissible for a revision made on the 25th and inadmissible
    for the original from the 10th."""
    today = {**IN_FORCE, 2: meta("Reserve Stuff", AFTER), 5: meta("Swanson", AFTER)}
    rev = snapshot(CTP.replace("Swanson (0-1)", "Reserve Stuff (0-1)"),
                   revision=2, revises="week-02",
                   revised_at="2026-09-25T12:00:00+00:00")
    assert frozen_at(rev) == "2026-09-25T12:00:00+00:00"
    assert frozen_at(snapshot()) == SHIPPED

    got, unmapped, _ = previews_from_snapshot(rev, 2, plain(today), names_meta=today)
    assert not unmapped and matchup_key(2, [2, 4]) in got

    _got0, unmapped0, _ = previews_from_snapshot(snapshot(), 2, plain(today),
                                                 names_meta=today)
    assert GAME_A in unmapped0


def test_f4_two_rosters_that_have_carried_one_name():
    """Roster 1 took Bandit after the issue shipped while roster 7 kept it.
    Two identical overrides are a state the table allows. Only the one in
    force at the freeze counts; and when both were, it is nobody."""
    today = {**IN_FORCE, 1: meta("Bandit", AFTER)}
    naive, unmapped_naive, _ = previews_from_snapshot(snapshot(), 2, plain(today))
    assert GAME_B in unmapped_naive, "two Bandits: the plain read cannot place it"

    got, unmapped, _ = previews_from_snapshot(snapshot(), 2, plain(today),
                                              names_meta=today)
    assert matchup_key(2, [7, 9]) in got and not unmapped

    both = {**today, 1: meta("Bandit", "2026-09-02T00:00:00+00:00")}
    got, unmapped, _ = previews_from_snapshot(snapshot(), 2, plain(both),
                                              names_meta=both)
    assert GAME_B in unmapped
    assert matchup_key(2, [1, 9]) not in got and matchup_key(2, [7, 9]) not in got


def test_f5_structural_identity_makes_names_irrelevant():
    garbage = {rid: meta(f"Nonsense {rid}", AFTER) for rid in range(1, 11)}
    frozen = [{"heading": GAME_A, "roster_ids": [2, 4]},
              {"heading": GAME_B, "roster_ids": [7, 9]}]
    got, unmapped, legacy = previews_from_snapshot(
        snapshot(matchups=frozen), 2, plain(garbage), names_meta=garbage)
    assert not unmapped and not legacy
    assert set(got) == {matchup_key(2, [2, 4]), matchup_key(2, [7, 9])}

    # the snapshot's own frozen names, with no matchup list, also beat today's
    teams = [{"roster_id": rid, "public_name": v["name"]} for rid, v in IN_FORCE.items()]
    got, unmapped, legacy = previews_from_snapshot(
        snapshot(teams=teams), 2, plain(garbage), names_meta=garbage)
    assert not unmapped and not legacy
    assert set(got) == {matchup_key(2, [2, 4]), matchup_key(2, [7, 9])}


# ------------------------------------------------------------- the pieces

def test_a_sleeper_name_is_never_evidence_about_the_past():
    today = {2: meta("Swanson", None, source="sleeper-team-name"), 4: meta("Dave")}
    assert admissible_names(today, SHIPPED) == {4: "Dave"}
    assert admissible_names(today, None) == {2: "Swanson", 4: "Dave"}, \
        "with no freeze time nothing is excluded"


def test_a_name_confirmed_at_the_freeze_is_admissible_and_one_second_later_is_not():
    at = {2: meta("Swanson", SHIPPED)}
    late = {2: meta("Swanson", "2026-09-10T12:00:01+00:00")}
    assert admissible_names(at, SHIPPED) == {2: "Swanson"}
    assert admissible_names(late, SHIPPED) == {}


def test_snapshot_names_prefer_the_issues_own_record():
    own = snapshot(teams=[{"roster_id": 2, "public_name": "Swanson"}])
    assert snapshot_names(own, {2: meta("Other")}) == {2: "Swanson"}
    assert snapshot_names(snapshot(), {2: meta("Other"), 5: meta("Late", AFTER)}) \
        == {2: "Other"}
    assert snapshot_names(snapshot(), None) == {}


def test_the_build_names_a_legacy_issue_it_had_to_match_by_name():
    got, unmapped, legacy = site_build._published_previews(snapshot(), 2, IN_FORCE)
    assert legacy and not unmapped
    assert matchup_key(2, [2, 4]) in got
    assert site_build._published_previews(None, 2, IN_FORCE) == ({}, [], False)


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
        return {rid: set(nm.lower().split())
                for rid, nm in snapshot_names(snap, None).items()}

    assert team_briefing.league_mentions(snaps, "New Hawks", 1, today) == []
    hits = team_briefing.league_mentions(snaps, "New Hawks", 1, today, tokens_for=then)
    assert len(hits) == 1 and hits[0]["issue_key"] == "week-02"
    assert "Old Falcons" in json.dumps(hits[0])


# ------------------------------------------------------------- the freeze

def test_publication_freezes_every_rosters_public_identity(tmp_path, monkeypatch):
    """What a later renderer needs to name a roster as it was named that
    day: id, public name, where it came from, when it was confirmed, the
    team-page slug. Built from the public names only -- nothing from the
    identity table, no owner display names, ever."""
    import leaguepage.issue_builder as ib
    import leaguepage.matchup_packet as mp
    from leaguepage.publish import publish_assembled_issue
    from leaguepage.storage import Storage
    from fixtures import approve, populate_league, populate_matchups

    monkeypatch.setattr(ib, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "load_managers", lambda: {})
    monkeypatch.setattr(mp, "load_coalitions",
                        lambda: {"identities": {}, "coalitions": [], "relationships": []})
    db = tmp_path / "t.sqlite3"
    season = "2027"
    with Storage(db) as s:
        populate_league(s, SURFEIT, teams=10, rounds=3, picks="complete", season=season)
        s.set_meta("current_week", "1")
        populate_matchups(s, SURFEIT, week=1, teams=10,
                          scores={rid: 90.0 + rid for rid in range(1, 11)})
        s.set_public_team_name("surfeit", 3, "The Third Estate")
        for key in ("hardware", "ctp", "power", "tracks", "fades", "forceflow",
                    "blackbox", "false-assumptions", "branches", "draft-capsules",
                    "custom"):
            s.set_issue_module(league_slug="surfeit", season=season, issue_key="draft",
                               module_key=key, included=0)
        ldir = tmp_path / "editorial" / season / "surfeit" / "draft" / "lowdown"
        ldir.mkdir(parents=True)
        (ldir / "lowdown.md").write_text("His words.\n", encoding="utf-8")
        approve(s, league_slug="surfeit", season=season, issue_key="draft",
                module_key="lowdown", base_dir=tmp_path / "editorial")
        path = publish_assembled_issue(s, SURFEIT, season, "draft",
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


# --------------------------------------------- the date, and the allowance

def test_a_re_saved_name_keeps_its_confirmation_date(tmp_path):
    """The date is when THIS name came into force. Every save used to
    overwrite it, which made August names inadmissible for September
    issues on the live data: the draft rankings were only attributable
    through rosters whose 'confirmation' post-dated the issue."""
    from leaguepage.storage import Storage

    with Storage(tmp_path / "t.sqlite3") as s:
        s.set_public_team_name("surfeit", 2, "Swanson")
        s._conn.execute("UPDATE team_names SET confirmed_at=? WHERE roster_id=2", (BEFORE,))
        s._conn.commit()
        s.set_public_team_name("surfeit", 2, "Swanson")            # a re-save
        assert s.get_public_team_name_rows("surfeit")[2]["confirmed_at"] == BEFORE
        s.set_public_team_name("surfeit", 2, "Reserve Stuff")      # a rename
        assert s.get_public_team_name_rows("surfeit")[2]["confirmed_at"] != BEFORE


def test_a_legacy_issue_is_read_with_todays_names_where_none_is_admissible_and_says_which():
    """The allowance the four legacy issues live on until they are
    republished as corrections. Reported, never silent, and never for an
    issue that froze its own identity."""
    from leaguepage import matchup_identity as mi

    today = {**IN_FORCE, 5: meta("Gary", AFTER)}
    names, legacy = mi.reading_names(snapshot(), today)
    assert names[5] == "Gary" and legacy == [5]
    assert names[2] == "Swanson"

    frozen = snapshot(teams=[{"roster_id": 2, "public_name": "Swanson"}])
    assert mi.reading_names(frozen, today) == ({2: "Swanson"}, [])


def test_the_allowance_never_makes_two_rosters_out_of_one_name():
    """Roster 1 took Bandit after the issue shipped while 7 kept it. Filling
    1 with today's name would put two Bandits in the issue; the one that
    carried it at the freeze stays alone."""
    from leaguepage import matchup_identity as mi

    today = {**IN_FORCE, 1: meta("Bandit", AFTER)}
    names, legacy = mi.reading_names(snapshot(), today)
    assert 1 not in names and legacy == []


def test_the_allowance_is_a_flag_and_off_it_is_strict(monkeypatch):
    from leaguepage import matchup_identity as mi

    monkeypatch.setattr(mi, "LEGACY_NAME_MATCHING", False)
    today = {**IN_FORCE, 5: meta("Gary", AFTER)}
    names, legacy = mi.reading_names(snapshot(), today)
    assert 5 not in names and legacy == []


def test_the_build_names_the_rosters_an_old_issue_reads_with_todays_names(tmp_path, monkeypatch):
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
        # Every override is confirmed today; the legacy issue below shipped
        # long before that, so nothing is admissible for it.
        for rid in range(1, 11):
            s.set_public_team_name("surfeit", rid, f"Team {rid}")
    pdir = tmp_path / "published" / "surfeit" / "2027"
    pdir.mkdir(parents=True)
    (pdir / "week-01.json").write_text(json.dumps({
        "league": "surfeit", "season": "2027", "issue_key": "week-01",
        "issue_label": "Week 1", "published_at": "2026-01-01T00:00:00+00:00",
        "headline": "Old words", "week": 1,
        "sections": [{"module_key": "lowdown", "title": "The Lowdown",
                      "content_md": "Team 3 looked sharp all afternoon, and nobody "
                                    "else in the league came close."}],
        "matchups": [], "inputs": {}}), encoding="utf-8")
    with Storage(db) as s:
        out = site_build.build_site(s, out_dir=tmp_path / "dist",
                                    published_dir=tmp_path / "published",
                                    editorial_dir=tmp_path / "editorial",
                                    leagues=[SURFEIT])
    legacy = [w for w in out["warnings"] if "froze no team identity" in w]
    assert len(legacy) == 1, out["warnings"]
    assert "Week 1" in legacy[0] and "republish it as a correction" in legacy[0]
    assert all(str(r) in legacy[0] for r in range(1, 11))
