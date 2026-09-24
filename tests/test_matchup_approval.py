"""A matchup preview has no approval of its own.

Common Tactical Picture is what publishes, signed off once over every
preview it is made of. The editor's per-preview Approve used to write a
stage word into `matchup_state.status`; nothing that publishes read it,
six previews once sat "approved" while CTP was still in the blocker list,
and the word is gone with the column. What the one approval records per
preview is `covered_sha` -- what the text said when CTP was approved over
it -- and that is what "approved" means for a child now.

The other thing the deleted per-preview "Mark preview done" button did was
feed the repetition log from the draft's `<!-- usage: -->` comment. That
was kept once as the only writer of Story Memory's corpus (docs/DECISIONS.md,
2026-09-07). It now happens where the approval actually happens.

The keyword-only guard at the bottom predates all of this and stays: the
root cause of the original bug was a positional call to a keyword-only
method, and the storage method is still keyword-only.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import leaguepage.config as cfg
import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
from leaguepage import provenance
from leaguepage.config import get_league
from leaguepage.desk import create_app
from leaguepage.storage import Storage

from fixtures import populate_league, populate_matchups, save_section

SEASON = "2027"
LG = get_league("surfeit")
EDIT = f"/commissioner/surfeit/{SEASON}/issue/week-01/edit"
SLUG = "team-1-vs-team-2"
TEXT = "Real prose about this matchup.\n<!-- usage: angle=cutline frame=oregon-trail bit=none -->\n"


@pytest.fixture
def env(tmp_path, monkeypatch):
    ed = tmp_path / "editorial"
    monkeypatch.setattr(ib, "EDITORIAL_DIR", ed)
    monkeypatch.setattr(mp, "EDITORIAL_DIR", ed)
    monkeypatch.setattr(cfg, "PUBLISHED_DIR", tmp_path / "published")
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        populate_matchups(s, LG, week=1, teams=10)
        s.set_meta("current_week", "1")
    for slug in (SLUG, "team-3-vs-team-4", "team-5-vs-team-6",
                 "team-7-vs-team-8", "team-9-vs-team-10"):
        mdir = ed / SEASON / LG.slug / "week-01" / "matchups" / slug
        mdir.mkdir(parents=True)
        (mdir / "draft.md").write_text(TEXT if slug == SLUG else "Words.\n",
                                       encoding="utf-8")
    return TestClient(create_app(db_path=db)), db


def _approve(client, section, action="approve"):
    return client.post(f"{EDIT}/approve", json={"section": section, "action": action})


def _child(db, slug=SLUG):
    with Storage(db) as s:
        return next(c for c in ib.matchup_children(s, LG, SEASON, "week-01", week=1)
                    if c["slug"] == slug)


def test_a_preview_cannot_be_approved_on_its_own(env):
    """The old endpoint answered 200 and wrote a word nothing read. It now
    says what to do instead, as JSON, so the button can show it."""
    client, db = env
    r = _approve(client, f"matchup:{SLUG}")
    assert r.status_code == 400, r.text
    assert "Common Tactical Picture" in r.json()["error"]
    assert not _child(db)["approved"]


def test_approving_ctp_covers_every_preview_at_the_text_it_had(env):
    client, db = env
    r = _approve(client, "ctp")
    assert r.status_code == 200, r.text
    with Storage(db) as s:
        rows = s.list_matchup_states(LG.slug, SEASON, 1)
    assert len(rows) == 5
    covered = next(r for r in rows.values() if r["slug"] == SLUG)
    assert covered["covered_sha"] == provenance.text_sha(TEXT)
    assert (covered["roster_lo"], covered["roster_hi"]) == (1, 2)
    assert _child(db)["approved"]


def test_a_preview_edited_after_the_approval_is_not_approved(env):
    """No stage word is written when the text moves; the coverage record
    simply stops matching the text."""
    client, db = env
    assert _approve(client, "ctp").status_code == 200
    r = save_section(client, EDIT, f"matchup:{SLUG}", "He rewrote it.\n")
    assert r.status_code == 200, r.text
    assert not _child(db)["approved"]


def test_ctp_approval_feeds_the_repetition_log(env):
    """The write the deleted button carried. Story Memory's corpus is what
    tells him later that a bit is getting stale, and it is written only by
    an approval that went through."""
    client, db = env
    assert _approve(client, "ctp").status_code == 200
    with Storage(db) as s:
        used = s.recent_editorial_usage(LG.slug, SEASON)
    logged = {(u["kind"], u["value"], u["matchup_slug"]) for u in used}
    assert ("angle", "cutline", SLUG) in logged
    assert ("frame", "oregon-trail", SLUG) in logged
    assert not any(v == "none" for _k, v, _s in logged)


def test_unapproving_ctp_clears_the_coverage(env):
    client, db = env
    assert _approve(client, "ctp").status_code == 200
    r = _approve(client, "ctp", action="unapprove")
    assert r.status_code == 200 and r.json()["approved"] is False
    assert not _child(db)["approved"]
    with Storage(db) as s:
        rows = s.list_matchup_states(LG.slug, SEASON, 1)
    assert all(r["covered_sha"] is None for r in rows.values())
    # the rows themselves stay: they own the directory names
    assert {r["slug"] for r in rows.values()} >= {SLUG}


@pytest.mark.parametrize("prominence", ["FEATURE", "MAJOR", "STANDARD"])
def test_prominence_is_an_editorial_weight_never_an_approval_gate(env, prominence):
    client, db = env
    with Storage(db) as s:
        s.set_matchup_state(league_slug="surfeit", season=SEASON, week=1,
                            roster_ids=(1, 2), slug=SLUG, prominence_override=prominence)
    assert _approve(client, "ctp").status_code == 200
    with Storage(db) as s:
        st = s.get_matchup_state(league_slug="surfeit", season=SEASON, week=1,
                                 roster_ids=(2, 1))
    assert st["prominence_override"] == prominence
    assert st["covered_sha"]
    assert st["selected_angle_id"] is None


def test_storage_call_uses_keywords(env):
    """The root cause was a positional call to a keyword-only method. If
    someone reintroduces one anywhere, this catches it before a user does."""
    import ast
    import inspect
    import pathlib

    from leaguepage import storage as storage_mod

    kwonly = {
        name for name, fn in vars(Storage).items()
        if callable(fn) and not name.startswith("__")
        and (lambda sig: not [p for p in sig.parameters.values()
                              if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                              and p.name != "self"]
             and any(p.kind == p.KEYWORD_ONLY for p in sig.parameters.values()))(
            inspect.signature(fn))
    }
    assert "set_matchup_state" in kwonly, "the method under test is no longer keyword-only"
    assert "get_matchup_state" in kwonly
    root = pathlib.Path(storage_mod.__file__).parent
    offenders = []
    for f in root.rglob("*.py"):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in kwonly and node.args):
                offenders.append(f"{f.name}:{node.lineno} {node.func.attr}()")
    assert offenders == [], offenders


def test_a_port_method_sharing_a_storage_name_shares_its_convention():
    """Why the check above keeps catching the editorial state port.

    `EditorialState` deliberately mirrors several Storage method names,
    because they mean the same thing. The AST walk cannot tell the two
    apart -- it sees an attribute name -- so a port method that took
    those arguments positionally would make the guard fire on correct
    code, and the tempting fix would be to teach the guard an exception.

    That would be the wrong fix. The reason Storage made them keyword-only
    is that they are runs of interchangeable strings, and that reason
    holds on the port too. So the rule is the simple one: same name, same
    convention.
    """
    import inspect

    from leaguepage import editorial_state as est
    from leaguepage.storage import Storage

    def no_positional_data(fn) -> bool:
        sig = inspect.signature(fn)
        return not [p for p in sig.parameters.values()
                    if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD,
                                  p.VAR_POSITIONAL)
                    and p.name != "self"]

    def kwonly(fn) -> bool:
        return (no_positional_data(fn)
                and any(p.kind == p.KEYWORD_ONLY
                        for p in inspect.signature(fn).parameters.values()))

    shared = []
    for cls in (est.SqliteEditorialState, est.PostgresEditorialState,
                est.EditorialState):
        for name, fn in vars(cls).items():
            if name.startswith("_") or not callable(fn):
                continue
            storage_fn = getattr(Storage, name, None)
            if storage_fn is None or not kwonly(storage_fn):
                continue
            shared.append(f"{cls.__name__}.{name}")
            assert no_positional_data(fn), (
                f"{cls.__name__}.{name} shares a keyword-only Storage name "
                "but takes positional arguments. Make it keyword-only, or "
                "give it a different name -- do not teach the AST guard an "
                "exception.")
    assert shared, ("no port method shares a keyword-only Storage name any "
                    "more; if that is deliberate, delete this test")
