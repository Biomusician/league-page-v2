"""The Weekly CTP theme: one editorial point of view per week.

Every week's matchup package gets an optional theme, a short phrase such as
"The Confidence Game", plus optional guidance on what he wants it to do.
The facts and the three-paragraph shape repeat every week; the framing is
what should not. The theme is the common thread, and each matchup gets its
own riff on it, planned with the whole package in view.

Where it lives, and why there:

  editorial/<season>/<league>/week-NN/ctp/theme.md    his theme and guidance
  editorial/<season>/<league>/week-NN/ctp/themes.md   Claude's suggestions
  editorial/<season>/<league>/week-NN/ctp/plan.md     Claude's per-matchup riffs

His theme is a research artifact, written through the EditorialState
research port (`act.state.set_research`): a file here on the filesystem
backend, a `research_artifacts` row on Postgres, and read back from the
same place. Claude's two files are plain local files that Claude Code
writes, so they are read from disk on every backend. No new column, no
migration, and nothing that assembly, snapshots or the public site ever
read, so all three are private by construction. It is deliberately NOT `issues.theme`: that
column is the issue-wide gimmick that already steers the Lowdown and the
section briefs, and it holds Lowdown frames rather than CTP themes.

The directory is gitignored like commissioner_notes.md, because guidance
is free text and may name people the way private notes do.

Nothing here calls a model. Claude Code reads the briefs this module writes
into, proposes themes and riffs into the files above, and he decides.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

SCOPE = "ctp"
THEME_NAME = "theme.md"
SUGGESTIONS_NAME = "themes.md"
PLAN_NAME = "plan.md"

# Previous issues whose themes a new one should not repeat by accident.
# Matches the matchup-angle collision window and the significance decay.
RECENT_WINDOW = 4
THEME_MAX = 80

NO_THEME = "NO WEEKLY CTP THEME SET"

# The theme block in a generated brief. Delimited so a theme change can
# rewrite exactly this block in every brief without recomputing a packet.
BLOCK_START = "<!-- ctp-theme:start -->"
BLOCK_END = "<!-- ctp-theme:end -->"
_BLOCK_RE = re.compile(re.escape(BLOCK_START) + r".*?" + re.escape(BLOCK_END), re.S)

PACKAGE_NAME = "CTP_PACKAGE.md"


# ------------------------------------------------------------ the record

def clean_theme(text: str | None) -> str:
    """One line, trimmed, capped. A theme is a phrase, not a paragraph."""
    line = " ".join((text or "").split())
    return line[:THEME_MAX].strip()


def clean_guidance(text: str | None) -> str:
    """His guidance as he typed it, line breaks kept, CRLF normalized."""
    return (text or "").replace("\r\n", "\n").strip()


def render(theme: str | None, guidance: str | None) -> str:
    """The stored body: `# <theme>`, a blank line, then the guidance.

    Empty when there is no theme, which is how a theme is cleared: the
    research port has no delete, and an empty artifact reads as none.
    Guidance with no theme is kept, so clearing the theme to try another
    does not throw away what he wrote about the week.
    """
    theme, guidance = clean_theme(theme), clean_guidance(guidance)
    if not theme and not guidance:
        return ""
    body = f"# {theme}\n"
    if guidance:
        body += f"\n{guidance}\n"
    return body


def parse(body: str | None) -> dict:
    """{"theme", "guidance"} from a stored body; both "" when unset."""
    text = (body or "").replace("\r\n", "\n").strip()
    if not text:
        return {"theme": "", "guidance": ""}
    first, _, rest = text.partition("\n")
    if first.startswith("#"):
        return {"theme": clean_theme(first.lstrip("#")), "guidance": rest.strip()}
    # Hand-edited without the heading: the first line is still the theme.
    return {"theme": clean_theme(first), "guidance": rest.strip()}


def ctp_dir(league, season: str, issue_key: str, base_dir: Path | None = None) -> Path:
    """The same directory the research port writes on this backend."""
    from leaguepage.issue_builder import issue_dir

    return issue_dir(league, season, issue_key, base_dir) / SCOPE


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError, OSError):
        return None


def _backend() -> str:
    from leaguepage import prose_store

    return prose_store.backend_name().strip().lower()


def _read_postgres(league_slug: str, season: str, issue_key: str,
                   name: str) -> str | None:
    from leaguepage import prose_store, settings

    dsn = settings.get(settings.DATABASE_URL)
    if not dsn:
        raise prose_store.ProseError(
            "research is set to postgres but DATABASE_URL is not configured. "
            "Refusing to fall back to the filesystem: a theme read from one "
            "store and written to another is the split this avoids.")
    import psycopg

    with psycopg.connect(dsn, connect_timeout=20) as conn:
        row = conn.execute(
            "select body from research_artifacts where league_slug=%s and "
            "season=%s and issue_key=%s and scope=%s and name=%s",
            (league_slug, season, issue_key, SCOPE, name)).fetchone()
    return row[0] if row else None


def artifact(league, season: str, issue_key: str, name: str,
             base_dir: Path | None = None) -> str | None:
    """One ctp research artifact, from the store the route wrote it to.

    The route writes through the research port, which is a file on the
    filesystem backend and a `research_artifacts` row on Postgres. Reading
    only the disk would lose every save on Postgres; this reads the same
    place the write went, with no actor, the way site_documents.read does
    for the About page, so packet builds and QA can read it too.
    """
    backend = _backend()
    if backend == "postgres":
        return _read_postgres(league.slug, season, issue_key, name)
    return _read(ctp_dir(league, season, issue_key, base_dir) / name)


def read(league, season: str, issue_key: str, base_dir: Path | None = None) -> dict:
    """This issue's theme and guidance, read where the port wrote them."""
    return parse(artifact(league, season, issue_key, THEME_NAME, base_dir))


