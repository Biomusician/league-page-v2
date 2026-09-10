"""Kill a cloud-backed click anywhere, and race two of them.

`tests/test_crash_between_coupled_writes.py` asks what survives a crash on
the FILESYSTEM, where a click is several transactions and the honest answer
is "the first part of it". This file asks the same question on Postgres,
where the answer should be "nothing", and then asks the question that only
starts to matter once the Desk is hosted: what happens when two clicks
arrive at once.

WHAT A FAULT MEANS HERE

`EditorialStore.action()` opens one transaction and psycopg commits it when
the block ends normally. So an exception raised anywhere inside -- the
first write, the middle, the last, or after the last and before the block
closes -- must leave the database exactly as it was. Not "mostly": the
before-and-after snapshot is compared row for row.

That is a different claim from the filesystem one and it is worth stating
plainly, because it is the single largest thing a cutover buys.

WHAT CONCURRENCY MEANS HERE

Two Commissioners is not the scenario -- there is one. Two TABS is, and so
is a phone left open on Tuesday and a laptop opened on Wednesday. Every
version-guarded route has to refuse the second writer rather than silently
overwrite the first, and refusing has to leave nothing behind.

Live, opt-in with LEAGUEPAGE_TEST_DATABASE_URL. Scratch namespace only.
"""
from __future__ import annotations

import pytest

from leaguepage import editorial_state as est, prose_store, site_documents
from leaguepage.prose_postgres import PostgresProseRepository

# The fixture, the namespace and the helpers are the ones the route tests
# already use, so a fault test and a happy-path test cannot drift apart
# about what "the same click" means.
from test_routes_on_postgres import (  # noqa: F401
    EDIT, ISSUE, LG_SLUG, SEASON, Boom, _cloud, _commissioner, _prov, _save,
    _stored, desk, fault_in,
)

pytestmark = pytest.mark.skipif(
    not __import__("os").environ.get("LEAGUEPAGE_TEST_DATABASE_URL"),
    reason="live opt-in not set")

WATCHED = ("sections", "prose_revisions", "prose_provenance", "issue_modules",
           "issue_revision_requests", "matchup_state")


def snapshot() -> dict:
    """Everything the scratch namespace holds, row for row."""
    import psycopg

    out: dict = {}
    with psycopg.connect(
            __import__("os").environ["LEAGUEPAGE_TEST_DATABASE_URL"],
            connect_timeout=30, autocommit=True) as c:
        for table in WATCHED:
            cols = {r[0] for r in c.execute(
                "select column_name from information_schema.columns "
                "where table_schema='public' and table_name=%s",
                (table,)).fetchall()}
            if "season" not in cols:
                continue
            out[table] = c.execute(
                f"select * from {table} where league_slug=%s and season=%s "
                f"order by 1,2,3", (LG_SLUG, SEASON)).fetchall()
    return out


# ------------------------------------------------------------ the faults

@pytest.mark.parametrize("cls,method,where", [
    (PostgresProseRepository, "put", "the first write: the words"),
    (est.PostgresEditorialState, "set_provenance", "the middle: the claim"),
    (est.PostgresEditorialState, "set_prose_state", "the last: the state"),
])
def test_a_fault_anywhere_in_a_save_leaves_the_database_untouched(
        desk, cls, method, where):
    """One transaction means the position of the fault cannot matter, and
    that is exactly what is asserted: three different seams, one outcome.

    The failing save goes to a section with nothing stored yet, because
    that is the save that writes ALL of them -- a re-save skips the
    provenance seam entirely, so faulting it there would prove nothing
    and pass anyway.
    """
    client, _actor = desk
    _save(client, "The text that should survive.\n")
    before = snapshot()

    with fault_in(cls, method):
        with pytest.raises(Boom):
            _save(client, "The text that must not.\n",
                  expected=None, section="hardware")

    assert snapshot() == before, (
        f"a fault at {where} left the database changed")
    assert _stored()[0] == "The text that should survive.\n"
    assert _cloud("select count(*) from sections where league_slug=%s "
                  "and season=%s and issue_key=%s and section=%s",
                  (LG_SLUG, SEASON, ISSUE, "hardware"))[0] == 0


