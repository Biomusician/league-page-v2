"""How this product turns commissioner prose into HTML, and what a stored
line break is allowed to mean before it gets there.

One renderer, because the rule it encodes has to be the same in the Desk
editor's preview, the full-issue preview, publication QA and the built
site. If the preview and the page disagree about what a line break means,
the preview is worthless.

The rule: a line break he typed is a line break he gets. Standard Markdown
folds a single newline into a space, which is right for prose you compose
in a text file and wrong for prose you compose in a box on a screen. He
writes stanzas, one-line verdicts and lists of names that are not
`<ul>` lists, and every one of those arrived on the page as a wall.

`nl2br` is how that is done, and it is the whole of it: no manual `<br>`
in the source, no `<pre>`, nothing for him to remember.

The cost is that a hard-wrapped paragraph now renders ragged, and reads
ragged in the editor box. Prose he types is never wrapped, because he does
not type a newline at column 78. Prose Claude Code writes to a file is
wrapped, because a diff is easier to read that way. So the wraps have to
come out at the boundary, and `canonicalize` below is where: it is applied
to a Claude proposal as it is read and again as it is accepted, so no
machine-wrapped paragraph can reach the editor or the page.

It is deliberately NOT applied to prose the Commissioner has written. In
his text a line break is content, and the whole point of `nl2br` is that
it survives.
"""
from __future__ import annotations

import re

import markdown

# `tables` for the standings-style blocks, `smarty` for real quotes and
# dashes, `nl2br` for the line breaks he typed.
EXTENSIONS = ["tables", "smarty", "nl2br"]

# The marker Claude Code leaves on prose he has not read, and the markers
# that keep text off the page altogether. Publication, the issue builder
# and the packet writer each carried a copy; this is the one.
ROUGH_DRAFT_MARKER = "ROUGH DRAFT - COMMISSIONER EDIT REQUIRED"
BLOCKED_MARKERS = (ROUGH_DRAFT_MARKER, "TEST DRAFT", "provisional label")

# HTML comments carry commissioner-only metadata (usage trackers, naming
# notes); they never reach a page.
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)


def strip_editorial_comments(text: str) -> str:
    return HTML_COMMENT_RE.sub("", text)


def render(text: str) -> str:
    """Commissioner prose to HTML. The one renderer; use it everywhere."""
    return markdown.markdown(text or "", extensions=EXTENSIONS)


# -- canonicalization -------------------------------------------------
#
# Moved here from scripts/reflow_prose.py, which ran it once as a
# migration. A migration cannot keep the invariant true, because Claude
# Code writes a new wrapped file every week; the rule belongs next to the
# renderer whose behaviour makes it necessary.

# A line that ends here ended a sentence, so the break after it is one
# the author meant. Anything else and the sentence is still running, which
# is the only unambiguous signature of a wrap.
_TERMINAL = ('.', '!', '?', ':', ';', '"', '”', '’', ')', '*', '_')

# The last alternative is a label row: a bold span standing alone, or
# followed only by `·` metadata, such as `**3. Gary** · was 9 · 1-0 ·
# 141.16`. It ends in a number rather than a full stop, so without this it
# read as a wrapped line and the capsule under it was joined onto it; that
# shipped in the Disco week 2 ranking. A bold lead followed by prose on the
# same line ("**Top Score: ...** The best score") is ordinary prose and is
# unaffected.
_STRUCTURAL = re.compile(
    r"^\s*(#|[-*+]\s|\d+[.)]\s|>|\||```|~~~|<|\[\^|•|→|·"
    r"|\*\*[^*\n]+\*\*\s*(?:·|$))")
# A list item or bullet owns the wrapped lines underneath it, so it opens a
# block. A heading, table row or HTML line owns nothing; it only closes the
# block above it.
_OPENS_BLOCK = re.compile(r"^\s*([-*+]\s|\d+[.)]\s|>|•|→|·)")


def _is_prose_line(line: str) -> bool:
    return bool(line.strip()) and not _STRUCTURAL.match(line)


# Long enough to have reached a wrap point. Used only to settle the breaks
# where a sentence happened to end exactly at the margin, which the
# runs-on test alone cannot tell from a break somebody typed.
WRAP_FLOOR = 58


def _runs_on(line: str) -> bool:
    """Is the break after this line the wrapper's rather than the author's?

    Two signatures, and either is enough.

    The sentence is still open, which no amount of hand-editing changes:
    that is the reliable one, and it is why this reads no wrap width as its
    primary test. The paragraphs it has to repair were wrapped near 78 and
    then edited by hand in the box, leaving lines of 12 and 143 inside one
    paragraph that no width rule would catch.

    Or the sentence ended, but the line ran all the way to the margin
    first. A break somebody typed lands where a thought ends, and a thought
    does not reliably end at column 78. A one-line verdict he meant is
    short, so it stays.
    """
    stripped = line.rstrip()
    if not stripped.endswith(_TERMINAL):
        return True
    return len(stripped) >= WRAP_FLOOR


def _reflow_block(block: list[str]) -> list[str]:
    """Join the lines of one blank-line-delimited block, pairwise.

    Joining is decided per break rather than for the block as a whole, so
    a paragraph that was wrapped and then partly repaired by hand still
    comes out whole, and a deliberate one-line verdict sitting under a
    wrapped paragraph still survives.
    """
    if len(block) < 2 or not all(_is_prose_line(l) for l in block[1:]):
        return block
    if any(l != l.rstrip() for l in block):
        return block          # trailing spaces are a Markdown hard break
    out = [block[0]]
    for nxt in block[1:]:
        if _runs_on(out[-1]):
            out[-1] = out[-1].rstrip() + " " + nxt.strip()
        else:
            out.append(nxt)
    return out


def canonicalize(text: str) -> str:
    """Unwrap machine-wrapped paragraphs; leave authored breaks alone.

    What it guarantees, which is what the editor box needs:

    - a single break inside a wrapped paragraph becomes one space
    - a blank line still separates paragraphs
    - a break after a finished sentence is one somebody meant, and it
      survives however short the line is
    - headings, list items, bullets, table rows, quotes, HTML and fenced
      code are never joined
    - CRLF and LF both work, and the result is LF
    - no double space is introduced, and no two words are run together

    Idempotent: canonicalizing canonical text returns it unchanged, which
    is what lets it sit on a read path.
    """
    if not text:
        return text or ""
    # Universal newlines first. Without this a CRLF file has a trailing
    # "\r" on every line, every line looks like a Markdown hard break, and
    # nothing reflows at all.
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    out: list[str] = []
    block: list[str] = []
    fenced = False

    def flush() -> None:
        out.extend(_reflow_block(block))
        block.clear()

    for line in text.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            flush()
            fenced = not fenced
            out.append(line)
            continue
        if fenced or not line.strip():
            flush()
            out.append(line)
            continue
        if not _is_prose_line(line):
            flush()
            if _OPENS_BLOCK.match(line):
                block.append(line)      # its continuation lines belong to it
            else:
                out.append(line)
            continue
        block.append(line)
    flush()
    return "\n".join(out)