def claude_file(league, season: str, issue_key: str, name: str,
                base_dir: Path | None = None) -> str | None:
    """One of Claude Code's own files, themes.md or plan.md, from disk.

    Claude Code writes these as local files in the week's `ctp/` folder, on
    every backend, and nothing copies them into the research port. Reading
    them through `artifact` would look for a Postgres row nobody writes.
    """
    return _read(ctp_dir(league, season, issue_key, base_dir) / name)


def suggestions(league, season: str, issue_key: str,
                base_dir: Path | None = None) -> str:
    """Claude's candidate themes for this week, if it has written any."""
    return (claude_file(league, season, issue_key, SUGGESTIONS_NAME, base_dir)
            or "").strip()


def week_of(issue_key: str) -> int | None:
    """The week number of a `week-NN` key; None for anything else,
    including week 0, a sign and non-ASCII digits."""
    digits = issue_key.removeprefix("week-") if issue_key.startswith("week-") else ""
    if not (digits.isascii() and digits.isdigit()):
        return None
    return int(digits) or None


def recent(league, season: str, issue_key: str, base_dir: Path | None = None,
           n: int = RECENT_WINDOW) -> list[dict]:
    """The themes of the previous `n` weekly issues of THIS league, newest
    first, skipping weeks that had none.

    Per league on purpose: a running gag from one league landing in the
    other reads as a copy-paste error. The draft issue has no matchups and
    so no CTP theme, and its `issues.theme` is a Lowdown frame, so it is
    not a source either.
    """
    week = week_of(issue_key)
    if not week:
        return []
    out = []
    for wk in range(week - 1, max(0, week - 1 - n), -1):
        key = f"week-{wk:02d}"
        rec = read(league, season, key, base_dir)
        if rec["theme"]:
            out.append({"issue_key": key, "week": wk, "theme": rec["theme"]})
    return out


def recent_line(items: list[dict]) -> str:
    if not items:
        return "none recorded"
    return "; ".join(f"W{r['week']}: {r['theme']}" for r in items)


