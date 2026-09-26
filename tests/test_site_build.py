from __future__ import annotations

import json
import re

import pytest

import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
import leaguepage.publish as pub
from leaguepage.config import League, get_league, week_of
from leaguepage.publish import publish_assembled_issue
from leaguepage.site_build import audit_output, build_site
from leaguepage.storage import Storage

from fixtures import approve, add_players, populate_league, populate_matchups
from season import stock_rosters, synthetic_adp

SEASON = "2027"  # deliberately not 2026: proves nothing hardcodes the season

TEST_DISCO = get_league("disco")
TEST_SURFEIT = get_league("surfeit")


@pytest.fixture
def site_env(tmp_path, monkeypatch):
    monkeypatch.setattr(ib, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "load_managers", lambda: {})
    monkeypatch.setattr(mp, "load_coalitions",
                        lambda: {"identities": {}, "coalitions": [], "relationships": []})
    # A reference board that ranks the synthetic players. Real leagues carry
    # an adp_source, so without this the build loads the real board, nothing
    # matches "sp0", every room scores zero and the whole positional layer
    # runs the branch that reports it has nothing to say -- while production
    # runs the other one.
    import leaguepage.adp as adp_mod
    import leaguepage.team_analytics as ta_mod
    board = synthetic_adp(12)
    # team_analytics binds the name at import, so both have to be patched.
    monkeypatch.setattr(adp_mod, "load_adp_for_league", lambda league, *a, **k: board)
    monkeypatch.setattr(ta_mod, "load_adp_for_league", lambda league, *a, **k: board)
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, TEST_SURFEIT, teams=10, rounds=3, picks="complete", season=SEASON)
        populate_league(s, TEST_DISCO, teams=12, rounds=3, picks="complete", season=SEASON)
        stock_rosters(s, TEST_SURFEIT, 10)
        stock_rosters(s, TEST_DISCO, 12)
        s.set_meta("current_week", "1")
        for lg, teams in ((TEST_SURFEIT, 10), (TEST_DISCO, 12)):
            for wk in (1, 2, 3):
                populate_matchups(s, lg, week=wk, teams=teams,
                                  scores={rid: 90.0 + rid + wk for rid in range(1, teams + 1)})
        s.upsert_archive_issue(
            league_slug="disco", season="2021", week=4, title="2021 Disco Week 4",
            source_path="archive/disco/t.md",
            body="McLovin rode the wagon ruts to victory.\n\nSeasons Past follows.",
            dating_confidence="high", dating_note="internal audit note")
    return db, tmp_path


def _publish_minimal(db, tmp_path, league: League, issue_key: str, text: str):
    with Storage(db) as s:
        for key in ("hardware", "ctp", "power", "tracks", "fades", "forceflow",
                    "blackbox", "false-assumptions", "branches", "draft-capsules"):
            s.set_issue_module(league_slug=league.slug, season=SEASON, issue_key=issue_key,
                              module_key=key, included=0)
        ldir = tmp_path / "editorial" / SEASON / league.slug / issue_key / "lowdown"
        ldir.mkdir(parents=True, exist_ok=True)
        (ldir / "lowdown.md").write_text(text, encoding="utf-8")
        approve(s, league_slug=league.slug, season=SEASON, issue_key=issue_key,
                          module_key="lowdown",
                base_dir=tmp_path / "editorial")
        wk = week_of(issue_key)
        return publish_assembled_issue(s, league, SEASON, issue_key, week=wk,
                                       published_dir=tmp_path / "published",
                                       base_dir=tmp_path / "editorial")


def _build(db, tmp_path, **kwargs):
    with Storage(db) as s:
        return build_site(s, out_dir=tmp_path / "dist",
                          published_dir=tmp_path / "published",
                          editorial_dir=tmp_path / "editorial", **kwargs)


def test_root_selector_and_both_league_homes(site_env):
    db, tmp = site_env
    _build(db, tmp)
    root = (tmp / "dist" / "index.html").read_text(encoding="utf-8")
    assert "Disco Chat" in root and "The Surfeit" in root
    for slug, name in (("disco", "DISCO CHAT"), ("surfeit", "THE SURFEIT")):
        home = (tmp / "dist" / slug / "index.html").read_text(encoding="utf-8")
        assert name in home
        assert SEASON in home


