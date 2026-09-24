"""One immutable name for a matchup, and the published prose that belongs to it.

A matchup has been identified three different ways in this product and two
of them move. The packet slug (`vhs-cowboys-vs-roster-10`) is built from
display names before public names resolve, so it changes the moment a team
is named: The Surfeit's week 1 holds seven `matchup_state` rows for five
games, because `roster-6-vs-swifty-mahomey` and `wild-seekats-vs-roster-10`
were stranded when rosters 6 and 10 got names. The public anchor is built
from the resolved names, so it changes when the Commissioner renames a
team. Both are display strings doing the work of a key.

The two roster ids do not move. A game is the two teams that played it in a
given week, and that is what everything here keys on. Display names stay
where they belong, on the page.

This module also answers the question the public board needs to ask after
an issue ships: *what did he actually write about this game?* The answer
lives in the published snapshot, which is immutable and is the only record
of what was approved -- not in `matchup_state`, which the publish pipeline
never advances (Disco's week-2 rows still read `packet_ready`, stamped nine
seconds before the issue published) and which loses rows to slug churn.
"""
from __future__ import annotations

import re
import unicodedata

CTP_MODULE = "ctp"

# The Common Tactical Picture is one markdown section with a heading per
# game. Every heading across the four published issues is `###`, but the
# level is not the load-bearing part -- the split is on any heading.
_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*$", re.M)

# " vs " and " vs. " both appear, the second only in The Surfeit's week 2.
_VS_RE = re.compile(r"\s+(?:vs\.?|v\.)\s+", re.I)

# A heading side may carry the team's record, in either of the two shapes
# the issues use: "Name (Callsign; 1-0)" and "Name (0-1)".
_RECORD_RE = re.compile(r"[;,]?\s*\d+-\d+(?:-\d+)?\s*", re.I)


def matchup_key(week: int, roster_ids) -> str:
    """`week:lo:hi` -- the one identifier for a game that never churns.

    League and season are not in the key because every store that uses it
    is already scoped to one league-season: the published snapshot is a
    file at `<league>/<season>/`, and the state table has both as columns.
    Putting them in the string again would only invite them to disagree
    with the container.
    """
    a, b = sorted(int(r) for r in roster_ids)
    return f"{int(week)}:{a}:{b}"


def key_of_matchup(week: int, matchup: dict) -> str | None:
    """The key for an `analyze_week` matchup, or None if it is not a pair."""
    rids = [t.get("roster_id") for t in (matchup.get("teams") or [])]
    rids = [r for r in rids if r is not None]
    if len(rids) != 2:
        return None
    return matchup_key(week, rids)


# --------------------------------------------------------------- name match

def _fold(s: str) -> str:
    """Compare names the way a reader would: case, accents and punctuation
    are not identity. The corpus needs every one of those -- curly
    apostrophes in "Goff'n", an accent in "L'entente", an emoji in
    "SHACtin' a Fool".
    """
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def _candidates(side: str) -> list[str]:
    """The strings a heading side might be matching, widest first.

    A published heading is prose he typed, so it carries whatever he felt
    like adding that week: the callsign, the record, both, or neither.
    """
    side = side.strip().strip("*_ ")
    out = [side]
    # drop a trailing record, with or without the parenthetical around it
    no_rec = re.sub(r"\(\s*" + _RECORD_RE.pattern + r"\)\s*$", "", side).strip()
    inner = re.sub(r"(\([^)]*?)" + _RECORD_RE.pattern + r"\)", r"\1)", side)
    inner = inner.replace("( ", "(").replace(" )", ")").replace("(;", "(")
    inner = re.sub(r"\(\s*\)", "", inner).strip()
    out += [no_rec, inner]
    # and the bare name before any parenthetical at all
    out.append(re.sub(r"\s*\([^)]*\)\s*$", "", side).strip())
    seen, uniq = set(), []
    for c in out:
        if c and c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


