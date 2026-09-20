"""Does the issue read like one newspaper, or like six generators describing
the same league?

Every section is drafted on its own, from its own brief, and each one is
usually fine alone. What goes wrong happens between them: a fade written
for a 1QB format in a Superflex league; a team named by the Sleeper string
in one section and its public name in another; a player praised as a
strength in a preview while another section reports him out; the same
player written up in four places; a paragraph lifted wholesale from the
other league's issue. None of that needs a language model to find. It
needs the roster, the league settings and a word boundary.

These are warnings. A callback is intentional, a fade can mention a
format on purpose, and the Commissioner reads the finding and decides.
Nothing here edits a sentence.

Pure functions over plain data: `check()` takes the assembled sections and
a context dict and returns finding dicts; `pubqa` turns them into its own
Finding type. Kept out of pubqa so that module's import graph stays flat.
"""
from __future__ import annotations

import re
from collections import defaultdict

OUT_STATUSES = {"IR", "Out", "Doubtful", "PUP", "Sus", "NA"}

# How many separate sections a player has to appear in before it is worth
# asking whether the paper is repeating itself. Three is a story told in the
# Lowdown, previewed in the matchups and written up again somewhere else.
SATURATION_SECTIONS = 3
# A paragraph short enough to recur by coincidence is not a duplicate.
DUPLICATE_MIN_WORDS = 25

# The digit form only. "One QB, two RB" is a lineup being described, not
# format advice; "1QB formats" and "in a 1QB league" are the imported kind.
_ONE_QB_RE = re.compile(r"\b1[- ]?QB\b", re.I)
_SUPERFLEX_RE = re.compile(r"\bsuper[- ]?flex\b", re.I)
_INJURY_WORDS_RE = re.compile(
    r"\b(injur|hurt|out\b|IR\b|unavailable|sidelined|questionable|doubtful|"
    r"suspend|reserve|ankle|hamstring|knee|birth defect)", re.I)
_TAG_RE = re.compile(r"\(([^()]{2,40})\)")
_WS_RE = re.compile(r"\s+")
_MARKUP_RE = re.compile(r"<[^>]+>|[*_#>`]+")


def _finding(category, title, detail, module_key, *, excerpt=None, evidence=None,
             severity="warning", suggestion=None) -> dict:
    return {"category": category, "severity": severity, "title": title,
            "detail": detail, "module_key": module_key, "excerpt": excerpt,
            "evidence": evidence or [], "suggestion": suggestion}


def _snippet(text: str, start: int, end: int, width: int = 55) -> str:
    a, b = max(0, start - width), min(len(text), end + width)
    return ("…" if a else "") + text[a:b].replace("\n", " ") + ("…" if b < len(text) else "")


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def normalize_paragraph(text: str) -> str:
    """Lowercased words only, so markup and punctuation cannot hide a copy.

    Curly apostrophes fold to the straight one first: the published pages
    use ’ and the Desk's inputs type ', and "don’t" must still be "don't"."""
    t = _MARKUP_RE.sub(" ", text or "").lower()
    t = t.replace("’", "'").replace("‘", "'").replace("ʼ", "'")
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    return _WS_RE.sub(" ", t).strip()


def _word_re(name: str) -> re.Pattern:
    return re.compile(rf"(?<![\w'])" + re.escape(name) + r"(?![\w'])")


# ------------------------------------------------------------- format

def format_mismatch(sections: list[dict], cctx: dict) -> list[dict]:
    """Copy written for the wrong lineup format.

    A fade that says "sit in 1QB formats" in a Superflex league, or a track
    quoting the Superflex consensus in a 1QB league, is generic advice that
    was never rewritten for this league's settings.
    """
    fmt = cctx.get("format")
    if fmt not in ("superflex", "1qb"):
        return []
    out = []
    for s in sections:
        text = s.get("content_md") or ""
        if fmt == "superflex":
            rx, wrong, right = _ONE_QB_RE, "1QB", "Superflex"
        else:
            rx, wrong, right = _SUPERFLEX_RE, "Superflex", "1QB"
        for m in rx.finditer(text):
            out.append(_finding(
                "coherence", "Copy written for the other lineup format",
                f"This league is {right}; the copy talks about {wrong} play. Advice "
                f"imported from a generic column, or a sentence that needs the "
                f"league's own format.",
                s["module_key"], excerpt=_snippet(text, m.start(), m.end()),
                evidence=[f"league roster positions say: {right}",
                          f"matched: '{m.group(0)}'"]))
    return out


