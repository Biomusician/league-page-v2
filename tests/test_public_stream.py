"""The adapter between the one ranking and the public page.

What may be seen, what may be said about it, and where it links. Nothing
here decides importance: score, band and horizon pass through untouched,
and the front page's tests prove it can only order them.
"""
from __future__ import annotations

import pytest

from leaguepage import public_stream as ps

SLUGS = {1: "statistical-anomalies", 2: "los-bandidos", 7: "wild-seekats"}
ISSUES = {1: "2026/week-01/index.html", 2: "2026/week-02/index.html"}

PRIVATE = ("evidence", "why", "note", "decision", "facts", "route", "significance",
           "before", "after", "what_changed", "teams", "matters", "anchor")


def inbox(item_id, score=50, *, decision=None, featured=False, roster_ids=(),
          week=None, horizon="current", **extra):
    """An inbox row as `build_inbox` returns it, private fields included."""
    row = {"item_id": item_id, "category": "x", "headline": f"H {item_id}",
           "what_changed": "why it moved", "before": "b", "after": "a",
           "teams": ["T"], "roster_ids": list(roster_ids), "week": week,
           "decision": decision, "route": None, "note": "his note",
           "featured": featured, "matters": "m", "anchor": "a1",
           "facts": ["a fact"], "evidence": ["sleeper:secret:1"], "why": ["private"],
           "significance": {"score": score, "band": "Worth a line" if score >= 40 else "Minor",
                            "horizon": horizon, "components": []}}
    row.update(extra)
    return row


def public(items, **kw):
    return ps.public_items(items, slugs=SLUGS, issue_hrefs=ISSUES, **kw)


@pytest.mark.parametrize("item_id", [
    "forceflow:1404561474176729088",       # a force-flow reading, with its popularity proxies
    "story:matchup:vhs-cowboys-vs-x",      # an editorial candidate; the game is on the board
    "story:coalition:mjs-vs-wild",         # research
    "story:high-score:2", "story:blowout:2", "txn:Week 1: Drew Lock (waiver)",
    "analytics:something", "track:1", "fade:1",
    "change:receipt:9",                     # a take the ledger has not cleared
])
def test_private_families_never_reach_the_page(item_id):
    assert public([inbox(item_id, 95)]) == []


@pytest.mark.parametrize("item_id,kind,label", [
    ("change:upset:1:1", "upset", "Upset"),
    ("change:blowout:1:4", "blowout", "Blowout"),
    ("change:narrow:2:5", "narrow", "Photo Finish"),
    ("change:season-high:170.2", "record", "Season Record"),
    ("change:standings:3", "standings", "Biggest Mover"),
    ("change:leader", "leader", "New Leader"),
    ("change:cellar", "cellar", "New Cellar"),
    ("change:playoff-clinch:3", "playoff", "Playoff Picture"),
    ("change:playoff:3", "playoff", "Playoff Picture"),
    ("change:pos:DEF:1", "room", "Room Shift"),
    ("change:txn:1403954042014617600", "move", "Biggest Move"),
    ("signal:construction:7", "watch", "Built Lopsided"),
    ("signal:availability:7:123", "availability", "Starting Short"),
    ("signal:cutline", "cutline", "The Cutline"),
    ("signal:draft:reach:31", "draft", "Boldest Call"),
    ("signal:draft:steal:88", "value", "Best Value"),
])
def test_public_families_and_their_labels(item_id, kind, label):
    out = public([inbox(item_id, roster_ids=[7])])
    assert len(out) == 1
    assert out[0]["kind"] == kind and out[0]["label"] == label
    assert "tags" not in out[0], "the label is the tag"


def test_form_is_labelled_by_its_direction():
    hot, cold = (public([inbox("signal:form:7", roster_ids=[7], direction=d)])[0]
                 for d in ("hot", "trouble"))
    assert (hot["label"], cold["label"]) == ("Running Hot", "Running Cold")


def test_his_decisions_are_reused_not_second_guessed():
    """Ignored is his verdict that it is not a story; saved is his verdict
    that it is one for later. Included and undecided both show."""
    rows = [inbox(f"change:upset:1:{i}", decision=d)
            for i, d in enumerate(("ignore", "save", "include", None))]
    assert [o["item_id"] for o in public(rows)] == ["change:upset:1:2", "change:upset:1:3"]


