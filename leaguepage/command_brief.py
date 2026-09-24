"""Editorial Command Brief — one page, before he writes.

The Desk computes a great deal and has, until now, presented it as boards:
a story board, an awards board, a review packet of decision states. None
of those answers the question an editor asks on Tuesday, which is "what
are this week's three or four stories, and what do I have to back them
up?" This is that page.

Everything here is deterministic and carries its evidence. Nothing is
generated prose, nothing is a recommendation to publish, and nothing here
reaches a reader.

**This page does not rank.** It used to: five hand-rolled integer formulas
over signals of its own, while the Change Inbox scored a different set with
`significance`. The two disagreed materially -- measured on the live data,
this page's top story sat at Inbox rank 3 on Disco and rank 12 on The
Surfeit -- and this was the ranking that won, because `top_story_lines`
writes it into the Lowdown's PREP.md and that is what a Claude Code
authoring session reads as "the week's stories". Two hidden models of what
matters, and the quieter one was steering the paper.

Now there is one stream, ranked once by `significance`, and this page is a
view of it. What it adds is editorial: grouping, the per-kind cap (five
rosters built lopsided is one story, not five), the narrative notes, the
Commissioner's own selections, and the supporting material -- matchups to
watch, the injury watch list, takes with a reading, receipts, the data
watch. None of that is a second opinion about importance.

It is written to `COMMAND_BRIEF.md` in the issue directory by the research
build, and rendered on the Desk from there.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from leaguepage import story_signals
from leaguepage.config import League
from leaguepage.issue_builder import issue_dir
from leaguepage.storage import Storage

TOP_STORIES = 5
MATCHUPS_TO_WATCH = 4
# How much of the ranked stream any surface reads. One number: this was
# 60 here, 200 in the Desk and the default 40 in Mission Control, so on
# a 42-item league the home page counted 40 of them and the brief all 42.
STREAM_LIMIT = 200
# Matchup interest starts from a baseline both axes hand out for free
# (competitive 25, story 10). Only what sits above it says anything.
INTEREST_BASELINE = 35
# A reference-rank snapshot older than this is stale enough to say so.
# Imported, not restated: this was a second copy of source_health's number
# and the two could have drifted apart on the same screen.
from leaguepage.source_health import REFERENCE_STALE_DAYS
# A kicker or defense room is not a construction story on either side of
# the ledger: the same calibration that keeps K/DST out of the draft
# page's headline reaches. Ranking teams by their punter would be a story
# about the reference board, not a roster.
SPECIAL_TEAMS = {"K", "DEF", "DST"}
# No more than this many stories of one kind in the top list. Five rosters
# built lopsided is one story, not five.
PER_KIND_CAP = 2


def _clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + " …"


def _week_of(issue_key: str) -> int | None:
    return int(issue_key.removeprefix("week-")) if issue_key.startswith("week-") else None


# An item's id says what kind of story it is; these are the prefixes the
# stream actually emits, mapped to the vocabulary this page groups by.
# Longest-prefix-first: "story:take:3" is a take, not a result, and the
# table is read in order.
_KIND_OF_ID = (
    ("signal:construction", "construction"), ("signal:availability", "availability"),
    ("change:txn", "move"), ("txn:", "move"), ("forceflow:", "move"),
    ("story:matchup", "matchup"), ("analytics:matchup", "matchup"),
    ("story:take", "take"), ("take:", "take"),
    ("change:receipt", "take"), ("receipt:", "take"),
    ("change:upset", "result"), ("change:blowout", "result"),
    ("change:narrow", "result"), ("story:", "result"),
)


def _kind_of(item: dict) -> str:
    if item.get("kind"):
        return str(item["kind"])
    iid = str(item.get("item_id") or "")
    for prefix, kind in _KIND_OF_ID:
        if iid.startswith(prefix):
            return kind
    return str(item.get("category") or "story")


def _stories_from_stream(storage: Storage, league: League, season: str,
                         week: int | None) -> list[dict]:
    """The canonical ranked stream, in this page's story shape.

    One ranking, computed once by `significance`, read by both surfaces.
    Decided items are dropped: a story he has already routed into the issue
    is not a thing to tell him about again.
    """
    from leaguepage.change_inbox import build_inbox

    # Raised, not swallowed. Consolidating onto one stream made this a
    # single point of failure, and returning [] made a crash look
    # exactly like a quiet week -- worse, it made the brief and PREP.md
    # say "nothing above the noise floor this week", which instructs the
    # authoring session to write that the week was quiet. A page that
    # publishes a failure as an editorial verdict is the one thing this
    # pipeline is not allowed to do. The caller decides what to show;
    # it can no longer decide by accident.
    inbox = build_inbox(storage, league, season, limit=STREAM_LIMIT)
    out = []
    for it in inbox.get("items") or []:
        if it.get("decision") in ("ignore",):
            continue
        sig = it.get("significance") or {}
        why = it.get("what_changed") or it.get("matters") or ""
        out.append({
            "headline": it.get("headline") or "",
            "why": why,
            "score": int(sig.get("score") or 0),
            "teams": list(it.get("teams") or []),
            "evidence": list(it.get("evidence") or []) or list(it.get("facts") or []),
            "kind": _kind_of(it),
            "selected": it.get("decision") == "include",
            "horizon": sig.get("horizon"),
            "band": sig.get("band"),
            "week": it.get("week"),
            "item_id": it.get("item_id"),
        })
    return out


# ------------------------------------------------------------------ signals

def _matchup_rows(computed: dict | None, profile: dict, names: dict[int, str],
                  injured_watch: list[str], selected_pairs: set | None = None) -> list[dict]:
    """Every matchup with what, if anything, makes it worth more than a
    capsule. Honest about boredom: a row with nothing beyond the baseline
    says so."""
    if not computed:
        return []
    n = profile.get("n") or 0
    ranks = profile.get("ranks") or {}
    rows = []
    ranks = {pos: r for pos, r in ranks.items() if pos not in SPECIAL_TEAMS}
    for sm in computed["scored"]:
        m = sm["matchup"]
        a, b = m["teams"]
        na, nb = names.get(a["roster_id"], f"Roster {a['roster_id']}"), names.get(b["roster_id"], f"Roster {b['roster_id']}")
        ci, sv = sm["competitive_importance"]["score"], sm["story_value"]["score"]
        comps = [c["label"] for c in sm["competitive_importance"]["components"]
                 + sm["story_value"]["components"] if not c["label"].startswith("baseline")]
        gaps = []
        for pos, r in ranks.items():
            ra, rb = r.get(a["roster_id"]), r.get(b["roster_id"])
            if ra is None or rb is None:
                continue
            if abs(ra - rb) >= max(3, n // 2):
                edge, other = (na, nb) if ra < rb else (nb, na)
                gaps.append(f"{pos}: {edge} #{min(ra, rb)} vs {other} #{max(ra, rb)}")
        watch = sorted((w for w in injured_watch if na in w or nb in w),
                       key=lambda w: w.startswith("QUESTIONABLE"))[:2]
        strong_angles = [ang for ang in (sm.get("angles") or [])
                         if ang.get("strength") == "strong" or "[strong]" in str(ang.get("title", ""))]
        rows.append({
            "selected": frozenset((a["roster_id"], b["roster_id"])) in (selected_pairs or set()),
            "label": f"{na} vs {nb}", "prominence": sm.get("recommended_prominence"),
            "ci": ci, "sv": sv, "interest": ci + sv - INTEREST_BASELINE,
            "why": comps[:3], "mismatches": gaps[:2], "availability": watch,
            "angles": len(strong_angles), "tags": list(sm.get("tags") or []),
            "boring": not comps and not gaps and not watch,
        })
    rows.sort(key=lambda r: (-r["interest"], -len(r["mismatches"]), r["label"]))
    return rows


def _reference_age(league: League) -> tuple[str | None, int | None]:
    from leaguepage.adp import load_adp_for_league

    src = load_adp_for_league(league)
    if src is None:
        return None, None
    when = getattr(src, "retrieved_at", None) or getattr(src, "imported_at", None)
    if not when:
        return getattr(src, "source_name", None) or league.adp_source, None
    try:
        then = dt.datetime.fromisoformat(str(when).replace("Z", "+00:00"))
        age = (dt.datetime.now(dt.timezone.utc) - then.astimezone(dt.timezone.utc)).days
    except ValueError:
        age = None
    return getattr(src, "source_name", None) or league.adp_source, age


# --------------------------------------------------------------------- data

def brief_data(storage: Storage, league: League, season: str, issue_key: str,
               *, candidates: list[dict] | None = None,
               base_dir: Path | None = None) -> dict:
    """Everything the brief prints, as data. Deterministic for a given DB."""
    from leaguepage import force_flow, identity_audit, pubqa
    from leaguepage import takes as takes_mod
    from leaguepage.issue_builder import assemble_issue
    from leaguepage.matchup_analysis import weekly_scores
    from leaguepage.team_analytics import positional_profile
    from leaguepage.team_names import resolve_public_names

    week = _week_of(issue_key)
    resolved = resolve_public_names(storage, league)
    names = {rid: (v["name"] or f"Roster {rid}") for rid, v in resolved.items()}
    scores = weekly_scores(storage, league.league_id, 18)
    weeks_played = max((len(v) for v in scores.values()), default=0)
    profile = positional_profile(storage, league, weeks_played=weeks_played)
    positions = (storage.get_league(league.league_id) or {}).get("roster_positions") or []
    superflex = "SUPER_FLEX" in positions

    computed = None
    if week is not None:
        from leaguepage.matchup_packet import compute_week

        computed = compute_week(storage, league, week)

    decisions = storage.get_story_decisions(league.slug, season, issue_key)
    included = {cid for cid, d in decisions.items() if d.get("decision") == "include"}
    ignored = {cid for cid, d in decisions.items() if d.get("decision") == "ignore"}
    if candidates is None:
        try:
            from leaguepage.desk import candidates_for

            candidates = candidates_for(storage, league, season, issue_key)
        except Exception:
            candidates = []

    # --- market: what the flagging layer noticed, plus what he selected on
    #     the Change Inbox himself (joined on the candidate id, never the
    #     headline). His selection is a signal even when no flag fired.
    try:
        reviewed = force_flow.review(storage, league, season, week or 0, names=names) if week else []
    except Exception:
        reviewed = []
    try:
        from leaguepage.transaction_analysis import (analyze_transactions, describe_move,
                                                     story_candidate_id)

        seen = {r["txn_id"] for r in reviewed}
        for row in (analyze_transactions(storage, league, week) if week else []):
            if story_candidate_id(row) in included and row["txn_id"] not in seen:
                reviewed.append({
                    "txn_id": row["txn_id"], "week": row["week"], "type": row["type"],
                    "line": describe_move(row),
                    "teams": [names.get(r, f"Roster {r}") for r in row.get("rids", [])],
                    "faab": row.get("faab"), "faab_share": row.get("faab_share"),
                    "flags": [{"flag": "selected", "label": "Included from the Change Inbox",
                               "inferred": False, "why": "The Commissioner selected it.",
                               "evidence": [(row.get("rationale") or {}).get("text") or ""]}],
                    "note": None, "selected": True})
    except Exception:
        pass

    # --- stories
    #
    # The ranking is not computed here any more. This page used to score its
    # own signals with five hand-rolled integer formulas while the Change
    # Inbox scored a different set with `significance`, and the two
    # disagreed materially: measured on the live data, this page's top story
    # sat at Inbox rank 3 on Disco and rank 12 on The Surfeit. That mattered
    # because this ranking is the one that wins -- `top_story_lines` writes
    # it into the Lowdown's PREP.md, so it is what a Claude Code authoring
    # session reads as "the week's stories".
    #
    # So there is one stream now, ranked once, and this page is a view of
    # it: the per-kind cap and the cut below are curation, not a second
    # opinion about what is important.
    _watch = story_signals.availability_items(storage, league, week, profile,
                                              names, season)[1]
    watch = _watch
    try:
        stories, stream_error = _stories_from_stream(storage, league, season,
                                                    week), None
    except Exception as exc:                                # noqa: BLE001
        # Caught here, where there is somewhere to put it. An empty list
        # and a failure are different facts and the brief now says which
        # one it is holding.
        stories = []
        stream_error = f"{type(exc).__name__}: {exc}"[:200]
    # Matchups he already included from the Inbox carry his selection as a
    # signal; the join is the candidate's roster ids, never its headline.
    slug_to_rid = {}
    if computed:
        slug_to_rid = {slug: t["roster_id"] for slug, t in computed["analysis"]["teams"].items()}
    selected_pairs = set()
    for c in candidates or []:
        if c.get("candidate_id") in included and c.get("category") == "matchup":
            rids = [slug_to_rid.get(t) for t in (c.get("teams") or [])]
            if all(r is not None for r in rids) and len(rids) == 2:
                selected_pairs.add(frozenset(rids))
    matchups = _matchup_rows(computed, profile, names, watch, selected_pairs)
    # A matchup he selected is a Commissioner choice, which is the one thing
    # this page may add to the ordering: it is editorial curation, not a
    # second scoring model. Everything else about the matchup -- including
    # its place in the list -- came from the shared stream above.
    selected_labels = {r["label"] for r in matchups if r.get("selected")}
    for st in stories:
        if st.get("kind") == "matchup" and any(
                lbl in st["headline"] for lbl in selected_labels):
            st["selected"] = True
    # takes with a reading, receipts on the record
    takes = []
    for t in storage.open_takes(league.slug, season):
        rec = t.get("recommended_status")
        label = takes_mod.STATUS_LABELS.get(rec, rec) if rec else None
        takes.append({"take_id": t["take_id"], "quote": t.get("quote") or "",
                      "subject": t.get("subject"), "context": t.get("context"),
                      "reading": label, "status": t.get("status")})
    receipts = []
    try:
        from leaguepage import config as _cfg
        from leaguepage.receipts import live_receipts
        from leaguepage.site_build import _load_snapshots

        snaps = _load_snapshots(league, _cfg.PUBLISHED_DIR)
        for r in live_receipts(storage, league, season, week or 0, snaps, resolved)[:3]:
            receipts.append({"quote": r.get("quote"), "status": r.get("status"),
                             "subject": (r.get("subject_name") or names.get(r.get("subject_roster_id"))
                                         or r.get("subject") or "the league"),
                             "issue": r.get("issue_label")})
    except Exception:
        pass
    # No re-sort. `significance.rank` already ordered this and documents
    # its tiebreak as (-score, category, item_id) so the order is stable
    # and testable; sorting again on (-score, headline) quietly replaced
    # that with an alphabetical one, and the per-kind cap then turned a
    # tie-order difference into a different set of stories. The page
    # that says in bold that it does not rank was deciding the order
    # that reaches PREP.md.
    top, per_kind, capped = [], {}, []
    for st in stories:
        if per_kind.get(st["kind"], 0) >= PER_KIND_CAP:
            # Named, not vanished. Two surfaces disagreeing about what the
            # week is about is the thing this pipeline set out to stop, and
            # a cap nobody is told about is the same disagreement moved to
            # a different place: an undecided Strong item sat at rank 3 of
            # the Inbox and was simply not in the document the authoring
            # session reads.
            capped.append(st)
            continue
        per_kind[st["kind"]] = per_kind.get(st["kind"], 0) + 1
        top.append(st)
        if len(top) >= TOP_STORIES:
            break
    # What the cut left behind that the Inbox would still be showing him
    # under an open heading.
    held_back = [s for s in capped
                 if s["score"] >= 60 and s.get("horizon") == "current"][:4]

    # --- QA, coherence, gates
    try:
        qa = pubqa.check_issue(storage, league, season, issue_key, base_dir=base_dir, week=week)
    except Exception:
        qa = {"blockers": [], "warnings": [], "groups": []}
    all_findings = (qa.get("blockers") or []) + (qa.get("warnings") or [])
    collisions = [f for f in all_findings if f.get("category") in ("coherence",)
                  or f.get("title") in ("Player attributed to the wrong roster",
                                        "Team named by a name the paper does not use")]
    freshness = [f for f in all_findings if f.get("category") == "freshness"]
    try:
        assembled = assemble_issue(storage, league, season, issue_key, base_dir=base_dir, week=week)
        gate_warnings = list(assembled.get("warnings") or [])
    except Exception as exc:
        gate_warnings = [str(exc)]
    try:
        identity = [f for f in identity_audit.audit_league(storage, league)]
        identity = [f.as_dict() if hasattr(f, "as_dict") else f for f in identity]
    except Exception:
        identity = []

    # --- data watch
    src_name, src_age = _reference_age(league)
    unnamed = [rid for rid, v in resolved.items() if v["name"] is None]
    from leaguepage.nfl_schedule import describe_source, teams_on_bye

    byes = teams_on_bye(season, week) if week else None
    data_watch = []
    # Every source, from the one reader that knows about all of them. This
    # listed the reference board alone, so the page he reads immediately
    # before writing said his only data problem was a stale ADP snapshot
    # while the Sleeper payload behind every number in the brief was six
    # days old and the players dictionary older still.
    try:
        from leaguepage import source_health

        for row in source_health.report(storage, league, season, week)["rows"]:
            if row["state"] == source_health.CURRENT:
                continue
            data_watch.append(f"{row['name'].lower()}: {row['ago']}"
                              f" — {row['state'].upper()}"
                              + (f" ({row['detail']})" if row.get("detail") else ""))
    except Exception as exc:                                # noqa: BLE001
        data_watch.append(f"source health unavailable: {type(exc).__name__}")
    # The verdict on this board comes from the table above; what this
    # line adds is which board, by name, which the prose needs in order
    # to attribute a rank.
    if src_name:
        data_watch.append(f"reference ranks: {src_name}"
                          + (f", {src_age} days old" if src_age is not None else ""))
    else:
        data_watch.append("reference ranks: none on file")
    data_watch.append("projections: none on file (Sleeper's public API publishes none); "
                      "nothing here is a projection")
    data_watch.append(f"basis for player values: {profile.get('stage')}"
                      + (" — preseason evidence is the only evidence in week 1" if week == 1 else ""))
    if byes is None:
        data_watch.append("byes: no schedule on file for this season")
    elif byes:
        data_watch.append(f"byes this week: {', '.join(sorted(byes))} ({describe_source(season)})")
    else:
        data_watch.append(f"byes: none this week ({describe_source(season)})")
    data_watch += [f"unnamed roster: {rid}" for rid in unnamed]
    data_watch += [f"identity: {f.get('code')} — {f.get('detail') or f.get('title')}" for f in identity][:4]
    data_watch += watch[:8]
    data_watch += [f"freshness: {f.get('title')} ({f.get('module_key')})" for f in freshness][:4]

    # --- continuity
    prior_power = []
    if week and week >= 2:
        prev = {p["roster_id"]: p.get("rank") for p in storage.get_power_rankings(league.slug, season, f"week-{week-1:02d}")}
        cur = {p["roster_id"]: p.get("rank") for p in storage.get_power_rankings(league.slug, season, issue_key)}
        for rid, r in cur.items():
            if r and prev.get(rid) and abs(prev[rid] - r) >= 3:
                prior_power.append(f"{names.get(rid, rid)}: #{prev[rid]} → #{r}")
    prior_hardware = []
    if week and week >= 2:
        for key, d in storage.get_award_decisions(league.slug, season, f"week-{week-1:02d}").items():
            if d.get("decision") in ("awarded", "manual"):
                prior_hardware.append(f"{key}: {d.get('winner') or '(winner not recorded)'}")

    # --- scorecard
    n_matchups = len(matchups)
    specific = sum(1 for r in matchups if not r["boring"])
    # The band, not a number calibrated to a scale that no longer
    # exists. `>= 50` was a threshold from the hand-rolled 40-100
    # formulas; against significance scores carrying two penalties it
    # had the Desk report "0 strong stories surfaced" directly above
    # five printed top stories.
    strong_stories = [s for s in top
                      if s.get("band") in ("Lead story", "Strong")]
    scorecard = {
        "Editorial focus": (f"BROKEN — the story stream did not build: {stream_error}"
                            if stream_error
                            else f"strong — {len(strong_stories)} strong stories, "
                            f"{len(included)} included from the Change Inbox"
                            if len(strong_stories) >= 3 and included
                            else f"review — {len(strong_stories)} strong stories surfaced, "
                                 f"{len(included)} included from the Change Inbox"),
        "Evidence freshness": ("current" if (src_age is None or src_age <= REFERENCE_STALE_DAYS)
                               and not freshness
                               else "review — " + "; ".join(
                                   ([f"reference ranks {src_age} days old"] if src_age and src_age > REFERENCE_STALE_DAYS else [])
                                   + [f"{len(freshness)} freshness finding(s)"] if freshness else
                                   [f"reference ranks {src_age} days old"])),
        "Matchup specificity": (f"strong — {specific} of {n_matchups} have something beyond the baseline"
                                if n_matchups and specific * 2 >= n_matchups
                                else f"thin — {specific} of {n_matchups} have anything beyond the baseline"),
        "Cross-section overlap": "clean" if not collisions else f"{len(collisions)} review item(s)",
        "Continuity": f"{len(takes) + len(receipts) + len(prior_power) + len(prior_hardware)} follow-up(s) found",
        "Fact QA": ("blocked — " + str(len(qa.get("blockers") or [])) + " blocker(s)" if qa.get("blockers")
                    else ("clean" if not qa.get("warnings") else f"{len(qa.get('warnings'))} warning(s)")),
        "Publication gates": "ready" if not gate_warnings else f"blocked — {len(gate_warnings)} from assembly",
    }
    return {
        "league": league.display_name, "season": season, "issue_key": issue_key, "week": week,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "scorecard": scorecard, "top_stories": top, "held_back": held_back,
        "stream_error": stream_error,
        "matchups": matchups[:MATCHUPS_TO_WATCH],
        "market": reviewed[:6], "takes": takes[:6], "receipts": receipts,
        "prior_power": prior_power[:6], "prior_hardware": prior_hardware,
        "collisions": collisions[:8], "data_watch": data_watch,
        "gate_warnings": gate_warnings[:6],
        "source_note": (f"one reference source on file ({src_name}); disagreement between "
                        f"sources cannot be measured until a second is imported"
                        if src_name else "no reference source on file"),
    }


# ------------------------------------------------------------------- render

def render_brief(d: dict) -> str:
    a = []
    a.append(f"# Editorial Command Brief — {d['league']} {d['season']} {d['issue_key']}")
    a.append("")
    a.append("Private. Deterministic. Every line names its evidence; nothing here is")
    a.append("a recommendation to publish and nothing here reaches a reader.")
    a.append("")
    a.append("## SCORECARD")
    a.append("")
    for k, v in d["scorecard"].items():
        a.append(f"- {k}: {v}")
    a.append("")
    a.append("## TOP STORIES")
    a.append("")
    if d.get("stream_error"):
        a.append(f"- **THE STORY STREAM FAILED TO BUILD**: {d['stream_error']}. "
                 "This is not a quiet week; it is a broken read. Do not "
                 "write around it — fix the read and regenerate.")
    elif not d["top_stories"]:
        a.append("- nothing above the noise floor this week; say so rather than inflate a line")
    for i, s in enumerate(d["top_stories"], 1):
        a.append(f"{i}. **{s['headline']}**  ({s['kind']}, {s['score']}"
                 + (", included from the Inbox" if s.get("selected") else "")
                 + (f", {s['horizon']}" if s.get("horizon") != "current" else "") + ")")
        a.append(f"   why: {s['why']}{_horizon_tag(s)}")
        if s["evidence"]:
            a.append(f"   evidence: {'; '.join(str(e) for e in s['evidence'][:4])}")
    a.append("")
    a.append("## MATCHUPS TO WATCH")
    a.append("")
    for r in d["matchups"]:
        head = f"- **{r['label']}** — {r['prominence'] or '?'} (CI {r['ci']}, SV {r['sv']})"
        a.append(head)
        if r["boring"]:
            a.append("  nothing beyond the baseline: keep it short, no manufactured angle")
            continue
        for w in r["why"]:
            a.append(f"  why: {w}")
        for g in r["mismatches"]:
            a.append(f"  mismatch: {g}")
        for w in r["availability"]:
            a.append(f"  availability: {w}")
        if r["angles"]:
            a.append(f"  strong angles on file: {r['angles']}")
    a.append("")
    a.append("## MARKET / ROSTER MOVEMENT")
    a.append("")
    if not d["market"]:
        a.append("- nothing flagged")
    for r in d["market"]:
        teams = " ↔ ".join(r["teams"]) if r.get("type") == "trade" else ", ".join(r["teams"])
        flags = "; ".join(f["label"] + (" (inferred)" if f.get("inferred") else "") for f in r["flags"])
        a.append(f"- **{teams}** — {r['line']} (wk {r['week']}"
                 + (f", {r['faab']} FAAB" if r.get("faab") else "") + f"): {flags}")
        if r.get("note"):
            a.append(f"  Commissioner: {r['note']}")
    a.append("")
    a.append("## SOURCE DISAGREEMENT")
    a.append("")
    a.append(f"- {d['source_note']}")
    a.append("")
    a.append("## CONTINUITY")
    a.append("")
    if not (d["takes"] or d["receipts"] or d["prior_power"] or d["prior_hardware"]):
        a.append("- nothing on the record yet")
    for t in d["takes"]:
        a.append(f"- take {t['take_id']} ({t.get('context') or 'undated'}; engine: {t['reading'] or 'no reading yet'}): "
                 f"\"{_clip(t['quote'], 120)}\"")
    for r in d["receipts"]:
        a.append(f"- receipt ({r['status']}) on {r['subject']}, from {r['issue']}: \"{_clip(r['quote'] or '', 120)}\"")
    for p in d["prior_power"]:
        a.append(f"- power movement since last week: {p}")
    for h in d["prior_hardware"]:
        a.append(f"- last week's hardware: {h}")
    a.append("")
    a.append("## EDITORIAL COLLISIONS")
    a.append("")
    if not d["collisions"]:
        a.append("- clean")
    for f in d["collisions"]:
        a.append(f"- {f.get('title')} [{f.get('module_key')}]: {f.get('detail')}")
    a.append("")
    a.append("## DATA WATCH")
    a.append("")
    for w in d["data_watch"]:
        a.append(f"- {w}")
    if d["gate_warnings"]:
        a.append("")
        a.append("## PUBLICATION GATES")
        a.append("")
        for w in d["gate_warnings"]:
            a.append(f"- {w}")
    a.append("")
    a.append(f"_generated {d['generated_at']}_")
    a.append("")
    return "\n".join(a)


def _horizon_tag(s: dict) -> str:
    """How a story's week reads in a document, when it is not this one.

    A covered week's story is legitimate Lowdown material -- the callback
    is often the point -- but it has to arrive saying so. Without this a
    week-1 upset whose issue shipped a fortnight ago was written into
    PREP.md as one of "the week's stories", with the week visible only as
    a digit buried inside a Sleeper evidence id.
    """
    h, wk = s.get("horizon"), s.get("week")
    if h == "historical":
        return f" [week {wk}, already published]" if wk else " [already published]"
    if h == "recent":
        return f" [week {wk}, not yet covered]" if wk else " [an earlier week]"
    return ""


def top_story_lines(d: dict) -> list[str]:
    """The stories as Lowdown ammunition, for PREP.md."""
    out = ["## Top stories (Editorial Command Brief — deterministic, evidence attached)", ""]
    if d.get("stream_error"):
        out.append(f"- **THE STORY STREAM FAILED TO BUILD**: {d['stream_error']}. "
                   "Nothing below is a statement about the week.")
    elif not d["top_stories"]:
        out.append("- nothing above the noise floor this week")
    for s in d["top_stories"]:
        out.append(f"- {s['headline']}{_horizon_tag(s)} — {s['why']}")
        if s["evidence"]:
            out.append(f"  - evidence: {'; '.join(str(e) for e in s['evidence'][:3])}")
    if d.get("held_back"):
        out.append("")
        out.append("Also open in the Change Inbox, held out of the list above "
                   "by the per-kind cap:")
        for s in d["held_back"]:
            out.append(f"- {s['headline']}{_horizon_tag(s)} — {s['why']}")
    return out


def build_command_brief(storage: Storage, league: League, season: str, issue_key: str,
                        *, candidates: list[dict] | None = None,
                        base_dir: Path | None = None) -> tuple[Path, dict]:
    d = brief_data(storage, league, season, issue_key, candidates=candidates, base_dir=base_dir)
    idir = issue_dir(league, season, issue_key, base_dir)
    idir.mkdir(parents=True, exist_ok=True)
    path = idir / "COMMAND_BRIEF.md"
    path.write_text(render_brief(d), encoding="utf-8")
    return path, d
