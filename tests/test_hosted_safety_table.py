"""The generated safety table has to keep passing its own gates.

`scripts/hosted_safety_table.py` joins three things that are each checked
somewhere else -- the declared claims, the route audit, and each route's
own source -- and refuses to produce a table when they disagree. Running it
from the suite is what stops the checked-in `docs/HOSTED_SAFETY.md` drifting
away from the code it describes.

Offline: the mapping check needs a database and skips itself without one,
which is the only part that does.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
TABLE = REPO / "docs" / "HOSTED_SAFETY.md"


def _script():
    spec = importlib.util.spec_from_file_location(
        "_safety_table", REPO / "scripts" / "hosted_safety_table.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def rows():
    return _script().rows()


def test_every_route_the_audit_finds_is_in_the_table(rows):
    # 43 since 2026-09-26: the direct POST /issue/{key}/publish route was
    # deleted on purpose (the one publish outside the job table).
    assert len(rows) >= 43, f"only {len(rows)} routes; the audit lost some"
    assert len({r["route"] for r in rows}) == len(rows), "duplicate route"


def test_no_call_target_is_unresolved(rows):
    """An unresolved target is a route whose writes are unknown, and an
    unknown write cannot be declared safe."""
    unresolved = {r["route"]: r["unresolved"] for r in rows if r["unresolved"]}
    assert unresolved == {}, f"unresolved call targets: {unresolved}"


def test_every_authoring_route_would_be_hosted_safe_on_postgres(rows):
    """The cutover claim, as one assertion.

    `hosted_safe_postgres` is derived from what each route leaves on this
    machine after the mapped tables move. It is the STATIC half; the driven
    half is tests/test_postgres_route_matrix.py, which watches the same
    routes write and checks the same boundary against a real database.
    """
    blocked = {r["route"]: r["left_behind"]
               for r in rows if r["authoring"] and not r["hosted_safe_postgres"]}
    assert blocked == {}, f"authoring routes a cutover would not fix: {blocked}"


def test_no_authoring_route_is_hosted_safe_today(rows):
    """The gate that has to keep failing until Jonathan says otherwise.

    Being ready is not being cut over. If this ever passes with the
    filesystem selected, something changed the selected backend.
    """
    live = [r["route"] for r in rows
            if r["authoring"] and r["hosted_safe_filesystem"]]
    assert live == [], (
        f"these authoring routes claim to be hosted-safe on the CURRENT "
        f"backend: {live}")


def test_nothing_can_tear(rows):
    """`UNGUARDED` means a click that could half-land. Every authoring
    route is store-owned, so none can."""
    torn = [r["route"] for r in rows if r["conflict"] == "UNGUARDED"]
    assert torn == [], f"routes that could half-land: {torn}"


def test_the_checked_in_table_is_the_one_this_code_generates():
    """A generated document nobody regenerates is a stale document."""
    assert TABLE.exists(), "docs/HOSTED_SAFETY.md has not been generated"
    mod = _script()
    fresh = mod.render(mod.rows())
    stored = TABLE.read_text(encoding="utf-8")
    assert stored == fresh, (
        "docs/HOSTED_SAFETY.md is out of date. Regenerate it:\n"
        "  .venv/Scripts/python.exe scripts/hosted_safety_table.py "
        "docs/HOSTED_SAFETY.md")


def test_the_local_to_cloud_mapping_points_at_things_that_exist():
    """Skips without a database, because the destination is the database."""
    missing = _script().verify_mapping()
    if missing is None:
        pytest.skip("no database configured")
    assert missing == [], f"mapped destinations that do not exist: {missing}"