def test_season_not_hardcoded(site_env):
    db, tmp = site_env
    _build(db, tmp)
    home = (tmp / "dist" / "surfeit" / "index.html").read_text(encoding="utf-8")
    assert SEASON in home and "2026" not in home


def test_standings_ten_and_twelve_team(site_env):
    db, tmp = site_env
    _build(db, tmp)
    s10 = (tmp / "dist" / "surfeit" / "standings" / "index.html").read_text(encoding="utf-8")
    s12 = (tmp / "dist" / "disco" / "standings" / "index.html").read_text(encoding="utf-8")
    # primary table, one row per team; the rank cell is hidden on phones
    assert len(re.findall(r'<tr><td( class="ph")?>', s10)) == 10
    assert "Under the Hood" in s10              # advanced view present (weeks played)
    assert len(re.findall(r'<tr><td( class="ph")?>', s12)) == 12
    assert "Team 12" in s12


def test_issue_permalink_latest_home_and_archive_retention(site_env):
    db, tmp = site_env
    _publish_minimal(db, tmp, TEST_SURFEIT, "week-01", "# The Lowdown\n\nWeek one words.")
    _publish_minimal(db, tmp, TEST_SURFEIT, "week-02", "# The Lowdown\n\nWeek two words.")
    _build(db, tmp)
    w1 = (tmp / "dist" / "surfeit" / SEASON / "week-01" / "index.html").read_text(encoding="utf-8")
    w2 = (tmp / "dist" / "surfeit" / SEASON / "week-02" / "index.html").read_text(encoding="utf-8")
    assert "Week one words" in w1 and "Week two words" in w2
    home = (tmp / "dist" / "surfeit" / "index.html").read_text(encoding="utf-8")
    assert "Week two words" in home  # latest issue is the hero
    archive = (tmp / "dist" / "surfeit" / "archive" / "index.html").read_text(encoding="utf-8")
    assert "week-01" in archive and "week-02" in archive  # old links never break


def test_published_issue_immutable_on_rebuild(site_env):
    db, tmp = site_env
    _publish_minimal(db, tmp, TEST_SURFEIT, "week-01", "# The Lowdown\n\nOriginal words.")
    _build(db, tmp)
    page = tmp / "dist" / "surfeit" / SEASON / "week-01" / "index.html"
    original = page.read_text(encoding="utf-8")
    # editorial source changes AFTER publication...
    ldir = tmp / "editorial" / SEASON / "surfeit" / "week-01" / "lowdown"
    (ldir / "lowdown.md").write_text("# The Lowdown\n\nSneaky new words.", encoding="utf-8")
    _build(db, tmp)
    assert page.read_text(encoding="utf-8") == original
    assert "Sneaky" not in page.read_text(encoding="utf-8")


def test_build_excludes_private_material(site_env):
    db, tmp = site_env
    # an unpublished rough draft exists in editorial
    sdir = tmp / "editorial" / SEASON / "surfeit" / "week-01" / "sections"
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "hardware.md").write_text(
        "<!-- ROUGH DRAFT - COMMISSIONER EDIT REQUIRED -->\nUnpublished award words.",
        encoding="utf-8")
    _build(db, tmp)
    dist = tmp / "dist"
    # no db, no editorial sources, no markdown, nothing but rendered html
    assert not list(dist.rglob("*.sqlite3"))
    assert not list(dist.rglob("*.md"))
    assert not (dist / "editorial").exists()
    blob = "\n".join(p.read_text(encoding="utf-8") for p in dist.rglob("*.html"))
    assert "Unpublished award words" not in blob
    assert "ROUGH DRAFT" not in blob
    assert "sleeper:pick" not in blob and "editorial:manager" not in blob
    assert "dating_confidence" not in blob and "internal audit note" not in blob
    assert audit_output(dist) == []


def test_audit_catches_planted_private_material(site_env):
    db, tmp = site_env
    _build(db, tmp)
    bad = tmp / "dist" / "surfeit" / "bad.html"
    bad.write_text("<p>contact SecretHandle99 at C:/Users/somewhere</p>", encoding="utf-8")
    violations = audit_output(tmp / "dist", extra_forbidden=["SecretHandle99"])
    assert any("SecretHandle99" in v for v in violations)
    assert any("C:/Users" in v for v in violations)


