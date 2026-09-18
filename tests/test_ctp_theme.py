"""The Weekly CTP theme: one editorial point of view per week, kept private.

What is pinned here: the theme saves at the issue level through the research
port, flows into every matchup brief and the week's package brief, shows the
previous four same-league themes, never touches his prose, never blocks a
publish, never reaches a snapshot or a clipboard envelope, and adds no second
authoring system or second copy of state.
"""
from __future__ import annotations

import hashlib
import json

import pytest
from fastapi.testclient import TestClient

import leaguepage.config as cfg
import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
from leaguepage import ctp_theme, prose_store
from leaguepage.config import get_league
from leaguepage.desk import create_app
from leaguepage.issue_builder import assemble_issue, write_authoring_index
from leaguepage.matchup_packet import CTP_CONTRACT, build_weekly_packet
from leaguepage.storage import Storage

from fixtures import populate_league, populate_matchups

SEASON = "2027"
LG = get_league("surfeit")
OTHER = get_league("disco")
W3 = f"/commissioner/surfeit/{SEASON}/issue/week-03"
SENTINEL_THEME = "Zebra Quartermaster Gambit"
SENTINEL_GUIDANCE = "Oblique heliotrope guidance nobody should ever read."


@pytest.fixture
def env(tmp_path, monkeypatch):
    ed = tmp_path / "editorial"
    monkeypatch.setattr(ib, "EDITORIAL_DIR", ed)
    monkeypatch.setattr(mp, "EDITORIAL_DIR", ed)
    monkeypatch.setattr(cfg, "PUBLISHED_DIR", tmp_path / "published")
    monkeypatch.setattr(mp, "load_managers", lambda: {})
    monkeypatch.setattr(mp, "load_coalitions",
                        lambda: {"identities": {}, "coalitions": [], "relationships": []})
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        for wk in (1, 2):
            populate_matchups(s, LG, week=wk, teams=10,
                              scores={rid: 90.0 + rid * wk for rid in range(1, 11)})
        populate_matchups(s, LG, week=3, teams=10)          # not played yet
        s.set_meta("current_week", "3")
    for key in ("week-01", "week-02", "week-03"):
        idir = ed / SEASON / "surfeit" / key
        (idir / "lowdown").mkdir(parents=True)
        (idir / "lowdown" / "lowdown.md").write_text("# The Lowdown\n\nHis words.\n",
                                                     encoding="utf-8")
        (idir / "sections").mkdir()
        (idir / "proposals").mkdir()
    return TestClient(create_app(db_path=db)), db, ed


def _idir(ed, key="week-03", league="surfeit"):
    return ed / SEASON / league / key


def _save(client, theme, guidance="", key="week-03", back="room"):
    return client.post(f"/commissioner/surfeit/{SEASON}/issue/{key}/ctp-theme",
                       data={"ctp_theme": theme, "ctp_guidance": guidance, "back": back},
                       follow_redirects=False)


def _build(db, ed, week=3):
    with Storage(db) as s:
        return build_weekly_packet(s, LG, week)


def _briefs(root):
    return sorted((root / "matchups").glob("*/generated/AUTHORING.md"))


# ------------------------------------------------------------ saving it

def test_theme_and_guidance_save_at_the_issue_level(env):
    client, db, ed = env
    r = _save(client, "  The Confidence Game ", "Everyone thinks Week 1\r\nproved something.")
    assert r.status_code == 303
    assert r.headers["location"].endswith("/issue/week-03/room#ctp")
    rec = ctp_theme.read(LG, SEASON, "week-03")
    assert rec == {"theme": "The Confidence Game",
                   "guidance": "Everyone thinks Week 1\nproved something."}
    # the research port's file, and nothing on the issues row
    body = (_idir(ed) / "ctp" / "theme.md").read_text(encoding="utf-8")
    assert body.startswith("# The Confidence Game\n")
    with Storage(db) as s:
        assert (s.get_issue("surfeit", SEASON, "week-03") or {}).get("theme") is None


