"""Two regressions in what shipped, pinned so they stay fixed.

- Story memory never searched the archive for a team's callsign, and the
  search was scoped to the league after the query filled its four slots,
  so half of Disco got no callback.
- scripts/sync.py recorded half of what the Desk's sync job records: no
  Change Inbox baseline, no take evaluation.
"""
from __future__ import annotations

from leaguepage import sync_jobs
from leaguepage.config import get_league
from leaguepage.storage import Storage
from leaguepage.story_memory import retrieve_callbacks

from fixtures import populate_league, populate_matchups
from season import stock_rosters

SEASON = "2027"
DISCO = get_league("disco")


# ------------------------------------------------------------ 2. callbacks

def _archive(storage):
    storage.upsert_archive_issue(
        league_slug="disco", season="2021", week=4, title="2021 Disco Week 4",
        source_path="archive/disco/a.md", dating_confidence="high",
        body="DIP once again started the wrong quarterback and nobody was surprised.")
    storage.upsert_archive_issue(
        league_slug="disco", season="2022", week=2, title="2022 Disco Week 2",
        source_path="archive/disco/b.md", dating_confidence="high",
        body="A quick dip in scoring for everyone this week, the bye weeks are here.")
    for i in range(6):
        storage.upsert_archive_issue(
            league_slug="daddy", season="2020", week=i + 1, title=f"Daddy {i + 1}",
            source_path=f"archive/daddy/{i}.md", dating_confidence="high",
            body="McLovin, McLovin, McLovin: the Anomalies again.")
    storage.upsert_archive_issue(
        league_slug="disco", season="2023", week=7, title="2023 Disco Week 7",
        source_path="archive/disco/c.md", dating_confidence="high",
        body="McLovin drafted three tight ends and started none of them.")


def test_the_callsign_in_the_public_name_is_a_search_term(storage):
    _archive(storage)
    team = {"team_slug": "boutte-qbs-dip", "team_name": "Boutte QBs",
            "display_name": "Boutte QBs (DIP)", "roster_id": 8, "manager_keys": []}
    hits = retrieve_callbacks(storage, "disco", [team], {}, season="2026")
    titles = {h["title"] for h in hits}
    assert "2021 Disco Week 4" in titles
    # "dip" the verb is not DIP the manager
    assert "2022 Disco Week 2" not in titles
    assert all(h["matched_term"] == "DIP" for h in hits)


def test_the_search_is_scoped_to_the_league_before_the_slots_fill(storage):
    """Six other-league issues shout the term; the one Disco issue that
    names him must still come back for a Disco packet."""
    _archive(storage)
    team = {"team_slug": "statistical-anomalies-mclovin", "team_name": "Statistical Anomalies",
            "display_name": "Statistical Anomalies (McLovin)", "roster_id": 1, "manager_keys": []}
    hits = retrieve_callbacks(storage, "disco", [team], {}, season="2026")
    assert hits and all(h["source_league"] == "disco" for h in hits)
    assert any(h["title"] == "2023 Disco Week 7" for h in hits)


def test_a_scoped_search_is_memoised_by_its_scope(storage):
    _archive(storage)
    from leaguepage import request_memo
    token = request_memo.begin()
    try:
        broad = storage.search_archive('"McLovin"', limit=4)
        narrow = storage.search_archive('"McLovin"', limit=4, league_slugs=("disco",))
    finally:
        request_memo.end(token)
    assert {h["league_slug"] for h in broad} == {"daddy"}
    assert {h["league_slug"] for h in narrow} == {"disco"}


def test_in_a_matchup_only_an_issue_naming_both_sides_is_strong(storage):
    """Callsign search found a one-sided line for nearly every roster, and
    each one scored the matchup a strong callback. The pairing the archive
    actually has, DIP against McLovin, lost its lift to games with none."""
    _archive(storage)
    storage.upsert_archive_issue(
        league_slug="disco", season="2024", week=9, title="2024 Disco Week 9",
        source_path="archive/disco/d.md", dating_confidence="high",
        body="DIP and McLovin traded quarterbacks and both regretted it by Sunday.")
    dip = {"team_slug": "boutte-qbs-dip", "team_name": "Boutte QBs",
           "display_name": "Boutte QBs (DIP)", "roster_id": 8, "manager_keys": []}
    mc = {"team_slug": "statistical-anomalies-mclovin", "team_name": "Statistical Anomalies",
          "display_name": "Statistical Anomalies (McLovin)", "roster_id": 1,
          "manager_keys": []}
    hits = retrieve_callbacks(storage, "disco", [dip, mc], {}, season="2026")
    assert hits[0]["title"] == "2024 Disco Week 9"
    assert hits[0]["pair"] and hits[0]["strength"] == "strong"
    assert all(h["strength"] == "supporting" for h in hits[1:])

    other = {"team_slug": "the-dude", "team_name": "The Dude",
             "display_name": "The Dude", "roster_id": 3, "manager_keys": []}
    one_sided = retrieve_callbacks(storage, "disco", [dip, other], {}, season="2026")
    assert one_sided and all(h["strength"] == "supporting" for h in one_sided)
    # a single team's own packet still gets its best line as strong
    alone = retrieve_callbacks(storage, "disco", [dip], {}, season="2026")
    assert alone[0]["strength"] == "strong"


# ------------------------------------------------------------ 3. the sync script

def test_the_terminal_sync_records_what_the_desk_sync_records(tmp_path):
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, DISCO, teams=12, rounds=3, picks="complete", season=SEASON)
        stock_rosters(s, DISCO, 12)
        populate_matchups(s, DISCO, week=1, teams=12,
                          scores={rid: 90.0 + rid for rid in range(1, 13)})
        s.set_meta("current_week", "1")
        assert s.latest_sync_snapshot(DISCO.slug, SEASON) is None
        bits = sync_jobs.record_league_context(s, DISCO, 1)
        assert any("change snapshot recorded" in b for b in bits)
        assert s.latest_sync_snapshot(DISCO.slug, SEASON) is not None
        # a second run with nothing changed is not a new baseline
        assert not any("change snapshot" in b for b in sync_jobs.record_league_context(s, DISCO, 1))


def test_the_sync_script_calls_the_shared_function():
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "scripts" / "sync.py").read_text(encoding="utf-8")
    assert "record_league_context" in src
    assert "change_inbox" not in src and "record_snapshot" not in src
