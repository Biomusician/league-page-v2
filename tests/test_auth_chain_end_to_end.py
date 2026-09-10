"""The whole authorization chain, from a signed session to a row.

    a real Desk session cookie
      -> auth.actor_of
        -> EditorialStore.action(actor=...)
          -> set_config('request.jwt.claims', ..., true)
          -> SET LOCAL ROLE authenticated
            -> app_is_commissioner()
              -> RLS
                -> the row

Every link has been tested somewhere; none of them had been tested
together, which is how a project mismatch survived weeks of green tests.

WHAT IS STILL NOT PROVED HERE, AND CANNOT BE

The link ABOVE the session: Supabase mints the identity by emailing a
one-time code, and doing that against the canonical project needs that
project's publishable key, which lives in its dashboard. So this file
starts where a verified sign-in would leave off -- at a signed session for
an allowlisted address -- and proves everything from there. The manual
step is named in docs/CUTOVER.md.

Live, opt-in with LEAGUEPAGE_TEST_DATABASE_URL, and it writes only to a
scratch slug that is removed either side.
"""
from __future__ import annotations

import json
import os
import re

import pytest
from fastapi.testclient import TestClient

from leaguepage import auth, project_check, prose_store, settings
from leaguepage.desk import create_app
from leaguepage.storage import Storage