def test_the_long_form_editor_returns_to_itself(env):
    client, _db, _ed = env
    r = _save(client, "Triage", back="")
    assert r.headers["location"].endswith("/issue/week-03/edit#sec-ctp")


def test_saving_a_blank_theme_clears_it(env):
    client, _db, _ed = env
    _save(client, "Triage")
    _save(client, "", "")
    assert ctp_theme.read(LG, SEASON, "week-03") == {"theme": "", "guidance": ""}


def test_only_a_canonical_weekly_issue_has_a_ctp_theme(env):
    client, _db, ed = env
    r = _save(client, "Triage", key="draft")
    assert r.status_code == 400
    assert not (ed / SEASON / "surfeit" / "draft" / "ctp").exists()
    # `week-3` would save under one directory and refresh week-03's briefs
    for key in ("week-3", "week-xx", "week-003", "week--1", "week-00", "week-０３"):
        assert _save(client, "Triage", key=key).status_code == 400, key
    assert not list(ed.rglob("theme.md"))
    assert ctp_theme.week_of("week--1") is None and ctp_theme.week_of("week-00") is None
    assert ctp_theme.week_of("week-12") == 12


@pytest.mark.parametrize("season", ["%2E%2E", "..%5C..", "20a7", "27", "２０２７"])
def test_a_season_that_is_not_a_year_writes_nothing(env, tmp_path, season):
    client, _db, ed = env
    r = client.post(f"/commissioner/surfeit/{season}/issue/week-03/ctp-theme",
                    data={"ctp_theme": "Escape"}, follow_redirects=False)
    assert r.status_code in (400, 404)
    assert not [p for p in tmp_path.rglob("theme.md")]


def test_the_research_port_refuses_a_segment_that_climbs(env):
    from leaguepage.editorial_state import SqliteEditorialState

    _client, db, ed = env
    with Storage(db) as s:
        port = SqliteEditorialState(s, base_dir=ed)
        for bad in ("..", ".hidden", "a/b", "a\\b", "c:x", ""):
            with pytest.raises(ValueError):
                port.set_research("surfeit", bad, "week-03", "ctp", "theme.md", "x")
            with pytest.raises(ValueError):
                port.set_research("surfeit", SEASON, "week-03", "ctp", bad or ".", "x")
    assert not list(ed.parent.rglob("theme.md")) and not list(ed.parent.rglob("x"))


def test_on_postgres_the_theme_is_read_where_the_route_wrote_it(env, monkeypatch):
    """The route writes a research_artifacts row on Postgres. Every reader
    (the card, the briefs, the recent list) must read that row, never a
    stale or absent file on this machine's disk."""
    from contextlib import contextmanager
    from types import SimpleNamespace

    from leaguepage import editorial_store

    client, db, ed = env
    rows: dict = {}
    real_reader = ctp_theme._read_postgres

    class State:
        def set_research(self, league, season, issue, scope, name, body):
            rows[(league, season, issue, scope, name)] = body

    class Store:
        @contextmanager
        def action(self, actor=None):
            yield SimpleNamespace(state=State())

    monkeypatch.setattr(ctp_theme, "_backend", lambda: "postgres")
    monkeypatch.setattr(ctp_theme, "_read_postgres", lambda lg, season, key, name:
                        rows.get((lg, season, key, ctp_theme.SCOPE, name)))
    with monkeypatch.context() as m:
        m.setattr(editorial_store, "store", lambda *a, **k: Store())
        assert _save(client, "Beta Middle", key="week-02").status_code == 303
        assert _save(client, "Postgres Parity", "Read it from the row.").status_code == 303
    assert rows[("surfeit", SEASON, "week-03", "ctp", "theme.md")].startswith(
        "# Postgres Parity\n")
    assert not list(ed.rglob("theme.md"))              # nothing went to disk
    assert ctp_theme.read(LG, SEASON, "week-03") == {
        "theme": "Postgres Parity", "guidance": "Read it from the row."}
    root = _build(db, ed)
    brief = _briefs(root)[0].read_text(encoding="utf-8")
    assert "WEEKLY CTP THEME: Postgres Parity" in brief
    assert "W2: Beta Middle" in brief
    room = client.get(f"{W3}/room").text
    assert 'value="Postgres Parity"' in room
    # Claude Code's own files are local files on every backend: the plan
    # and the suggestions are read from disk, where it writes them
    slug = _briefs(root)[0].parent.parent.name
    (_idir(ed) / "ctp").mkdir(exist_ok=True)
    (_idir(ed) / "ctp" / "plan.md").write_text(
        f"Theme: Postgres Parity\n\n## {slug}\nRiff: PLANNED-ON-DISK.\n", encoding="utf-8")
    (_idir(ed) / "ctp" / "themes.md").write_text("## SUGGESTED-ON-DISK\nWhy.\n",
                                                 encoding="utf-8")
    _build(db, ed)
    assert "PLANNED-ON-DISK" in _briefs(root)[0].read_text(encoding="utf-8")
    assert "SUGGESTED-ON-DISK" in client.get(f"{W3}/room").text
    # and with no DATABASE_URL the real reader refuses rather than falling
    # back to the disk, which would be the split this exists to prevent
    from leaguepage import settings

    monkeypatch.setattr(ctp_theme, "_read_postgres", real_reader)
    monkeypatch.setattr(settings, "get", lambda *_a, **_k: None)
    with pytest.raises(prose_store.ProseError):
        ctp_theme.read(LG, SEASON, "week-03")