def test_only_the_whitelisted_fields_leave():
    out = public([inbox("signal:construction:7", 41, roster_ids=[7], featured=True)])[0]
    assert set(out) == {"item_id", "kind", "label", "headline", "detail", "href", "cta",
                        "score", "band", "horizon", "featured", "roster_ids", "week"}
    assert not any(k in out for k in PRIVATE)
    assert "secret" not in repr(out) and "his note" not in repr(out)


def test_the_rankings_verdict_passes_through_untouched():
    rows = [inbox("change:upset:2:2", 77, horizon="historical", week=2, roster_ids=[2, 7]),
            inbox("signal:construction:7", 40, roster_ids=[7], featured=True)]
    out = public(rows)
    assert [(o["score"], o["band"], o["horizon"], o["featured"]) for o in out] == [
        (77, "Worth a line", "historical", False), (40, "Worth a line", "current", True)]
    assert [o["item_id"] for o in out] == [r["item_id"] for r in rows], "ranking order kept"
    assert out[0]["roster_ids"] == [2, 7] and out[0]["week"] == 2


def test_where_each_item_links():
    def href(item_id, **kw):
        out = public([inbox(item_id, **kw)])
        return (out[0]["href"], out[0]["cta"]) if out else None

    # one roster's story links to that team's page
    assert href("signal:construction:7", roster_ids=[7]) == ("team/wild-seekats/index.html", "Team page")
    assert href("change:pos:DEF:1", roster_ids=[1]) == ("team/statistical-anomalies/index.html", "Team page")
    assert href("signal:form:2", roster_ids=[2], direction="hot") == ("team/los-bandidos/index.html", "Team page")
    # a roster the site has no slug for falls back to the index
    assert href("signal:construction:9", roster_ids=[9]) == ("teams/index.html", "Teams")
    # a result links to the issue that covered its week, else the standings
    assert href("change:upset:2:2", week=2, roster_ids=[2, 7]) == (ISSUES[2], "The issue")
    assert href("change:upset:3:2", week=3, roster_ids=[2, 7]) == ("standings/index.html", "Standings")
    assert href("change:txn:1", roster_ids=[2]) == ("transactions/index.html", "Force Flow")
    assert href("signal:draft:reach:3", roster_ids=[2]) == ("draft/index.html", "Draft board")
    assert href("signal:cutline", roster_ids=[2, 7]) == ("standings/index.html", "Playoff picture")
    assert href("change:leader", roster_ids=[2, 7]) == ("standings/index.html", "Standings")


def test_a_receipt_is_his_words_whole_and_only_when_the_ledger_allows():
    quote = "I assumed tight end was optional until round 14, and my reward was Juwan Johnson."
    base = dict(roster_ids=[1], quote=quote, href="2026/draft/index.html")
    assert public([inbox("change:receipt:3", **base)]) == [], "not cleared"
    out = public([inbox("change:receipt:3", public_receipt=True, verbatim=True, **base)])[0]
    assert out["headline"] == f"“{quote}”"
    assert out["href"] == "2026/draft/index.html"
    para = public([inbox("change:receipt:3", public_receipt=True, verbatim=False, **base)])[0]
    assert para["headline"] == quote, "a paraphrase is never inside quotation marks"
    # no provenance, no publication
    assert public([inbox("change:receipt:3", public_receipt=True, roster_ids=[1],
                         quote=quote, href=None)]) == []


def test_the_detail_is_one_finished_sentence():
    out = public([inbox("change:upset:1:1", roster_ids=[7], what_changed="why it moved")])
    assert out[0]["detail"] == "Why it moved."
    out = public([inbox("change:upset:1:1", roster_ids=[7], what_changed="Decided by 2.")])
    assert out[0]["detail"] == "Decided by 2."


def test_a_receipts_detail_is_his_ruling_not_the_engines_reading():
    quote = "Tight end was optional until round 14."
    out = public([inbox("change:receipt:3", public_receipt=True, verbatim=True,
                        public_status="Holding up", what_changed="evidence is moving against it",
                        roster_ids=[1], quote=quote, href="2026/draft/index.html")])[0]
    assert out["detail"] == "Holding up."


def test_a_result_links_to_the_issue_that_recaps_it():
    """A week-1 result is recapped by the week-2 issue; with no week-3
    issue a week-2 result goes to the standings."""
    href = lambda item_id, **kw: (lambda o: (o["href"], o["cta"]))(public([inbox(item_id, **kw)])[0])  # noqa: E731
    assert href("change:upset:1:2", week=1, covered_week=2, roster_ids=[2, 7]) == (ISSUES[2], "The issue")
    assert href("change:upset:2:2", week=2, covered_week=3, roster_ids=[2, 7]) == ("standings/index.html", "Standings")
