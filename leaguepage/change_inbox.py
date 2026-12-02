"""Commissioner Change Inbox — "what changed since my last sync?"

The Desk already computes plenty. What it never did was tell the commissioner
where to look after pressing Sync, which meant opening five pages and diffing
them by eye. This module answers that in one screen.

Two halves:

* **Change detection.** Every sync stores a compact snapshot of league state
  (`sync_snapshots`). Comparing the current snapshot against the baseline
  yields typed items that carry BEFORE and AFTER, not just a headline, because
  "moved from 8th to 3rd" is the story and "3rd" is only a fact.
* **Merge and rank.** Change items join the existing weekly story candidates
  (`weekly_signals.weekly_story_candidates`, which already aggregates matchup
  interest, results, force flow, tracks/fades, black box, takes, coalitions
  and analytics deltas) and the whole set is scored by `significance`.

Deliberately reused rather than rebuilt: decisions live in `story_decisions`,
which has carried include/ignore/save plus a destination route since the Story
Board shipped. Add to Issue, Ignore This Week and Save for Later are those
three values, so an inbox decision is the same decision the issue builder and
the authoring briefs already read. No second decision store exists.

Everything here is private. Nothing in this module reaches `dist/`.
"""
from __future__ import annotations

import re

from leaguepage.config import League, week_of
from leaguepage.matchup_analysis import faab_cost
from leaguepage.storage import Storage

# A change has to clear its category's floor to become an item at all. Scoring
# a trivial change low is not enough: the inbox has to be short, so noise is
# dropped before it can accumulate small positives.
FLOORS = {
    "standings_rank": 2,       # places moved
    "playoff_odds": 0.08,      # absolute probability change
    "positional_rank": 3,      # places moved in a positional room
    "faab_share": 0.15,        # share of the waiver budget
    # The STORY floor: from here a result is a Blowout item worth triaging.
    # matchup_research.BLOWOUT_LABEL_MARGIN (40) is the descriptive label
    # for a past meeting and weekly_awards' Mercy Rule floor is 20; each
    # answers a different question and none is the other's drift.
    "margin_blowout": 35.0,    # points
    "margin_narrow": 5.0,      # points
}

# Denominators that turn a raw change into a 0..1 magnitude inside its own
# category, so categories are comparable without any of them being hardcoded
# as automatically important.
SCALES = {
    "playoff_odds": 0.50,      # a 50-point swing is a full-scale event
    "margin_blowout": 70.0,
    "score_extreme": 40.0,     # points beyond the previous season extreme
}

# Destinations offered on an inbox item. One vocabulary, so every surface
# writes the same story_decisions.route.
ROUTE_CHOICES = [
    ("lowdown", "Lowdown"), ("matchup", "Matchup"), ("awards", "Award consideration"),
    ("tracks", "Tracks of Interest"), ("fades", "Fades"),
    ("force-flow", "Force Flow"), ("black-box", "Black Box"),
    ("false-assumptions", "False Assumptions"), ("custom", "Custom section"),
]
SURFEIT_ONLY_ROUTES = {"false-assumptions"}


def anchor_for(league_slug: str, item_id: str) -> str:
    """A fragment-safe, league-scoped id for one inbox row.

    `item_id` is a storage key, not a URL part. Twelve of the fifty-four
    live rows carry spaces and parentheses -- "txn:Week 1: Drew Lock
    (waiver)" -- which are not legal in an HTML id and do not survive an
    unencoded fragment. And two ids exist in BOTH leagues
    ("change:upset:1:5"), so the unfiltered board would emit each of them
    twice; the slug carries the league for that reason.
    """
    tail = _NOT_ID_RE.sub("-", item_id.lower()).strip("-") or "x"
    return f"{league_slug}-{tail}"


_NOT_ID_RE = re.compile(r"[^a-z0-9]+")

CATEGORY_SECTIONS = {
    "result": ["lowdown", "ctp"],
    "standings": ["lowdown", "tracks"],
    "playoff": ["lowdown", "tracks", "intel"],
    "strength": ["tracks", "forceflow"],
    "transaction": ["forceflow", "tracks"],
    "record": ["blackbox", "lowdown"],
    "receipt": ["false-assumptions", "lowdown"],
    "matchup": ["ctp", "lowdown"],
}


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def ordinal(n) -> str:
    """1st/2nd/3rd/11th. Standings copy is read by a person, so "2th" is a bug."""
    n = int(n)
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def published_weeks(league: League, season: str) -> set[int]:
    """The weeks whose issue has shipped.

    Read off the published directory rather than the issues table, because
    the snapshot on disk is the thing that is actually public: a row can say
    published while the file it points at was never written, and the reader
    only ever sees the file.

    Which means the file has to be read, not just counted. Checking the
    name alone was a weaker guarantee than the docstring claimed, and it
    put this function and the site build on opposite sides of the same
    failure: `publish_assembled_issue` writes with a plain `write_text`,
    so a crash or a full disk leaves a truncated file behind, and that
    file closed the week for the ranker while `site_build` could not
    render the issue at all.
    """
    import json

    from leaguepage.config import PUBLISHED_DIR

    out: set[int] = set()
    root = PUBLISHED_DIR / league.slug / season
    if not root.exists():
        return out
    for p in root.glob("week-*.json"):
        # `week-02.json` or a correction `week-02.r2.json`: the key is the
        # stem before the revision suffix, and the key says the week.
        wk = week_of(p.stem.split(".r", 1)[0])
        if wk is None:
            continue
        try:
            snap = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(snap, dict) and snap.get("published_at"):
            out.add(wk)
    return out