# ------------------------------------------------------------- identity

def _name_tokens(name: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (name or "").lower()) if len(w) > 1}


def stale_team_names(sections: list[dict], cctx: dict) -> list[dict]:
    """A team called by a name the paper does not use.

    Two sources, both structural. The raw Sleeper name when it differs from
    the confirmed public name (`Stafford&Son` against `Stafford and Sons`),
    and any former name recorded for the roster. Either one in the prose
    means a section was written from a different name table than the rest.
    """
    public = cctx.get("public_names") or {}
    sleeper = cctx.get("sleeper_names") or {}
    former = dict(cctx.get("former_names") or {})
    candidates: list[tuple[str, int, str]] = []
    for rid, raw in sleeper.items():
        pub = public.get(rid)
        if not raw or not pub:
            continue
        raw_t, pub_t = _name_tokens(raw), _name_tokens(re.sub(r"\([^)]*\)", "", pub))
        if raw_t and raw_t != pub_t and not raw_t <= pub_t:
            candidates.append((raw, rid, "the Sleeper team name"))
    for name, rid in former.items():
        if name and public.get(rid) and _name_tokens(name) != _name_tokens(public[rid]):
            candidates.append((name, rid, "a former name"))
    out = []
    for s in sections:
        text = s.get("content_md") or ""
        for name, rid, kind in candidates:
            for m in _word_re(name).finditer(text):
                out.append(_finding(
                    "identity", "Team named by a name the paper does not use",
                    f"'{name}' is {kind} for {public.get(rid)}; the rest of the "
                    f"issue calls the team by its public name.",
                    s["module_key"], excerpt=_snippet(text, m.start(), m.end()),
                    evidence=[f"public name: {public.get(rid)}", f"roster {rid}"],
                    suggestion=public.get(rid)))
                break
    return out


def owner_attribution(sections: list[dict], cctx: dict) -> list[dict]:
    """"Kyle Pitts, TE (POP)" when Pitts is on somebody else's roster.

    The attribution convention in Tracks and Fades puts the owner's
    callsign or team name right after the player. That is structured enough
    to check against the synced rosters: a callsign resolves to a roster,
    and the player is either on it or he is not.
    """
    players = cctx.get("players") or {}
    callsigns = cctx.get("callsigns") or {}
    public = cctx.get("public_names") or {}
    if not players or not (callsigns or public):
        return []
    team_lookup = {re.sub(r"\s*\([^)]*\)\s*$", "", nm).strip().lower(): rid
                   for rid, nm in public.items()}
    out = []
    for s in sections:
        text = s.get("content_md") or ""
        for name, info in players.items():
            for m in _word_re(name).finditer(text):
                # the attribution sits in the player's own sentence; a team
                # name opening the next sentence is a new subject
                tail = re.split("[.!?;" + chr(10) + "]", text[m.end():m.end() + 70], maxsplit=1)[0]
                tag = _TAG_RE.search(tail)
                claimed = None
                if tag:
                    for tok in re.split(r"[/,]", tag.group(1)):
                        tok = tok.strip()
                        if tok in callsigns:
                            claimed = callsigns[tok]
                            break
                if claimed is None:
                    low = tail.lower()
                    for team_name, rid in team_lookup.items():
                        if team_name and team_name in low:
                            claimed = rid
                            break
                if claimed is None or claimed == info["rid"]:
                    continue
                out.append(_finding(
                    "identity", "Player attributed to the wrong roster",
                    f"{name} is attributed to {public.get(claimed, claimed)} here, "
                    f"but the synced roster has him on {public.get(info['rid'], info['rid'])}.",
                    s["module_key"], excerpt=_snippet(text, m.start(), m.end() + len(tail.split(')')[0]) + 1),
                    evidence=[f"synced roster: {public.get(info['rid'])}",
                              f"copy says: {public.get(claimed)}"]))
                break
    return out