def resolve_side(side: str, names: dict[int, str], *, extend: bool = True) -> int | None:
    """Which roster a heading side names, or None when it is not certain.

    Ambiguity is None, never a guess. Two teams whose names fold to the
    same string is a real possibility in a league that lets a manager pick
    the name, and picking one of them would attach his writing about one
    game to another.

    `extend` allows the last resort below, a side that STARTS with exactly
    one team's name; a heading he extended rather than annotated. Off for
    an award winner, where "Josh Allen" must not resolve to a team named
    Josh.
    """
    full = {rid: _fold(nm) for rid, nm in names.items()}
    # The stored name usually carries the callsign ("Statistical Anomalies
    # (McLovin)") and a heading sometimes does not, so both sides get the
    # parenthetical stripped before the widest comparison.
    bare = {rid: _fold(re.sub(r"\s*\([^)]*\)\s*$", "", nm or ""))
            for rid, nm in names.items()}
    for folded in (full, bare):
        for cand in _candidates(side):
            f = _fold(cand)
            if not f:
                continue
            hits = [rid for rid, fn in folded.items() if fn == f]
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                return None
    # last resort: the heading side starts with exactly one team's name.
    # "Swanson (0-1)" against "Swanson" is already handled above; this
    # catches a name he extended rather than annotated.
    if not extend:
        return None
    f_side = _fold(side)
    hits = [rid for rid, fn in folded.items() if fn and f_side.startswith(fn)]
    if len(hits) == 1:
        return hits[0]
    return None


# ------------------------------------------------------- published previews

def split_ctp(content_md: str) -> list[tuple[str, str]]:
    """[(heading, body)] for one published Common Tactical Picture section.

    Prose before the first heading is the section's own opening and belongs
    to no game, so it is dropped rather than attached to the first one.
    """
    if not content_md:
        return []
    out: list[tuple[str, str]] = []
    marks = list(_HEADING_RE.finditer(content_md))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(content_md)
        body = content_md[m.end():end].strip()
        if body:
            out.append((m.group(2).strip(), body))
    return out


def frozen_at(snapshot: dict) -> str | None:
    """When the snapshot's text was fixed: a revision regenerates its
    headings, so its own time is the right bound for one."""
    return snapshot.get("revised_at") or snapshot.get("published_at")


def admissible_names(names_meta: dict[int, dict], frozen: str | None) -> dict[int, str]:
    """Today's names that could have been in a heading frozen at `frozen`.

    A commissioner override is admissible only if it was confirmed at or
    before the freeze; one confirmed after cannot be the name in that
    heading, and matching on it is how two rosters swapping names put his
    preview of one game on another's card with no warning. A Sleeper name
    is never admissible here: the users table is overwritten on every sync
    and carries no date, so it can be set to collide after the fact and
    nothing would know. With no freeze time nothing is excluded.
    """
    out: dict[int, str] = {}
    for rid, v in (names_meta or {}).items():
        name = (v or {}).get("name")
        if not name:
            continue
        if frozen is None:
            out[rid] = name
        elif v.get("source") == "commissioner" and v.get("confirmed_at") \
                and v["confirmed_at"] <= frozen:
            out[rid] = name
    return out


def snapshot_names(snapshot: dict, names_meta: dict[int, dict] | None) -> dict[int, str]:
    """roster_id -> name, as this issue knew it.

    The snapshot's own frozen `teams` when it has them; otherwise the
    admissible subset of today's names. Readers that interpret historical
    prose -- receipts, mentions, the published ranking -- take their name
    tokens from here rather than from today's table.
    """
    teams = snapshot.get("teams")
    if teams:
        return {int(x["roster_id"]): x["public_name"] for x in teams
                if x.get("public_name")}
    return admissible_names(names_meta or {}, frozen_at(snapshot))


# The four issues published before snapshots carried `matchups` and `teams`
# (disco and surfeit, 2026 weeks 1 and 2). They are immutable, so their
# headings are matched by name for as long as they are on the board; a
# revision of either would carry the frozen lists and retire this path.
LEGACY_NAME_MATCHING = True