def signal_items(storage: Storage, league: League, season: str, week: int,
                 names: dict[int, str]) -> list[dict]:
    """Roster construction and starter availability, as ranked items.

    Returned with the watch list dropped: that is a Brief presentation
    concern, and the Brief recomputes it for itself. Failures are swallowed
    because a missing reference board or NFL schedule must not empty the
    whole inbox -- the same posture the candidate stream already takes.
    """
    from leaguepage.story_signals import (availability_items, construction_items,
                                          cutline_item, draft_items, form_items)

    from leaguepage.matchup_analysis import weekly_scores

    # The same weeks_played the standings and the snapshot use. Profiling
    # at the default of zero read every room off preseason consensus once
    # the season had started: a second definition of room strength, on
    # the board beside the first.
    scores = weekly_scores(storage, league.league_id, week)
    weeks_played = max((len(v) for v in scores.values()), default=0)
    out: list[dict] = []
    try:
        from leaguepage.team_analytics import positional_profile

        profile = positional_profile(storage, league, weeks_played=weeks_played)
        positions = (storage.get_league(league.league_id) or {}).get("roster_positions") or []
        superflex = any(p in ("SUPER_FLEX", "SUPERFLEX", "QB/RB/WR/TE") for p in positions)
        starters = {pos: positions.count(pos) for pos in set(positions)}
        out += construction_items(profile, names, superflex=superflex, starters=starters)
        out += availability_items(storage, league, week, profile, names, season)[0]
    except Exception:
        pass
    # The three families the front page used to score for itself. Each
    # fails alone, for the same reason as above.
    try:
        from leaguepage.team_analytics import recent_form

        out += form_items(recent_form(storage, league, week), names)
    except Exception:
        pass
    try:
        from leaguepage.team_analytics import playoff_outlook

        cut = cutline_item(playoff_outlook(storage, league, week), names)
        if cut:
            out.append(cut)
    except Exception:
        pass
    try:
        from leaguepage.adp import load_adp_for_league
        from leaguepage.draft_analysis import analyze_league_draft
        out += draft_items(analyze_league_draft(storage, league, managers={},
                                                adp=load_adp_for_league(league)),
                           names, weeks_played=weeks_played)
    except Exception:
        pass
    return out


# ------------------------------------------------------------- state capture

def capture_state(storage: Storage, league: League, season: str, week: int,
                  *, profile: dict | None = None, outlook: dict | None = None) -> dict:
    """A compact, JSON-safe picture of everything the inbox can diff.

    `profile` and `outlook` are accepted so a caller that already computed
    them (the sync job does) pays for them once."""
    from leaguepage.matchup_analysis import (
        COMPLETE, all_play, derived_records, week_states, weekly_scores,
    )
    from leaguepage.team_analytics import playoff_outlook, positional_profile, scoring_streaks

    scores = weekly_scores(storage, league.league_id, max(week, 1))
    weeks_played = max((len(v) for v in scores.values()), default=0)
    profile = profile or positional_profile(storage, league, weeks_played=weeks_played)
    outlook = outlook if outlook is not None else playoff_outlook(storage, league, max(week, 1))

    rosters = storage.get_rosters(league.league_id)
    # The same records the standings table and the snapshot use. This read
    # Sleeper's counter, so the order stored here and the order stored by
    # team_analytics.record_snapshot for the same league-week disagreed
    # about two Disco rosters, under the 2-slot floor that hid it.
    recs = derived_records(storage, league.league_id, max(week, 1))
    order = sorted(recs, key=lambda rid: (-recs[rid]["wins"], -recs[rid]["fpts"]))
    ap = all_play(scores)

    results: dict[str, list] = {}
    # A result is a finished game. A week under way -- Thursday night,
    # Sunday afternoon -- has scores on some rosters and 0.00 on the rest,
    # and pairing those reported "Upset: X beat Y" over a game Y had not
    # played yet.
    states = week_states(storage, league.league_id, max(week, 1))
    for wk in range(1, max(week, 1) + 1):
        if states.get(wk) != COMPLETE:
            continue
        rows = [r for r in storage.get_matchups(league.league_id, wk)
                if r.get("matchup_id") is not None]
        by_mid: dict[int, list] = {}
        for r in rows:
            by_mid.setdefault(r["matchup_id"], []).append(r)
        for mid, pair in by_mid.items():
            if len(pair) != 2:
                continue
            a, b = pair
            pa, pb = float(a.get("points") or 0), float(b.get("points") or 0)
            if pa <= 0 and pb <= 0:
                continue  # not played yet
            results[f"{wk}:{mid}"] = [a["roster_id"], round(pa, 2),
                                      b["roster_id"], round(pb, 2)]

    tx_ids = []
    for wk in range(1, max(week, 1) + 1):
        for t in storage.get_transactions(league.league_id, wk):
            if t.get("status") == "complete" and t.get("transaction_id"):
                tx_ids.append(str(t["transaction_id"]))

    all_pts = [p for rows in scores.values() for _, p in rows]
    return {
        "week": int(week),
        "weeks_played": weeks_played,
        "n_teams": len(rosters),
        "standings": {str(rid): i + 1 for i, rid in enumerate(order)},
        "records": {str(rid): [recs[rid]["wins"], recs[rid]["losses"]] for rid in recs},
        "points_for": {str(rid): round(recs[rid]["fpts"], 2) for rid in recs},
        "all_play": {str(rid): [v["wins"], v["losses"]] for rid, v in ap.items()},
        "playoff": ({str(rid): round(t["odds"], 4) for rid, t in outlook["teams"].items()}
                    if "teams" in outlook else None),
        "playoff_spots": outlook.get("playoff_teams"),
        "positional_ranks": {pos: {str(rid): r for rid, r in profile["ranks"][pos].items()}
                             for pos in profile["positions"]},
        "streaks": {str(rid): [v["kind"], v["length"]]
                    for rid, v in scoring_streaks(storage, league, max(week, 1)).items()},
        "results": results,
        "transactions": sorted(tx_ids),
        "high_score": round(max(all_pts), 2) if all_pts else None,
        "low_score": round(min(all_pts), 2) if all_pts else None,
    }


def record(storage: Storage, league: League, season: str, week: int,
           **kwargs) -> dict | None:
    """Capture and store. Returns the stored snapshot, or None when this sync
    changed nothing."""
    payload = capture_state(storage, league, season, week, **kwargs)
    return storage.record_sync_snapshot(league_slug=league.slug, season=season,
                                        week=week, payload=payload)


# Why a reader would care, as opposed to why the ranker ranked it. `explain`
# answers the second question well and the first not at all: "+12 standings
# or playoff consequence (50%)" is a scoring line, and 50% is not a reason.
MATTERS = {
    "result": "Results are the only thing the standings are made of.",
    "standings": "The table is what everyone checks first.",
    "playoff": "This moves who is actually going to be playing in December.",
    "strength": "Roster construction is the thing that keeps producing "
                "results after this week.",
    "transaction": "Somebody spent something to change their team.",
    "record": "A season mark is the kind of thing the Black Box exists for.",
    "receipt": "A published claim has moved, one way or the other.",
    "matchup": "This is a game somebody will want previewed.",
}