def test_the_research_port_and_the_reader_agree(env, tmp_path):
    """The route writes through the port; the briefs read the path. They
    must be the same file on this backend."""
    from leaguepage.editorial_state import SqliteEditorialState

    _client, db, ed = env
    with Storage(db) as s:
        SqliteEditorialState(s, base_dir=ed).set_research(
            "surfeit", SEASON, "week-03", ctp_theme.SCOPE, ctp_theme.THEME_NAME,
            ctp_theme.render("Hold the Line", "Nobody moves."))
    assert ctp_theme.read(LG, SEASON, "week-03", ed) == {
        "theme": "Hold the Line", "guidance": "Nobody moves."}


# ------------------------------------------------ into every brief it goes

def test_the_theme_flows_into_every_matchup_brief_and_the_package(env):
    client, db, ed = env
    _save(client, "The Confidence Game", "Show five kinds of certainty.")
    root = _build(db, ed)
    briefs = _briefs(root)
    assert len(briefs) == 5
    for b in briefs:
        text = b.read_text(encoding="utf-8")
        assert "WEEKLY CTP THEME: The Confidence Game" in text
        assert "EDITORIAL INTENT: Show five kinds of certainty." in text
        assert "generated/CTP_PACKAGE.md" in text
        assert "proposals/matchup--" in text            # same canonical destination
    pkg = (root / "generated" / ctp_theme.PACKAGE_NAME).read_text(encoding="utf-8")
    assert "WEEKLY CTP THEME: The Confidence Game" in pkg
    assert pkg.count("packet: `../matchups/") == 5
    assert "one package, one sitting" in pkg
    assert "## Redrafting one preview" in pkg
    assert "League evidence from week 2" in pkg         # the last completed week
    assert "- Highest score: " in pkg                   # real evidence lines
    assert "(no completed week yet)" not in pkg
    for shape in ("This is a matchup between", "There are two kinds of"):
        assert shape in pkg                             # the banned openers are named


def test_the_package_points_at_the_previews_he_already_wrote(env):
    client, db, ed = env
    root = _build(db, ed)
    slug = _briefs(root)[0].parent.parent.name
    (_idir(ed) / "matchups" / slug / "draft.md").write_text("His preview.\n",
                                                            encoding="utf-8")
    _build(db, ed)
    pkg = (root / "generated" / ctp_theme.PACKAGE_NAME).read_text(encoding="utf-8")
    assert f"written: his preview is `../matchups/{slug}/draft.md`" in pkg
    assert pkg.count("written: his preview is") == 1
    assert "never propose over it" in pkg