# --------------------------------------------------------- Claude's plan

# Every Markdown heading, at any level and indented up to three spaces, is
# a section boundary, so one matchup's text can never run on into another's
# riff and a trailing "# Package checks" never lands in the last one. Only
# level-2 headings name a matchup.
_PLAN_HEAD_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*)$", re.M)
_PLAN_THEME_RE = re.compile(r"^\s*Theme:\s*(.+?)\s*$", re.M | re.I)
_SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]*")


def _plan_key(heading: str) -> str | None:
    """The slug a `## ` heading names: the first slug-shaped token once
    backticks and trailing punctuation are ignored, so "## `a-vs-b`" and
    "## a-vs-b: Basement Brawl" both key as "a-vs-b"."""
    m = _SLUG_RE.search(heading.replace("`", "").strip().lower())
    return m.group(0) if m else None


def plan_riffs(text: str | None, slugs: set[str] | None = None) -> dict[str, str]:
    """`## <slug>` sections of plan.md, by slug.

    plan.md is Claude's package plan: each matchup's strongest factual
    story and the riff it takes on the week's theme, written before any
    preview is drafted so no two riffs are the same story. With `slugs`,
    a heading that names no matchup of this week ("## Opener check") is
    ignored rather than counted as a plan.
    """
    text = (text or "").replace("\r\n", "\n")
    heads = list(_PLAN_HEAD_RE.finditer(text))
    out = {}
    for i, m in enumerate(heads):
        if len(m.group(1)) != 2:
            continue
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = text[m.end():end].strip()
        key = _plan_key(m.group(2))
        if body and key and (slugs is None or key in slugs):
            out[key] = body
    return out


def plan_theme(text: str | None) -> str:
    """The theme a plan was written for: its required `Theme:` line, before
    the first matchup heading."""
    text = (text or "").replace("\r\n", "\n")
    first = next((m for m in _PLAN_HEAD_RE.finditer(text) if len(m.group(1)) == 2), None)
    m = _PLAN_THEME_RE.search(text[:first.start()] if first else text)
    return clean_theme(m.group(1)) if m else ""


def _same_theme(a: str, b: str) -> bool:
    """Case, spacing, punctuation and backticks aside, the same theme.

    Only punctuation is dropped, so two themes in emoji, accents or another
    script are told apart; with nothing but punctuation, the raw text
    decides."""
    def norm(s: str) -> str:
        s = unicodedata.normalize("NFKC", s or "").casefold().replace("`", " ")
        words = "".join(" " if unicodedata.category(ch).startswith("P") else ch
                        for ch in s).split()
        return " ".join(words) or " ".join(s.split())

    return bool(norm(a)) and norm(a) == norm(b)


def plan_state(league, season: str, issue_key: str, theme: str,
               base_dir: Path | None = None,
               slugs: set[str] | None = None) -> dict:
    """{"riffs", "stale_for"}: the riffs usable under the CURRENT theme.

    A plan records the theme it was written for. Riffs planned for a theme
    he has since replaced would pair the new theme with the old riffs, so
    they are withheld and `stale_for` names the theme they belonged to.
    With no theme there is nothing to riff on, so no riff is used at all.
    """
    text = claude_file(league, season, issue_key, PLAN_NAME, base_dir)
    if not text or not theme:
        return {"riffs": {}, "stale_for": ""}
    written_for = plan_theme(text)
    if not _same_theme(written_for, theme):
        return {"riffs": {}, "stale_for": written_for or "an unrecorded theme"}
    return {"riffs": plan_riffs(text, slugs), "stale_for": ""}


def plan(league, season: str, issue_key: str, base_dir: Path | None = None,
         slugs: set[str] | None = None) -> dict[str, str]:
    """The usable riffs for this week's current theme."""
    theme = read(league, season, issue_key, base_dir)["theme"]
    return plan_state(league, season, issue_key, theme, base_dir, slugs)["riffs"]