def _matters(item: dict) -> str:
    """One sentence on why this is worth a reader's attention."""
    if item.get("consequence_label"):
        return f"{MATTERS.get(item.get('category'), '')} {item['consequence_label'].capitalize()}.".strip()
    return MATTERS.get(item.get("category"), "")


# ------------------------------------------------------------ change items

def _item(item_id, category, headline, *, what_changed, before=None, after=None,
          magnitude=0.0, teams=None, roster_ids=None, facts=None, evidence=None,
          **signals) -> dict:
    return {
        "item_id": item_id, "category": category, "headline": headline,
        "what_changed": what_changed, "before": before, "after": after,
        "magnitude": _clamp01(magnitude),
        # Who it is about, as roster ids. `teams` is the display names for
        # the row; this is the identity the public page links and rules on.
        "teams": teams or [], "roster_ids": [int(r) for r in (roster_ids or [])],
        "facts": facts or [], "evidence": evidence or [],
        "sections": CATEGORY_SECTIONS.get(category, ["lowdown"]),
        "source": "change",
        **signals,
    }


def _names(storage: Storage, league: League) -> dict[int, str]:
    from leaguepage.team_names import resolve_public_names

    return {rid: (v["name"] or f"Roster {rid}")
            for rid, v in resolve_public_names(storage, league).items()}


def _get(d, rid):
    if not d:
        return None
    return d.get(str(rid), d.get(rid))