def test_saving_refreshes_briefs_already_built_and_nothing_else(env):
    client, db, ed = env
    root = _build(db, ed)
    brief = _briefs(root)[0]
    data = brief.parent / "data.json"
    before_brief = brief.read_text(encoding="utf-8")
    before_data = data.read_bytes()
    assert ctp_theme.NO_THEME in before_brief
    _save(client, "Buyer's Remorse", "Everyone paid too much for Week 1.")
    after = brief.read_text(encoding="utf-8")
    assert "WEEKLY CTP THEME: Buyer's Remorse" in after
    assert ctp_theme.NO_THEME not in after
    # only the delimited block moved
    outside = lambda t: ctp_theme._BLOCK_RE.sub("", t)  # noqa: E731
    assert outside(after) == outside(before_brief)
    assert data.read_bytes() == before_data
    pkg = (root / "generated" / ctp_theme.PACKAGE_NAME).read_text(encoding="utf-8")
    assert "WEEKLY CTP THEME: Buyer's Remorse" in pkg


def test_a_rebuild_is_stable(env):
    """The packet's idempotence contract covers the new package brief."""
    client, db, ed = env
    _save(client, "Triage")
    root = _build(db, ed)
    first = (root / "generated" / ctp_theme.PACKAGE_NAME).read_bytes()
    _build(db, ed)
    assert (root / "generated" / ctp_theme.PACKAGE_NAME).read_bytes() == first


def test_recent_themes_are_this_leagues_previous_four(env):
    client, db, ed = env
    _save(client, "Alpha Opening", key="week-01")
    _save(client, "Beta Middle", key="week-02")
    # the other league's theme must never leak across
    (_idir(ed, "week-02", "disco") / "ctp").mkdir(parents=True)
    (_idir(ed, "week-02", "disco") / "ctp" / "theme.md").write_text(
        "# Disco Only\n", encoding="utf-8")
    root = _build(db, ed)
    pkg = (root / "generated" / ctp_theme.PACKAGE_NAME).read_text(encoding="utf-8")
    brief = _briefs(root)[0].read_text(encoding="utf-8")
    for text in (pkg, brief):
        assert "W2: Beta Middle; W1: Alpha Opening" in text
        assert "Disco Only" not in text


def test_the_recent_window_is_four_issues(tmp_path):
    ed = tmp_path / "editorial"
    for wk in range(1, 7):
        d = ed / SEASON / "surfeit" / f"week-{wk:02d}" / "ctp"
        d.mkdir(parents=True)
        (d / "theme.md").write_text(f"# Theme {wk}\n", encoding="utf-8")
    got = ctp_theme.recent(LG, SEASON, "week-07", ed)
    assert [r["week"] for r in got] == [6, 5, 4, 3]
    assert ctp_theme.recent(LG, SEASON, "week-01", ed) == []
    assert ctp_theme.recent(LG, SEASON, "draft", ed) == []


def test_a_planned_riff_is_carried_into_its_own_brief(env):
    client, db, ed = env
    _save(client, "The Confidence Game")
    root = _build(db, ed)
    slugs = [b.parent.parent.name for b in _briefs(root)]
    (_idir(ed) / "ctp").mkdir(exist_ok=True)
    (_idir(ed) / "ctp" / "plan.md").write_text(
        f"# Plan\n\nTheme: The Confidence Game\n\n"
        f"## {slugs[0]}\nStory: the bench outscored the lineup.\n"
        f"Riff: confidence the loss proved the roster is good.\n\n"
        f"## {slugs[1]}\nStory: no moves at 1-0.\nRiff: inactivity as discipline.\n",
        encoding="utf-8")
    _save(client, "The Confidence Game")          # a save refreshes the blocks
    first = _briefs(root)[0].read_text(encoding="utf-8")
    second = _briefs(root)[1].read_text(encoding="utf-8")
    third = _briefs(root)[2].read_text(encoding="utf-8")
    assert "confidence the loss proved the roster is good" in first
    assert "inactivity as discipline" in second
    assert "inactivity as discipline" not in first
    assert "not planned yet" in third