# Sections whose own structure already names both fantasy teams. The CTP
# page prints `TEAM (GM; REC) vs. TEAM (GM; REC)` above every preview, so a
# second attribution in the prose repeats what the reader just read.
ATTRIBUTION_EXEMPT = {"ctp", "masthead", "power", "standings", "intel"}


def missing_owner_attribution(sections: list[dict], cctx: dict) -> list[dict]:
    """A player named in non-CTP prose with no manager attached.

    The rule outside CTP is `Patrick Mahomes (HOP)`: a reader meeting a
    player mid-column should not have to know whose roster he is on. This
    flags the first unattributed mention per player per section, and says
    nothing about later mentions, because attributing every one of them is
    the clutter the rule warns against.

    Three answers it refuses to guess at: a name two rostered players share
    is reported as ambiguous with both rosters rather than attributed, a
    roster with no confirmed public name has no label to print, and a
    player this league does not roster is somebody else's problem.
    """
    players = cctx.get("players") or {}
    owner_labels = cctx.get("owner_labels") or {}
    ambiguous = cctx.get("ambiguous_players") or set()
    if not players or not owner_labels:
        return []
    out = []
    for s in sections:
        if s.get("module_key") in ATTRIBUTION_EXEMPT:
            continue
        text = s.get("content_md") or ""
        for name, info in players.items():
            hits = list(_word_re(name).finditer(text))
            if not hits:
                continue
            if any(_TAG_RE.search(_attribution_tail(text, m)) for m in hits):
                continue                       # attributed somewhere; enough
            m = hits[0]
            if name.lower() in ambiguous:
                out.append(_finding(
                    "identity", "Two rostered players share this name",
                    f"{name} names two players on rosters in this league, so the "
                    f"owner cannot be resolved from the name. Say which one is "
                    f"meant, by NFL team, and attribute him from the packet's "
                    f"ownership file.",
                    s["module_key"], excerpt=_snippet(text, m.start(), m.end()),
                    evidence=[f"candidate rosters: "
                              f"{', '.join(str(r) for r in sorted(info.get('candidates') or []))}"]))
                continue
            label = owner_labels.get(info["rid"])
            if not label:
                continue                       # no confirmed public name to print
            out.append(_finding(
                "identity", "Player named without the manager who rosters him",
                f"Outside the matchup previews a player carries his manager: "
                f"\"{name} ({label})\". The previews are exempt because the "
                f"heading already names both teams.",
                s["module_key"], excerpt=_snippet(text, m.start(), m.end()),
                evidence=[f"synced roster: {label}"],
                suggestion=f"{name} ({label})"))
    return out


def free_agent_mislabelled(sections: list[dict], cctx: dict) -> list[dict]:
    """"(free agent)" on a player somebody rosters.

    The free-agent tag is the one attribution `owner_attribution` cannot
    check, because it resolves to no callsign and no team name and so looks
    like no claim at all.
    """
    players = cctx.get("players") or {}
    owner_labels = cctx.get("owner_labels") or {}
    out = []
    for s in sections:
        text = s.get("content_md") or ""
        for name, info in players.items():
            for m in _word_re(name).finditer(text):
                tail = _attribution_tail(text, m)
                tag = _TAG_RE.search(tail)
                if not tag or "free agent" not in tag.group(1).lower():
                    continue
                label = owner_labels.get(info["rid"])
                out.append(_finding(
                    "identity", "A rostered player is called a free agent",
                    f"{name} is tagged as a free agent here, but the synced "
                    f"rosters have him" + (f" on {label}." if label else "."),
                    s["module_key"], excerpt=_snippet(text, m.start(), m.end() + len(tail)),
                    evidence=[f"synced roster: {label or info['rid']}"],
                    suggestion=f"{name} ({label})" if label else None))
                break
    return out


def _attribution_tail(text: str, m: re.Match) -> str:
    """The rest of the player's own sentence, where his manager sits."""
    return re.split("[.!?;" + chr(10) + "]", text[m.end():m.end() + 70], maxsplit=1)[0]


# ------------------------------------------------------------- freshness

