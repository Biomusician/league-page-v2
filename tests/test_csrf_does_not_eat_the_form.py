"""The CSRF check must not consume the body it inspects.

Found on 2026-09-10, driving the authoring routes with sign-in ON for the
first time. `RequireCommissioner` looked for the token in a header and, not
finding one, called `await request.form()`. That reads the request body, and
the route downstream then received an EMPTY form.

It did not fail. `about_save` read `text` as `""`, saved the empty string,
and answered 303, so a hosted Commissioner would have watched a save appear
to succeed and blank the page he was editing.

Three things kept it invisible:

  - this machine runs with sign-in OFF, and the middleware returns before
    the CSRF block in that mode, so no local save ever took the path
  - `static/desk.js` sets the `x-csrf-token` HEADER for `fetch`, and the
    header path never reads the form -- so every route driven by script was
    fine, and only ordinary form posts were affected
  - the response was a normal redirect, so nothing logged, raised or
    reported

Which is every authoring form in the Desk, in exactly the configuration
Hosted Beta requires and no other. Hence a file of its own.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

import leaguepage.issue_builder as ib
from leaguepage import auth as authmod, prose_store, site_documents
from leaguepage.desk import create_app
from leaguepage.storage import Storage

ACTOR = "commissioner@example.invalid"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """A Desk with sign-in REQUIRED, on the filesystem, in a scratch tree."""
    monkeypatch.setenv("LEAGUEPAGE_AUTH_MODE", "required")
    monkeypatch.setenv("LEAGUEPAGE_COMMISSIONER_EMAILS", ACTOR)
    monkeypatch.setenv("LEAGUEPAGE_SECRET_KEY", "test-secret-key")
    root = tmp_path / "editorial"
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(ib, "EDITORIAL_DIR", root)
    authmod._USED_LOGIN_JTI.clear()
    authmod._LOGIN_ATTEMPTS.clear()
    prose_store.reset_cache()

    db = tmp_path / "d.sqlite3"
    with Storage(db):
        pass
    client = TestClient(create_app(db), follow_redirects=False)
    token = authmod.issue_login_token(ACTOR)
    r = client.get(f"/auth/callback?token={token}")
    assert r.status_code == 303
    client.cookies.set(authmod.SESSION_COOKIE, r.cookies[authmod.SESSION_COOKIE])
    yield client, root
    prose_store.reset_cache()


def _token(client, path: str = "/commissioner/site/about") -> str:
    page = client.get(path)
    assert page.status_code == 200, f"{path} -> {page.status_code}"
    found = re.search(r'name="csrf-token" content="([^"]*)"', page.text)
    assert found and found.group(1), "the page carries no CSRF token"
    return found.group(1)


def _about(root):
    path = site_documents.path_for(site_documents.ABOUT, root)
    return path.read_text(encoding="utf-8") if path.exists() else None


# ------------------------------------------------------- the bug itself

def test_a_form_post_keeps_its_body_when_the_token_is_a_form_field(desk):
    """The regression. This is what a browser sends for a plain form
    submit: the token as a field, and no header at all."""
    client, root = desk
    body = "# survived the middleware\n"
    r = client.post("/commissioner/site/about",
                    data={"text": body, "action": "save",
                          "csrf_token": _token(client)})
    assert r.status_code in (200, 303)
    assert _about(root) == body, (
        "the CSRF check consumed the request body and the route saved "
        "whatever was left of it")


def test_the_header_path_still_works(desk):
    """`fetch` sends the token as a header, and the middleware never reads
    the form in that case. This path was always fine; it is here so a
    future change cannot fix one and break the other."""
    client, root = desk
    body = "# via the header\n"
    r = client.post("/commissioner/site/about",
                    data={"text": body, "action": "save"},
                    headers={"x-csrf-token": _token(client)})
    assert r.status_code in (200, 303)
    assert _about(root) == body


def test_an_empty_save_is_still_possible_on_purpose(desk):
    """The failure mode was an empty save nobody asked for, so the fix must
    not make a deliberate one impossible."""
    client, root = desk
    client.post("/commissioner/site/about",
                data={"text": "# something\n", "action": "save",
                      "csrf_token": _token(client)})
    r = client.post("/commissioner/site/about",
                    data={"text": "", "action": "save",
                          "csrf_token": _token(client)})
    assert r.status_code in (200, 303)
    assert _about(root) == ""


# ------------------------------ and the check it must not have weakened

def test_a_post_with_no_token_at_all_is_still_refused(desk):
    client, root = desk
    _token(client)
    r = client.post("/commissioner/site/about",
                    data={"text": "# unauthorized\n", "action": "save"})
    assert r.status_code == 403
    assert _about(root) is None, "a request with no CSRF token wrote anyway"


def test_a_post_with_the_wrong_token_is_still_refused(desk):
    client, root = desk
    _token(client)
    r = client.post("/commissioner/site/about",
                    data={"text": "# unauthorized\n", "action": "save",
                          "csrf_token": "not-the-token"})
    assert r.status_code == 403
    assert _about(root) is None


def test_another_session_token_is_refused(desk, tmp_path):
    """A token is bound to a session, not to the application."""
    client, root = desk
    other = authmod.create_session("someone-else@example.invalid")
    stolen = authmod.unsign(other, kind="session")["csrf"]
    r = client.post("/commissioner/site/about",
                    data={"text": "# unauthorized\n", "action": "save",
                          "csrf_token": stolen})
    assert r.status_code == 403
    assert _about(root) is None


# ------------------------------------------- it is not about One route

@pytest.mark.parametrize("path,payload,reads", [
    ("/commissioner/takes", {"text": "a scratch take", "action": "add"},
     "text"),
    ("/commissioner/site/about", {"text": "# x\n", "action": "save"}, "text"),
])
def test_the_body_reaches_the_route_whatever_the_route_is(desk, path, payload,
                                                          reads):
    """The middleware runs before every route, so the defect was never
    about About. This drives a second, unrelated authoring form and asserts
    the field arrives with its value rather than empty."""
    client, _root = desk
    seen = {}
    import leaguepage.desk as desk_mod

    original = desk_mod.Request.form

    async def spy(self):
        form = await original(self)
        if self.url.path == path:
            seen.setdefault("value", form.get(reads))
        return form

    desk_mod.Request.form = spy
    try:
        client.post(path, data={**payload, "csrf_token": _token(client)})
    finally:
        desk_mod.Request.form = original

    assert seen.get("value") == payload[reads], (
        f"{path} received {seen.get('value')!r} instead of "
        f"{payload[reads]!r}")