def test_a_fault_after_the_last_write_still_rolls_everything_back(desk):
    """The seam a filesystem backend cannot cover: everything succeeded and
    the transaction had not committed yet."""
    client, actor = desk
    _save(client, "Committed earlier.\n")
    before = snapshot()

    from leaguepage.editorial_store import store as estore

    key = prose_store.ProseKey.for_section(LG_SLUG, SEASON, ISSUE, "lowdown")
    with pytest.raises(Boom):
        with estore().action(actor=actor) as act:
            act.save_section(key, "Written, then abandoned.\n",
                             expected_version=act.prose.get(key).version)
            # every write has landed; nothing has committed
            assert act.prose.get(key).text == "Written, then abandoned.\n"
            raise Boom("after the last write")

    assert snapshot() == before, "an abandoned action committed anyway"
    assert _stored()[0] == "Committed earlier.\n"


def test_a_fault_retiring_a_proposal_keeps_the_proposal_and_the_text(desk):
    """Accept is two prose objects. On the filesystem a crash between them
    re-offers a rewrite that was already accepted; here neither moves."""
    client, actor = desk
    _save(client, "His own words.\n")

    from leaguepage.editorial_store import store as estore

    target = prose_store.ProseKey.for_section(LG_SLUG, SEASON, ISSUE, "lowdown")
    prop = prose_store.ProseKey.proposal(LG_SLUG, SEASON, ISSUE, "lowdown")
    with estore().action(actor=actor) as act:
        act.prose.put(prop, "A rewrite.\n",
                      expected_version=act.prose.get(prop).version,
                      source="claude-proposal")
    before = snapshot()

    with fault_in(PostgresProseRepository, "delete"):
        with pytest.raises(Boom):
            with estore().action(actor=actor) as act:
                act.accept_proposal(
                    target, prop, "A rewrite.\n",
                    expected_version=act.prose.get(target).version)

    assert snapshot() == before, "a half-accepted proposal was committed"
    assert _stored()[0] == "His own words.\n", "the target moved"
    with estore().action(actor=actor) as act:
        assert act.prose.get(prop).exists, "the proposal was retired anyway"
        assert act.prose.get(prop).text == "A rewrite.\n"


# ------------------------------------------------------- the concurrency

def test_two_saves_from_the_same_version_and_the_second_is_refused(desk):
    client, _actor = desk
    _save(client, "Original.\n")
    version = client.get(f"{EDIT}/section-state",
                         params={"section": "lowdown"}).json()["version"]

    first = _save(client, "Tab one.\n", expected=version)
    assert first.status_code == 200, first.text
    before = snapshot()

    second = _save(client, "Tab two.\n", expected=version)
    assert second.status_code == 409, second.text
    assert snapshot() == before, "a refused save still changed something"
    assert _stored()[0] == "Tab one.\n"


def test_a_stale_save_after_an_approval_is_refused_and_keeps_the_approval(
        desk):
    """Approve, then a tab that never saw the approval saves over it.

    The refusal has to come before anything is written, or the approval
    would be retired by a save that did not happen.
    """
    client, _actor = desk
    _save(client, "Approved text.\n")
    stale = client.get(f"{EDIT}/section-state",
                       params={"section": "lowdown"}).json()["version"]
    _save(client, "Moved on.\n")
    r = client.post(f"{EDIT}/approve",
                    json={"section": "lowdown", "action": "approve"})
    assert r.status_code == 200, r.text
    before = snapshot()

    late = _save(client, "From the stale tab.\n", expected=stale)
    assert late.status_code == 409, late.text
    assert snapshot() == before, "a refused save retired an approval"