def test_team_routes_and_draft_page(site_env):
    db, tmp = site_env
    _build(db, tmp)
    team = (tmp / "dist" / "surfeit" / "team" / "team-1" / "index.html").read_text(encoding="utf-8")
    assert "Team 1" in team and "Roster" in team
    draft = (tmp / "dist" / "surfeit" / "draft" / "index.html").read_text(encoding="utf-8")
    assert "Full Board" in draft
    assert "Player Number1" in draft
    disco_draft = (tmp / "dist" / "disco" / "draft" / "index.html").read_text(encoding="utf-8")
    # The summary is a strip of labelled figures now: "Picks" / "36 of 36".
    assert "36 of 36" in disco_draft  # 12 teams x 3 rounds


def test_historical_archive_issue_renders_verbatim_without_metadata(site_env):
    db, tmp = site_env
    _build(db, tmp)
    archive = (tmp / "dist" / "disco" / "archive" / "index.html").read_text(encoding="utf-8")
    # The index groups by season and labels each issue by its week; the
    # filed title only shows when it says something the label does not.
    assert "2021" in archive and "Week 4" in archive
    # Keyed on the source path, not the autoincrement issue_id: the id is
    # reassigned whenever the index is rebuilt, which moved 45 of the 55
    # live archive links to a different newsletter.
    assert re.search(r'href="[^"]*archive/issue/[a-z0-9-]+/index\.html"', archive)
    issue_pages = list((tmp / "dist" / "disco" / "archive" / "issue").rglob("*/index.html"))
    assert issue_pages
    page = issue_pages[0].read_text(encoding="utf-8")
    assert "Imported Historical Issue" in page
    assert "wagon ruts" in page                 # verbatim content
    assert "internal audit note" not in page    # provenance stays private
    assert "high" != page  # dating confidence not rendered anywhere meaningful


def test_force_flow_page_distinguishes_log_from_editorial(site_env):
    db, tmp = site_env
    add_players_db = db
    with Storage(add_players_db) as s:
        add_players(s, {"TX1": ("Log Player", "RB", 500)})
        s.save_transactions(TEST_SURFEIT.league_id, 1, [
            {"transaction_id": "t1", "type": "waiver", "status": "complete", "leg": 1,
             "adds": {"TX1": 3}, "drops": {}, "waiver_budget": [{"amount": 5}]}])
    _build(db, tmp)
    page = (tmp / "dist" / "surfeit" / "transactions" / "index.html").read_text(encoding="utf-8")
    assert "Transaction Log" in page and "Log Player" in page
    assert "Moves That Mattered" not in page  # nothing published -> no editorial section


def test_black_box_population_labeling(site_env):
    db, tmp = site_env
    _build(db, tmp)
    page = (tmp / "dist" / "surfeit" / "black-box" / "index.html").read_text(encoding="utf-8")
    assert "weeks 1-3" in page and SEASON in page
    assert "this league only" in page


def test_mobile_and_a11y_basics_in_markup(site_env):
    db, tmp = site_env
    _build(db, tmp)
    home = (tmp / "dist" / "surfeit" / "index.html").read_text(encoding="utf-8")
    assert 'name="viewport"' in home
    # The stylesheet is one cached file per theme rather than 98 inline
    # copies, so the responsive rules are asserted where they now live.
    assert 'rel="stylesheet"' in home
    css = (tmp / "dist" / "assets" / "surfeit.css").read_text(encoding="utf-8")
    assert "max-width" in css and "@media" in css
    assert 'class="skip"' in home                       # keyboard skip link
    assert "prefers-reduced-motion" in css
    assert 'aria-label="League navigation"' in home
    standings = (tmp / "dist" / "surfeit" / "standings" / "index.html").read_text(encoding="utf-8")
    assert 'class="tablewrap"' in standings             # tables scroll in their own viewport