def diff_snapshots(before: dict, after: dict, names: dict[int, str],
                   *, league_id: str = "") -> list[dict]:
    """Typed change items with before/after. Only material changes survive:
    each category has a floor in FLOORS, applied here rather than downstream,
    because a short inbox is the product."""
    items: list[dict] = []
    n = max(2, after.get("n_teams") or 12)
    spread = n - 1

    def nm(rid):
        return names.get(int(rid), f"Roster {rid}")

    # ---- results that completed since the baseline
    new_results = {k: v for k, v in (after.get("results") or {}).items()
                   if k not in (before.get("results") or {})}
    b_stand = before.get("standings") or {}
    # Seeds mean nothing before a game has been played: the standings at
    # 0-0 are roster-id order, so "was 8th going in" would be a fact about
    # Sleeper's numbering. Blowouts and photo finishes need no seed.
    # Nor are they "going in" when the baseline is older than the week
    # before the game. Ten unpublished weeks put a week-12 upset against
    # week-1 standings, and a team that was 12th in September was not 12th
    # going into week 12.
    before_played = before.get("weeks_played") or 0

    def seeds_meaningful(game_week: int) -> bool:
        return before_played > 0 and before_played >= game_week - 1

    for key, (rid_a, pts_a, rid_b, pts_b) in sorted(new_results.items()):
        if pts_a <= 0 or pts_b <= 0:
            # A side at 0.00 has not played. `capture_state` no longer
            # stores such a pair, but a snapshot stored before it learned
            # that is the baseline until the next sync, and this is the
            # line that read one as a 59.82-point blowout.
            continue
        wk = key.split(":")[0]
        win_rid, win_pts, lose_rid, lose_pts = (
            (rid_a, pts_a, rid_b, pts_b) if pts_a >= pts_b else (rid_b, pts_b, rid_a, pts_a))
        margin = round(win_pts - lose_pts, 2)
        ev = [f"sleeper:matchup:{league_id}:{wk}:{key.split(':')[1]}"] if league_id else []
        seed_w, seed_l = _get(b_stand, win_rid), _get(b_stand, lose_rid)
        # upset: the lower-seeded team won, scaled by the seed gap it closed
        if seeds_meaningful(int(wk)) and seed_w and seed_l and seed_w - seed_l >= 2:
            gap = seed_w - seed_l
            items.append(_item(
                f"change:upset:{key}", "result",
                f"Upset: {nm(win_rid)} beat {nm(lose_rid)}",
                what_changed=f"{nm(win_rid)} was {ordinal(seed_w)} going in and won by {margin:g}",
                before=f"{nm(win_rid)} {ordinal(seed_w)}, {nm(lose_rid)} {ordinal(seed_l)}",
                after=f"{nm(win_rid)} {win_pts:g}, {nm(lose_rid)} {lose_pts:g}",
                magnitude=_clamp01(gap / spread + 0.25), teams=[nm(win_rid), nm(lose_rid)], roster_ids=[win_rid, lose_rid],
                facts=[f"Week {wk}: {win_pts:g} to {lose_pts:g}."], evidence=ev,
                # An upset is rare by construction -- that is what the word
                # means -- and it matters more the higher the team that lost.
                # A fixed 0.5 consequence had a nine-seed beating a three-seed
                # scoring below a bench-piece trade, and filed as Minor.
                consequence=_clamp01(0.35 + 0.65 * (1 - (seed_l - 1) / spread)),
                consequence_label=f"the {ordinal(seed_l)} seed lost",
                rarity=_clamp01(0.3 + gap / spread),
                rarity_label=f"{gap} seeds of upset",
                expectation=_clamp01(gap / spread),
                expectation_label=f"{gap} seeds of upset",
                week=int(wk), covered_week=int(wk) + 1,
                magnitude_label=f"{gap} seeds"))
        if margin >= FLOORS["margin_blowout"]:
            items.append(_item(
                f"change:blowout:{key}", "result",
                f"Blowout: {nm(win_rid)} by {margin:g}",
                what_changed=f"{margin:g}-point margin",
                before=None, after=f"{win_pts:g} to {lose_pts:g}",
                magnitude=margin / SCALES["margin_blowout"],
                teams=[nm(win_rid), nm(lose_rid)], roster_ids=[win_rid, lose_rid],
                facts=[f"Week {wk} margin of {margin:g}."], evidence=ev,
                rarity=_clamp01((margin - FLOORS["margin_blowout"]) / 40.0),
                week=int(wk), covered_week=int(wk) + 1,
                magnitude_label=f"{margin:g} points"))
        elif margin <= FLOORS["margin_narrow"]:
            items.append(_item(
                f"change:narrow:{key}", "result",
                f"Photo finish: {nm(win_rid)} by {margin:g}",
                what_changed=f"decided by {margin:g}",
                before=None, after=f"{win_pts:g} to {lose_pts:g}",
                magnitude=(FLOORS["margin_narrow"] - margin) / FLOORS["margin_narrow"],
                teams=[nm(win_rid), nm(lose_rid)], roster_ids=[win_rid, lose_rid],
                facts=[f"Week {wk} margin of {margin:g}."], evidence=ev,
                rarity=0.4, week=int(wk), covered_week=int(wk) + 1,
                magnitude_label=f"{margin:g}-point margin"))

    # ---- scoring extremes
    for kind, key, better in (("high", "high_score", True), ("low", "low_score", False)):
        b_val, a_val = before.get(key), after.get(key)
        if a_val is None or b_val is None or a_val == b_val:
            continue
        moved = (a_val > b_val) if better else (a_val < b_val)
        if not moved:
            continue
        delta = abs(a_val - b_val)
        holder = None
        for k, (ra, pa, rb, pb) in (after.get("results") or {}).items():
            for rid, pts in ((ra, pa), (rb, pb)):
                if abs(pts - a_val) < 0.01:
                    holder = rid
        items.append(_item(
            f"change:season-{kind}:{a_val}", "record",
            f"New season {kind} score: {nm(holder) if holder else 'a team'} at {a_val:g}",
            what_changed=f"season {kind} moved",
            before=f"{b_val:g}", after=f"{a_val:g}",
            magnitude=_clamp01(delta / SCALES["score_extreme"]),
            teams=[nm(holder)] if holder else [],
            roster_ids=[holder] if holder else [],
            facts=[f"Previous season {kind} was {b_val:g}."],
            rarity=0.8, rarity_label="a season record for this league",
            history=0.5, history_label="it goes in the Black Box",
            magnitude_label=f"{delta:g} points past the old mark"))

    # ---- standings movement.
    # Preseason standings are an arbitrary tiebreak among 0-0 teams, so a diff
    # against a baseline with no games played reports every team as having
    # "moved" and buries the week's actual story. Rank movement only means
    # something once both sides of the comparison have results behind them.
    a_stand = after.get("standings") or {}
    standings_meaningful = (before.get("weeks_played") or 0) > 0
    for rid_key, now in (a_stand.items() if standings_meaningful else []):
        then = _get(b_stand, rid_key)
        if not then or abs(now - then) < FLOORS["standings_rank"]:
            continue
        moved = then - now
        items.append(_item(
            f"change:standings:{rid_key}", "standings",
            f"{nm(rid_key)} moved {abs(moved)} places to {ordinal(now)}",
            what_changed=f"standings {ordinal(then)} to {ordinal(now)}",
            before=ordinal(then), after=ordinal(now),
            magnitude=abs(moved) / spread, teams=[nm(rid_key)], roster_ids=[rid_key],
            facts=[f"Record now {'-'.join(str(x) for x in (_get(after.get('records'), rid_key) or []))}."],
            consequence=_clamp01(abs(moved) / spread + (0.4 if now <= 3 or now >= n - 2 else 0)),
            magnitude_label=f"{abs(moved)} places"))
    # leadership and cellar changes are their own story, not a rank delta
    slots = ((1, "first place", "standings"), (n, "last place", "standings"))
    for slot, label, cat in (slots if standings_meaningful else ()):
        b_who = next((r for r, v in b_stand.items() if v == slot), None)
        a_who = next((r for r, v in a_stand.items() if v == slot), None)
        if b_who and a_who and b_who != a_who:
            items.append(_item(
                f"change:{'leader' if slot == 1 else 'cellar'}", cat,
                f"New {label}: {nm(a_who)}",
                what_changed=f"{label} changed hands",
                before=nm(b_who), after=nm(a_who),
                magnitude=0.8 if slot == 1 else 0.45,
                teams=[nm(a_who), nm(b_who)], roster_ids=[a_who, b_who],
                facts=[f"{nm(b_who)} held {label} at the last sync."],
                consequence=0.9 if slot == 1 else 0.3,
                rarity=0.5, magnitude_label=f"{label} changed hands"))

    # ---- playoff outlook
    b_odds, a_odds = before.get("playoff"), after.get("playoff")
    if b_odds and a_odds:
        for rid_key, now in a_odds.items():
            then = _get(b_odds, rid_key)
            if then is None:
                continue
            delta = now - then
            clinched = now >= 0.99 and then < 0.99
            eliminated = now <= 0.01 and then > 0.01
            if abs(delta) < FLOORS["playoff_odds"] and not (clinched or eliminated):
                continue
            if clinched or eliminated:
                word = "clinched a playoff berth" if clinched else "was eliminated"
                items.append(_item(
                    f"change:playoff-{'clinch' if clinched else 'elim'}:{rid_key}",
                    "playoff", f"{nm(rid_key)} {word}",
                    what_changed=word, before=f"{then:.0%}", after=f"{now:.0%}",
                    magnitude=1.0, teams=[nm(rid_key)], roster_ids=[rid_key],
                    facts=[f"Playoff probability {then:.0%} to {now:.0%}."],
                    consequence=1.0, rarity=0.9,
                    consequence_label="the season's shape is now settled for this team",
                    magnitude_label="decisive"))
                continue
            items.append(_item(
                f"change:playoff:{rid_key}", "playoff",
                f"{nm(rid_key)} playoff odds {then:.0%} to {now:.0%}",
                what_changed=f"playoff probability {delta:+.0%}",
                before=f"{then:.0%}", after=f"{now:.0%}",
                magnitude=_clamp01(abs(delta) / SCALES["playoff_odds"]),
                teams=[nm(rid_key)], roster_ids=[rid_key],
                facts=[f"Moved {abs(delta):.0%} since the last reviewed sync."],
                consequence=_clamp01(abs(delta) / 0.3),
                magnitude_label=f"{abs(delta):.0%} probability"))

    # ---- positional strength
    for pos, ranks in (after.get("positional_ranks") or {}).items():
        b_ranks = (before.get("positional_ranks") or {}).get(pos) or {}
        for rid_key, now in ranks.items():
            then = _get(b_ranks, rid_key)
            if not then or abs(now - then) < FLOORS["positional_rank"]:
                continue
            moved = then - now
            direction = "strengthened" if moved > 0 else "weakened"
            items.append(_item(
                f"change:pos:{pos}:{rid_key}", "strength",
                f"{nm(rid_key)} {pos} room {direction}: #{then} to #{now}",
                what_changed=f"{pos} room #{then} to #{now}",
                before=f"#{then}", after=f"#{now}",
                magnitude=abs(moved) / spread, teams=[nm(rid_key)], roster_ids=[rid_key],
                facts=[f"{pos} room moved {abs(moved)} places among {n} teams."],
                consequence=0.35 if now >= n - 2 or now <= 2 else 0.15,
                magnitude_label=f"{abs(moved)} places at {pos}"))

    return items