def test_plan_parsing():
    riffs = ctp_theme.plan_riffs("# x\n\n## a-vs-b\nStory: s\nRiff: r\n\n## c-vs-d\n\n## e-vs-f\nRiff: q\n")
    assert riffs == {"a-vs-b": "Story: s\nRiff: r", "e-vs-f": "Riff: q"}


def test_plan_parsing_tolerates_how_a_plan_actually_gets_written():
    text = ("Theme: `The Confidence Game`\r\n\r\n"
            "## `a-vs-b`\r\nRiff: backticked\r\n\r\n"
            "## c-vs-d: Basement Brawl\nRiff: titled\n\n"
            "## Opener check\nAll six openers differ.\n\n"
            "##   e-vs-f   \nRiff: spaced\n")
    riffs = ctp_theme.plan_riffs(text, {"a-vs-b", "c-vs-d", "e-vs-f"})
    assert riffs == {"a-vs-b": "Riff: backticked", "c-vs-d": "Riff: titled",
                     "e-vs-f": "Riff: spaced"}
    # a stray section never runs on into the matchup above it
    assert "openers" not in riffs["c-vs-d"]
    assert ctp_theme.plan_theme(text) == "`The Confidence Game`"
    assert ctp_theme._same_theme(ctp_theme.plan_theme(text), "the confidence game")
    assert ctp_theme.plan_theme("## a-vs-b\nTheme: inside a section\n") == ""
    # a title above the Theme line is fine
    assert ctp_theme.plan_theme("# Plan\n\nTheme: Triage\n\n## a-vs-b\nRiff: r\n") == "Triage"


def test_any_heading_ends_a_riff_and_only_level_two_names_one():
    text = ("Theme: X\n\n## a-vs-b\nRiff: RA\n\n"
            "  ## c-vs-d\nRiff: RC\n\n"
            "### Opener check\nAll differ.\n\n"
            "# Package checks\nDiscarded riff for a-vs-b: vindication.\n")
    assert ctp_theme.plan_riffs(text, {"a-vs-b", "c-vs-d"}) == {
        "a-vs-b": "Riff: RA", "c-vs-d": "Riff: RC"}


def test_a_different_theme_is_never_the_same_theme():
    same = ctp_theme._same_theme
    assert same("`The Confidence Game`", "the confidence  game")
    assert same("Buyer’s Remorse", "BUYER’S REMORSE")
    for a, b in (("🔥", "🧊"), ("日本", "中国"), ("???", "!!!"), ("Café", "Cafè"),
                 ("The 🐐", "The 🤡"), ("½ Measures", "Measures")):
        assert not same(a, b), (a, b)
    assert not same("", "") and not same("Triage", "")


def test_a_plan_for_an_earlier_theme_is_set_aside(env):
    client, db, ed = env
    _save(client, "The Confidence Game")
    root = _build(db, ed)
    slugs = [b.parent.parent.name for b in _briefs(root)]
    (_idir(ed) / "ctp").mkdir(exist_ok=True)
    (_idir(ed) / "ctp" / "plan.md").write_text(
        f"Theme: The Confidence Game\n\n## {slugs[0]}\nRiff: certainty after one week.\n",
        encoding="utf-8")
    _save(client, "The Confidence Game")
    assert "certainty after one week" in _briefs(root)[0].read_text(encoding="utf-8")
    # he changes the theme: the old riff must not ride along under the new one
    _save(client, "Buyer's Remorse")
    brief = _briefs(root)[0].read_text(encoding="utf-8")
    assert "certainty after one week" not in brief
    assert 'written for "The Confidence Game"' in brief
    pkg = (root / "generated" / ctp_theme.PACKAGE_NAME).read_text(encoding="utf-8")
    assert "RIFF PLAN: the plan on file was written for \"The Confidence Game\"" in pkg
    room = client.get(f"{W3}/room").text
    assert "written for an earlier" in room
    # a rebuild agrees with the refresh
    _build(db, ed)
    assert "certainty after one week" not in _briefs(root)[0].read_text(encoding="utf-8")
    # a plan with no Theme line is never trusted either
    (_idir(ed) / "ctp" / "plan.md").write_text(
        f"## {slugs[0]}\nRiff: undated.\n", encoding="utf-8")
    _save(client, "Buyer's Remorse")
    assert "undated" not in _briefs(root)[0].read_text(encoding="utf-8")