def reading_names(snapshot: dict, names_meta: dict[int, dict] | None,
                  ) -> tuple[dict[int, str], list[int]]:
    """(roster_id -> the name this issue's prose is read with, the rosters
    read with today's name on the legacy allowance).

    The issue's own frozen `teams`, or the admissible subset of today's
    names (`snapshot_names`). An issue that froze nothing is one of the
    legacy issues, and a roster with no admissible name for it is read
    with today's name while LEGACY_NAME_MATCHING stands: reported back,
    so the build can say which rosters that was, and retired by
    republishing the issue as a correction, which freezes identity. Three
    readers used to fall back to today's names silently instead, and the
    live data showed why that matters: both Draft Power Rankings were
    attributable only through names whose confirmation date was later
    than the issue, because a re-save had overwritten the date.

    Never for an issue that froze its own identity, and never a today's
    name that collides with an admissible one: two rosters that have both
    carried a name stay the way `admissible_names` left them.
    """
    own = snapshot_names(snapshot, names_meta)
    if snapshot.get("teams") or not LEGACY_NAME_MATCHING:
        return own, []
    taken = {_fold(nm) for nm in own.values()}
    filled, legacy = dict(own), []
    for rid, v in (names_meta or {}).items():
        name = (v or {}).get("name")
        if rid in filled or not name or _fold(name) in taken:
            continue
        filled[rid] = name
        legacy.append(rid)
    return filled, sorted(legacy)


def previews_from_snapshot(snapshot: dict, week: int, names: dict[int, str],
                           *, names_meta: dict[int, dict] | None = None,
                           ) -> tuple[dict[str, dict], list[str], bool]:
    """(key -> {heading, body}, unmapped headings, legacy matching used).

    Three routes, in order. A snapshot published from now on carries a
    frozen `matchups` list pairing each heading with the roster ids that
    played, resolved while the names were still current -- read that and
    no name matching happens at all. Failing that, the snapshot's own
    frozen `teams` are the names to match against. An issue that has
    neither is immutable, so its headings are matched against today's
    names -- only the ones that could have been in it, when `names_meta`
    says which those are -- and a heading that cannot be resolved to
    exactly one pair is returned as unmapped rather than attached to a
    game on a guess.
    """
    section = next((s for s in (snapshot.get("sections") or [])
                    if s.get("module_key") == CTP_MODULE), None)
    if not section:
        return {}, [], False
    blocks = split_ctp(section.get("content_md") or "")
    frozen = {(m.get("heading") or "").strip(): m.get("roster_ids")
              for m in (snapshot.get("matchups") or [])}
    if snapshot.get("teams"):
        match_names = snapshot_names(snapshot, None)
    elif names_meta is not None:
        match_names = admissible_names(names_meta, frozen_at(snapshot))
    else:
        match_names = names

    out: dict[str, dict] = {}
    unmapped: list[str] = []
    legacy = False
    for heading, body in blocks:
        rids = frozen.get(heading)
        if not rids:
            legacy = legacy or not snapshot.get("teams")
            sides = _VS_RE.split(heading)
            if len(sides) == 2:
                pair = [resolve_side(s, match_names) for s in sides]
                rids = pair if all(p is not None for p in pair) else None
        if not rids or len(set(rids)) != 2:
            unmapped.append(heading)
            continue
        out[matchup_key(week, rids)] = {"heading": heading, "body": body}
    return out, unmapped, legacy


# A published body can open with the provenance banner the issue builder
# injects, which is markup rather than writing.
_BANNER_RE = re.compile(r"\A(?:\s*<(p|div)\b[^>]*>.*?</\1>\s*)+", re.S | re.I)
_BLOCK_MARKUP_RE = re.compile(r"\A\s*(?:<[^>]+>|[#>*\-\d.|`]+\s)")
# A terminator ends a sentence only outside brackets and quotes. The same
# rule receipts.py needs, for the same reason: a quoted exclamation is not
# the end of anything.
_TERMINATORS = ".!?"