# --------------------------------------------------------- transactions

def _starting_now(storage: Storage, league: League, current_week: int,
                  adds: dict, *, storage_names: dict[int, str]) -> str | None:
    """"…and he is starting this week", when that is true.

    The one consequence this product can actually compute from its own
    data: the current week's lineup is synced, so whether a player a move
    brought in is in it is a fact rather than an inference. Returns the
    sentence, or None -- never a guess.
    """
    if not adds or not current_week:
        return None
    rows = storage.get_matchups(league.league_id, current_week) or []
    # Per roster, not pooled. Pooled, this fired whenever ANY team started
    # a player the move had touched, and then printed the roster from the
    # transaction rather than the one actually starting him -- routine
    # waiver churn (claimed in week N-1, dropped, picked up by somebody
    # else) producing a sentence that attributed a player to the wrong
    # team, which is the exact defect the pipeline's own QA list names.
    # It was worse than a wrong sentence: `live_consequence` is what keeps
    # a closed week's item at full score, so a false one bought a covered
    # transaction immunity from the demotion.
    starters = {r.get("roster_id"): {str(p) for p in (r.get("starters") or [])}
                for r in rows}
    if not any(starters.values()):
        return None
    named = []
    for pid, rid in adds.items():
        if str(pid) in starters.get(rid, ()):
            p = storage.get_player(pid) or {}
            named.append(f"{p.get('full_name') or pid} "
                         f"({storage_names.get(rid, f'Roster {rid}')})")
    if not named:
        return None
    who = ", ".join(sorted(named)[:2])
    return f"{who} is in this week's starting lineup"


def transaction_items(storage: Storage, league: League, before: dict, after: dict,
                      names: dict[int, str], *, current_week: int = 0) -> list[dict]:
    """New completed transactions since the baseline, with cost and intent."""
    seen = set(before.get("transactions") or [])
    fresh = [t for t in (after.get("transactions") or []) if t not in seen]
    if not fresh:
        return []
    budget = float((storage.get_league(league.league_id) or {})
                   .get("settings", {}).get("waiver_budget") or 100)
    wanted = set(fresh)
    out = []
    for wk in range(1, max(after.get("week") or 1, 1) + 1):
        for t in storage.get_transactions(league.league_id, wk):
            tid = str(t.get("transaction_id") or "")
            if tid not in wanted or t.get("status") != "complete":
                continue
            # A claim's price is in settings.waiver_bid; waiver_budget is
            # budget moving between teams in a trade. Reading only the
            # second made every waiver claim free, so a 45%-of-budget claim
            # was filtered out as a routine add/drop and never reached the
            # Commissioner.
            faab = faab_cost(t)
            share = faab / budget if budget else 0.0
            is_trade = t.get("type") == "trade"
            if share < FLOORS["faab_share"] and not is_trade:
                continue  # routine add/drop never reaches the inbox
            adds, teams = [], []
            for pid, rid in (t.get("adds") or {}).items():
                p = storage.get_player(pid) or {}
                adds.append(p.get("full_name") or pid)
                teams.append(names.get(rid, f"Roster {rid}"))
            label = "Trade" if is_trade else f"Waiver claim for {faab} FAAB"
            # A move made in a closed week is still this week's story when
            # the player it brought in is in a starting lineup now. That is
            # the difference between "he claimed Drew Lock a fortnight ago"
            # and "the quarterback he paid 25 FAAB for starts today".
            live = _starting_now(storage, league, current_week, t.get("adds") or {},
                                 storage_names=names) if wk < current_week else None
            # Whose move it was, first. The de-dupe keeps THIS row over
            # the force-flow candidate because this one carries the FAAB
            # share and a before/after -- but the fix that put the
            # manager in the headline landed on the row being dropped,
            # so the merge was choosing the better-scored row and the
            # worse-named one. "Waiver claim for 25 FAAB: Drew Lock"
            # does not say who paid.
            who = ", ".join(sorted(set(teams))[:2])
            what = ", ".join(sorted(set(adds))[:3]) or "roster move"
            out.append(_item(
                f"change:txn:{tid}", "transaction",
                f"{who} \u00b7 {label}: {what}" if who else f"{label}: {what}",
                what_changed=label,
                before=None,
                after=f"{', '.join(sorted(set(teams)))} added {', '.join(sorted(set(adds))[:3])}",
                # A trade is not important because it is a trade. It is
                # important when it moves real players or costs real money,
                # so the old floor of 0.55 on every trade -- which put a
                # bench-piece swap above a three-seed upset -- is gone.
                magnitude=_clamp01(max(share, 0.30 + 0.08 * len(set(adds))
                                       if is_trade else 0.0)),
                teams=sorted(set(teams)),
                roster_ids=sorted({int(r) for r in (t.get('adds') or {}).values()}),
                facts=[f"Week {wk} {t.get('type')}"
                       + (f", {faab} of a {budget:g} budget ({share:.0%})." if faab else ".")],
                evidence=[f"sleeper:transaction:{tid}"],
                # A zero-FAAB trade cost nothing in money. It cost players,
                # which is what magnitude above is measuring, so claiming a
                # cost here as well was scoring the same fact twice.
                cost=_clamp01(share),
                cost_label=(f"{share:.0%} of the waiver budget" if faab
                            else "no money changed hands"),
                week=wk, live_consequence=live,
                magnitude_label=(f"{share:.0%} of budget" if faab else "a trade")))
    return out


