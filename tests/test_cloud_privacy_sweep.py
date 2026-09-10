"""Nothing private reaches a reader when the cloud is the source.

The privacy audits already scan the built site. What none of them had seen
is a site built from POSTGRES, and one thing on that path is genuinely new:
`site_documents.updated_by` holds the Commissioner's email address, written
by the About route on every save. It is a column the filesystem backend
does not have, so no existing test could have covered it.

The About row is written with a sentence nobody would ever publish, so the
first test can prove the build actually READ the cloud. Every test after it
asserts an absence, and an absence over output that was never produced from
the cloud would pass for the wrong reason.

What this file does NOT do is search the site for the text of a real
`baseline_text`. That was tried and it is the wrong test: when he barely
edits a draft the baseline is nearly the published prose, so a substring
hit says nothing. tests/test_baseline_text_stays_private.py plants a
sentinel instead, which is the right way round, and it is left to do it.

Live, opt-in with LEAGUEPAGE_TEST_DATABASE_URL. The About row is written
and removed; nothing else in the cloud is touched.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

import leaguepage.config as cfg
import leaguepage.issue_builder as ib
from leaguepage import prose_store, settings, site_documents
from leaguepage.storage import Storage

LIVE = os.environ.get("LEAGUEPAGE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not LIVE, reason="live opt-in not set")

REPO = Path(__file__).resolve().parent.parent
DB = REPO / "data" / "league.sqlite3"


def _applied() -> bool:
    import psycopg

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        return c.execute(
            "select to_regclass('public.site_documents') is not null"
        ).fetchone()[0]


needs_0007 = pytest.mark.skipif(
    LIVE is not None and not _applied(),
    reason="migration 0007 has not been applied to this database yet")


def _commissioner() -> str:
    import psycopg

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        return c.execute("select email from app_commissioners "
                         "order by email limit 1").fetchone()[0]


@pytest.fixture
def cloud_site(tmp_path, monkeypatch):
    """The whole public site, built with Postgres as the prose source.

    `editorial_dir` stays the real tree because the build reads research
    from it; the prose it renders comes from the cloud, which is the point.
    Output goes to tmp_path, never to dist/.
    """
    import psycopg

    from leaguepage.site_build import build_site

    real_get = settings.get

    def get(name, default=None):
        if name == prose_store.BACKEND_SETTING:
            return prose_store.POSTGRES
        if name == "DATABASE_URL":
            return LIVE
        return real_get(name, default)

    monkeypatch.setattr(settings, "get", get)
    monkeypatch.setattr(cfg, "PUBLISHED_DIR", REPO / "published")
    prose_store.reset_cache()

    actor = _commissioner()
    body = "# About\n\nA sentence only this test would write: quokka lantern.\n"
    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        c.execute("delete from site_documents where slug=%s",
                  (site_documents.ABOUT,))
        c.execute("insert into site_documents (slug, body, updated_by) "
                  "values (%s,%s,%s)", (site_documents.ABOUT, body, actor))
    out = tmp_path / "dist"
    try:
        result = build_site(Storage(DB).__enter__(), out_dir=out,
                            editorial_dir=ib.EDITORIAL_DIR)
        yield out, result, actor, body
    finally:
        with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
            c.execute("delete from site_documents where slug=%s",
                      (site_documents.ABOUT,))
        prose_store.reset_cache()


def _text(out: Path) -> str:
    return "\n".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in out.rglob("*")
        if p.is_file() and p.suffix in (".html", ".json", ".xml", ".txt",
                                        ".css", ".js"))


# ------------------------------------------- the test is not vacuous first

@needs_0007
def test_the_cloud_about_row_really_did_reach_the_page(cloud_site):
    """Everything below is an absence, and an absence proves nothing if the
    build never read the cloud at all. So first: the presence."""
    out, _result, _actor, body = cloud_site
    assert "quokka lantern" in _text(out), (
        "the About row did not reach the built site, so the sweep below "
        "would pass for the wrong reason")


# ---------------------------------------------------------- the sweep

@needs_0007
def test_the_commissioner_email_is_not_on_any_public_page(cloud_site):
    """`site_documents.updated_by` is a real address, written on every
    About save, and it is a column the filesystem backend never had."""
    out, _result, actor, _body = cloud_site
    text = _text(out)
    assert actor not in text, "the Commissioner's address reached the site"
    user = actor.split("@")[0]
    assert len(user) >= 6 and user not in text, (
        f"the local part of the Commissioner's address reached the site")


@needs_0007
def test_no_credential_shape_reaches_the_built_site(cloud_site):
    """The shared list, so this cannot drift from the repo audit."""
    from leaguepage.privacy import PRIVATE_PATTERNS

    out, _result, _actor, _body = cloud_site
    text = _text(out)
    hits = [(label, m.group(0)[:30])
            for pattern, label in PRIVATE_PATTERNS
            if label != "email address"
            for m in [pattern.search(text)] if m]
    assert hits == [], f"credential shapes in the built site: {hits}"


@needs_0007
def test_the_builds_own_audit_passes_on_a_cloud_built_site(cloud_site):
    """The gate `scripts/build_public_site.py` runs before deploying, run
    against output the cloud produced rather than the filesystem."""
    from leaguepage.site_build import audit_output

    out, result, _actor, _body = cloud_site
    # `public_names` is what makes a published team name public rather than
    # a private handle. `scripts/build_public_site.py` passes it and so must
    # this, or the audit reports the paper's own mastheads.
    violations = audit_output(out, public_names=result.get("public_names"))
    assert violations == [], f"{len(violations)} finding(s): {violations[:5]}"


@needs_0007
def test_no_authoring_artifact_marker_survives_into_the_site(cloud_site):
    from leaguepage.privacy import ALWAYS_FORBIDDEN

    out, _result, _actor, _body = cloud_site
    text = _text(out)
    found = [m for m in ALWAYS_FORBIDDEN if m in text]
    assert found == [], f"authoring markers on public pages: {found}"


@needs_0007
def test_research_and_briefs_never_reach_the_site(cloud_site):
    """Named files rather than a shape, because these are the ones a
    hosted Desk would be reading over the same connection."""
    out, _result, _actor, _body = cloud_site
    text = _text(out)
    leaked = []
    for name in ("COMMAND_BRIEF.md", "AUTHORING_INDEX.md", "REVIEW_PACKET.md",
                 "REVISION_REQUESTS.md", "PREP.md", "CORRECTION_CANDIDATE.md",
                 "commissioner_notes.md"):
        source = list(REPO.glob(f"editorial/**/{name}"))
        for path in source[:2]:
            words = re.sub(r"[^a-z0-9 ]+", " ",
                           path.read_text(encoding="utf-8",
                                          errors="ignore").lower()).split()
            if len(words) < 20:
                continue
            run = " ".join(words[len(words) // 2:len(words) // 2 + 8])
            if run and run in re.sub(r"[^a-z0-9 ]+", " ", text.lower()):
                leaked.append(f"{name}: {run[:40]}")
    assert leaked == [], f"research material on public pages: {leaked}"


@needs_0007
def test_no_snapshot_carries_a_private_field_name(cloud_site):
    """The FIELD, not its contents.

    Searching the built site for the TEXT of a real baseline does not work
    and should not be attempted: when he barely edits a draft the baseline
    is almost the published prose, so a substring hit means nothing. That
    property is proved the right way in
    tests/test_baseline_text_stays_private.py, which plants a sentence
    nobody would ever publish and then looks for that.

    What is worth asserting here is structural, and it is the half that is
    new: a frozen snapshot carries no private field at all, including
    `updated_by`, which arrived with `site_documents` and is an address.
    """
    import json

    _out, _result, _actor, _body = cloud_site
    for snap in (REPO / "published").rglob("*.json"):
        blob = json.dumps(json.loads(snap.read_text(encoding="utf-8")))
        for field in ("baseline_text", "updated_by", "generated_sha",
                      "approved_sha"):
            assert field not in blob, f"{snap.name} carries {field}"


@needs_0007
def test_an_unauthenticated_request_reaches_no_authored_state(cloud_site):
    """The Desk with sign-in ON, asked for things without a cookie."""
    from fastapi.testclient import TestClient

    from leaguepage import auth as authmod
    from leaguepage.desk import create_app

    _out, _result, actor, body = cloud_site
    import os as _os

    _os.environ["LEAGUEPAGE_AUTH_MODE"] = "required"
    _os.environ["LEAGUEPAGE_COMMISSIONER_EMAILS"] = actor
    _os.environ["LEAGUEPAGE_SECRET_KEY"] = "test-secret-key"
    try:
        client = TestClient(create_app(db_path=DB), follow_redirects=False)
        for path in ("/commissioner", "/commissioner/site/about",
                     "/commissioner/site/about/preview", "/health"):
            r = client.get(path)
            assert "quokka lantern" not in r.text, (
                f"{path} served About content with no session")
            assert actor not in r.text, f"{path} served the Commissioner's "
            if path != "/health":
                assert r.status_code in (303, 401, 403), (
                    f"{path} answered {r.status_code} without a session")
    finally:
        for name in ("LEAGUEPAGE_AUTH_MODE", "LEAGUEPAGE_COMMISSIONER_EMAILS",
                     "LEAGUEPAGE_SECRET_KEY"):
            _os.environ.pop(name, None)
        authmod._LOGIN_ATTEMPTS.clear()


@needs_0007
def test_no_log_on_this_machine_carries_the_about_row(cloud_site):
    """A hosted Desk logs; this checks the logs a build leaves behind."""
    _out, _result, _actor, _body = cloud_site
    for log in (REPO / "logs").rglob("*") if (REPO / "logs").exists() else []:
        if not log.is_file():
            continue
        assert "quokka lantern" not in log.read_text(encoding="utf-8",
                                                     errors="ignore"), (
            f"{log.name} carries About content")