def unavailable_players_cited(sections: list[dict], cctx: dict) -> list[dict]:
    """A player carrying an Out/IR/NA designation, discussed as if he plays.

    Skipped when the paragraph already knows -- it says out, injured, IR,
    or the like -- because the Commissioner writing about an injury is the
    point, not the defect.
    """
    players = cctx.get("players") or {}
    public = cctx.get("public_names") or {}
    out = []
    for s in sections:
        text = s.get("content_md") or ""
        for para in _paragraphs(text):
            if _INJURY_WORDS_RE.search(para):
                continue
            for name, info in players.items():
                status = info.get("status")
                if status not in OUT_STATUSES:
                    continue
                m = _word_re(name).search(para)
                if not m:
                    continue
                out.append(_finding(
                    "freshness", "Player with an out-type designation is written up as available",
                    f"{name} carries '{status}' on the synced roster of "
                    f"{public.get(info['rid'], info['rid'])}; this paragraph does not "
                    f"mention it.",
                    s["module_key"], excerpt=_snippet(para, m.start(), m.end()),
                    evidence=[f"injury_status: {status}",
                              f"roster: {public.get(info['rid'])}"]))
    return out


# ------------------------------------------------------------- coherence

def rank_claim_conflicts(rank_claims: list[dict], cctx: dict) -> list[dict]:
    """Two sections that disagree about where a room ranks.

    `rank_claims` rows: {module_key, rid, pos, claimed}. The freshness check
    already compares each claim against today's data; this compares the
    sections against each other, which is the reader's experience.
    """
    public = cctx.get("public_names") or {}
    by_key: dict[tuple[int, str], dict[int, set[str]]] = defaultdict(lambda: defaultdict(set))
    for c in rank_claims or []:
        by_key[(c["rid"], c["pos"])][c["claimed"]].add(c["module_key"])
    out = []
    for (rid, pos), claims in sorted(by_key.items()):
        if len(claims) < 2:
            continue
        parts = "; ".join(f"#{n} in {', '.join(sorted(mods))}" for n, mods in sorted(claims.items()))
        out.append(_finding(
            "coherence", "Sections disagree about a positional rank",
            f"{public.get(rid, rid)}'s {pos} room is ranked {parts}. One of them "
            f"was written from older data, or one of them is wrong.",
            sorted(next(iter(claims.values())))[0],
            evidence=[f"{public.get(rid, rid)} · {pos}: {parts}"]))
    return out


def subject_saturation(sections: list[dict], cctx: dict) -> list[dict]:
    """One player written up in three or more sections.

    Sometimes that is the week's story and belongs everywhere. Sometimes it
    is the same fact told four times because four briefs surfaced it. The
    finding names the sections so the Commissioner can tell which.
    """
    players = cctx.get("players") or {}
    seen: dict[str, list[str]] = defaultdict(list)
    for s in sections:
        text = s.get("content_md") or ""
        for name in players:
            if " " not in name:
                continue
            if _word_re(name).search(text):
                seen[name].append(s["module_key"])
    out = []
    for name, mods in sorted(seen.items()):
        mods = sorted(set(mods))
        if len(mods) < SATURATION_SECTIONS:
            continue
        out.append(_finding(
            "coherence", "One player carries several sections",
            f"{name} appears in {len(mods)} sections: {', '.join(mods)}. Fine if he "
            f"is the week's story; worth a look if each section is telling the "
            f"same fact.",
            mods[0], evidence=[f"sections: {', '.join(mods)}"]))
    return out