# ------------------------------------------------------------- receipts

def receipt_items(storage: Storage, league: League, after: dict,
                  names: dict[int, str]) -> list[dict]:
    """Open takes whose subject just did something. A take is only worth
    resurfacing when new evidence exists, so this reads the current state
    rather than the take table alone."""
    from leaguepage import takes as takes_mod

    from leaguepage.team_names import public_slugs

    # A take tracked before it carried a roster names its subject by slug.
    # The reverse lookup here used to run that slug against display names,
    # which a slug never is, so every such take reached the page with no
    # roster to link.
    by_slug = {v: k for k, v in public_slugs(storage, league).items()}
    out = []
    for t in storage.open_takes(league.slug):
        rid = t.get("subject_roster_id")
        if rid is None:
            rid = by_slug.get(t.get("subject") or "")
        name = names.get(rid) or t.get("subject_name") or t.get("subject") or "the league"
        rec_status = t.get("recommended_status")
        evidence_lines = t.get("evidence") or []
        # A tracked claim is only inbox-worthy once the engine has actually
        # leaned somewhere. An open take with nothing new to say is not news,
        # and putting it here every week would train him to skip the section.
        if rec_status not in (takes_mod.LEANING_RIGHT, takes_mod.LEANING_WRONG,
                              takes_mod.RESOLVED_RIGHT, takes_mod.RESOLVED_WRONG):
            continue
        if rec_status == t.get("status"):
            continue        # already ruled on; not a new decision for him
        direction = ("evidence supports it" if rec_status in
                     (takes_mod.LEANING_RIGHT, takes_mod.RESOLVED_RIGHT)
                     else "evidence is moving against it")
        pr = takes_mod.public_receipt(t, names=names)
        out.append(_item(
            f"change:receipt:{t['take_id']}", "receipt",
            f"Receipt ready on {name}",
            what_changed=direction,
            before=f"\"{(t.get('quote') or '')[:110]}\"",
            after=(evidence_lines[0] if evidence_lines else "current state available"),
            magnitude=0.65, teams=[name],
            facts=([f"Tracked in {t.get('issue_key') or t.get('context') or 'an issue'}; "
                    f"engine reads it as {takes_mod.STATUS_LABELS.get(rec_status, rec_status)}."]
                   + list(evidence_lines[:3])),
            evidence=[f"take:{t['take_id']}"],
            roster_ids=[rid] if rid is not None else [],
            # What the public page needs and the row does not: his words
            # whole, where they were published, and whether the takes
            # ledger already lets this claim be public at all.
            quote=t.get("quote"), verbatim=bool(t.get("verbatim", True)),
            href=t.get("href"),
            public_receipt=pr is not None,
            # His ruling, as the public page states it. The direction in
            # `what_changed` is the engine's reading and is for him: the
            # page was printing "evidence is moving against it" under a
            # claim he had ruled right.
            public_status=(pr or {}).get("status"),
            receipt=0.95, receipt_label="a tracked claim now has evidence either way",
            history=0.4, magnitude_label="a claim the Commissioner made is testable"))
    return out


# ------------------------------------------------------------------ inbox

def build_inbox(storage: Storage, league: League, season: str,
                *, include_candidates: bool = True, limit: int = 200) -> dict:
    """The Change Inbox for one league: ranked items, decisions applied, and
    enough context for the Desk to render without recomputing anything."""
    from leaguepage import significance

    latest = storage.latest_sync_snapshot(league.slug, season)
    baseline = storage.baseline_sync_snapshot(league.slug, season)
    names = _names(storage, league)
    week = int((latest or {}).get("week") or storage.get_meta("current_week") or 1)
    issue_key = f"week-{week:02d}"

    items: list[dict] = []
    if latest and baseline:
        a, b = latest["payload"], baseline["payload"]
        items += diff_snapshots(b, a, names, league_id=league.league_id)
        items += transaction_items(storage, league, b, a, names, current_week=week)
        items += receipt_items(storage, league, a, names)
        for it in items:
            it["fresh"] = True

    if include_candidates:
        # A result candidate is dropped only when the diff really did
        # produce the item that covers it, which is why the ids go in
        # rather than a boolean. With no baseline the diff produced
        # nothing at all and the candidates are the week's only coverage.
        items += _candidate_items(storage, league, season, week,
                                  diff_ids={i["item_id"] for i in items})
        # The two families the Command Brief used to score for itself. They
        # arrive here so that one ranking exists rather than two that
        # disagree; what each surface shows from it is presentation.
        items += signal_items(storage, league, season, week, names)
        # One move, one row. The diff item is the one to keep: it carries
        # the FAAB share and a before/after, which the candidate does not.
        diffed = {i["item_id"].split(":")[-1] for i in items
                  if i["item_id"].startswith("change:txn:")}
        items = [i for i in items
                 if not (i["item_id"].startswith(DUPLICATED_TXN_PREFIX)
                         and i["item_id"].split(":")[-1] in diffed)]

    decisions = storage.get_story_decisions(league.slug, season, issue_key)
    prior_lanes = _prior_lanes(storage, league, season, week)
    saved = saved_earlier(storage, league, season, week)

    # Which weeks the paper has already covered. A week closes when the
    # issue about it publishes, not when the games end: an unpublished week
    # is still live editorial material however old it is. A result is
    # covered by the issue after its week (the week-N issue previews week
    # N and recaps N-1) and says so with `covered_week`.
    covered = published_weeks(league, season)

    def ctx_for(item):
        return {**significance.repetition_context(item, prior_lanes),
                "current_week": week, "covered_weeks": covered}

    ranked = significance.rank(items, ctx_for)
    for it in ranked:
        d = decisions.get(it["item_id"]) or {}
        # An empty decision is a reopened item, not a decided one.
        it["decision"] = d.get("decision") or None
        it["route"] = d.get("route")
        it["note"] = d.get("note")
        it["featured"] = bool(d.get("featured"))
        it["why"] = significance.explain(it)
        it["anchor"] = anchor_for(league.slug, it["item_id"])
        it["matters"] = it.get("matters") or _matters(it)
        # Shown by the row's own line in the template. It used to be
        # prepended to `what_changed`, which the public page prints.
        it["saved_week"] = saved.get(it["item_id"])

    # Counted over what is RETURNED, never over the full ranked list. The
    # header read "42 open of 42" beside forty rendered rows, so two real
    # Surfeit items sat on no group and could not be triaged from the page
    # at all -- against a commit whose own defence of the collapsed groups
    # was "an item he cannot see is one he cannot choose".
    #
    # The cap that caused it was there to keep the page from becoming a
    # wall of equal rows. Grouping solved that a different way, and it
    # scales: everything below Needs attention is collapsed whether there
    # are ten rows or a hundred. So the cap is now a backstop rather than
    # a page-length control, and `hidden` says so out loud when it bites.
    shown = ranked[:limit]
    open_items = [i for i in shown if i["decision"] is None]
    return {
        "league": league.slug, "season": season, "week": week,
        "issue_key": issue_key,
        "groups": group_items(shown),
        "baseline_at": (baseline or {}).get("taken_at"),
        # How many weeks were complete when the baseline was taken. The
        # public page needs it to tell "since the last issue" from "this
        # week"; the two differ whenever an issue is skipped.
        "baseline_weeks_played": ((baseline or {}).get("payload") or {}).get("weeks_played"),
        "latest_at": (latest or {}).get("taken_at"),
        "has_baseline": bool(latest and baseline),
        "items": shown,
        "open_count": len(open_items),
        "hidden": len(ranked) - len(shown),
        "counts": {
            "total": len(shown),
            "lead": sum(1 for i in shown if i["significance"]["band"] == "Lead story"),
            "decided": sum(1 for i in shown if i["decision"]),
        },
    }