# A period after one of these is not the end of a sentence. Kept small and
# concrete rather than general: this is a football newsletter, and the
# abbreviations that actually break it are player names. Without the guard
# a card read "The Dude has Amon-Ra St." and stopped there.
_ABBREV = {"st", "jr", "sr", "dr", "mr", "mrs", "ms", "no", "vs", "etc",
           "inc", "co", "ft", "mt", "approx", "est"}
_ABBREV_RE = re.compile(r"(?:^|[^A-Za-z])([A-Za-z]{1,6})\Z")


def _ends_sentence(text: str, i: int) -> bool:
    """Is the terminator at `text[i]` really the end of one?"""
    if text[i] != ".":
        return True
    m = _ABBREV_RE.search(text[:i])
    if not m:
        return True
    word = m.group(1)
    # a single letter is an initial: "A.J. Brown", "D.K. Metcalf"
    return not (len(word) == 1 or word.lower() in _ABBREV)


def _mentions(text: str, names: tuple[str, ...]) -> bool:
    """Does this span name either side of the game it belongs to."""
    low = text.lower()
    return any(n and n.lower() in low for n in names)


def _first_sentences(text: str, *, minimum: int = 70, cap: int = 200,
                     names: tuple[str, ...] = ()) -> str:
    """The opening sentence or two of a paragraph, whole and unaltered.

    This selects; it never rewrites, summarises or truncates mid-sentence.
    A thesis of five words is a real thing he writes -- "Eek." -- so a very
    short opener takes the next sentence with it rather than standing alone
    on a card, and the pair stops at the first sentence boundary past the
    cap rather than cutting one in half.

    `names` is the two teams playing, and it is what makes the length
    rule mean something. The card exists so that the preview says
    something about THIS game, and a character count cannot tell whether
    it does: Disco's feature card stopped at 154 characters on "Here is
    the number worth your attention before anything else. Across Disco's
    twelve rosters there are 33 players carrying an injury designation
    this week" -- a true sentence about the other eleven teams, with the
    sentence that named Corn-Fed Fatties cut off behind it. He opens with
    a framing line often enough that this will happen again. So the
    minimum is length AND a team named, and the cap still ends it either
    way, because a card is not the place to lose an argument about what
    counts as on-topic.
    """
    depth = quote = 0
    straight = False
    end = 0
    for i, ch in enumerate(text):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        elif ch == '"':
            straight = not straight
        elif ch == "“":
            quote += 1
        elif ch == "”":
            quote = max(0, quote - 1)
        elif (ch in _TERMINATORS and not (depth or quote or straight)
              and _ends_sentence(text, i)):
            # Cut the ORIGINAL span rather than re-joining pieces. Joining
            # with a space turned "Well..." into "Well. . ." -- three
            # characters inserted into text this function promises never to
            # alter, because an ellipsis is three terminators in a row.
            end = i + 1
            long_enough = end >= minimum and (not names
                                              or _mentions(text[:end], names))
            if long_enough or end >= cap:
                return text[:end].strip()
    return (text[:end].strip() if end else text.strip())


def excerpt_of(body: str, *, minimum: int = 70, cap: int = 200,
               names: tuple[str, ...] = ()) -> str | None:
    """The card's display line, taken verbatim from the published preview.

    The first paragraph that is prose rather than markup: a published body
    can open with the provenance banner, and a card that led with "AI
    AI-generated - Commish edited" would be showing the reader the
    scaffolding instead of the writing.
    """
    body = _BANNER_RE.sub("", body or "").strip()
    for para in re.split(r"\n\s*\n", body):
        para = para.strip()
        if not para or _BLOCK_MARKUP_RE.match(para):
            continue
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", para)).strip()
        if len(text) < 25:
            continue
        return _strip_inline_markdown(_first_sentences(text, minimum=minimum,
                                                       cap=cap, names=names))
    return None