# ------------------------------------------------------ the brief blocks

def matchup_block(record: dict, recent_items: list[dict], riff: str | None,
                  stale_for: str = "") -> str:
    """The theme block for one matchup's AUTHORING.md.

    Always present, so a brief never silently lacks it: with no theme it
    says so, and says what to do instead.
    """
    theme, guidance = record.get("theme") or "", record.get("guidance") or ""
    lines = [BLOCK_START, "## Weekly CTP theme (private)", ""]
    if theme:
        lines += [f"WEEKLY CTP THEME: {theme}",
                  f"EDITORIAL INTENT: {guidance or '(none given)'}"]
    else:
        lines += [f"WEEKLY CTP THEME: {NO_THEME}",
                  "Draft this preview from the evidence alone, and put "
                  f"`<!-- {NO_THEME} -->` on the line after the ROUGH DRAFT "
                  "marker. Do not pick a theme yourself: choosing one is his "
                  "call, and candidates only ever go to `../../../ctp/themes.md`."]
        if guidance:
            lines += [f"EDITORIAL INTENT (no theme chosen yet): {guidance}"]
    lines += [f"RECENT THEMES (this league, previous {RECENT_WINDOW} issues; "
              f"do not repeat unless it is a deliberate callback): "
              f"{recent_line(recent_items)}"]
    if not theme:
        lines += ["THIS MATCHUP'S RIFF: none. There is no weekly theme to riff "
                  "on, so tell the strongest factual story."]
    elif riff:
        lines += ["THIS MATCHUP'S RIFF (from the package plan, private):", "", riff]
    elif stale_for:
        lines += [f"THIS MATCHUP'S RIFF: not planned for this theme. The plan on "
                  f"file was written for \"{stale_for}\", so its riffs are set "
                  f"aside. Replan the package for the current theme, per "
                  f"`../../../generated/CTP_PACKAGE.md`, into `../../../ctp/plan.md`."]
    else:
        lines += ["THIS MATCHUP'S RIFF: not planned yet. Plan the whole package "
                  "first, per `../../../generated/CTP_PACKAGE.md`, and record it "
                  "under this matchup's slug in `../../../ctp/plan.md`."]
    lines += ["",
              "This preview is one of the week's set. Read "
              "`../../../generated/CTP_PACKAGE.md` before drafting. Drafting the "
              "week means drafting the unwritten set in one sitting; asked for "
              "this preview alone, follow \"Redrafting one preview\" there.",
              BLOCK_END]
    return "\n".join(lines) + "\n"


def package_block(record: dict, recent_items: list[dict], stale_for: str = "") -> str:
    """The theme block at the top of CTP_PACKAGE.md."""
    theme, guidance = record.get("theme") or "", record.get("guidance") or ""
    lines = [BLOCK_START, "## Weekly CTP theme", ""]
    if theme:
        lines += [f"WEEKLY CTP THEME: {theme}",
                  f"EDITORIAL INTENT: {guidance or '(none given)'}"]
        if stale_for:
            lines += [f"RIFF PLAN: the plan on file was written for \"{stale_for}\". "
                      "Its riffs are set aside; replan for this theme."]
    else:
        lines += [f"WEEKLY CTP THEME: {NO_THEME}",
                  "See \"If no theme is set\" below: suggest, never choose."]
        if guidance:
            lines += [f"EDITORIAL INTENT (no theme chosen yet): {guidance}"]
    lines += [f"RECENT THEMES (this league, previous {RECENT_WINDOW} issues): "
              f"{recent_line(recent_items)}", BLOCK_END]
    return "\n".join(lines) + "\n"


def replace_block(text: str, block: str) -> str:
    """Swap the delimited block in `text`; append it if there is none."""
    if _BLOCK_RE.search(text):
        return _BLOCK_RE.sub(lambda _m: block.rstrip("\n"), text, count=1)
    return text.rstrip("\n") + "\n\n" + block


# ------------------------------------------------------- the package brief

