"""The hosted-safety table, generated rather than maintained.

    .venv/Scripts/python.exe scripts/hosted_safety_table.py [out.md]

Every mutating Desk route with the eleven columns a cutover decision needs.
Nothing here is typed by hand twice: each column comes from something that
is checked somewhere else, and the point of the script is to put them in
one place and to fail loudly when they disagree.

WHERE EACH COLUMN COMES FROM

  authoring / exposed / owner / cloud / local / restart-safe
        `CLAIMS` in tests/test_hosted_mutation_audit.py, which is driven
        against a real Desk by that file and cross-checked against this
        script's own audit by `test_moving_a_route_did_not_move_the_cutover`
  sinks / unresolved
        scripts/audit_route_writes.py, resolving CALLS rather than names
  conflict
        read out of the route's own source and its declared signature.
        Says what stops a second tab doing damage: a version, a content
        signature, or one transaction whose newest submission is meant to
        win. See `conflict_column` for why that is four answers.
  hosted-safe (filesystem) / hosted-safe (postgres)
        the first is the live answer and is False for every authoring
        route by design, because the selected backend is this machine.
        The second is what a cutover would make true, and it is the claim
        tests/test_postgres_route_matrix.py drives route by route.

The two hosted-safe columns are separate on purpose. Collapsing them is
exactly the mistake that would let "ready in data" read as "ready".
"""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))

# Routes whose local footprint is a rendering of a cloud row rather than a
# source of truth. Named, not pattern-matched, so adding one is a decision.
DERIVED_LOCAL = {
    "request_rewrite": "REVISION_REQUESTS.md is regenerated from the queue",
    "proposal_action": "REVISION_REQUESTS.md is regenerated from the queue",
}

# `CLAIMS[...].local` says "this is a SQLite table and it is authoritative
# TODAY". That is not the same as "this has nowhere to go", and reading it
# that way would mark every route a blocker when the 842-row import already
# proved otherwise. So the mapping is written down and CHECKED against the
# live schema by `verify_mapping()`: a local table with a cloud home is not
# a cutover blocker, and one without a home is.
LOCAL_TO_CLOUD = {
    "takes": "takes",
    "issues": "issues",
    "issue_modules": "issue_modules",
    "issue_revision_requests": "issue_revision_requests",
    "story_decisions": "story_decisions",
    "award_decisions": "award_decisions",
    "power_rankings": "power_rankings",
    "prose_provenance": "prose_provenance",
    "matchup_state": "matchup_state",
    "team_names": "team_names",
    "force_flow_notes": "force_flow_notes",
    "editorial_usage": "editorial_usage",
    "bit_usage": "bit_usage",
    # Not a table on Postgres: the state lives on the row it describes.
    "section_prose_state": "sections.state",
}

# Local tables with no cloud home ON PURPOSE. A hosted Desk syncs Sleeper
# itself, so copying these would move a cache and a queue that no longer
# describes anything.
RECOMPUTABLE_LOCAL = {"sync_snapshots", "sleeper_cache", "jobs", "job_events",
                      "meta", "editorial_meta"}


def verify_mapping() -> list[str] | None:
    """Every mapped destination has to exist in the database this would cut
    over to. Without this the mapping is a wish.

    None means there was no database to ask, which is a different answer
    from "nothing is missing" and callers are expected to tell them apart.
    """
    import os

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        from leaguepage import settings
        dsn = settings.get(settings.DATABASE_URL)
    if not dsn:
        return None
    try:
        import psycopg
    except ImportError:
        return None
    with psycopg.connect(dsn, connect_timeout=30, autocommit=True) as c:
        tables = {r[0] for r in c.execute(
            "select table_name from information_schema.tables "
            "where table_schema = 'public'").fetchall()}
        columns = {(r[0], r[1]) for r in c.execute(
            "select table_name, column_name from information_schema.columns "
            "where table_schema = 'public'").fetchall()}
    missing = []
    for local, dest in sorted(LOCAL_TO_CLOUD.items()):
        if "." in dest:
            table, column = dest.split(".", 1)
            if (table, column) not in columns:
                missing.append(f"{local} -> {dest} (no such column)")
        elif dest not in tables:
            missing.append(f"{local} -> {dest} (no such table)")
    return missing