def test_preview_issue_flagged_and_confined_to_preview_build(site_env):
    db, tmp = site_env
    ldir = tmp / "editorial" / SEASON / "surfeit" / "draft" / "lowdown"
    ldir.mkdir(parents=True, exist_ok=True)
    (ldir / "lowdown.md").write_text("# The Lowdown\n\nDraft issue preview words.",
                                     encoding="utf-8")
    _build(db, tmp)  # normal build: unpublished draft issue absent
    assert not (tmp / "dist" / "surfeit" / SEASON / "draft").exists()
    with Storage(db) as s:
        build_site(s, out_dir=tmp / "dist-preview", published_dir=tmp / "published",
                   editorial_dir=tmp / "editorial", preview_issues={"surfeit": "draft"})
    page = (tmp / "dist-preview" / "surfeit" / SEASON / "draft" / "index.html").read_text(encoding="utf-8")
    assert "UNPUBLISHED COMMISSIONER PREVIEW" in page
    assert "Draft issue preview words" in page


def test_all_internal_links_resolve(site_env):
    """Regression: lroot once counted depth from the site root instead of the
    league root, leaving every nav link one level too high (404s everywhere)."""
    import posixpath
    import re
    db, tmp = site_env
    _publish_minimal(db, tmp, TEST_SURFEIT, "week-01", "# The Lowdown\n\nWords.")
    _build(db, tmp)
    dist = tmp / "dist"
    bad = []
    for page in dist.rglob("*.html"):
        page_dir = page.parent.relative_to(dist).as_posix()
        html = page.read_text(encoding="utf-8")
        for _attr, url in re.findall(r'(href|src)="([^"]+)"', html):
            if url.startswith(("http:", "https:", "mailto:", "#")):
                continue
            target = posixpath.normpath(
                posixpath.join(page_dir if page_dir != "." else "", url.split("#")[0]))
            t = dist / target
            if target.startswith("..") or not (t.is_file() or (t / "index.html").is_file()):
                bad.append((page.relative_to(dist).as_posix(), url))
    assert bad == []


def test_comments_disabled_by_default_nowhere_in_dist(site_env):
    db, tmp = site_env
    _publish_minimal(db, tmp, TEST_SURFEIT, "week-01", "# The Lowdown\n\nWords.")
    _build(db, tmp)
    blob = "\n".join(p.read_text(encoding="utf-8")
                     for p in (tmp / "dist").rglob("*.html"))
    assert "giscus" not in blob


def test_comments_enabled_on_native_issues_only(site_env, monkeypatch):
    import leaguepage.config as cfg

    db, tmp = site_env
    monkeypatch.setattr(cfg, "COMMENTS", {
        "repo": "example/league-comments", "repo_id": "R_test",
        "category": "Issues", "category_id": "DIC_test",
        "disabled_issues": [f"surfeit:{SEASON}:week-02"]})
    _publish_minimal(db, tmp, TEST_SURFEIT, "week-01", "# The Lowdown\n\nWeek one.")
    _publish_minimal(db, tmp, TEST_SURFEIT, "week-02", "# The Lowdown\n\nWeek two.")
    _build(db, tmp)
    w1 = (tmp / "dist" / "surfeit" / SEASON / "week-01" / "index.html").read_text(encoding="utf-8")
    w2 = (tmp / "dist" / "surfeit" / SEASON / "week-02" / "index.html").read_text(encoding="utf-8")
    assert "giscus.app/client.js" in w1
    assert f'data-term="surfeit:{SEASON}:week-01"' in w1     # stable per-issue thread
    assert "Comments" in w1 and "<noscript>" in w1           # graceful failure text
    assert "giscus" not in w2                                # per-issue opt-out works
    # imported historical issues stay read-only
    for page in (tmp / "dist" / "disco" / "archive").rglob("a*/index.html"):
        assert "giscus" not in page.read_text(encoding="utf-8")
    # comments wrapper leaks nothing private and the audit still passes
    assert "commissioner" not in w1.split("giscus")[1][:600].lower()
    assert audit_output(tmp / "dist") == []