PACKAGE_METHOD = f"""## How to draft this week: one package, one sitting

The matchup previews are one weekly column, not five or six separate
requests. The test is whether they read as one coherent column written in
one sitting.

1. Read every matchup's packet below: `AUTHORING.md`, `research.md` and
   `data.json` in each `matchups/<slug>/generated/`. A matchup marked
   "written" already has his preview in `../matchups/<slug>/draft.md`
   (check for that file yourself too, since he may have written one since
   this brief was built). Read it; never propose over it.
2. Read the theme above, and the Lowdown if it is written
   (`../lowdown/lowdown.md`) and its frames (`../lowdown/themes.md`).
3. Name the strongest factual story in each matchup. Evidence chooses
   the story.
4. With a theme set, give each matchup its own riff on it: one central
   thematic idea per matchup, a different one each time (vindication,
   false confidence, panic dressed as activity, quiet confidence from a
   deep bench, and so on), respecting any riff his written previews
   already take. Write the plan to `../ctp/plan.md` in exactly this form:

       Theme: <the weekly theme, exactly as above>

       ## <slug>
       Story: <the strongest factual story>
       Riff: <this matchup's riff on the theme>

   One `## ` heading per matchup, the slug exactly as listed below and
   nothing else on the line. The riffs are private writing guidance and
   never appear in a preview as labels. With no theme set, skip this step
   and write no plan.
5. Check that no two riffs, including his, tell the same story.
6. Draft every UNWRITTEN preview, each to its own proposal file as its
   `AUTHORING.md` says.
7. Read the whole set consecutively, his written previews included.
8. Remove anything repeated across the set: jokes, metaphors, openings,
   transitions, conclusions, and facts another preview already handled.
   His text is his; change only yours.

## Redrafting one preview

Asked for one preview (a revision request, or a single unwritten
matchup): read this file for the theme, read the other previews (their
`draft.md`, or a waiting proposal in `../proposals/`) so this one does
not repeat them, keep this matchup's planned riff, and write only this
preview's proposal. Change no other file.

## The theme unifies; it never repeats

Same album, different songs. Across the week, do not repeat:

- the same joke, metaphor or catchphrase
- the theme's own name (name it in one preview at most, or none)
- the same opening construction or closing construction
- the same vocabulary for the theme's idea

Paragraph 1 is exactly one sentence and it is the best place to establish
this matchup's riff. Guard it hardest against formula. Across one week,
avoid repeating shapes such as "This is a matchup between...", "Week 1
showed...", "The question here is...", "If X proved anything...", "For X,
this week is about...", "There are two kinds of...". Vary the sentence
length, the syntax, where the joke sits, whether a team, a result or a
player enters first, how dry it is, and whether the thesis is blunt,
observational or understated. Before presenting the set, list the openers
together and rewrite any two that share a shape.

Jokes are distributed, not industrialized. One good joke or observation
beats three obvious theme references, and a preview may have none. Vary
the mechanism: understatement, callback, contrast, self-own, the
absurdly literal, a team-name or callsign opportunity, dry consequence,
reversal. No metaphor chains.

## The theme never overrides the facts

The facts choose the story; the theme shapes how it is told. Where a
matchup does not support the theme, give it a light touch and tell the
stronger factual story. Never invent a motive, manufacture panic, call
activity desperation without evidence, joke over serious injury news,
or pass over the most important roster story because another metaphor
fits better. The three-paragraph contract, the header and the voice
delta all still apply; the theme never adds a paragraph, a heading or a
closing line.

## The rest of the issue

The theme belongs to the matchup package. The Lowdown may share it or not;
if the Lowdown already spends the obvious joke or metaphor, take a related
but different angle here. Tracks, Fades and Force Flow keep their own jobs
and may echo the theme lightly where it is natural. The issue should feel
cohesive, not like one extended metaphor.

## If no theme is set

Choosing the theme is his. There are two different requests:

- **Asked for theme suggestions:** write `../ctp/themes.md` and stop.
  Draft nothing.
- **Asked to draft with no theme set:** draft the unwritten previews from
  the evidence, skipping step 4, with `<!-- {NO_THEME} -->` on the line
  after the ROUGH DRAFT marker in every proposal, so he can see the week
  went out without one.

`themes.md` holds three to five SHORT candidates drawn from the evidence
below, each as:

    ## THEME NAME
    One sentence on why this week earns it.
    - how one real matchup below could riff on it
    - how another could
    - (optionally) a third

Skip anything close to the recent themes above unless the callback is
deliberate and worth it.
"""