def unhoused(claim, derived: bool) -> list[str]:
    """What this route writes that a cutover would leave on this machine."""
    out = []
    for entry in claim.local:
        if "/" in entry:                      # a file, not a table
            if not derived:
                out.append(entry)
        elif entry not in LOCAL_TO_CLOUD and entry not in RECOMPUTABLE_LOCAL:
            out.append(entry)
    return out


def conflict_column(claim, source: str | None) -> str:
    """What stops a second tab doing damage. Four answers, because one
    would flatten two different properties into a word that means neither.

    Torn state and lost updates are separate risks:

      TORN     half the click lands. Impossible for every store-owned
               route, because the action is one transaction -- which is
               what tests/test_postgres_faults_and_concurrency.py proves
               by breaking it at each seam.
      LOST     a whole click silently overwrites one somebody else made.
               Only a version or a content signature stops that.

    So: `version` hands the client's version to the store and the second
    writer is refused. `content` carries a signature over the text, which
    is stronger for approval than a version would be -- an approval whose
    text has moved retires itself rather than standing over words nobody
    approved. `last-write-wins` is a complete form replacing a complete
    collection, or a single upsert, inside one transaction: nothing tears
    and the newest submission is the intended answer. `UNGUARDED` is a
    route that could tear, which means one that is not store-owned; there
    are none among the authoring routes and this exists so that stays
    visible if it ever changes.
    """
    if conflict_safe(source):
        return "version"
    if claim.signature:
        return "content"
    if claim.owner == "store":
        return "last-write-wins"
    written = len(claim.cloud) + len([t for t in claim.local if "/" not in t])
    return "single-write" if written <= 1 else "UNGUARDED"


def _claims() -> dict:
    spec = importlib.util.spec_from_file_location(
        "_hosted_audit", REPO / "tests" / "test_hosted_mutation_audit.py")
    mod = importlib.util.module_from_spec(spec)
    # Registered before execution because `@dataclass` looks the defining
    # module up in sys.modules while it is still being built.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.CLAIMS


def _audit() -> list[dict]:
    out = REPO / "route_writes.json"
    subprocess.run([sys.executable,
                    str(REPO / "scripts" / "audit_route_writes.py"), str(out)],
                   check=True, capture_output=True, cwd=REPO)
    return json.loads(out.read_text(encoding="utf-8"))