def test_navigation_order_standings_teams_before_archive(site_env):
    import re
    db, tmp = site_env
    _build(db, tmp)
    for slug in ("disco", "surfeit"):
        home = (tmp / "dist" / slug / "index.html").read_text(encoding="utf-8")
        nav = re.search(r'aria-label="League navigation".*?</nav>', home, re.S).group(0)
        # The branded label is `.nl`; `.ns` underneath it is the
        # plain-language line, hidden on a phone. "My team" carries no
        # subtitle because it is not house vocabulary.
        labels = re.findall(r'<span class="nl">([^<]+)</span>', nav) \
            + re.findall(r'>([^<]+)</a>', nav)
        assert labels == ["Home", "Common Tactical Picture", "Peer and Near-Peer",
                          "Force Flow", "Draft", "Black Box", "Standings", "Teams",
                          "Archive",
                          # revealed by assets/myteam.js only once this
                          # browser has picked a team; ships hidden
                          "My team"]
        assert 'data-myteam-nav' in nav and "hidden" in nav
        # Every house term carries its translation. These four are the ones
        # a first-time reader cannot decode.
        subs = dict(re.findall(
            r'<span class="nl">([^<]+)</span><span class="ns">([^<]+)</span>', nav))
        for brand in ("Common Tactical Picture", "Peer and Near-Peer",
                      "Force Flow", "Black Box"):
            assert subs.get(brand), f"{brand} has no plain-language subtitle"


def test_teams_matrix_and_team_page_positional(site_env):
    db, tmp = site_env
    _build(db, tmp)
    teams = (tmp / "dist" / "surfeit" / "teams" / "index.html").read_text(encoding="utf-8")
    assert "Positional Strength — League Comparison" in teams
    assert ">QB<" in teams and ">RB<" in teams
    assert "actual lineup requirements" in teams          # methodology text
    page = (tmp / "dist" / "surfeit" / "team" / "team-1" / "index.html").read_text(encoding="utf-8")
    assert "Positional Strength" in page and "Assessment" in page
    assert "lineup demand" in page                        # methodology text


def test_standings_playoff_picture_preseason_honest(site_env):
    db, tmp = site_env
    _build(db, tmp)
    st = (tmp / "dist" / "disco" / "standings" / "index.html").read_text(encoding="utf-8")
    assert "Playoff Picture" in st
    assert "opens after" in st or "playoff spots" in st   # too-early note, no fake odds
    assert "%" not in st.split("Playoff Picture")[1][:400]


# ------------------------------------------------- no public dead ends

PRIMARY_ROUTES = ("index.html", "matchups/index.html", "power/index.html",
                  "transactions/index.html", "draft/index.html",
                  "black-box/index.html", "standings/index.html",
                  "teams/index.html", "archive/index.html")

MUST_BE_SUBSTANTIVE = ("index.html", "matchups/index.html", "power/index.html",
                       "black-box/index.html", "standings/index.html",
                       "teams/index.html", "draft/index.html")

DEAD_END_STRINGS = ("Preview pending", "No ranking has been published",
                    "Coming soon", "TBD", "TODO",
                    "Not enough recorded weeks to claim any records")


def test_no_primary_route_is_a_dead_end(site_env):
    """Every tab in the nav must answer a click with something.

    The state that shipped: eleven matchups saying "Preview pending.", both
    Peer and Near-Peer pages saying "No ranking has been published yet", and
    a Black Box that just shrugged."""
    db, tmp = site_env
    _build(db, tmp)
    for slug in ("disco", "surfeit"):
        for route in PRIMARY_ROUTES:
            page = (tmp / "dist" / slug / route).read_text(encoding="utf-8")
            for bad in DEAD_END_STRINGS:
                assert bad not in page, f"{slug}/{route} is a dead end: {bad!r}"
            body = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", page)
            body = re.sub(r"<[^>]+>", " ", body.split("<main")[-1])
            # Routes that must carry real analysis in every season state,
            # versus index pages whose job is to be a list of links.
            floor = 40 if route in MUST_BE_SUBSTANTIVE else 20
            assert len(body.split()) > floor, f"{slug}/{route} has almost no content"


def test_matchups_show_scout_view_when_no_preview_is_approved(site_env):
    db, tmp = site_env
    _build(db, tmp)
    page = (tmp / "dist" / "surfeit" / "matchups" / "index.html").read_text(encoding="utf-8")
    # The disclosure moved from a heading on every card to one line above
    # them all; eleven copies of "computed, not the Commissioner" is eleven
    # headings for one fact.
    assert "Scout View" in page
    assert "it is not his copy" in page
    assert "Why this matchup is interesting" in page
    assert page.count("Scout View") == 1