def cross_league_duplicates(sections: list[dict], cctx: dict) -> list[dict]:
    """A paragraph that also appears in the other league's issue.

    Both leagues are researched from the same national sources, so a
    generic paragraph about a player can land in both papers word for
    word. A reader in both leagues notices. Same-league memory stays in its
    league; identical prose across them is the thing the voice profile
    bans.
    """
    other = cctx.get("other_league_paragraphs") or set()
    label = cctx.get("other_league_label") or "the other league"
    if not other:
        return []
    out = []
    for s in sections:
        key = s.get("module_key") or ""
        # His own prose, written once for both papers on purpose: the
        # Lowdown and a special section. The check is for research lanes
        # drafted from national sources, where a shared paragraph is an
        # accident. One finding per section, with the count.
        if key == "lowdown" or key.startswith("custom"):
            continue
        shared = [para for para in _paragraphs(s.get("content_md") or "")
                  if len(normalize_paragraph(para).split()) >= DUPLICATE_MIN_WORDS
                  and normalize_paragraph(para) in other]
        if not shared:
            continue
        out.append(_finding(
            "coherence", "Paragraph also appears in the other league's issue",
            f"{len(shared)} paragraph(s) here are word-for-word in {label}. Two "
            f"leagues, one column: at least one of them should be rewritten for "
            f"its own readers.",
            key, excerpt=shared[0][:140] + ("…" if len(shared[0]) > 140 else ""),
            evidence=[f"{len(shared)} identical after normalisation to {label}"]))
    return out


# ------------------------------------------------ the week's matchup package

# The previews are one weekly column, so a formula shows across them rather
# than inside any one. These flag, never block, and are deliberately blunt:
# three previews opening with the same three words is a formula whatever the
# words are, and anything subtler than that is the package brief's job
# (generated/CTP_PACKAGE.md tells Claude to read the set together and
# rewrite repeats before presenting it).
CTP_OPENER_WORDS = 3
CTP_OPENER_MIN = 3
CTP_PHRASE_PAIR = 2          # previews a distinctive four-word run may share
CTP_PHRASE_MIN = 3           # previews a short three-word image may share
CTP_PHRASE_FINDINGS = 3

_PROV_P_RE = re.compile(r'<p class="prov"[^>]*>.*?</p>', re.S)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_PREVIEW_HEAD_RE = re.compile(r"(?m)^###\s+(.+?)\s*$")
_INITIAL_RE = re.compile(r"\b([A-Z])\.")
_ABBREV_RE = re.compile(r"\b(vs|St|Jr|Sr|Mr|Mrs|Dr|No)\.", re.I)
_SENTENCE_END_RE = re.compile(r"[.!?][\"'”’)\]]*(?:\s|$)")
_PHRASE_STOP = {
    "the", "a", "an", "and", "or", "but", "of", "to", "in", "on", "at", "for",
    "with", "by", "from", "is", "are", "was", "were", "be", "been", "it", "its",
    "this", "that", "these", "those", "as", "his", "her", "their", "they",
    "he", "she", "we", "you", "i", "my", "our", "has", "have", "had", "not",
    "no", "so", "if", "then", "than", "who", "what", "which", "when", "where",
    "one", "two", "all", "each", "both", "into", "out", "up", "down", "just",
    "against", "over", "under", "after", "before", "about", "through",
    "without", "between", "behind", "around", "off", "only", "more", "most",
    "really", "still", "also", "hasn't", "doesn't", "isn't", "didn't", "won't",
    "can't", "he's", "she's", "it's", "that's", "there's", "they're", "i'm",
    "will", "would", "could", "should", "might", "must", "can", "may",
    # the league's own vocabulary: a repeated fact, never a catchphrase
    "week", "points", "game", "team", "teams", "bench", "lineup", "last",
    "score", "scored", "scoring", "best", "worst", "highest", "lowest",
    "quarterback", "running", "back", "backs", "receiver", "receivers",
    "wide", "tight", "end", "ends", "kicker", "defense", "dst", "flex",
    "room", "backfield", "starter", "starting", "starters", "start",
    "monday", "thursday", "sunday", "night", "waiver", "waivers", "wire", "faab",
    "playoff", "playoffs", "seeding", "seed", "bye", "byes", "toilet", "bowl",
    "record",
    "cardinals", "falcons", "ravens", "bills", "panthers", "bears", "bengals",
    "browns", "cowboys", "broncos", "lions", "packers", "texans", "colts",
    "jaguars", "chiefs", "raiders", "chargers", "rams", "dolphins", "vikings",
    "patriots", "saints", "giants", "jets", "eagles", "steelers", "49ers",
    "niners", "seahawks", "buccaneers", "bucs", "titans", "commanders",
}


