"""One-time migration: unwrap machine-wrapped editorial prose.

Line breaks in a section file used to mean nothing — Markdown folded a
single newline into a space — so prose written to disk by Claude Code was
hard-wrapped at about 78 columns for readability in a diff. Now a line
break means a line break (see leaguepage/prose.py), and those wraps would
render as ragged lines on the published page.

So the wraps come out, once, and stay out: editorial prose is stored one
line per paragraph and soft-wrapped in the editor.

A break is the wrapper's when the sentence runs straight through it: a
long line that did not finish a sentence, followed by one that carries on.
A break the author typed lands where a thought ends. And because a
paragraph is either wrapped or not, one certain wrap inside it settles the
rest — which is what catches the breaks where a sentence happened to end
exactly at the margin.

Headings, list items, bullets, table rows, quotes, HTML and code are never
touched, and neither is any paragraph with a short line in it, because a
short line is somewhere he stopped on purpose.

Run:  .venv/Scripts/python.exe scripts/reflow_prose.py [--only FRAGMENT] [--apply]
Without --apply it reports what it would change. Either way it refuses any
file whose rendered page would move, comparing under the pre-migration
renderer.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import markdown  # noqa: E402

from leaguepage import prose  # noqa: E402

EDITORIAL = REPO / "editorial"

# What publishes. `generated/`, dossiers, AUTHORING/PREP/README briefs and
# commissioner notes are working material and are not touched.
PUBLISHES = ("sections", "lowdown", "matchups", "proposals")
SKIP_NAMES = ("AUTHORING", "PREP", "README", "REVIEW_PACKET", "REVISION_REQUESTS",
              "AUTHORING_INDEX")
SKIP_DIRS = ("generated", "dossiers", "test-archive", "features")

# The unwrap rule itself now lives beside the renderer that makes it
# necessary, so the Desk's read/accept path and this migration cannot
# drift apart. This script keeps only the file selection and the
# render-safety check.
reflow = prose.canonicalize


def candidates(only: str = "") -> list[Path]:
    """Files this tool may rewrite, optionally narrowed to a path fragment.

    The filter exists because published issues are immutable. A repair
    aimed at an unpublished issue must not reach one that has already
    gone out, and "aim it at week-02" is a safer instruction to give this
    tool than "remember not to pass --apply while week-01 is in the list".
    """
    found = []
    for f in EDITORIAL.rglob("*.md"):
        rel = f.relative_to(EDITORIAL)
        if only and only not in rel.as_posix():
            continue
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if f.stem.split("-")[0] in SKIP_NAMES or f.stem in SKIP_NAMES:
            continue
        if not any(part in PUBLISHES for part in rel.parts):
            continue
        found.append(f)
    return sorted(found)


def _old_render(text: str) -> str:
    """The renderer as it was before nl2br. If what this paints moves, the
    migration changed something that was already published correctly.

    Compared with whitespace runs collapsed, because that is what a browser
    does to the newlines Markdown leaves inside a <p>: joining two wrapped
    lines changes those bytes and changes nothing on the page. A file
    carrying a <pre> block is refused outright rather than compared this
    way, since whitespace is content in there."""
    html = markdown.markdown(text, extensions=["tables", "smarty"])
    if "<pre" in html:
        return "REFUSE:" + html
    return re.sub(r"\s+", " ", html).strip()



def refuse_unless_filesystem_is_authoritative() -> None:
    """This tool edits `editorial/**/*.md` directly.

    That is correct while the filesystem is the authoritative prose store
    and actively harmful the moment it is not: the Desk would be reading
    Postgres while this rewrote files nobody looks at any more, which is
    the split brain the cutover design exists to prevent. So it refuses
    rather than writing somewhere that is no longer the truth.
    """
    from leaguepage import prose_store

    backend = prose_store.backend_name()
    if backend != prose_store.FILESYSTEM:
        raise SystemExit(
            f"refusing to run: prose is stored in {backend!r}, not on the "
            f"filesystem. This tool edits Markdown files directly, so running "
            f"it now would change something nothing reads. Use the Desk, or "
            f"export first (scripts/prose_tool.py export --to DIR).")


def main() -> int:
    refuse_unless_filesystem_is_authoritative()
    apply = "--apply" in sys.argv
    only = ""
    for i, a in enumerate(sys.argv):
        if a == "--only" and i + 1 < len(sys.argv):
            only = sys.argv[i + 1]
    changed, unsafe = [], []
    for f in candidates(only):
        before = f.read_text(encoding="utf-8")
        after = reflow(before)
        if after == before:
            continue
        if _old_render(before) != _old_render(after):
            unsafe.append(f)
            continue
        changed.append((f, before, after))
        if apply:
            f.write_text(after, encoding="utf-8")

    for f, before, after in changed:
        print(f"{'reflowed' if apply else 'would reflow'}: "
              f"{f.relative_to(REPO).as_posix()} "
              f"({len(before.splitlines())} -> {len(after.splitlines())} lines)")
    print(f"\n{len(changed)} file(s); rendered HTML identical under the "
          f"pre-migration renderer.")
    if unsafe:
        print(f"\nREFUSED {len(unsafe)} file(s) — reflowing them would change "
              f"the rendered page:")
        for f in unsafe:
            print(f"  {f.relative_to(REPO).as_posix()}")
        return 1
    if not apply:
        print("Dry run. Re-run with --apply to write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