def package_md(league, season: str, week: int, record: dict,
               recent_items: list[dict], matchups: list[dict],
               leaders: list[str], stale_for: str = "") -> str:
    """The week's package brief. Private: it lands in gitignored
    `week-NN/generated/`, and only Claude Code reads it.

    `matchups` rows: {slug, heading, prominence, tags, angle, written}.
    `leaders`: plain evidence lines from the last completed week.
    """
    lines = [f"# CTP PACKAGE: {league.display_name} {season} week {week}", "",
             "PRIVATE. The week's Common Tactical Picture brief, for Claude Code.",
             "Nothing here publishes. Facts come from each matchup's packet; this",
             "file is the editorial point of view that ties them together.", "",
             package_block(record, recent_items, stale_for).rstrip("\n"), "",
             PACKAGE_METHOD.rstrip("\n"), "",
             "## This week's matchups", ""]
    for m in matchups:
        tags = ", ".join(m.get("tags") or []) or "none"
        lines += [f"- `{m['slug']}`: {m['heading']}",
                  f"  prominence {m['prominence']}; tags: {tags}; "
                  f"selected angle: {m.get('angle') or 'none yet'}",
                  f"  packet: `../matchups/{m['slug']}/generated/`"]
        if m.get("written"):
            lines += [f"  written: his preview is `../matchups/{m['slug']}/draft.md`. "
                      "Read it for the repetition check; never propose over it."]
    lines += ["", f"## League evidence from week {week - 1}" if week > 1
              else "## League evidence", ""]
    lines += [f"- {x}" for x in leaders] or ["- (no completed week yet)"]
    return "\n".join(lines) + "\n"


def refresh_briefs(league, season: str, week: int,
                   base_dir: Path | None = None,
                   record: dict | None = None) -> int:
    """Rewrite the theme block in every existing brief for this week.

    What a theme save calls, so the next brief Claude reads carries the
    theme he just set without a packet rebuild. Only the delimited block
    changes: data, research and angles are untouched, and so is every
    file outside `generated/`. Commissioner prose is never opened.

    Returns how many briefs were updated. A week whose packets were never
    built has nothing to update; the next Build writes the block fresh.
    """
    from leaguepage.issue_builder import issue_dir

    issue_key = f"week-{week:02d}"
    root = issue_dir(league, season, issue_key, base_dir)
    rec = record if record is not None else read(league, season, issue_key, base_dir)
    items = recent(league, season, issue_key, base_dir)
    mroot = root / "matchups"
    briefs = sorted(mroot.glob("*/generated/AUTHORING.md")) if mroot.is_dir() else []
    slugs = {b.parent.parent.name for b in briefs}
    planned = plan_state(league, season, issue_key, rec.get("theme") or "",
                         base_dir, slugs or None)
    n = 0
    pkg = root / "generated" / PACKAGE_NAME
    text = _read(pkg)
    if text is not None:
        pkg.write_text(replace_block(text, package_block(rec, items, planned["stale_for"])),
                       encoding="utf-8")
        n += 1
    for brief in briefs:
        slug = brief.parent.parent.name
        text = _read(brief)
        if text is None:
            continue
        brief.write_text(replace_block(text, matchup_block(
            rec, items, planned["riffs"].get(slug), planned["stale_for"])),
            encoding="utf-8")
        n += 1
    return n
