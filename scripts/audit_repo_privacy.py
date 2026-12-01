"""Audit git-TRACKED files for private material before pushing main.

This is the source-repo counterpart of the public-site audit in
site_build.audit_output (which checks dist/). Run it before any push of
main to GitHub:

    .venv/Scripts/python.exe scripts/audit_repo_privacy.py             # HEAD
    .venv/Scripts/python.exe scripts/audit_repo_privacy.py --unpushed  # commits a push would send
    .venv/Scripts/python.exe scripts/audit_repo_privacy.py --history   # all commits

`--unpushed` is the pre-push check: every commit between the branch's
upstream and HEAD, which is exactly what `git push` is about to publish.
Each distinct file version is scanned once however many commits carry it,
so even `--history` takes minutes rather than most of an hour.

Checks every tracked file for:
  - private Sleeper handles (loaded from local editorial/managers.json,
    which is itself gitignored and never printed by this script);
  - credential patterns (GitHub/JWT/AWS tokens, private keys);
  - forbidden tracked paths (databases, .env, logs, bundles, managers.json).

The verbatim historical archive (archive/) is exempt from the handle check:
those newsletters really were written with handles and are deliberately
public. Exit code is non-zero on any finding; nothing sensitive is echoed.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from leaguepage.privacy import (MIN_HANDLE_LEN, PRIVATE_PATTERNS,  # noqa: E402
                                handle_re, published_matcher)

# Both audits now read one list (leaguepage/privacy.py). They used to keep
# separate ones that disagreed: a Supabase URL or a postgres:// URL was
# blocked from dist/ but committable to main, and an AWS key was the other
# way round. A shape that is private is private in both places.
#
# The email pattern is the one deliberate exception. Tracked source legitimately
# carries addresses (docs, .env.example placeholders, this file's own docstring),
# and the site audit's job of keeping them off public pages is not this one's.
TOKEN_PATTERNS = [(pat, label) for pat, label in PRIVATE_PATTERNS
                  if label not in ("email address", "internal field name",
                                   "absolute path", "private repo path",
                                   "authoring artifact")]
# `.env` and friends are forbidden; `.env.example` carries NAMES ONLY and is
# meant to be committed, so it is explicitly exempt.
# Everything here is gitignored, so only a `git add -f` or an
# already-tracked file reaches this check -- which is exactly the case the
# audit exists to catch.
FORBIDDEN_PATHS = re.compile(
    r"(\.sqlite3$|\.db$|^\.env(?!\.example$)|/\.env(?!\.example$)|\.log$|^logs/"
    r"|^data/|^backups/|^dist/|^dist-preview/"
    r"|commissioner_notes\.md$|/PREP\.md$|/generated/|/dossiers/|^editorial/.*/ctp/"
    r"|\.pem$|\.key$|(^|/)id_rsa|\.mbox$"
    r"|\.bundle$|editorial/managers\.json$|auth\.json$|yahoo_token)")
HANDLE_EXEMPT = ("archive/",)
# .env.example exists to document the SHAPE of each setting with <placeholder>
# values and no secrets, so a connection-string template in it is the file
# doing its job. Nothing else is exempt from the credential patterns.
# Two test files are exempt for the same reason and under the same
# condition: they exist to prove that `leaguepage/project_check.py` parses
# Supabase URLs and Postgres DSNs correctly, which cannot be tested without
# something shaped like one. Every value in them is invented -- fake refs,
# a fake password -- and `tests/test_repo_privacy_exemptions.py` asserts
# that against the LIVE configuration, so the exemption cannot quietly
# become a place where a real credential hides.
TOKEN_EXEMPT = (".env.example",
                "tests/test_project_consistency.py",
                "tests/test_auth_chain_end_to_end.py")

# Exact historical file versions (git blob ids) whose credential-shaped
# strings are invented, checked one by one on 2026-12-01. They are already
# on GitHub, and their files' current versions assemble the same fakes so
# they never match. Without this list --history could never pass. A blob id
# is those exact bytes: any later edit gets a new id and is scanned like
# everything else, so nothing new can hide here. Only the credential
# patterns are skipped; the handle scan still runs. Every entry is checked
# against the live configuration by tests/test_repo_privacy_exemptions.py.
KNOWN_INVENTED_BLOBS = {
    "7f2ad0b49d02229bd8aad4b603dde2974f060bd2":
        "docs/HANDOFF.md: names the bare postgres URL scheme",
    "0a61c2488694f1f2f7c9c0e9f2954d0fbd75b2d3":
        "tests/test_build_audit.py: fake tokens the site audit must catch",
    "d2d708bcce7031faa5e8bbc5037daf873bd3f6c1":
        "tests/test_build_audit.py: fake tokens the site audit must catch",
    "87f5e3ca4334c782f2d2a3c161cc637b28bb8c41":
        "tests/test_prose_repository.py: bare schemes in a list of leak markers",
    "6a404e1847ae0d8d5ad48c069993e5f19bd35620":
        "tests/test_supabase_auth.py: a 'proj' project URL and a u:pw@host DSN",
}


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True,
                          text=True, encoding="utf-8", errors="replace",
                          check=True).stdout


def _handles() -> list[str]:
    mpath = REPO / "editorial" / "managers.json"
    if not mpath.exists():
        raise SystemExit("editorial/managers.json not found; cannot audit "
                         "for handles. Do not push without it.")
    data = json.loads(mpath.read_text(encoding="utf-8"))
    # Keys only was half the file. Aliases and display names are where real
    # first names live, so a real first name committed to main was invisible
    # to this audit while the site audit would have caught it.
    from leaguepage.site_build import _is_author

    names: set[str] = set()
    for key, m in data.items():
        names.add(key)
        if not isinstance(m, dict):
            continue
        # The Commissioner's own aliases are his byline, the same rule the
        # site audit applies (decision 2026-09-05): a nickname he signs his
        # own prose with is not somebody else's name reaching the public.
        # His Sleeper handle and display name stay on the list.
        fields = (("display_name",) if _is_author(m)
                  else ("display_name", "aliases", "unverified_aliases"))
        for field in fields:
            v = m.get(field)
            if isinstance(v, str):
                names.add(v)
            elif isinstance(v, list):
                names.update(x for x in v if isinstance(x, str))
    # The commissioner's own public account name is not private. It lives in
    # the file rather than in this script so the exemption cannot drift.
    public = {str(x).lower() for x in (data.get("_public_handles") or [])}
    public.add("biomusician")
    # A nickname a manager put in his own team name is his to publish, and
    # the site audit has always subtracted those. Without the same
    # subtraction, reading aliases here would flag every test fixture that
    # names a real team. The published names come from the local DB, which
    # this script already depends on being present alongside managers.json.
    is_published = published_matcher(_public_names())
    return sorted(h for h in names
                  if h and len(h) >= MIN_HANDLE_LEN
                  and h.lower() not in public and not is_published(h))


def _public_names() -> list[str]:
    """Current public team names, or nothing if the DB is not here.

    Falling back to an empty list is the fail-LOUD direction: the audit then
    flags published nicknames and the operator has to look, rather than
    quietly scanning less than it reports.
    """
    try:
        from leaguepage.config import LEAGUES
        from leaguepage.storage import Storage
        from leaguepage.team_names import resolve_public_names
    except ImportError:
        return []
    out: list[str] = []
    try:
        with Storage() as storage:
            for league in LEAGUES:
                for v in resolve_public_names(storage, league).values():
                    if v.get("name"):
                        out.append(v["name"])
    except Exception as exc:                       # noqa: BLE001
        print(f"  note: public team names unavailable ({type(exc).__name__}); "
              "handle scan will not subtract published nicknames")
    return out


def _scan(path: str, sha: str, text: str,
          handle_pats: list[tuple[str, re.Pattern]]) -> list[str]:
    """What one file version holds, as finding text without the commit."""
    found = []
    if not path.startswith(HANDLE_EXEMPT):
        for h, pat in handle_pats:
            if pat.search(text):
                found.append(f"private handle ({h[:3]}***) in {path}")
    if path not in TOKEN_EXEMPT and sha not in KNOWN_INVENTED_BLOBS:
        for pat, label in TOKEN_PATTERNS:
            if pat.search(text):
                found.append(f"{label} pattern in {path}")
    return found


def audit(revs: list[str]) -> list[str]:
    handle_pats = [(h, handle_re(h)) for h in _handles()]
    violations: list[str] = []
    # A file version is the same bytes in every commit that carries it, so
    # it is read and scanned once. Reading every file of every commit made
    # --history take over forty minutes for 258 commits.
    scanned: dict[tuple[str, str], list[str]] = {}
    for rev in revs:
        for line in _git("ls-tree", "-r", rev).splitlines():
            meta, path = line.split("\t", 1)
            _mode, kind, sha = meta.split()
            if FORBIDDEN_PATHS.search(path):
                violations.append(f"{rev[:10]}: forbidden path tracked: {path}")
            if kind != "blob" or path.endswith((".jpg", ".png", ".gif", ".ico")):
                continue
            if (sha, path) not in scanned:
                scanned[(sha, path)] = _scan(path, sha, _git("cat-file", "blob", sha),
                                             handle_pats)
            violations.extend(f"{rev[:10]}: {f}" for f in scanned[(sha, path)])
    return violations


def _unpushed_revs() -> list[str]:
    """Commits between the branch's upstream and HEAD: what a push sends."""
    try:
        upstream = _git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}").strip()
    except subprocess.CalledProcessError:
        raise SystemExit("this branch has no upstream, so 'unpushed' means nothing; "
                         "run with --history instead") from None
    return _git("rev-list", f"{upstream}..HEAD").split()


def main() -> int:
    if "--history" in sys.argv:
        # The site branch carries rendered PUBLIC output and is audited by
        # site_build.audit_output at build time with the right exemptions
        # (verbatim archive, public team names that happen to match a
        # handle). This audit covers the SOURCE history only.
        revs = _git("rev-list", "--exclude=refs/heads/site",
                    "--exclude=refs/remotes/*/site", "--all").split()
        scope = "all reachable history"
    elif "--unpushed" in sys.argv:
        revs = _unpushed_revs()
        scope = "unpushed commits"
        if not revs:
            print("repo privacy audit: nothing unpushed, nothing to check.")
            return 0
    else:
        revs = ["HEAD"]
        scope = "HEAD"
    violations = audit(revs)
    if violations:
        print(f"REPO PRIVACY AUDIT FAILED - {len(violations)} finding(s):")
        seen = set()
        for v in violations:
            if v not in seen:
                seen.add(v)
                print(f"  {v}")
        print("Do not push until these are resolved.")
        return 1
    print(f"repo privacy audit clean ({scope}, {len(revs)} commit(s)).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