# ------------------------------------------------------------------ grouping
#
# Fifty-four rows of equal weight is not a queue, it is a wall. The
# question this page exists to answer is "what deserves my attention", and
# a flat list ranked 100 to 0 makes him answer it himself, every row, every
# week. These four groups answer it once.
#
# The line between the first two is the band the scorer already draws.
# Nothing is hidden: the last group is collapsed, not dropped, because an
# item he cannot see is one he cannot choose.
NEEDS_ATTENTION = "Needs attention"
CURRENT_STORIES = "This week"
CONTEXT = "Context"
HANDLED = "Handled"
GROUP_ORDER = (NEEDS_ATTENTION, CURRENT_STORIES, CONTEXT, HANDLED)

GROUP_BLURB = {
    NEEDS_ATTENTION: "Lead or strong, this week, and undecided.",
    CURRENT_STORIES: "This week, worth a line, still open.",
    CONTEXT: "Minor, or about a week the paper has already covered. "
             "Still here if you want the callback.",
    HANDLED: "Decided. Reopen any of them.",
}


def group_of(item: dict) -> str:
    """Which of the four an item belongs in."""
    from leaguepage import significance

    if item.get("decision"):
        return HANDLED
    sig = item.get("significance") or {}
    if sig.get("horizon") == significance.HISTORICAL:
        return CONTEXT
    band = sig.get("band")
    if band in ("Lead story", "Strong"):
        return NEEDS_ATTENTION
    if band == "Worth a line":
        return CURRENT_STORIES
    return CONTEXT


def group_items(items: list[dict]) -> list[dict]:
    """[{name, blurb, items}] in a fixed order, empty groups dropped."""
    buckets: dict[str, list[dict]] = {name: [] for name in GROUP_ORDER}
    for it in items:
        buckets[group_of(it)].append(it)
    return [{"name": name, "blurb": GROUP_BLURB[name], "items": buckets[name]}
            for name in GROUP_ORDER if buckets[name]]


# Result candidates the snapshot diff covers better, because the diff
# carries before/after and a real magnitude -- PAIRED WITH the diff id that
# has to actually be on the board before the candidate is dropped.
#
# It used to drop them on the assumption that the diff had produced a
# replacement. It had not. A Disco week where every margin sat between the
# narrow floor of 5 and the blowout floor of 35 produced no diff result at
# all, and the scoring extremes short-circuit whenever either side of the
# comparison is None -- which is every first-of-season baseline, taken
# before a game was played. So the Commissioner opened his only triage
# surface and the week's games were not on it: four real week-2 stories
# dropped for a covering item that was never emitted. It was survivable
# while the Story Board still rendered the undropped list; deleting that
# page made this load-bearing.
#
# `None` means the covering id carries no week, so any one of them counts.
DUPLICATED_BY_DIFF = {
    "story:blowout:": "change:blowout:{week}:",
    "story:photo-finish:": "change:narrow:{week}:",
    "story:high-score:": "change:season-high:",
    "story:low-score:": "change:season-low:",
    # the analytics stream restates what the snapshot diff already said,
    # with a flat magnitude and no before/after, so the same fact was
    # triaged twice
    "analytics:standings:": "change:standings:",
    "analytics:odds:": "change:playoff",
    "analytics:pos:": "change:pos:",
}


def _is_covered(cid: str, week: int, diff_ids: set[str]) -> bool:
    """True when the snapshot diff really did produce the covering item."""
    for prefix, covering in DUPLICATED_BY_DIFF.items():
        if not cid.startswith(prefix):
            continue
        want = covering.format(week=int(week))
        return any(d.startswith(want) for d in diff_ids)
    return False

# Two producers describe the same transaction: the snapshot diff, which has
# the FAAB share and a before/after, and the force-flow candidate, which has
# the editorial reason it is interesting. They carry the same Sleeper id, so
# one move was arriving as two rows to triage.
DUPLICATED_TXN_PREFIX = "forceflow:"


# What a candidate is worth before anything specific is known about it.
# Every non-matchup candidate used to arrive at a flat 0.4 with no other
# signal, which meant they all scored exactly 16 and the second half of the
# inbox was sorted alphabetically by id.
CANDIDATE_BASE = {
    "result": 0.55, "record": 0.60, "take": 0.55, "force-flow": 0.45,
    "transaction": 0.45, "analytics": 0.40, "track": 0.35, "fade": 0.35,
    "coalition": 0.30, "matchup": 0.40,
}