def _ctp_previews(sections: list[dict]) -> list[tuple[str, str]]:
    """(heading, body) for each matchup preview in the CTP section.

    The provenance badge under each heading is removed first: it opens
    every preview with the same words, so an opener check that kept it
    would flag every issue ever published."""
    ctp = next((s for s in sections if s.get("module_key") == "ctp"), None)
    if not ctp:
        return []
    text = _COMMENT_RE.sub("", ctp.get("content_md") or "")
    parts = _PREVIEW_HEAD_RE.split(text)
    out = []
    for i in range(1, len(parts) - 1, 2):
        body = _PROV_P_RE.sub("", parts[i + 1]).strip()
        if body:
            out.append((parts[i].strip(), body))
    return out


def first_sentence(body: str) -> str:
    """The preview's opening sentence, markup gone, initials intact.

    "A.J. Brown" and "vs." are not sentence ends; a short punchy opener
    ("Double TDs is 0-2.") is still a sentence, which is where the shared
    receipts splitter, with its length floor, gets this wrong."""
    para = next((p for p in _paragraphs(body)), "")
    plain = _WS_RE.sub(" ", _MARKUP_RE.sub(" ", para)).strip()
    guarded = _ABBREV_RE.sub(lambda m: m.group(1) + "․", plain)
    guarded = _INITIAL_RE.sub(lambda m: m.group(1) + "․", guarded)
    # A terminator inside an open parenthesis ("finally (apparently?)
    # settled") is an aside, not the end of the thesis.
    m = next((x for x in _SENTENCE_END_RE.finditer(guarded)
              if guarded.count("(", 0, x.start()) <= guarded.count(")", 0, x.start())),
             None)
    sentence = guarded[:m.end()].strip() if m else guarded
    return sentence.replace("․", ".")


def _content_words(words: list[str], min_len: int = 3,
                   stop: set[str] = _PHRASE_STOP) -> int:
    return sum(1 for w in words if len(w) >= min_len and w not in stop
               and not w.isdigit())


_NUMBER_RUN_RE = re.compile(r"\b\d+(?: \d+)*\b")


# The opener formulas the package brief names. Matched on the lowercased
# first sentence, so the team or week in the slot can be anything.
_FORMULA_OPENERS = [
    ("This is a matchup between", re.compile(r"^this is a matchup between\b")),
    ("Week N showed", re.compile(r"^week \d+ showed\b")),
    ("The question here is", re.compile(r"^the question here is\b")),
    ("If X proved anything", re.compile(r"^if .{1,60}? proved anything\b")),
    ("For X, this week is about", re.compile(r"^for [^,]{1,60}, this week is about\b")),
    ("There are two kinds of", re.compile(r"^there are two kinds of\b")),
]