def test_with_no_theme_no_riff_is_used_and_claude_picks_none(env):
    client, db, ed = env
    root = _build(db, ed)
    slugs = [b.parent.parent.name for b in _briefs(root)]
    (_idir(ed) / "ctp").mkdir(exist_ok=True)
    (_idir(ed) / "ctp" / "plan.md").write_text(
        f"Theme: Leftover\n\n## {slugs[0]}\nRiff: from a cleared theme.\n",
        encoding="utf-8")
    _save(client, "", "Keep it dry this week.")
    brief = _briefs(root)[0].read_text(encoding="utf-8")
    assert ctp_theme.NO_THEME in brief
    assert "from a cleared theme" not in brief
    assert "THIS MATCHUP'S RIFF: none." in brief
    assert "Do not pick a theme yourself" in brief
    assert "EDITORIAL INTENT (no theme chosen yet): Keep it dry this week." in brief
    pkg = (root / "generated" / ctp_theme.PACKAGE_NAME).read_text(encoding="utf-8")
    assert "suggest, never choose" in pkg
    # the two requests a blank week can bring are told apart
    assert "Asked for theme suggestions:** write `../ctp/themes.md` and stop." in pkg
    assert "Asked to draft with no theme set:" in pkg


def test_recent_skips_weeks_with_no_theme(tmp_path):
    ed = tmp_path / "editorial"
    # week 5 is what the route stores for guidance with the theme cleared
    bodies = {3: "# Three\n", 4: "", 5: ctp_theme.render("", "Guidance only."),
              6: "# Six\n"}
    for wk, body in bodies.items():
        d = ed / SEASON / "surfeit" / f"week-{wk:02d}" / "ctp"
        d.mkdir(parents=True)
        (d / "theme.md").write_text(body, encoding="utf-8")
    got = ctp_theme.recent(LG, SEASON, "week-07", ed)
    assert [r["week"] for r in got] == [6, 3]
    assert ctp_theme.recent_line(got) == "W6: Six; W3: Three"


# -------------------------------------------------- nothing of his is touched

def test_changing_the_theme_never_touches_commissioner_prose(env):
    client, db, ed = env
    root = _build(db, ed)
    slug = _briefs(root)[0].parent.parent.name
    idir = _idir(ed)
    files = {
        idir / "matchups" / slug / "draft.md": "His preview.\n",
        idir / "sections" / "ctp.md": "His opening remarks.\n",
        idir / "proposals" / f"matchup--{slug}.md": "A Claude proposal.\n",
        idir / "lowdown" / "lowdown.md": "# The Lowdown\n\nStill his.\n",
        idir / "matchups" / slug / "commissioner_notes.md": "private note\n",
    }
    for path, text in files.items():
        path.write_text(text, encoding="utf-8")
    before = {p: p.read_bytes() for p in files}
    _save(client, "The Bill Comes Due", "Regression arrives.")
    _save(client, "Hold the Line", "")
    assert {p: p.read_bytes() for p in files} == before


# ---------------------------------------------------- never a blocker

def test_no_theme_never_blocks_publication(env):
    client, db, ed = env
    root = _build(db, ed)
    assert ctp_theme.NO_THEME in (root / "generated" / ctp_theme.PACKAGE_NAME).read_text(
        encoding="utf-8")
    with Storage(db) as s:
        assemble_issue(s, LG, SEASON, "week-03", week=3, enforce=True)
    room = client.get(f"{W3}/room").text
    assert "No weekly CTP theme set." in room
    assert "Nothing blocks publishing." in room