# The card is the only place a published sentence is shown without going
# through the markdown renderer, so emphasis and links would arrive as the
# characters he typed: "**Double TDs** is 0-2". Latent today -- no first
# paragraph in the corpus uses inline markdown -- and the alternative is a
# card that renders HTML from prose, which is a bigger door than this needs.
_INLINE_MD = (
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),     # [text](url)
    (re.compile(r"(\*\*|__)(.+?)\1", re.S), r"\2"),    # bold
    (re.compile(r"(?<![\w*])\*([^*]+)\*(?![\w*])"), r"\1"),   # italic
    (re.compile(r"(?<![\w_])_([^_]+)_(?![\w_])"), r"\1"),     # italic
    (re.compile(r"`([^`]*)`"), r"\1"),                 # code
)


def _strip_inline_markdown(text: str) -> str:
    for pattern, repl in _INLINE_MD:
        text = pattern.sub(repl, text)
    return text


_PROV_MARK_RE = re.compile(r'<span class="prov-mark"[^>]*>(.*?)</span>', re.S)
_PROV_LABEL_RE = re.compile(r'<span class="prov-label"[^>]*>(.*?)</span>', re.S)


def provenance_of(body: str) -> dict | None:
    """The authorship disclosure a published preview carries, if any.

    Every one of the eleven week-2 previews is recorded `origin='ai'` and
    opens with the banner "AI-generated - Commish edited". The excerpt
    strips that banner, correctly, because a card leading with markup shows
    the reader the scaffolding. But stripping it and then labelling the
    card "His preview" makes a claim about authorship that the issue page
    itself does not make, so the mark travels with the sentence.
    """
    mark = _PROV_MARK_RE.search(body or "")
    label = _PROV_LABEL_RE.search(body or "")
    if not (mark or label):
        return None
    def _text(m):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""
    return {"badge_text": _text(mark) or "AI", "label": _text(label)}


def ctp_prose(content_md: str) -> list[str]:
    """The Common Tactical Picture reduced to his words.

    For deciding whether an issue's text has changed. The headings are
    regenerated from names and records, the order from computed
    prominence, and the provenance banner from the provenance table; none
    of that is prose, and all of it moved on the live data with nobody
    having typed a word -- every published week issue read "text changed
    since publication", and a publish that crashed after its file landed
    could never be finished. What is left is the section's own opening,
    then each preview's body with its banner stripped, whitespace folded,
    as an unordered list.
    """
    if not content_md:
        return []
    marks = list(_HEADING_RE.finditer(content_md))
    preamble = content_md[:marks[0].start()] if marks else content_md
    parts = [" ".join(preamble.split())] if preamble.strip() else []
    bodies = sorted(" ".join(_BANNER_RE.sub("", body).split())
                    for _heading, body in split_ctp(content_md))
    return parts + [b for b in bodies if b]


def frozen_matchups(week: int, ctp_md: str, names: dict[int, str]) -> list[dict]:
    """What publication freezes so a later build never has to name-match.

    The resolution happens here, at the one moment the names in the heading
    and the names in the league are certainly the same. Recorded beside the
    prose it describes, for the same reason section provenance is: the claim
    "this heading is that game" is only true of the names in force when it
    was written, and a rename six weeks later must not be able to reach it.

    A heading that cannot be placed is simply absent, which leaves the
    reader to try name matching and, failing that, to fall back to Scout
    View. Publication is never blocked on this.
    """
    out = []
    for heading, _body in split_ctp(ctp_md or ""):
        sides = _VS_RE.split(heading)
        if len(sides) != 2:
            continue
        rids = [resolve_side(s, names) for s in sides]
        if any(r is None for r in rids) or len(set(rids)) != 2:
            continue
        out.append({
            "heading": heading,
            "key": matchup_key(week, rids),
            "roster_ids": sorted(int(r) for r in rids),
            "names": [names.get(int(r)) or f"Roster {r}" for r in rids],
        })
    return out