def test_restore_from_a_stale_version_is_refused(desk):
    client, _actor = desk
    _save(client, "One.\n")
    _save(client, "Two.\n")
    stale = client.get(f"{EDIT}/section-state",
                       params={"section": "lowdown"}).json()["version"]
    _save(client, "Three.\n")
    rows = client.get(f"{EDIT}/revisions", params={"section": "lowdown"}).json()
    before = snapshot()

    r = client.post(f"{EDIT}/restore",
                    json={"section": "lowdown",
                          "revision_id": rows["revisions"][0]["id"],
                          "expected_version": stale})
    assert r.status_code == 409, r.text
    assert snapshot() == before
    assert _stored()[0] == "Three.\n"


def test_replace_origin_from_a_stale_version_is_refused(desk):
    """Replace-with-my-copy clears the box. Doing that against a version
    somebody has since edited would delete writing he never saw."""
    client, actor = desk
    _save(client, "Placeholder.\n")

    from leaguepage import provenance
    from leaguepage.editorial_store import store as estore

    key = prose_store.ProseKey.for_section(LG_SLUG, SEASON, ISSUE, "lowdown")
    prop = prose_store.ProseKey.proposal(LG_SLUG, SEASON, ISSUE, "lowdown")
    with estore().action(actor=actor) as act:
        act.prose.put(prop, "Generated.\n",
                      expected_version=act.prose.get(prop).version,
                      source="claude-proposal")
    version = client.get(f"{EDIT}/section-state",
                         params={"section": "lowdown"}).json()["version"]
    r = client.post(f"{EDIT}/proposal",
                    json={"section": "lowdown", "action": "accept",
                          "expected_version": version})
    assert r.status_code == 200, r.text
    with estore().action(actor=actor) as act:
        assert provenance.origin_of(act.state.provenance(key)) == "ai"

    stale = client.get(f"{EDIT}/section-state",
                       params={"section": "lowdown"}).json()["version"]
    _save(client, "Edited since.\n")
    before = snapshot()

    r = client.post(f"{EDIT}/replace-origin",
                    json={"section": "lowdown", "confirm": "yes",
                          "expected_version": stale})
    assert r.status_code == 409, r.text
    assert snapshot() == before, "a refused replace-origin cleared the box"
    assert _stored()[0] == "Edited since.\n"


def test_accepting_a_proposal_against_a_concurrently_edited_section_refused(
        desk):
    client, actor = desk
    _save(client, "His own words.\n")

    from leaguepage.editorial_store import store as estore

    prop = prose_store.ProseKey.proposal(LG_SLUG, SEASON, ISSUE, "lowdown")
    with estore().action(actor=actor) as act:
        act.prose.put(prop, "A rewrite.\n",
                      expected_version=act.prose.get(prop).version,
                      source="claude-proposal")

    stale = client.get(f"{EDIT}/section-state",
                       params={"section": "lowdown"}).json()["version"]
    _save(client, "He kept typing.\n")
    before = snapshot()

    r = client.post(f"{EDIT}/proposal",
                    json={"section": "lowdown", "action": "accept",
                          "expected_version": stale})
    assert r.status_code == 409, r.text
    assert snapshot() == before, "a refused accept still wrote"
    assert _stored()[0] == "He kept typing.\n"
    with estore().action(actor=actor) as act:
        assert act.prose.get(prop).exists, "a refused accept retired it anyway"