# ------------------------------------------------------------- privacy

def test_theme_and_guidance_never_leave_the_private_briefs(env, tmp_path):
    from leaguepage import publish as pub

    client, db, ed = env
    _save(client, SENTINEL_THEME, SENTINEL_GUIDANCE)
    root = _build(db, ed)
    slug = _briefs(root)[0].parent.parent.name
    (_idir(ed) / "matchups" / slug / "draft.md").write_text(
        "A preview he wrote.\n", encoding="utf-8")
    with Storage(db) as s:
        assembled = assemble_issue(s, LG, SEASON, "week-03", week=3)
        out = pub.publish_assembled_issue(s, LG, SEASON, "week-03", week=3,
                                          published_dir=tmp_path / "published")
    for leak in (json.dumps(assembled, default=str), out.read_text(encoding="utf-8")):
        assert SENTINEL_THEME not in leak and SENTINEL_GUIDANCE not in leak
    # the clipboard envelopes: a path to the package, never the theme
    for to in ("claude", "chatgpt"):
        p = client.get(f"{W3}/edit/claude-prompt",
                       params={"section": f"matchup:{slug}", "to": to}).json()["prompt"]
        assert SENTINEL_THEME not in p and SENTINEL_GUIDANCE not in p
        if to == "claude":
            assert "generated/CTP_PACKAGE.md" in p
    # the tracked task list points at the package and carries no theme
    index = write_authoring_index(LG, SEASON, "week-03").read_text(encoding="utf-8")
    assert "generated/CTP_PACKAGE.md" in index and SENTINEL_THEME not in index
    assert "- AUTHORING_INDEX.md" not in write_authoring_index(
        LG, SEASON, "week-03").read_text(encoding="utf-8")
    # positive control: the private brief does carry it
    assert SENTINEL_THEME in _briefs(root)[0].read_text(encoding="utf-8")
    # and the public-output guard knows the private names
    from leaguepage.privacy import ALWAYS_FORBIDDEN
    assert "CTP_PACKAGE" in ALWAYS_FORBIDDEN and "WEEKLY CTP THEME" in ALWAYS_FORBIDDEN


def test_published_history_is_unchanged(env, tmp_path):
    from leaguepage import publish as pub

    client, db, ed = env
    with Storage(db) as s:
        snap = pub.publish_assembled_issue(s, LG, SEASON, "week-01", week=1,
                                           published_dir=tmp_path / "published")
    digest = hashlib.sha256(snap.read_bytes()).hexdigest()
    _save(client, "Regression Comes for Us All", key="week-01")
    _save(client, "Small Sample, Big Feelings", key="week-02")
    _build(db, ed, week=2)
    assert hashlib.sha256(snap.read_bytes()).hexdigest() == digest
    assert client.get(f"/commissioner/surfeit/{SEASON}/issue/week-01/room").status_code == 200


# --------------------------------------- one workflow, one copy of state

def test_the_same_canonical_ctp_workflow(env):
    _client, db, ed = env
    assert "Every week has an editorial point of view." in CTP_CONTRACT
    assert "—" not in CTP_CONTRACT
    for kept in ("At most 3 paragraphs", "Exactly one sentence", "No odds",
                 "No heading", "last week's result", '"they"'):
        assert kept in CTP_CONTRACT, kept
    # no new prose kind, and the theme files are not prose
    assert prose_store.KINDS == ("section", "matchup", "proposal")
    d = _idir(ed) / "ctp"
    d.mkdir()
    (d / "theme.md").write_text("# Triage\n", encoding="utf-8")
    (d / "plan.md").write_text("## x\nRiff: y\n", encoding="utf-8")
    stored = prose_store.repository(base_dir=ed).list_issue("surfeit", SEASON, "week-03")
    names = {p.key.name for p in stored}
    assert "lowdown" in names                       # the listing does work
    assert not names & {"theme", "plan", "themes", "ctp/theme"}


