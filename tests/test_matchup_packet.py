from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from leaguepage.config import get_league
from leaguepage.desk import create_app
from leaguepage.matchup_packet import ROUGH_DRAFT_MARKER, build_weekly_packet
from leaguepage.storage import Storage

from fixtures import TEST_LEAGUE, populate_league, populate_matchups


@pytest.fixture
def week_env(storage, tmp_path, monkeypatch):
    import leaguepage.matchup_packet as mp

    monkeypatch.setattr(mp, "load_managers", lambda: {})
    monkeypatch.setattr(mp, "load_coalitions",
                        lambda: {"identities": {}, "coalitions": [], "relationships": []})
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10)
    return storage, tmp_path


def _pair_of(storage, slug: str, league=TEST_LEAGUE, week: int = 1) -> list[int]:
    from leaguepage.matchup_packet import compute_week

    sm = next(x for x in compute_week(storage, league, week)["scored"]
              if x["matchup"]["matchup_slug"] == slug)
    return [t["roster_id"] for t in sm["matchup"]["teams"]]


def test_packet_layout_and_authoring_brief(week_env):
    storage, tmp = week_env
    root = build_weekly_packet(storage, TEST_LEAGUE, 1, base_dir=tmp)
    assert root is not None
    mdirs = sorted((root / "matchups").iterdir())
    assert len(mdirs) == 5
    gen = mdirs[0] / "generated"
    for f in ("data.json", "analytics.json", "history.md", "story_memory.md",
              "angles.md", "evidence.json", "AUTHORING.md"):
        assert (gen / f).exists(), f
    authoring = (gen / "AUTHORING.md").read_text(encoding="utf-8")
    # the authoritative skill path is required reading
    assert ".claude/skills/my-writing-style/SKILL.md" in authoring
    assert "UNVERIFIED / DO NOT ASSERT" in authoring
    assert ROUGH_DRAFT_MARKER in authoring
    analytics = json.loads((gen / "analytics.json").read_text(encoding="utf-8"))
    assert "not objective" in analytics["score_disclaimer"]


def test_packet_idempotent_and_preserves_commissioner_files(week_env):
    storage, tmp = week_env
    root = build_weekly_packet(storage, TEST_LEAGUE, 1, base_dir=tmp)
    slug_dir = sorted((root / "matchups").iterdir())[0]
    notes = slug_dir / "commissioner_notes.md"
    notes.write_text("# Notes\n\nRoast the bench.\n", encoding="utf-8")
    draft = slug_dir / "draft.md"
    draft.write_text("my precious draft\n", encoding="utf-8")
    # The briefs read his files, so they are expected to change when he
    # writes one; everything else must come back byte-identical.
    snapshot = {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8")
                for p in root.rglob("*") if p.is_file() and "week.json" not in p.name
                and "AUTHORING" not in p.name and "CTP_PACKAGE" not in p.name}
    build_weekly_packet(storage, TEST_LEAGUE, 1, base_dir=tmp)
    for rel, text in snapshot.items():
        assert (root / rel).read_text(encoding="utf-8") == text, rel
    # notes flowed into the rebuilt AUTHORING
    authoring = (slug_dir / "generated" / "AUTHORING.md").read_text(encoding="utf-8")
    assert "Roast the bench." in authoring
    # and the package brief now knows his preview is written
    package = (root / "generated" / "CTP_PACKAGE.md").read_text(encoding="utf-8")
    assert f"written: his preview is `../matchups/{slug_dir.name}/draft.md`" in package


def test_selected_angle_and_revisions_flow_into_authoring(week_env):
    storage, tmp = week_env
    root = build_weekly_packet(storage, TEST_LEAGUE, 1, base_dir=tmp)
    slug = sorted(p.name for p in (root / "matchups").iterdir())[0]
    rids = _pair_of(storage, slug)
    storage.set_matchup_state(league_slug="testleague", season="2026", week=1,
                              roster_ids=rids, slug=slug,
                              selected_angle_id=f"{slug}:competitive",
                              revision_requests=["shorter", "new opening: colder"])
    build_weekly_packet(storage, TEST_LEAGUE, 1, base_dir=tmp)
    authoring = (root / "matchups" / slug / "generated" / "AUTHORING.md").read_text(encoding="utf-8")
    assert f"SELECTED" in authoring and f"{slug}:competitive" in authoring
    assert "- shorter" in authoring and "new opening: colder" in authoring


def test_desk_matchup_decisions_persist(tmp_path):
    db = tmp_path / "desk.sqlite3"
    with Storage(db) as s:
        populate_league(s, get_league("surfeit"), teams=10, rounds=3, picks="complete")
        populate_matchups(s, get_league("surfeit"), week=1, teams=10)
    client = TestClient(create_app(db))
    r = client.get("/commissioner/surfeit/2026/week/1/matchups")
    assert r.status_code == 200
    # find a slug from the page
    slug = "team-1-vs-team-2"
    r = client.post(f"/commissioner/surfeit/2026/week/1/matchups/{slug}/angle",
                    data={"angle_id": f"{slug}:competitive", "action": "select", "note": ""},
                    follow_redirects=False)
    assert r.status_code == 303
    r = client.post(f"/commissioner/surfeit/2026/week/1/matchups/{slug}/prominence",
                    data={"prominence": "CAPSULE"})
    r = client.post(f"/commissioner/surfeit/2026/week/1/matchups/{slug}/angle",
                    data={"action": "note", "note": "watch the TE room", "angle_id": ""})
    with Storage(db) as s:
        state = next(r for r in s.list_matchup_states("surfeit", "2026", 1).values()
                     if r["slug"] == slug)
    assert state["selected_angle_id"] == f"{slug}:competitive"
    assert state["prominence_override"] == "CAPSULE"
    assert state["angle_note"] == "watch the TE room"


def test_desk_draft_and_revision_requests_persist(tmp_path, monkeypatch):
    """The Lab's draft form and its revision queue, keyed on the pair.

    There used to be approve/lock/reject buttons here writing a stage word
    nothing read; a preview is approved by approving Common Tactical
    Picture. What the Lab still owns is the draft text, the name it was
    written under, and the requests queued for the next Claude Code pass.
    """
    import leaguepage.desk as desk_mod

    db = tmp_path / "desk.sqlite3"
    with Storage(db) as s:
        populate_league(s, get_league("surfeit"), teams=10, rounds=3, picks="complete")
        populate_matchups(s, get_league("surfeit"), week=1, teams=10)
    # sandbox the editorial dir the desk writes drafts into
    monkeypatch.setattr(desk_mod, "week_dir",
                        lambda league, season, week, base_dir=None:
                        tmp_path / "editorial" / season / league.slug / f"week-{week:02d}")
    client = TestClient(create_app(db))
    slug = "team-1-vs-team-2"
    client.post(f"/commissioner/surfeit/2026/week/1/matchups/{slug}/draft",
                data={"draft_text": "Clean edited preview."})
    with Storage(db) as s:
        row = next(r for r in s.list_matchup_states("surfeit", "2026", 1).values()
                   if r["slug"] == slug)
    assert (row["roster_lo"], row["roster_hi"]) == (1, 2)
    # revision request queues for the next Claude Code pass
    client.post(f"/commissioner/surfeit/2026/week/1/matchups/{slug}/revision",
                data={"request_type": "shorter", "detail": "cut 50 words"})
    with Storage(db) as s:
        state = s.get_matchup_state(league_slug="surfeit", season="2026", week=1,
                                    roster_ids=(1, 2))
    assert "shorter: cut 50 words" in state["revision_requests"]
    assert state["slug"] == slug