def test_accepting_a_proposal_a_second_run_replaced_is_refused(desk):
    """The proposal moved, not the section. Accepting then would publish
    text he never read."""
    client, actor = desk
    _save(client, "His own words.\n")

    from leaguepage.editorial_store import store as estore

    prop = prose_store.ProseKey.proposal(LG_SLUG, SEASON, ISSUE, "lowdown")
    with estore().action(actor=actor) as act:
        first = act.prose.put(prop, "The one he read.\n",
                              expected_version=act.prose.get(prop).version,
                              source="claude-proposal")
    with estore().action(actor=actor) as act:
        act.prose.put(prop, "A second run wrote this.\n",
                      expected_version=act.prose.get(prop).version,
                      source="claude-proposal")
    version = client.get(f"{EDIT}/section-state",
                         params={"section": "lowdown"}).json()["version"]
    before = snapshot()

    r = client.post(f"{EDIT}/proposal",
                    json={"section": "lowdown", "action": "accept",
                          "expected_version": version,
                          "proposal_version": first.version})
    assert r.status_code == 409, r.text
    assert snapshot() == before
    assert _stored()[0] == "His own words.\n"


# ------------------------------------------------------------- and About

def test_about_survives_a_restart_because_it_is_not_in_the_process(desk):
    """The whole reason About moved. A hosted Desk restarts and the page
    describing how the paper is made has to still be there."""
    import psycopg

    from leaguepage.desk import create_app

    client, actor = desk
    dsn = __import__("os").environ["LEAGUEPAGE_TEST_DATABASE_URL"]
    with psycopg.connect(dsn, connect_timeout=30, autocommit=True) as c:
        c.execute("delete from site_documents where slug=%s",
                  (site_documents.ABOUT,))
    try:
        r = client.post("/commissioner/site/about",
                        data={"text": "# Survives\n", "action": "save"})
        assert r.status_code in (200, 303), r.text
        # A new application object against the same configuration is what a
        # restart is: the Desk keeps nothing between requests.
        prose_store.reset_cache()
        fresh = __import__("fastapi.testclient", fromlist=["TestClient"]) \
            .TestClient(create_app(db_path=None))
        page = fresh.get("/commissioner/site/about")
        assert page.status_code == 200
        assert "# Survives" in page.text, "About did not survive the restart"
    finally:
        with psycopg.connect(dsn, connect_timeout=30, autocommit=True) as c:
            c.execute("delete from site_documents where slug=%s",
                      (site_documents.ABOUT,))


def test_an_about_save_that_fails_leaves_no_row_and_no_file(desk):
    """About writes one row, so there is no coupled state to half-write.
    Proved rather than asserted: the failure is injected and both stores
    are checked."""
    import psycopg

    client, _actor = desk
    dsn = __import__("os").environ["LEAGUEPAGE_TEST_DATABASE_URL"]
    with psycopg.connect(dsn, connect_timeout=30, autocommit=True) as c:
        c.execute("delete from site_documents where slug=%s",
                  (site_documents.ABOUT,))

    with fault_in(est.PostgresEditorialState, "set_site_document"):
        with pytest.raises(Boom):
            client.post("/commissioner/site/about",
                        data={"text": "# never\n", "action": "save"})

    with psycopg.connect(dsn, connect_timeout=30, autocommit=True) as c:
        assert c.execute("select count(*) from site_documents where slug=%s",
                         (site_documents.ABOUT,)).fetchone()[0] == 0
    path = site_documents.path_for(site_documents.ABOUT)
    assert not path.exists(), (
        "a failed cloud save fell back to writing a file, which is the "
        "split brain the backend selection exists to prevent")


def test_about_refuses_an_actor_the_database_does_not_authorize(desk):
    """Authorization failure, at the layer that cannot be argued with."""
    import psycopg

    from leaguepage.editorial_store import store as estore

    _client, _actor = desk
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with estore(backend=prose_store.POSTGRES).action(
                actor="nobody@example.invalid") as act:
            act.state.set_site_document(site_documents.ABOUT, "# theirs\n",
                                        "nobody@example.invalid")

    dsn = __import__("os").environ["LEAGUEPAGE_TEST_DATABASE_URL"]
    with psycopg.connect(dsn, connect_timeout=30, autocommit=True) as c:
        assert c.execute("select count(*) from site_documents where slug=%s",
                         (site_documents.ABOUT,)).fetchone()[0] == 0