def test_power_page_shows_the_model_board_with_its_disclosure(site_env):
    db, tmp = site_env
    _build(db, tmp)
    page = (tmp / "dist" / "disco" / "power" / "index.html").read_text(encoding="utf-8")
    assert "Model view · Commissioner rankings not yet published" in page
    assert "Model Board" in page
    assert "makes no claim to be" in page
    # In this fixture no team has a reference rank, so every skill room
    # scores zero and the ranks are roster order wearing a rank. The board
    # now says that instead of naming a strongest room it cannot tell apart.
    assert ("strongest room" in page
            or "no room separates this roster" in page)
    # The board's only input is a stored consensus ranking, and the page used
    # to claim it was "roster construction and nothing else" without ever
    # naming it. A stat with no provenance is not publishable here.
    assert "Room strength is measured against" in page


def test_team_draft_recap_never_headlines_a_kicker(site_env):
    """The calibration decision, applied where it was leaking.

    Overall ECR puts every K and DST below the draftable range, so their
    deltas measure the reference board, not a roster decision. The Draft
    page already excluded them from headline Reaches; team pages did not."""
    db, tmp = site_env
    _build(db, tmp)
    for slug, teams in (("surfeit", 10), ("disco", 12)):
        for rid in range(1, teams + 1):
            path = tmp / "dist" / slug / "team" / f"team-{rid}" / "index.html"
            if not path.exists():
                continue
            page = path.read_text(encoding="utf-8")
            if "Biggest Reach" not in page:
                continue
            headline = page.split("Biggest Reach")[1][:400]
            assert ">K<" not in headline and ">DEF<" not in headline
            assert "Headline Reach and Steal cover QB/RB/WR/TE" in page


# ------------------------------------------------- the board's authority rule

def _publish_with_previews(db, tmp_path, league: League, issue_key: str,
                           preview: str):
    """Publish an issue whose Common Tactical Picture carries real previews."""
    from leaguepage.matchup_packet import compute_week

    with Storage(db) as s:
        for key in ("hardware", "power", "tracks", "fades", "forceflow",
                    "blackbox", "false-assumptions", "branches", "draft-capsules"):
            s.set_issue_module(league_slug=league.slug, season=SEASON, issue_key=issue_key,
                               module_key=key, included=0)
        wk = week_of(issue_key)
        idir = tmp_path / "editorial" / SEASON / league.slug / issue_key
        ldir = idir / "lowdown"
        ldir.mkdir(parents=True, exist_ok=True)
        (ldir / "lowdown.md").write_text("# The Lowdown\n\nWords.", encoding="utf-8")
        approve(s, league_slug=league.slug, season=SEASON, issue_key=issue_key,
                module_key="lowdown", base_dir=tmp_path / "editorial")

        computed = compute_week(s, league, wk)
        # A DISTINCT preview per game, tagged with the two roster ids, so a
        # regression that handed every card the same prose is detectable.
        # It was not: every matchup used to get the same string, which made
        # the join that decides which preview lands on which card -- one
        # line, site_build.py -- the least covered thing in the build.
        written = {}
        for sm in computed["scored"]:
            m = sm["matchup"]
            rids = sorted(t_["roster_id"] for t_ in m["teams"])
            body = preview.replace("THIS GAME", f"rosters {rids[0]} and {rids[1]}")
            mdir = idir / "matchups" / m["matchup_slug"]
            mdir.mkdir(parents=True, exist_ok=True)
            (mdir / "draft.md").write_text(body, encoding="utf-8")
            written[f"{wk}:{rids[0]}:{rids[1]}"] = body
        approve(s, league_slug=league.slug, season=SEASON, issue_key=issue_key,
                module_key="ctp", base_dir=tmp_path / "editorial")
        path = publish_assembled_issue(s, league, SEASON, issue_key, week=wk,
                                       published_dir=tmp_path / "published",
                                       base_dir=tmp_path / "editorial")
        return path, written


PREVIEW = ("The loser of THIS GAME owns the doghouse. "
           "Both of these rosters have a hole in them somewhere.")