def ctp_package_repetition(sections: list[dict], cctx: dict) -> list[dict]:
    """Formula across the week's previews: shared openers, the package
    brief's formula openers, the theme named in most of them, and a
    distinctive phrase recurring.

    Private and advisory. The weekly theme should be felt across the
    package, not repeated like a chorus, and this catches the mechanical
    versions of that failure. Whether two previews tell the same story is
    a judgement, and it stays one: the package brief asks for it."""
    previews = _ctp_previews(sections)
    if len(previews) < 2:
        return []
    out: list[dict] = []

    # 1. The same opening construction, three or more times.
    openers = [(h, first_sentence(b)) for h, b in previews]
    groups: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for heading, sentence in openers:
        # A record or a score is a slot: "Two 2-0 teams" and "Two 0-2
        # teams" are the same construction.
        slotted = _NUMBER_RUN_RE.sub("n", normalize_paragraph(sentence))
        key = " ".join(slotted.split()[:CTP_OPENER_WORDS])
        if len(key.split()) == CTP_OPENER_WORDS:
            groups[key].append((heading, sentence))
    flagged: set[str] = set()
    for key, rows in sorted(groups.items()):
        if len(rows) >= CTP_OPENER_MIN:
            flagged.update(h for h, _s in rows)
            out.append(_finding(
                "coherence", "Matchup previews open the same way",
                f"{len(rows)} of the week's {len(previews)} previews open with "
                f"\"{key}...\". Paragraph 1 is each matchup's own thesis. Vary "
                f"the syntax, what enters first and where the joke sits.",
                "ctp", excerpt=rows[0][1][:140],
                evidence=[f"{h}: {s}" for h, s in rows]))

    # 1b. The formula shapes the package brief names, twice is enough:
    # "For X, this week is about..." differs in its first three words every
    # time and is the same sentence every time.
    for label, rx in _FORMULA_OPENERS:
        rows = [(h, s) for h, s in openers if rx.search(s.lower())]
        if len(rows) >= 2 and not {h for h, _s in rows} <= flagged:
            flagged.update(h for h, _s in rows)
            out.append(_finding(
                "coherence", "Matchup previews share a formula opener",
                f"{len(rows)} previews open with the \"{label}\" shape, one of "
                f"the formulas the package brief rules out. Give each thesis "
                f"its own construction.",
                "ctp", excerpt=rows[0][1][:140],
                evidence=[f"{h}: {s}" for h, s in rows]))

    # 2. The theme's own name in most previews. Matched as words, with any
    # leading article dropped, so "Triage" counts and "a confidence game"
    # names "The Confidence Game".
    theme_words = normalize_paragraph(cctx.get("ctp_theme") or "").split()
    while theme_words and theme_words[0] in ("the", "a", "an"):
        theme_words = theme_words[1:]
    if theme_words:
        rx = _word_re(" ".join(theme_words))
        named = [h for h, b in previews if rx.search(normalize_paragraph(b))]
        if len(named) >= 2 and len(named) * 2 > len(previews):
            out.append(_finding(
                "coherence", "The week's theme is named in most previews",
                f"The weekly theme is named outright in {len(named)} of "
                f"{len(previews)} previews. The reader should feel the thread. "
                f"Name it once at most and let the riffs carry it.",
                "ctp", excerpt=cctx.get("ctp_theme"), evidence=named))

    # 3. A distinctive phrase recurring: four words with three that carry
    # meaning, in two previews; or a short image, three words with two
    # that do, in three. Stock phrasing, the league's own vocabulary
    # (scores, positions, NFL teams) and the names the context knows are
    # stop words: a repeated fact is not a catchphrase.
    stop = _PHRASE_STOP | _context_names(cctx)
    texts: dict[str, list[str]] = {}
    seen: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for heading, body in previews:
        words = normalize_paragraph(body).split()
        if heading in flagged:
            # Its opener is already a finding; don't report it twice.
            words = words[len(normalize_paragraph(first_sentence(body)).split()):]
        texts[heading] = words
        for n, need, min_len in ((4, 3, 3), (3, 2, 4)):
            for i in range(len(words) - n + 1):
                gram = words[i:i + n]
                if _content_words(gram, min_len, stop) >= need:
                    seen[" ".join(gram)][heading].append(i)
    candidates = sorted(
        ((g, occ) for g, occ in seen.items()
         if len(occ) >= (CTP_PHRASE_PAIR if len(g.split()) == 4 else CTP_PHRASE_MIN)),
        key=lambda x: (-len(x[1]), -len(x[0].split()), x[0]))
    covered: dict[str, set[int]] = defaultdict(set)
    reported = 0
    for gram, occ in candidates:
        n = len(gram.split())
        # Every window of a run already reported is that run again: one
        # copied sentence is one finding, however long it is.
        if all(any(set(range(i, i + n)) <= covered[h] for i in starts)
               for h, starts in occ.items()):
            continue
        starts, length = _shared_run(texts, {h: s[0] for h, s in occ.items()}, n)
        for h, s in starts.items():
            covered[h].update(range(s, s + length))
        first = next(iter(starts))
        run = texts[first][starts[first]:starts[first] + length]
        shown = " ".join(run[:14]) + (" …" if len(run) > 14 else "")
        reported += 1
        out.append(_finding(
            "coherence", "The same phrase recurs across previews",
            f"\"{shown}\" appears in {len(occ)} previews. A catchphrase, a "
            f"metaphor or a punchline lands once. After that it is a template.",
            "ctp", excerpt=shown, evidence=sorted(occ)))
        if reported >= CTP_PHRASE_FINDINGS:
            break
    return out


