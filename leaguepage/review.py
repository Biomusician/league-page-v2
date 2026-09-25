"""What in an issue may not have been read yet. Advice, never a gate.

This replaces per-section approval. Approval asked him to click every
section before a publish would go through, which measured clicks rather
than reading, and the week-2 issue went out behind eighteen of them anyway.
What it guarded against is real, though: a Claude draft reaching the page
without anybody having looked at it. So the question survives and the
state machine does not.

Every signal here is evidence, and each one is conservative:

  strong  the ROUGH DRAFT marker is still in the text
  strong  the text is exactly what Claude generated: provenance says the
          origin is AI and the stored hash still matches, byte for byte
  strong  a rewrite request he opened is still open
  strong  the Peer and Near-Peer intro is itself a ranking, so the section
          would print two
  medium  a Claude proposal is waiting beside text that says something else
  weak    nobody recorded where the text came from

Nothing is inferred from how much changed. Three characters edited is not
evidence of review, and a section he read and liked as it stood is
indistinguishable from one he never opened, so an unedited Claude draft is
flagged either way. A false alarm costs him one glance at a list; a false
all-clear is the thing this exists to prevent.

The publish page shows all of it once, and publishing anyway is his call.
"""
from __future__ import annotations

import re
from pathlib import Path

from leaguepage import provenance
from leaguepage.config import League
from leaguepage.matchup_packet import ROUGH_DRAFT_MARKER
from leaguepage.storage import Storage

# "Is the data this issue is about to publish against old enough that he
# should look again?" Lineups, injuries and waiver claims all move inside a
# game week, and the week-2 drafts were written against a lineup that
# changed twice before kickoff. A different question from
# `source_health.SYNC_STALE_HOURS` (20): that one asks whether the league
# dataset itself is due a sync, on the daily cadence. Two windows on
# purpose; not one STALE_HOURS.
PUBLISH_DATA_STALE_HOURS = 12

# A ranked line: "1. Name", "**1. Name**", "#1 Name". Three of them in the
# intro means it is a ranking, not an introduction to one.
_RANKED_LINE = re.compile(r"^\s*(?:\*\*)?\s*#?\d{1,2}[.)]\s+\S", re.M)
RANKING_IN_INTRO = 3


def looks_like_ranking(text: str | None) -> bool:
    """The Peer and Near-Peer intro contains a ranking of its own.

    The ranking table already prints the order, so an intro that repeats
    it shows the league twice. That is how the Disco week 2 page went out
    with 24 ranked lines for 12 teams.
    """
    return len(_RANKED_LINE.findall(text or "")) >= RANKING_IN_INTRO


def _reasons_for(storage: Storage, league: League, season: str,
                 issue_key: str, section: str, text: str,
                 proposal: str | None, open_requests: set[str]) -> list[dict]:
    out: list[dict] = []
    if ROUGH_DRAFT_MARKER in text:
        out.append({"strength": "strong", "short": "rough draft",
                    "text": "still carries the ROUGH DRAFT marker"})
    row = storage.get_prose_provenance(league.slug, season, issue_key, section)
    origin = provenance.origin_of(row)
    if origin == "ai" and provenance.claims_exact(row, text):
        out.append({"strength": "strong", "short": "Claude draft, unedited",
                    "text": "Claude's draft, unedited"})
    elif origin == "unknown" and text.strip():
        out.append({"strength": "weak", "short": "origin unknown",
                    "text": "origin not recorded, so there is no way to tell "
                            "whether it was read"})
    if section in open_requests:
        out.append({"strength": "strong", "short": "rewrite open",
                    "text": "a rewrite request is still open"})
    if proposal and proposal.strip():
        from leaguepage.prose import canonicalize

        proposed = re.sub(r"<!--.*?-->", "", canonicalize(proposal), flags=re.S)
        if provenance.text_sha(proposed) != provenance.text_sha(text):
            out.append({"strength": "medium", "short": "proposal waiting",
                        "text": "a Claude proposal is waiting beside it"})
    return out