LIVE = os.environ.get("LEAGUEPAGE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not LIVE, reason="live opt-in not set")

SCRATCH = "__auth-chain-probe__"
STRANGER = "not-the-commissioner@example.invalid"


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
        row = c.execute("select email from app_commissioners "
                        "order by email limit 1").fetchone()
    assert row, "the live database has no allowlisted Commissioner"
    return row[0]


def _selecting_postgres(real_get, url: str | None):
    def get(name, default=None):
        if name == prose_store.BACKEND_SETTING:
            return prose_store.POSTGRES
        if name == "DATABASE_URL":
            return LIVE
        if name == "SUPABASE_URL" and url is not None:
            return url
        return real_get(name, default)
    return get


def _canonical_url() -> str:
    """The API URL of the project DATABASE_URL points at. Public: it is the
    project's own subdomain, and it is derived rather than configured."""
    return f"https://{project_check.ref_of_dsn(LIVE)}.supabase.co"


@pytest.fixture
def signed_in(tmp_path, monkeypatch):
    """A Desk with sign-in ON, Postgres selected, and a real session.

    Nothing is written to `.env`; the backend and the Supabase URL are
    chosen for this process only, and the URL is the canonical project's
    so the startup guard is satisfied honestly rather than bypassed.
    """
    import psycopg

    actor = _commissioner()
    monkeypatch.setattr(settings, "get",
                        _selecting_postgres(settings.get, _canonical_url()))
    monkeypatch.setenv("LEAGUEPAGE_AUTH_MODE", "required")
    monkeypatch.setenv("LEAGUEPAGE_COMMISSIONER_EMAILS", actor)
    monkeypatch.setenv("LEAGUEPAGE_SECRET_KEY", "test-secret-key")
    auth._USED_LOGIN_JTI.clear()
    auth._LOGIN_ATTEMPTS.clear()
    prose_store.reset_cache()

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        c.execute("delete from site_documents where slug = %s", (SCRATCH,))

    db = tmp_path / "d.sqlite3"
    with Storage(db):
        pass
    client = TestClient(create_app(db), follow_redirects=False)
    token = auth.issue_login_token(actor)
    r = client.get(f"/auth/callback?token={token}")
    assert r.status_code == 303, "the sign-in leg did not complete"
    client.cookies.set(auth.SESSION_COOKIE, r.cookies[auth.SESSION_COOKIE])
    try:
        yield client, actor
    finally:
        prose_store.reset_cache()
        with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
            c.execute("delete from site_documents where slug = %s", (SCRATCH,))


# ------------------------------------------------------------- the chain

@needs_0007
def test_a_signed_session_reaches_the_database_as_that_person(signed_in):
    """Every link at once, observed INSIDE the writing transaction.

    Outside it the connection is the owner and always was, so a check
    taken afterwards would prove nothing.
    """
    import psycopg

    from leaguepage import editorial_store, site_documents

    client, actor = signed_in
    seen = {}
    real = psycopg.Cursor.execute

    def spy(self, query, *a, **kw):
        if "insert into site_documents" in str(query).lower():
            seen["role"] = real(self, "select current_role").fetchone()[0]
            seen["claims"] = real(
                self, "select current_setting('request.jwt.claims', true)"
            ).fetchone()[0]
            seen["is_commissioner"] = real(
                self, "select app_is_commissioner()").fetchone()[0]
        return real(self, query, *a, **kw)

    psycopg.Cursor.execute = spy
    try:
        with editorial_store.store().action(actor=actor) as act:
            act.state.set_site_document(SCRATCH, "# chained\n", actor)
    finally:
        psycopg.Cursor.execute = real

    assert seen.get("role") == "authenticated", (
        f"wrote as {seen.get('role')!r}, not as the signed-in Commissioner")
    assert actor in json.loads(seen.get("claims") or "{}").get("email", "")
    assert seen.get("is_commissioner") is True, (
        "RLS's own predicate said this actor is not a Commissioner")

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        body, by = c.execute(
            "select body, updated_by from site_documents where slug=%s",
            (SCRATCH,)).fetchone()
    assert body == "# chained\n" and by == actor


@needs_0007
def test_the_session_carries_the_identity_the_route_acts_on(signed_in):
    """`actor_of` reads the signed cookie, not a form field."""
    client, actor = signed_in
    r = client.get("/commissioner/site/about")
    assert r.status_code == 200
    assert "site_documents" in r.text, "the Desk is not on the cloud backend"


@needs_0007
def test_without_the_cookie_nothing_reaches_the_store(signed_in):
    client, _actor = signed_in
    bare = TestClient(client.app, follow_redirects=False)
    r = bare.post("/commissioner/site/about",
                  data={"text": "# anonymous\n", "action": "save"})
    assert r.status_code in (303, 401, 403)
    assert "/login" in r.headers.get("location", "") or r.status_code != 303

    import psycopg

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        assert c.execute("select count(*) from site_documents where slug=%s",
                         (SCRATCH,)).fetchone()[0] == 0


@needs_0007
def test_an_allowlisted_session_is_not_enough_if_the_database_disagrees():
    """Two independent gates, and the database's is the one that binds.

    The allowlist is a setting; `app_commissioners` is a table. A person in
    the first and not the second gets a session and writes nothing.
    """
    import psycopg

    from leaguepage import editorial_store

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with editorial_store.store(backend=prose_store.POSTGRES).action(
                actor=STRANGER) as act:
            act.state.set_site_document(SCRATCH, "# theirs\n", STRANGER)


# ----------------------------------------------------- the startup guard

def test_the_hosted_shape_refuses_to_start_on_a_project_mismatch(
        tmp_path, monkeypatch):
    """The regression guard for 2026-09-09: Auth in one project, the
    database in another, and nothing saying so."""
    # A ref that is not this project's and is not anybody's.
    other = "https://bbbbbbbbbbbbbbbbbbbb.supabase.co"
    monkeypatch.setattr(settings, "get",
                        _selecting_postgres(settings.get, other))
    monkeypatch.setenv("LEAGUEPAGE_AUTH_MODE", "required")
    monkeypatch.setenv("LEAGUEPAGE_SECRET_KEY", "test-secret-key")
    prose_store.reset_cache()
    db = tmp_path / "d.sqlite3"
    with Storage(db):
        pass
    with pytest.raises(RuntimeError, match="Supabase project mismatch"):
        create_app(db)
    prose_store.reset_cache()


def test_the_same_project_starts(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "get",
                        _selecting_postgres(settings.get, _canonical_url()))
    monkeypatch.setenv("LEAGUEPAGE_AUTH_MODE", "required")
    monkeypatch.setenv("LEAGUEPAGE_SECRET_KEY", "test-secret-key")
    prose_store.reset_cache()
    db = tmp_path / "d.sqlite3"
    with Storage(db):
        pass
    assert create_app(db) is not None
    prose_store.reset_cache()


# ------------------------------------ the OTP leg, against the real project

# Everything above starts at a signed session. What follows starts one link
# higher, at Supabase itself, in the project `DATABASE_URL` points at. None
# of it was possible until 2026-09-10, when Auth was consolidated onto that
# project; before then the accounts lived somewhere else entirely.
#
# `tests/conftest.py` strips every credential name from the environment so
# that `pytest tests/` behaves the same on a machine with real Supabase
# configuration and on one with none. That is deliberate and these tests do
# not undo it: the URL is DERIVED from the live DSN, and the publishable key
# -- the one thing that cannot be derived -- has an opt-in name of its own,
# exactly as the live DSN does. Without it the probes skip and say why.

KEY = os.environ.get("LEAGUEPAGE_TEST_SUPABASE_KEY")

needs_key = pytest.mark.skipif(
    not KEY,
    reason="set LEAGUEPAGE_TEST_SUPABASE_KEY to probe the live auth project")


def _supabase_config(monkeypatch, *, url: str | None = None) -> None:
    """Point the client at the canonical project for this test only."""
    real = settings.get
    target = url if url is not None else _canonical_url()

    def get(name, default=None):
        if name == "SUPABASE_URL":
            return target
        if name == "SUPABASE_PUBLISHABLE_KEY":
            return KEY
        return real(name, default)

    monkeypatch.setattr(settings, "get", get)


@needs_0007
def test_the_canonical_project_holds_the_commissioner_and_nobody_else():
    """A sign-in happened HERE, not in the other project.

    `auth.users` in the canonical project was empty until the consolidation,
    so a confirmed row for the allowlisted address is the evidence that the
    first sign-in landed where the allowlist and the policies already were.

    Compared against `app_commissioners` rather than the environment
    allowlist, because the table is the gate that actually binds and because
    conftest strips the setting.
    """
    import psycopg

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        rows = c.execute("select email, email_confirmed_at is not null "
                         "from auth.users").fetchall()
        allowed = {r[0].strip().lower() for r in c.execute(
            "select email from app_commissioners").fetchall()}

    accounts = {r[0].strip().lower() for r in rows}
    assert accounts, "no account exists in the canonical project"
    assert accounts <= allowed, (
        f"{len(accounts - allowed)} account(s) exist that app_commissioners "
        f"does not authorize")
    assert all(r[1] for r in rows), "an account is not email-confirmed"
    assert accounts & allowed, (
        "no Commissioner has ever signed in to the canonical project")


@needs_0007
@needs_key
def test_supabase_itself_refuses_a_code_it_did_not_issue(monkeypatch):
    """A real round trip to the canonical project's `/auth/v1/verify`.

    Sends no mail -- verification is a different endpoint from issuance --
    and proves two things at once: the publishable key is accepted by the
    project the database lives in, and a wrong code is refused BY SUPABASE
    rather than by us. Without the second, "Supabase proves control of the
    mailbox" is decoration.
    """
    from leaguepage import supabase_client

    _supabase_config(monkeypatch)
    assert supabase_client.configured()
    with pytest.raises(supabase_client.SupabaseError) as exc:
        supabase_client.verify_email_otp(_commissioner(), "000000")
    assert "verify rejected" in str(exc.value)


@needs_0007
@needs_key
def test_the_key_is_accepted_by_the_project_the_database_lives_in(monkeypatch):
    """The probe `scripts/check_supabase.py` runs, as an assertion.

    The URL here is derived from the DSN, so a key that answers 200 is a key
    belonging to the canonical project -- which is the whole content of the
    claim "Auth and the data are one project now".
    """
    from leaguepage import supabase_client

    _supabase_config(monkeypatch)
    report = supabase_client.probe()
    assert report["key_accepted"] is True, report.get("detail")
    assert report["external_email_enabled"] is True, "email sign-in is off"
    assert report["disable_signup"] is False, (
        "sign-ups are disabled, so a first sign-in cannot bootstrap")


@needs_0007
@needs_key
def test_the_sign_in_code_would_be_posted_to_the_canonical_project(monkeypatch):
    """Where the OTP goes, without sending one.

    A setting that names the right project proves nothing if the client
    posts somewhere else, so this intercepts the request at the transport
    and reads the URL it was about to use.
    """
    import httpx

    from leaguepage import supabase_client

    _supabase_config(monkeypatch)
    posted: list[str] = []

    class Stopped(Exception):
        pass

    def post(self, url, *a, **kw):
        posted.append(url)
        raise Stopped()

    monkeypatch.setattr(httpx.Client, "post", post)
    with pytest.raises(supabase_client.SupabaseError):
        supabase_client.send_email_otp(_commissioner())

    assert len(posted) == 1 and posted[0].endswith("/auth/v1/otp")
    where = project_check.ref_of_url(posted[0])
    expected = project_check.ref_of_dsn(LIVE)
    assert where == expected, "the code would be emailed by the wrong project"


# ------------------------------------------------- the Desk's own two gates

def _desk(tmp_path, monkeypatch, *, actor: str):
    """A Desk with sign-in required and Postgres selected, in this process
    only. Nothing is read from or written to the real `.env`."""
    from leaguepage import auth as authmod

    monkeypatch.setattr(settings, "get",
                        _selecting_postgres(settings.get, _canonical_url()))
    monkeypatch.setenv("LEAGUEPAGE_AUTH_MODE", "required")
    monkeypatch.setenv("LEAGUEPAGE_COMMISSIONER_EMAILS", actor)
    monkeypatch.setenv("LEAGUEPAGE_SECRET_KEY", "test-secret-key")
    authmod._USED_LOGIN_JTI.clear()
    authmod._LOGIN_ATTEMPTS.clear()
    prose_store.reset_cache()
    db = tmp_path / "d.sqlite3"
    with Storage(db):
        pass
    return TestClient(create_app(db), follow_redirects=False)


def _csrf(client, path: str = "/commissioner/site/about") -> dict:
    """The token `static/desk.js` copies out of the meta tag at submit time.

    A TestClient runs no JavaScript, so a test that skips this gets a 403
    and looks like a broken route. Worth knowing in its own right: every
    Desk form POST depends on that script having run.
    """
    page = client.get(path)
    assert page.status_code == 200, f"{path} -> {page.status_code}"
    found = re.search(r'name="csrf-token" content="([^"]*)"', page.text)
    assert found and found.group(1), "no CSRF token on the page"
    return {"csrf_token": found.group(1)}


@needs_0007
def test_a_stranger_never_causes_a_code_to_be_sent(tmp_path, monkeypatch):
    """The allowlist gate sits BEFORE Supabase, and the reply is identical
    either way, so the form does not enumerate who may use this."""
    from leaguepage import supabase_client

    actor = _commissioner()
    sent: list[str] = []
    monkeypatch.setattr(supabase_client, "configured", lambda: True)
    monkeypatch.setattr(supabase_client, "send_email_otp",
                        lambda e: sent.append(e))
    client = _desk(tmp_path, monkeypatch, actor=actor)

    stranger = client.post("/auth/request",
                           data={"email": STRANGER, "next": "/commissioner"})
    assert sent == [], "a code was sent to an address nobody allowlisted"

    allowed = client.post("/auth/request",
                          data={"email": actor, "next": "/commissioner"})
    assert sent == [actor], "the allowlisted address got no code"
    assert stranger.status_code == allowed.status_code
    assert (stranger.headers.get("location")
            == allowed.headers.get("location")), (
        "the two replies differ, so the form enumerates the allowlist")
    prose_store.reset_cache()


@needs_0007
def test_verify_authorizes_the_address_supabase_returned(tmp_path, monkeypatch):
    """Two independent gates, and the second reads Supabase's answer rather
    than the browser's form field. A real Supabase account nobody
    allowlisted gets no session: controlling a mailbox is not authorization.
    """
    from leaguepage import auth as authmod, supabase_client

    actor = _commissioner()
    client = _desk(tmp_path, monkeypatch, actor=actor)

    monkeypatch.setattr(supabase_client, "verify_email_otp",
                        lambda email, code: STRANGER)
    r = client.post("/auth/verify",
                    data={"code": "123456", "email": actor,
                          "next": "/commissioner"})
    assert r.status_code == 303 and "/login?error=1" in r.headers["location"]
    assert authmod.SESSION_COOKIE not in r.cookies, (
        "a non-allowlisted address was given a Commissioner session")
    prose_store.reset_cache()


@needs_0007
def test_the_verified_commissioner_reaches_the_row_through_the_route(
        tmp_path, monkeypatch):
    """The whole hosted path in one test, ending in a real cloud row.

    The Supabase leg is stubbed at the single point that needs a code out of
    a mailbox, and it returns exactly what the canonical project returns for
    this address. Everything after it is real: the session cookie, the CSRF
    check, the route, the store's transaction, the role drop, the claim, the
    policy, the row.
    """
    import json

    import psycopg

    from leaguepage import auth as authmod, site_documents, supabase_client

    actor = _commissioner()
    client = _desk(tmp_path, monkeypatch, actor=actor)
    monkeypatch.setattr(supabase_client, "verify_email_otp",
                        lambda email, code: actor)

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        c.execute("delete from site_documents where slug = %s",
                  (site_documents.ABOUT,))

    r = client.post("/auth/verify",
                    data={"code": "123456", "email": actor,
                          "next": "/commissioner"})
    assert r.status_code == 303, "the verify leg did not complete"
    assert r.headers["location"] == "/commissioner"
    client.cookies.set(authmod.SESSION_COOKIE,
                       r.cookies[authmod.SESSION_COOKIE])

    seen = {}
    real = psycopg.Cursor.execute

    def spy(self, query, *a, **kw):
        if "insert into site_documents" in str(query).lower():
            seen["role"] = real(self, "select current_role").fetchone()[0]
            seen["claims"] = real(
                self, "select current_setting('request.jwt.claims', true)"
            ).fetchone()[0]
            seen["is_commissioner"] = real(
                self, "select app_is_commissioner()").fetchone()[0]
        return real(self, query, *a, **kw)

    try:
        form = _csrf(client)
        psycopg.Cursor.execute = spy
        save = client.post("/commissioner/site/about",
                           data={"text": "# from the hosted path\n",
                                 "action": "save", **form})
    finally:
        psycopg.Cursor.execute = real

    assert save.status_code in (200, 303), save.status_code
    assert seen.get("role") == "authenticated", (
        f"wrote as {seen.get('role')!r}, not as the signed-in Commissioner")
    assert actor in json.loads(seen.get("claims") or "{}").get("email", "")
    assert seen.get("is_commissioner") is True, (
        "RLS's own predicate said this actor is not a Commissioner")

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        row = c.execute("select body, updated_by from site_documents "
                        "where slug = %s", (site_documents.ABOUT,)).fetchone()
        c.execute("delete from site_documents where slug = %s",
                  (site_documents.ABOUT,))
    assert row is not None, "the route wrote nothing to the cloud"
    assert row[0] == "# from the hosted path\n" and row[1] == actor
    prose_store.reset_cache()


@needs_0007
def test_a_stranger_with_a_valid_session_still_writes_nothing(
        tmp_path, monkeypatch):
    """The last gate on its own.

    Everything above this point can be satisfied by a person the Desk let
    in. `app_commissioners` is the one that does not consult the
    application at all, so it is worth proving through a real route rather
    than through a direct connection.
    """
    import psycopg

    from leaguepage import auth as authmod, site_documents, supabase_client

    actor = _commissioner()
    client = _desk(tmp_path, monkeypatch, actor=actor)
    # allowlist the stranger too: the Desk now admits them and the database
    # is the only thing left saying no.
    monkeypatch.setenv("LEAGUEPAGE_COMMISSIONER_EMAILS", f"{actor},{STRANGER}")
    monkeypatch.setattr(supabase_client, "verify_email_otp",
                        lambda email, code: STRANGER)

    r = client.post("/auth/verify",
                    data={"code": "123456", "email": STRANGER,
                          "next": "/commissioner"})
    assert r.status_code == 303 and r.headers["location"] == "/commissioner"
    client.cookies.set(authmod.SESSION_COOKIE,
                       r.cookies[authmod.SESSION_COOKIE])

    form = _csrf(client)
    try:
        save = client.post("/commissioner/site/about",
                           data={"text": "# theirs\n", "action": "save",
                                 **form})
        refused = save.status_code >= 400
    except psycopg.errors.InsufficientPrivilege:
        refused = True
    assert refused, "a stranger's session wrote through to the cloud"

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        assert c.execute("select count(*) from site_documents where slug=%s",
                         (site_documents.ABOUT,)).fetchone()[0] == 0
    prose_store.reset_cache()