def test_no_duplicate_state(env):
    client, db, ed = env
    _save(client, "Triage", "Only one copy.")
    with Storage(db) as s:
        assert (s.get_issue("surfeit", SEASON, "week-03") or {}).get("theme") is None
    files = sorted(p.relative_to(_idir(ed)).as_posix()
                   for p in _idir(ed).rglob("*") if "Only one copy." in
                   (p.read_text(encoding="utf-8") if p.is_file() else ""))
    assert files == ["ctp/theme.md"]


# ----------------------------------------------------------- the card

def _card(room: str) -> str:
    start = room.index('id="ctp-theme"')
    return room[start:room.index("<style>", start)]


def test_the_card_offers_the_theme_and_claudes_suggestions(env):
    client, db, ed = env
    _save(client, "Alpha Opening", key="week-02")
    (_idir(ed) / "ctp").mkdir()
    (_idir(ed) / "ctp" / "themes.md").write_text(
        "## THE CONFIDENCE GAME\nWeek 2 made everyone certain.\n- one riff\n",
        encoding="utf-8")
    room = client.get(f"{W3}/room").text
    card = _card(room)
    assert "Weekly CTP theme" in card and ">Save theme</button>" in card
    assert 'name="ctp_theme"' in card and 'name="ctp_guidance"' in card
    assert 'action="' + W3 + '/ctp-theme"' in card
    assert 'name="back" value="room"' in card
    assert "Recent: W2: Alpha Opening" in card
    assert "Claude&#39;s suggested themes" in card or "Claude's suggested themes" in card
    assert "THE CONFIDENCE GAME" in card
    assert "Suggest weekly CTP themes" in card          # the blank-week ask
    # a suggestion is never chosen for him
    assert ctp_theme.read(LG, SEASON, "week-03")["theme"] == ""
    # the guidance box is a plain field; the prose autosave must not claim it
    box = card[card.index('id="ctp-guidance-input"') - 200:card.index('id="ctp-guidance-input"')]
    assert "autosave" not in box and 'class="prose' not in box
    # the long-form editor carries the same card, pointed back at itself
    edit = client.get(f"{W3}/edit").text
    assert 'id="ctp-theme"' in edit and 'name="back" value="room"' not in _card(edit)


def test_the_card_copy_keeps_the_ui_register(env):
    """No em-dash, semicolon or parenthesis in the card's own words, in any
    of its states. His suggestions file is his text and is left out."""
    import re

    client, db, ed = env
    states = [client.get(f"{W3}/room").text]           # blank, nothing built
    _build(db, ed)
    _save(client, "Triage", "Guidance (with parens; and a semicolon).")
    states.append(client.get(f"{W3}/room").text)       # set and built
    for room in states:
        card = _card(room)
        # drop the form values and the code sample, which are his and data
        words = re.sub(r'value="[^"]*"|<textarea[^>]*>.*?</textarea>|<code>.*?</code>',
                       "", card, flags=re.S)
        words = re.sub(r"<[^>]+>", " ", words)
        for bad in ("—", ";", "(", ")"):
            assert bad not in words.replace("&#39;", "'"), (bad, words)


def test_the_card_hints_follow_the_week(env):
    client, db, ed = env
    _save(client, "The Confidence Game")
    assert "Build the packets on the issue workspace first." in _card(
        client.get(f"{W3}/room").text)
    root = _build(db, ed)
    card = _card(client.get(f"{W3}/room").text)
    assert "Build the packets" not in card
    assert "Draft the unwritten previews in the week" in card
    slugs = [b.parent.parent.name for b in _briefs(root)]
    (_idir(ed) / "ctp" / "plan.md").write_text(
        f"Theme: The Confidence Game\n\n## {slugs[0]}\nRiff: a.\n\n"
        f"## {slugs[1]}\nRiff: b.\n\n## not-a-matchup\nRiff: c.\n", encoding="utf-8")
    card = _card(client.get(f"{W3}/room").text)
    assert "Riffs are planned for 2 matchups." in " ".join(card.split())
