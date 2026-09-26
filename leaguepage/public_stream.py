"""What the public front page may say, taken from the one ranking.

The Change Inbox ranks one stream of items -- what changed since the last
reviewed sync, what is true this week, the roster signals -- with a
significance score, a horizon and the Commissioner's decision on each. The
front page used to run seven scorers of its own beside that and the two
disagreed on real data. Now there is one importance model, and this module
is the adapter between it and the public page: a whitelist of the families
a reader may see, a whitelist of the fields each item may carry, and a
place to link to. It keeps the ranking's score, band and horizon on every
item so the front page can only ORDER them, never re-score.

Private by construction: force-flow readings, editorial candidates,
analytics notes, anything he ignored or saved for later, and every field
that is his -- evidence, why-lines, notes, decisions -- never reach the
output. A tracked claim reaches it only when the takes ledger already lets
it be public.
"""
from __future__ import annotations

# (item_id prefix, public family). Order matters where prefixes nest.
FAMILIES = (
    ("change:upset:", "upset"),
    ("change:blowout:", "blowout"),
    ("change:narrow:", "narrow"),
    ("change:season-", "record"),
    ("change:standings:", "standings"),
    ("change:leader", "leader"),
    ("change:cellar", "cellar"),
    ("change:playoff", "playoff"),
    ("change:pos:", "room"),
    ("change:txn:", "move"),
    ("change:receipt:", "receipt"),
    ("signal:construction:", "watch"),
    ("signal:availability:", "availability"),
    ("signal:cutline", "cutline"),
    ("signal:form:", "form"),
    ("signal:draft:reach:", "draft"),
    ("signal:draft:steal:", "value"),
)

LABELS = {
    "upset": "Upset", "blowout": "Blowout", "narrow": "Photo Finish",
    "record": "Season Record", "standings": "Biggest Mover", "leader": "New Leader",
    "cellar": "New Cellar", "playoff": "Playoff Picture", "room": "Room Shift",
    "move": "Biggest Move", "receipt": "Receipt", "watch": "Built Lopsided",
    "availability": "Starting Short", "cutline": "The Cutline",
    "draft": "Boldest Call", "value": "Best Value",
}
# Both are states of the scoring, and the headline under them carries the
# number. "In Trouble" was the machine grading a peer; cold is a temperature.
FORM_LABELS = {"hot": "Running Hot", "trouble": "Running Cold"}

# Families whose story is one roster's, so the link is that team's page.
_TEAM_PAGE = {"watch", "availability", "room", "standings", "form", "record"}
# Families whose story is a game, so the link is the issue that covered it.
_RESULT = {"upset", "blowout", "narrow"}

# Decisions that take an item off the public page. Ignored is his verdict
# that it is not a story this week; saved is his verdict that it is one
# for a later week. Both are intent already recorded, reused rather than
# second-guessed.
_HELD = ("ignore", "save")


def kind_of(item: dict) -> str | None:
    """The public family for an inbox item, or None when it is private."""
    item_id = str(item.get("item_id") or "")
    for prefix, kind in FAMILIES:
        if item_id.startswith(prefix):
            if kind == "receipt" and not item.get("public_receipt"):
                return None
            return kind
    return None


def _href(kind: str, item: dict, roster_ids: list[int], slugs: dict[int, str],
          issue_hrefs: dict[int, str]) -> tuple[str | None, str]:
    """(href, cta) for one item; None when it has nowhere to go."""
    if kind in _TEAM_PAGE and len(roster_ids) == 1 and slugs.get(roster_ids[0]):
        return f"team/{slugs[roster_ids[0]]}/index.html", "Team page"
    if kind in _RESULT:
        # The issue that recaps the game, which is the one after its week.
        wk = item.get("covered_week") or item.get("week")
        if wk is not None and int(wk) in issue_hrefs:
            return issue_hrefs[int(wk)], "The issue"
        return "standings/index.html", "Standings"
    if kind in ("cutline", "playoff"):
        return "standings/index.html", "Playoff picture"
    if kind in ("leader", "cellar", "standings", "form", "record", "room"):
        return "standings/index.html", "Standings"
    if kind == "move":
        return "transactions/index.html", "Force Flow"
    if kind in ("draft", "value"):
        return "draft/index.html", "Draft board"
    if kind == "receipt":
        return (item.get("href") or None), "The issue"
    if kind in ("watch", "availability"):
        return "teams/index.html", "Teams"
    return None, "More"


def _headline(kind: str, item: dict) -> str:
    if kind == "receipt":
        # His words, whole. The inbox row truncates the quote for its own
        # layout; the page never does, and a paraphrase he edited when he
        # tracked it is never put inside quotation marks.
        quote = (item.get("quote") or "").strip()
        if quote:
            return f"“{quote}”" if item.get("verbatim", True) else quote
    return str(item.get("headline") or "").strip()


def _sentence(text: str) -> str:
    """One line of briefing copy: capitalised, and ended."""
    text = " ".join(str(text or "").split())
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?\u2026\u201d\"" else text + "."


def _detail(kind: str, item: dict) -> str:
    if kind == "receipt":
        # His ruling, as the ledger states it for readers; the inbox row's
        # own line is the engine's reading and is for him.
        return _sentence(item.get("public_status") or "")
    return _sentence(item.get("what_changed") or "")


def public_items(items: list[dict], *, slugs: dict[int, str],
                 issue_hrefs: dict[int, str] | None = None) -> list[dict]:
    """The ranked public subset, in the ranking's order, fields whitelisted.

    Every output item carries `score`, `band` and `horizon` straight from
    `significance`, `featured` straight from the decision row, and the
    roster ids the item is about. Nothing here is computed; the front page
    reads these and chooses."""
    issue_hrefs = issue_hrefs or {}
    out: list[dict] = []
    for item in items:
        if item.get("decision") in _HELD:
            continue
        kind = kind_of(item)
        if not kind:
            continue
        sig = item.get("significance") or {}
        roster_ids = [int(r) for r in (item.get("roster_ids") or [])]
        href, cta = _href(kind, item, roster_ids, slugs, issue_hrefs)
        if not href:
            continue        # an item that goes nowhere is a fact, not a story
        label = (FORM_LABELS.get(item.get("direction") or "", "Form")
                 if kind == "form" else LABELS[kind])
        out.append({
            "item_id": item["item_id"],
            "kind": kind,
            "label": label,
            "headline": _headline(kind, item),
            "detail": _detail(kind, item),
            "href": href,
            "cta": cta,
            "score": int(sig.get("score") or 0),
            "band": sig.get("band") or "Minor",
            "horizon": sig.get("horizon") or "current",
            "featured": bool(item.get("featured")),
            "roster_ids": roster_ids,
            "week": item.get("week"),
        })
    return out
