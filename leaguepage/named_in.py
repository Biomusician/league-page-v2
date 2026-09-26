"""Which sections of a published issue name a team.

A reader arrives from the group chat on the issue page, and the one thing
every one of them wants is the sentence about him. The issue is 3,700
words and twelve teams are each named in three to six of its sections.
This is the index: for one roster, the sections of one frozen issue that
name it, each with the anchor to jump to. It says where, never what; the
card never quotes.

Matching is structural where the issue is structural (a Common Tactical
Picture heading resolves to two rosters through the frozen `matchups`
list, so the reader lands on his own game), and by name in free prose:
the callsign as a whole word in its own case, the team's name as a
phrase, and the tokens that identify exactly one team. A name that is
also part of a rostered player's name ("Dave" in "Dave Canales", "Kats" in
"Travis Kats") does not count where the player is who the text means.
"""
from __future__ import annotations

import re
from functools import lru_cache

from leaguepage.matchup_identity import CTP_MODULE
from leaguepage.ownership import split_public_name

# Tokens shorter than this identify nobody on their own.
MIN_TOKEN = 4


def game_anchor(roster_ids) -> str:
    """The id a preview heading carries on the issue page: `game-lo-hi`,
    from the two roster ids, which never churn."""
    lo, hi = sorted(int(r) for r in roster_ids)
    return f"game-{lo}-{hi}"


@lru_cache(maxsize=4096)
def _word(term: str, *, case_sensitive: bool) -> re.Pattern:
    """`term` as a whole word. A possessive still counts ("DIP's bench"),
    a longer word through an apostrophe does not."""
    return re.compile(rf"(?<![\w'])" + re.escape(term) + r"(?!\w)(?!'(?!s\b))",
                      0 if case_sensitive else re.I)


def _names_team(text: str, *, name: str, distinctive: set[str],
                player_names: dict[str, list[str]]) -> bool:
    base, callsign = split_public_name(name)
    if callsign:
        for part in callsign.split("/"):
            part = part.strip()
            if (len(part) >= 2 and _word(part, case_sensitive=True).search(text)
                    and not _is_a_player(text, part, player_names)):
                return True
    base = base.strip()
    if base and len(base) >= MIN_TOKEN and _word(base, case_sensitive=False).search(text):
        if not _is_a_player(text, base, player_names):
            return True
    for tok in distinctive:
        if len(tok) < MIN_TOKEN:
            continue
        if _word(tok, case_sensitive=False).search(text) and not _is_a_player(text, tok, player_names):
            return True
    return False


def player_index(player_names) -> dict[str, list[str]]:
    """word -> the rostered players' full names containing it, lowercased."""
    index: dict[str, list[str]] = {}
    for full in {n.lower() for n in (player_names or ()) if n}:
        for w in full.split():
            index.setdefault(w, []).append(full)
    return index


def _is_a_player(text: str, term: str, player_names: dict[str, list[str]]) -> bool:
    """Every occurrence of `term` sits inside a rostered player's full name,
    in any word position. "Dave" in "Dave Canales" and "Kats" in "Travis
    Kats" are people; "Dave" alone is the team. The first version checked
    only the word after the term, so a team named for a surname matched
    every sentence about the player."""
    names = player_names.get(term.lower()) if player_names else None
    if not names:
        return False
    hits = list(_word(term, case_sensitive=False).finditer(text))
    if not hits:
        return False
    spans = [m.span() for full in names
             for m in _word(full, case_sensitive=False).finditer(text)]
    return all(any(a <= h.start() and h.end() <= b for a, b in spans) for h in hits)


def sections_naming(snap: dict, rid: int, *, name: str, distinctive: set[str],
                    player_names: set[str] | None = None) -> list[dict]:
    """[{title, anchor}] for the sections of `snap` that name roster `rid`,
    in the issue's own order. `name` is the public name this issue is read
    with (its frozen name, not today's); `distinctive` the tokens that
    identify only this team among that issue's names."""
    out: list[dict] = []
    players = (player_names if isinstance(player_names, dict)
               else player_index(player_names))
    frozen = snap.get("matchups") or []
    for s in snap.get("sections") or []:
        key = s.get("module_key") or ""
        text = s.get("content_md") or ""
        if key == CTP_MODULE:
            game = next((m for m in frozen if int(rid) in [int(r) for r in m.get("roster_ids", [])]),
                        None)
            if game:
                # The reader's own game, so it says so: the section's
                # title alone read as the whole slate.
                out.append({"title": "Game preview", "game": True,
                            "section": key,
                            "anchor": game_anchor(game["roster_ids"])})
                continue
        if _names_team(text, name=name, distinctive=distinctive, player_names=players):
            out.append({"title": s.get("title") or key, "anchor": key})
    return out


def _fold(text: str) -> str:
    """A heading as typed and as rendered compare equal: markdown emphasis
    dropped, entities decoded, smart quotes straightened, dashes and
    ellipses reduced to one form, tags and whitespace collapsed. The
    frozen heading is the markdown he typed ("*Boutte QBs* (DIP)", "--");
    the page carries what the renderer made of it (<em>, an en dash)."""
    import html as _html

    text = re.sub(r"<[^>]+>", "", _html.unescape(text or ""))
    text = re.sub(r"[*_`]", "", text)
    text = (text.replace("’", "'").replace("‘", "'")
                .replace("“", '"').replace("”", '"')
                .replace("—", "-").replace("–", "-")
                .replace("---", "-").replace("--", "-")
                .replace("…", "..."))
    return re.sub(r"\s+", " ", text).strip().lower()


_HEADING = re.compile(r"(<(h[2-4])\b[^>]*>)(.*?)</\2>", re.S)


def placed_ids(html: str) -> set[str]:
    """The game ids a rendered section actually carries."""
    return set(re.findall(r'<h[2-4]\b[^>]*\bid="(game-\d+-\d+)"', html or ""))


def add_heading_ids(html: str, frozen: list[dict]) -> str:
    """Give each preview heading in the rendered CTP section the id its
    game carries on the home card and the issue's Named-in line,
    `game-lo-hi`, by matching the rendered heading's text against the
    heading the snapshot froze beside its two roster ids. Nothing in the
    prose changes; a heading the snapshot could not place stays bare (the
    index then sends the reader to the section instead), and a heading
    that already has an id keeps it."""
    wanted = {_fold(m["heading"]): game_anchor(m["roster_ids"])
              for m in frozen if m.get("heading") and m.get("roster_ids")}
    if not wanted:
        return html

    def _tag(m: re.Match) -> str:
        open_tag, level, inner = m.group(1), m.group(2), m.group(3)
        anchor = wanted.get(_fold(inner))
        if not anchor or " id=" in open_tag:
            return m.group(0)
        return f'{open_tag[:-1]} id="{anchor}">{inner}</{level}>'

    return _HEADING.sub(_tag, html)