def lowdown_echo(sections: list[dict], cctx: dict) -> list[dict]:
    """The Lowdown and a matchup preview making the same joke.

    The Lowdown runs first and gets first claim on the week's obvious
    line. A preview that lands the same phrase reads as the paper
    repeating itself to a reader going straight down the page.
    """
    lowdown = next((s for s in sections if s.get("module_key") == "lowdown"), None)
    previews = _ctp_previews(sections)
    if not lowdown or not previews:
        return []
    stop = _PHRASE_STOP | _context_names(cctx)
    words = normalize_paragraph(lowdown.get("content_md") or "").split()
    mine = {" ".join(words[i:i + 4]) for i in range(len(words) - 3)
            if _content_words(words[i:i + 4], 3, stop) >= 3}
    out = []
    for heading, body in previews:
        theirs = normalize_paragraph(body).split()
        shared = sorted({" ".join(theirs[i:i + 4]) for i in range(len(theirs) - 3)}
                        & mine)
        if not shared:
            continue
        out.append(_finding(
            "coherence", "The Lowdown and a preview share a line",
            f"\"{shared[0]}\" is in the Lowdown and in this preview. The "
            f"Lowdown has first claim on the week's obvious joke, so take a "
            f"related angle here rather than the same one.",
            "ctp", excerpt=shared[0], evidence=[heading, "also in: the Lowdown"]))
        if len(out) >= CTP_PHRASE_FINDINGS:
            break
    return out


def _context_names(cctx: dict) -> set[str]:
    """Words from the names the QA context knows: players, teams and
    callsigns. A player named in two previews is reporting, not a gag."""
    names = list((cctx.get("players") or {}).keys())
    names += list((cctx.get("public_names") or {}).values())
    names += list((cctx.get("callsigns") or {}).keys())
    return {w for name in names for w in normalize_paragraph(str(name)).split()
            if len(w) >= 3}


def _shared_run(texts: dict[str, list[str]], starts: dict[str, int],
                n: int) -> tuple[dict[str, int], int]:
    """Grow an n-word match to the longest run the same previews share."""
    def same(offset: int) -> bool:
        """Every preview has the same word at start + offset."""
        got = {texts[h][s + offset] if 0 <= s + offset < len(texts[h]) else None
               for h, s in starts.items()}
        return len(got) == 1 and None not in got

    length = n
    while same(length):
        length += 1
    while same(-1):
        starts = {h: s - 1 for h, s in starts.items()}
        length += 1
    return starts, length


def check(sections: list[dict], cctx: dict, *, rank_claims: list[dict] | None = None) -> list[dict]:
    """Every coherence finding for an assembled issue, as plain dicts."""
    out: list[dict] = []
    out += format_mismatch(sections, cctx)
    out += stale_team_names(sections, cctx)
    out += owner_attribution(sections, cctx)
    out += missing_owner_attribution(sections, cctx)
    out += free_agent_mislabelled(sections, cctx)
    out += unavailable_players_cited(sections, cctx)
    out += rank_claim_conflicts(rank_claims or [], cctx)
    out += subject_saturation(sections, cctx)
    out += cross_league_duplicates(sections, cctx)
    out += ctp_package_repetition(sections, cctx)
    out += lowdown_echo(sections, cctx)
    return out


def other_league_paragraphs(texts: list[str]) -> set[str]:
    """Normalised paragraphs from the other league, ready for `check`."""
    out = set()
    for text in texts:
        for para in _paragraphs(text or ""):
            norm = normalize_paragraph(para)
            if len(norm.split()) >= DUPLICATE_MIN_WORDS:
                out.add(norm)
    return out


def callsigns_from_names(public_names: dict[int, str]) -> dict[str, int]:
    """'Wild SeeKats (Seebass/Kats)' -> {'Seebass': 7, 'Kats': 7}."""
    out: dict[str, int] = {}
    for rid, nm in (public_names or {}).items():
        m = re.search(r"\(([^()]+)\)\s*$", nm or "")
        if not m:
            continue
        for tok in re.split(r"[/,]", m.group(1)):
            tok = tok.strip()
            if tok:
                out[tok] = rid
    return out