def review_signals(storage: Storage, league: League, season: str,
                   issue_key: str, *, week: int | None = None,
                   base_dir: Path | None = None, now=None) -> dict:
    """Sections that may not have been reviewed, and whether data is stale.

    Returns {"items": [...], "stale": {...} | None, "omitted": [...]}.
    `items` is one row per section with every reason it was flagged, so the
    page lists a section once however many signals it tripped. `omitted`
    names included sections that will not appear because they are empty;
    that is not a review question, but he should see it before publishing.
    """
    from leaguepage import prose_store
    from leaguepage.issue_builder import (
        _module_content_md, _prose_of, issue_dir, module_states)
    from leaguepage.team_names import resolve_public_names

    idir = issue_dir(league, season, issue_key, base_dir)
    # The same root `_prose_of` derives, so both read the same tree however
    # the editorial directory was configured.
    repo = prose_store.repository(base_dir=idir.parent.parent.parent)
    open_requests = {r["section"] for r in
                     storage.list_rewrite_requests(league.slug, season, issue_key)}
    public_names = {rid: v["name"] or f"Roster {rid}"
                    for rid, v in resolve_public_names(storage, league).items()}

    def proposal_of(section: str) -> str | None:
        try:
            rec = repo.get(prose_store.ProseKey.proposal(
                league.slug, season, issue_key, section))
        except prose_store.ProseError:
            return None
        return rec.text if rec.exists else None

    items: list[dict] = []
    omitted: list[dict] = []
    for m in module_states(storage, league, season, issue_key,
                           base_dir=base_dir, week=week):
        if not m["included"] or m["kind"] in ("auto", "intel"):
            continue
        key, title = m["module_key"], m["title"]

        if m["kind"] == "ctp":
            for child in m.get("children") or []:
                sec = child["section"]
                text = _prose_of(idir, sec, repo) or ""
                label = f"CTP: {child['title']}"
                if not text.strip():
                    omitted.append({"module_key": key, "anchor": child["anchor"],
                                    "label": label})
                    continue
                reasons = _reasons_for(storage, league, season, issue_key, sec,
                                       text, proposal_of(sec), open_requests)
                if reasons:
                    items.append({"module_key": key, "anchor": child["anchor"],
                                  "label": label, "reasons": reasons})
            continue

        if m["kind"] == "power":
            content = _module_content_md(storage, league, season, issue_key, m,
                                         idir, public_names, base_dir=base_dir)
            intro = _prose_of(idir, key, repo) or ""
            if content is None:
                omitted.append({"module_key": key, "anchor": f"sec-{key}",
                                "label": f"{title} (no ranking entered)"})
                continue
            reasons = []
            if looks_like_ranking(intro):
                reasons.append({"strength": "strong", "short": "ranking printed twice",
                                "text": "the intro is itself a ranking, so the "
                                        "section would print the league twice"})
            reasons += _reasons_for(storage, league, season, issue_key, key,
                                    content, proposal_of(key), open_requests)
            if reasons:
                items.append({"module_key": key, "anchor": f"sec-{key}",
                              "label": title, "reasons": reasons})
            continue

        text = _prose_of(idir, key, repo) or ""
        if not text.strip():
            if m["kind"] in ("lowdown", "section", "all-city"):
                omitted.append({"module_key": key, "anchor": f"sec-{key}",
                                "label": title})
            continue
        reasons = _reasons_for(storage, league, season, issue_key, key, text,
                               proposal_of(key), open_requests)
        if reasons:
            items.append({"module_key": key, "anchor": f"sec-{key}",
                          "label": title, "reasons": reasons})

    return {"items": items, "omitted": omitted,
            "stale": stale_data(storage, now=now)}


def stale_data(storage: Storage, *, now=None) -> dict | None:
    """How old the synced data is, when that is old enough to matter."""
    import datetime as dt

    from leaguepage.sync_jobs import LAST_SYNC_KEY

    raw = storage.get_meta(LAST_SYNC_KEY)
    now = now or dt.datetime.now(dt.timezone.utc)
    if not raw:
        return {"hours": None,
                "text": "No sync time is recorded, so the lineups, injuries and "
                        "records in this issue are of unknown age."}
    try:
        at = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=dt.timezone.utc)
    hours = (now - at).total_seconds() / 3600
    if hours < PUBLISH_DATA_STALE_HOURS:
        return None
    return {"hours": round(hours, 1),
            "text": f"League data was last synced {round(hours)} hours ago. "
                    f"Lineups, injuries and records in this issue may have "
                    f"moved since."}