def _cards(html: str) -> list[str]:
    return re.findall(r'<a class="game.*?</a>', html, re.S)


def test_before_publication_the_board_shows_the_machine_fallback(site_env):
    """Nothing has shipped, so there is nothing of his to show."""
    db, tmp = site_env
    _build(db, tmp)
    home = (tmp / "dist" / "surfeit" / "index.html").read_text(encoding="utf-8")
    cards = _cards(home)
    assert cards, "the board renders"
    assert all("Scout view" in c for c in cards)
    assert not any("Read the preview" in c for c in cards)


def test_after_publication_the_board_shows_what_he_published(site_env):
    """The defect this exists to prevent: all eleven real cards said "Scout
    view" while 14,637 characters of his previews were already public inside
    the issue, because the board asked Desk workflow state instead of the
    published issue."""
    db, tmp = site_env
    _publish_with_previews(db, tmp, TEST_SURFEIT, "week-01", PREVIEW)
    _build(db, tmp)
    home = (tmp / "dist" / "surfeit" / "index.html").read_text(encoding="utf-8")
    cards = _cards(home)
    assert cards
    assert all("Read the preview" in c for c in cards), cards[0][:400]
    assert "owns the doghouse" in home, "his own sentence reaches the card"


def test_the_card_quotes_him_and_does_not_rewrite_him(site_env):
    """No summarisation at build time and no generated replacement copy:
    the excerpt is a literal run of sentences out of the published preview."""
    db, tmp = site_env
    prose = (PREVIEW + "\n\nA whole paragraph that must not appear on a card.")
    _path, written = _publish_with_previews(db, tmp, TEST_SURFEIT, "week-01", prose)
    _build(db, tmp)
    home = (tmp / "dist" / "surfeit" / "index.html").read_text(encoding="utf-8")
    shown = [m.replace("&#39;", "'").replace("&amp;", "&")
             for m in re.findall(r'class="thesis">(.*?)</span>', home, re.S)]
    assert len(shown) == 5, home[:500]
    bodies = [" ".join(b.split()) for b in written.values()]
    for text in shown:
        assert text.startswith("The loser of rosters ")
        assert "whole paragraph" not in text
        assert any(text in b for b in bodies), f"not verbatim: {text!r}"


def test_each_card_gets_its_own_games_preview(site_env):
    """The join that decides which prose lands on which card is one line in
    the build, and it had no coverage: every fixture matchup was given the
    same preview, so a regression that handed every card the first one would
    have passed."""
    db, tmp = site_env
    path, written = _publish_with_previews(db, tmp, TEST_SURFEIT, "week-01", PREVIEW)
    _build(db, tmp)
    home = (tmp / "dist" / "surfeit" / "index.html").read_text(encoding="utf-8")
    shown = re.findall(r'class="thesis">(.*?)</span>', home, re.S)
    assert len(shown) == len(written) == 5
    assert len(set(shown)) == 5, "five games, five different sentences"

    by_key = {m["key"]: m for m in json.loads(path.read_text(encoding="utf-8"))["matchups"]}
    for card in _cards(home):
        names = re.search(r'class="names">(.*?)</span>', card, re.S).group(1)
        thesis = re.search(r'class="thesis">(.*?)</span>', card, re.S).group(1)
        rids = re.search(r"rosters (\d+) and (\d+)", thesis)
        assert rids, thesis
        key = f"1:{rids.group(1)}:{rids.group(2)}"
        assert key in by_key, f"{thesis!r} names a game that week did not have"
        for nm in by_key[key]["names"]:
            assert nm.split(" (")[0] in names, \
                f"the card for {names!r} is showing {key}'s prose"


def test_desk_workflow_state_no_longer_decides_what_readers_see(site_env):
    """matchup_state is Desk intent: publishing never touched it, and the
    public board reads the published issue. Renaming every row's research
    directory must not take his published writing off the page."""
    db, tmp = site_env
    _publish_with_previews(db, tmp, TEST_SURFEIT, "week-01", PREVIEW)
    with Storage(db) as s:
        s._conn.execute(
            "UPDATE matchup_state SET slug=slug||'-churned' "
            "WHERE league_slug=? AND season=? AND week=?",
            (TEST_SURFEIT.slug, SEASON, 1))
        s._conn.commit()
    _build(db, tmp)
    home = (tmp / "dist" / "surfeit" / "index.html").read_text(encoding="utf-8")
    assert all("Read the preview" in c for c in _cards(home))
    assert "owns the doghouse" in home