def _route_sources() -> dict[str, str]:
    """Each route handler's source text, by function name."""
    found: dict[str, str] = {}
    for path in sorted((REPO / "leaguepage").glob("desk*.py")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(
                r"^(\s*)(?:async\s+)?def\s+(\w+)\s*\(", text, re.M):
            indent, name = match.group(1), match.group(2)
            start = match.start()
            rest = text[match.end():]
            end = re.search(rf"^{indent}(?:async\s+)?def\s|\Z", rest, re.M)
            found[name] = text[start:match.end() + (end.start() if end
                                                    else len(rest))]
    return found


def conflict_safe(source: str | None) -> bool:
    """A route is conflict-safe when the client's version reaches the store.

    Reading it is not enough and neither is accepting the field: it has to
    be PASSED, because that is the argument the repository compares.
    """
    if not source:
        return False
    return bool(re.search(r"expected_version\s*=", source))


def rows() -> list[dict]:
    claims, audit, sources = _claims(), _audit(), _route_sources()
    out = []
    for entry in sorted(audit, key=lambda e: e["name"]):
        name = entry["name"]
        claim = claims.get(name)
        if claim is None:
            raise SystemExit(f"route {name} is not declared in CLAIMS")
        derived = name in DERIVED_LOCAL
        left_behind = unhoused(claim, derived)
        # Already hosted-safe stays hosted-safe: a cutover cannot take a
        # property away from a route that writes nothing authoritative
        # anywhere. Everything else has to be authoring, store-owned, and
        # leave nothing on this machine.
        hosted_pg = claim.safe or (claim.kind == "authoring"
                                   and claim.owner == "store"
                                   and not left_behind)
        out.append({
            "route": name,
            "path": entry["route"],
            "authoring": claim.kind == "authoring",
            "kind": claim.kind,
            "exposed": claim.hosted_exposed,
            "owner": claim.owner,
            "cloud": list(claim.cloud),
            "sqlite_local": [t for t in claim.local if "/" not in t],
            "fs_local": [t for t in claim.local if "/" in t],
            "fs_dep": claim.fs_dep,
            "restart_safe": claim.restart_safe,
            "conflict": conflict_column(claim, sources.get(name)),
            "left_behind": left_behind,
            "hosted_safe_filesystem": claim.safe,
            "hosted_safe_postgres": hosted_pg,
            "derived_local": DERIVED_LOCAL.get(name, ""),
            "unresolved": entry.get("unresolved") or [],
        })
    return out


def render(data: list[dict]) -> str:
    def mark(v):
        return "yes" if v else "no"

    lines = [
        "# Hosted safety table",
        "",
        "Generated by `scripts/hosted_safety_table.py`. Do not hand-edit.",
        "",
        f"{len(data)} mutating routes. "
        f"{sum(1 for r in data if r['authoring'])} authoring, "
        f"{sum(1 for r in data if not r['authoring'])} other. "
        f"{sum(len(r['unresolved']) for r in data)} unresolved call targets.",
        "",
        "`hosted-safe` is asked twice because it has two answers. The",
        "filesystem column is the live one and is `no` for every authoring",
        "route by design: the selected backend is this machine, and that is",
        "where the write lands. The postgres column is what a cutover would",
        "make true.",
        "",
        "| route | kind | exposed | owner | cloud writes | local sqlite | "
        "local files | restart | conflict | hosted (fs) | hosted (pg) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in data:
        lines.append(
            f"| `{r['route']}` | {r['kind']} | {mark(r['exposed'])} "
            f"| {r['owner']} | {', '.join(r['cloud']) or '-'} "
            f"| {', '.join(r['sqlite_local']) or '-'} "
            f"| {', '.join(r['fs_local']) or '-'} "
            f"| {mark(r['restart_safe'])} | {r['conflict']} "
            f"| {mark(r['hosted_safe_filesystem'])} "
            f"| {mark(r['hosted_safe_postgres'])} |")

    blocked = [r for r in data
               if r["authoring"] and r["exposed"]
               and not r["hosted_safe_postgres"]]
    local_only = [r for r in data if not r["hosted_safe_postgres"]]
    lines += [
        "",
        "## Authoring routes a cutover would NOT make hosted-safe",
        "",
        ("\n".join(f"- `{r['route']}`: nowhere to put {r['left_behind']}"
                   for r in blocked)
         if blocked else "None."),
        "",
        "## Not hosted-safe even after a cutover, and why that is a",
        "## decision rather than a defect",
        "",
    ]
    for r in local_only:
        reason = r["fs_dep"] or r["left_behind"] or "by product decision"
        lines.append(f"- `{r['route']}` ({r['kind']}): {reason}")
    lww = [r for r in data if r["conflict"] == "last-write-wins"]
    lines += [
        "",
        "## Routes where the newest submission simply wins",
        "",
        "One transaction each, so nothing tears. No version is carried, so",
        "the later of two concurrent submissions is the one kept. That is",
        "the intended semantics for a complete form replacing a complete",
        "collection, and it is written down here rather than discovered.",
        "",
    ]
    for r in lww:
        lines.append(f"- `{r['route']}` -> "
                     f"{', '.join(r['cloud'] + r['sqlite_local']) or '-'}")
    lines += [
        "",
        "## Local files that are renderings, not sources",
        "",
    ]
    for r in data:
        if r["derived_local"]:
            lines.append(f"- `{r['route']}`: {r['derived_local']}")
    return "\n".join(lines) + "\n"


def main() -> int:
    missing = verify_mapping()
    if missing:
        print("FAIL: the local-to-cloud mapping names destinations that do "
              "not exist:", file=sys.stderr)
        for line in missing:
            print(f"  {line}", file=sys.stderr)
        return 1

    data = rows()
    text = render(data)
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(text, encoding="utf-8")
        print(f"wrote {sys.argv[1]}")
    else:
        print(text)

    unguarded = [r["route"] for r in data if r["conflict"] == "UNGUARDED"]
    if unguarded:
        print(f"FAIL: routes writing several things with no version guard: "
              f"{unguarded}", file=sys.stderr)
        return 1

    unresolved = sum(len(r["unresolved"]) for r in data)
    blocked = [r["route"] for r in data
               if r["authoring"] and r["exposed"]
               and not r["hosted_safe_postgres"]]
    if unresolved:
        print(f"FAIL: {unresolved} unresolved call target(s)", file=sys.stderr)
        return 1
    if blocked:
        print(f"FAIL: authoring routes a cutover would not fix: {blocked}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