def _candidate_magnitude(c: dict) -> tuple[float, str, dict]:
    """Carry the signals the candidate already has instead of discarding them.

    A candidate arrives with a category, the facts that justified it, and
    sometimes a confidence note. None of that reached the ranker.
    """
    cat = (c.get("category") or "story").lower()
    base = CANDIDATE_BASE.get(cat, 0.35)
    facts = [f for f in (c.get("facts") or []) if f]
    # more supporting facts is weak evidence that more happened
    base += min(0.15, 0.05 * max(0, len(facts) - 1))
    extra: dict = {}
    if c.get("players"):
        extra["consequence"] = 0.25
        extra["consequence_label"] = "names a specific player"
    if (c.get("confidence") or "").strip():
        extra["rarity"] = 0.2
        extra["rarity_label"] = str(c["confidence"])[:60]
    label = f"{cat} signal"
    if facts:
        label += f", {len(facts)} supporting fact{'' if len(facts) == 1 else 's'}"
    return _clamp01(base), label, extra


def _candidate_items(storage: Storage, league: League, season: str, week: int,
                     *, diff_ids: set[str] | None = None) -> list[dict]:
    """The existing weekly Story Board, converted into inbox items. These are
    'what is true this week'; the diff items above are 'what changed'.

    Matchup candidates keep the Competitive Importance and Story Value they
    already carry: this layer is meant to coordinate the existing two-axis
    model rather than flatten it into a constant."""
    from leaguepage.editorial import load_coalitions
    from leaguepage.matchup_packet import compute_week
    from leaguepage.weekly_signals import weekly_story_candidates

    computed = compute_week(storage, league, week)
    if not computed:
        return []
    try:
        cands = weekly_story_candidates(storage, league, week, computed,
                                        coalitions=load_coalitions())
    except Exception:
        return []

    interest = {}
    for sc in computed.get("scored", []):
        ci_score = sc["competitive_importance"]["score"]
        sv_score = sc["story_value"]["score"]
        interest[sc["matchup"]["matchup_slug"]] = (ci_score, sv_score)

    out = []
    for c in cands:
        cid = c["candidate_id"]
        if _is_covered(cid, week, diff_ids or set()):
            continue
        cat = {"result": "result", "matchup": "matchup", "force-flow": "transaction",
               "transaction": "transaction", "take": "receipt",
               "analytics": "standings"}.get(c.get("category"), c.get("category") or "story")
        magnitude, mag_label, extra = _candidate_magnitude(c)
        if cid.startswith("story:matchup:"):
            slug = cid.removeprefix("story:matchup:")
            ci_score, sv_score = interest.get(slug, (0, 0))
            magnitude = _clamp01((ci_score + sv_score) / 200.0)
            mag_label = f"CI {ci_score} + SV {sv_score} of 200"
            extra = {"consequence": _clamp01(ci_score / 100.0),
                     "consequence_label": f"competitive importance {ci_score}",
                     "history": _clamp01(sv_score / 200.0)}
        out.append({
            "item_id": cid, "category": cat,
            "headline": c["headline"],
            "what_changed": c.get("why") or "",
            "before": None, "after": None,
            "magnitude": magnitude, "magnitude_label": mag_label,
            "teams": c.get("teams") or [], "facts": c.get("facts") or [],
            "evidence": c.get("evidence") or [],
            "sections": c.get("recommended_sections") or ["lowdown"],
            # The week the candidate is about, which the ranker needs to
            # know whether the paper has already covered it. The producer
            # dropped this on the floor until it was threaded through
            # `weekly_signals._cand`; `None` here now means the candidate
            # genuinely has no week, not that nobody passed one.
            "week": c.get("week"),
            "source": "candidate", "fresh": False, **extra,
        })
    return out


def as_candidates(items: list[dict]) -> list[dict]:
    """Inbox items in the shape the issue builders read.

    The inbox offered "Add to Issue" on every item and the decision reached
    nothing for a `change:*` id, because the builders iterate the story
    candidate list and a diff item was never in it. So a triaged upset
    appeared in no PREP.md, no AUTHORING file and no ghost brief, and the
    Commissioner re-typed by hand what he had already decided.
    """
    out = []
    for it in items:
        facts = list(it.get("facts") or [])
        if it.get("before") and it.get("after"):
            facts.insert(0, f"{it['before']} -> {it['after']}")
        why = it.get("matters") or it.get("what_changed") or ""
        out.append({
            "candidate_id": it["item_id"],
            "category": it.get("category") or "change",
            "headline": it.get("headline") or "",
            "teams": it.get("teams") or [],
            "players": it.get("players") or [],
            "facts": facts,
            "evidence": it.get("evidence") or [],
            "why": why,
            "recommended_sections": it.get("sections") or ["lowdown"],
            "confidence": (it.get("significance") or {}).get("band"),
        })
    return out


def saved_earlier(storage: Storage, league: League, season: str,
                  week: int, *, weeks_back: int = 5) -> dict[str, int]:
    """item_id -> the week it was saved, for anything saved and not since used.

    "Save for later" wrote a decision row under this week's key and nothing
    ever read it again, so later was never. An item can only come back while
    it is still true -- the decision row holds an id, not a story -- which is
    the honest limit: a saved item that has stopped being the case has
    stopped being a story.
    """
    saved: dict[str, int] = {}
    for back in range(weeks_back, 0, -1):
        wk = week - back
        if wk < 1:
            continue
        for cid, d in storage.get_story_decisions(
                league.slug, season, f"week-{wk:02d}").items():
            if d.get("decision") == "save":
                saved[cid] = wk
            elif d.get("decision") in ("include", "ignore"):
                saved.pop(cid, None)
    return saved


def _prior_lanes(storage: Storage, league: League, season: str,
                 week: int) -> dict[str, int]:
    """lane -> weeks since it was last INCLUDED in an issue. Drives the
    repetition penalty, so a running gag cools off instead of repeating."""
    from leaguepage import significance

    lanes: dict[str, int] = {}
    for back in range(1, 6):
        wk = week - back
        if wk < 1:
            break
        rows = storage.get_story_decisions(league.slug, season, f"week-{wk:02d}")
        for cid, d in rows.items():
            if d.get("decision") != "include":
                continue
            lanes.setdefault(significance.lane_of(cid), back)
    return lanes