def test_a_rename_on_sleeper_does_not_move_a_game_out_from_under_its_draft(site_env):
    """The defect the pair key exists for. A manager renaming his team on
    Sleeper used to change the slug `analyze_week` computed, so the Desk
    looked for the draft under a directory that did not exist: The
    Surfeit's `roster-2-vs-roster-5`, fifty revisions deep and published,
    became `roster-2-vs-reserve-stuff` with no row, no directory and no
    draft. The row owns the name now."""
    from leaguepage.matchup_packet import compute_week

    db, tmp = site_env
    with Storage(db) as s:
        computed = compute_week(s, TEST_SURFEIT, 1)
        sm = computed["scored"][0]
        before = sm["matchup"]["matchup_slug"]
        rids = [t["roster_id"] for t in sm["matchup"]["teams"]]
        s.set_matchup_state(league_slug=TEST_SURFEIT.slug, season=SEASON, week=1,
                            roster_ids=rids, slug=before)
        # the manager renames on Sleeper
        users = s.get_league_users(TEST_SURFEIT.league_id)
        owner = next(r["owner_id"] for r in s.get_rosters(TEST_SURFEIT.league_id)
                     if r["roster_id"] == rids[0])
        for u in users:
            if u["user_id"] == owner:
                u.setdefault("metadata", {})["team_name"] = "Completely New Name"
        s.save_league_users(TEST_SURFEIT.league_id, users)
        after = next(x for x in compute_week(s, TEST_SURFEIT, 1)["scored"]
                     if x["matchup"].get("key") == sm["matchup"]["key"])
    assert after["matchup"]["matchup_slug"] == before, (
        "the row names the game; today's Sleeper name does not")


def test_publication_freezes_which_game_each_heading_is_about(site_env):
    """So a rename six weeks later cannot reach an issue that already
    shipped, and no build ever has to match a heading he typed against
    whatever the teams are called that day."""
    db, tmp = site_env
    path, _written = _publish_with_previews(db, tmp, TEST_SURFEIT, "week-01", PREVIEW)
    frozen = json.loads(path.read_text(encoding="utf-8"))["matchups"]
    assert len(frozen) == 5, frozen
    for m in frozen:
        assert m["heading"] and len(m["roster_ids"]) == 2
        assert m["key"] == f"1:{m['roster_ids'][0]}:{m['roster_ids'][1]}"
    assert len({tuple(m["roster_ids"]) for m in frozen}) == 5, "every game once"


def test_a_published_issue_is_never_written_back_to(site_env):
    """Reading previews out of the snapshot must not touch it."""
    db, tmp = site_env
    path, _written = _publish_with_previews(db, tmp, TEST_SURFEIT, "week-01", PREVIEW)
    original = path.read_bytes()
    _build(db, tmp)
    _build(db, tmp)
    assert path.read_bytes() == original


def test_a_rename_after_publication_does_not_move_his_words(site_env):
    """The churn that stranded two of The Surfeit's week-1 state rows, run
    against the board: rename every team in the league and his published
    previews stay attached to the games they were written about. The names
    in the heading are frozen at publication, so nothing later has to guess.
    """
    db, tmp = site_env
    _publish_with_previews(db, tmp, TEST_SURFEIT, "week-01", PREVIEW)
    _build(db, tmp)
    before = (tmp / "dist" / "surfeit" / "index.html").read_text(encoding="utf-8")
    assert before.count("Read the preview") == 5

    with Storage(db) as s:
        for rid in range(1, 11):
            s.set_public_team_name("surfeit", rid, f"Renamed Squad {rid}")
    _build(db, tmp)
    after = (tmp / "dist" / "surfeit" / "index.html").read_text(encoding="utf-8")

    assert "Renamed Squad" in after, "the rename did reach the page"
    assert after.count("Read the preview") == 5, "and took none of his writing with it"
    assert "owns the doghouse" in after
