"""Weekly matchup analysis — deterministic facts with provenance.

Pairs the week's Sleeper matchup rows into matchups and computes everything
the data actually supports: records, standings, points ranks, score history,
all-play, streaks, average margin, lineup efficiency (when player points
exist), H2H within the synced league, and recent transactions. Metrics the
data cannot support are set to None with the absence stated in `unavailable`
rather than fabricated — projections in particular: Sleeper's public API does
not expose them, so projection fields stay null until a projection source is
added.

Works for any league size; team identity resolution is shared with the draft
layer.
"""
from __future__ import annotations

import statistics
from collections import defaultdict

from leaguepage import evidence
from leaguepage.config import League
from leaguepage.draft_analysis import _team_identity, slugify
from leaguepage.storage import Storage

FLEX_ELIGIBLE = {
    "FLEX": ("RB", "WR", "TE"),
    "SUPER_FLEX": ("QB", "RB", "WR", "TE"),
    "WRRB_FLEX": ("RB", "WR"),
    "REC_FLEX": ("WR", "TE"),
}


def team_record(roster: dict) -> dict:
    s = roster.get("settings") or {}
    fpts = float(s.get("fpts", 0)) + float(s.get("fpts_decimal", 0)) / 100.0
    return {"wins": s.get("wins", 0), "losses": s.get("losses", 0),
            "ties": s.get("ties", 0), "fpts": round(fpts, 2)}


ZERO_RECORD = {"wins": 0, "losses": 0, "ties": 0, "fpts": 0.0, "pa": 0.0}


def _standings(rosters: list[dict], records: dict[int, dict]) -> dict[int, int]:
    """roster_id -> standings position (1-based): wins desc, then fpts desc.

    `records` covers every roster -- `derived_records` zero-fills -- so
    there is nothing to fall back to. It used to fall back to Sleeper's
    counters for a missing roster, which is how a week-1 preview came to
    be ordered by the results of week 1."""
    def rec(r):
        return records.get(r["roster_id"], ZERO_RECORD)

    ranked = sorted(rosters, key=lambda r: (-rec(r)["wins"], -rec(r)["fpts"]))
    return {r["roster_id"]: i + 1 for i, r in enumerate(ranked)}


UNPLAYED = "unplayed"
IN_PROGRESS = "in_progress"
COMPLETE = "complete"


def week_state(rows: list[dict]) -> str:
    """Has this week finished, started, or not begun?

    Sleeper's matchup payload carries no status, so the scores answer it: a
    roster whose games have not kicked off sits at exactly 0.00, and one
    that has played essentially never does. A week where every paired
    roster has scored is over; a week where some have is Thursday night or
    Sunday afternoon, and it is not a result yet.

    This distinction was missing, and everything downstream inherited the
    absence: a Thursday-night partial counted as a finished week, so the
    front page called a 39.82 to 0.00 fragment a Final, the leaders table
    crowned the only team that had played, and the standings advanced.
    """
    paired = [r for r in rows if r.get("matchup_id") is not None]
    if not paired:
        return UNPLAYED
    scored = sum(1 for r in paired if (r.get("points") or 0) > 0)
    if not scored:
        return UNPLAYED
    return COMPLETE if scored == len(paired) else IN_PROGRESS


def week_states(storage: Storage, league_id: str, through_week: int) -> dict[int, str]:
    """week -> state, for every week up to `through_week`.

    A week that still looks in progress while a LATER week has scores is
    over: the only way week 3 exists is that week 2 finished. That rescues
    the rare real 0.00 (a roster that started nobody) from freezing the
    season at the week before it.
    """
    states = {wk: week_state(storage.get_matchups(league_id, wk))
              for wk in range(1, through_week + 1)}
    latest_scored = max((wk for wk, st in states.items() if st != UNPLAYED), default=0)
    return {wk: (COMPLETE if st == IN_PROGRESS and wk < latest_scored else st)
            for wk, st in states.items()}


def weekly_scores(storage: Storage, league_id: str, through_week: int, *,
                  include_in_progress: bool = False) -> dict[int, list[tuple[int, float]]]:
    """roster_id -> [(week, points)] for COMPLETED weeks only.

    Every season-to-date number in this product reads this: records,
    all-play, form, points for and against, the standings table, the team
    briefings and the front page's own sense of how far the season has
    got. A half-played week in here is a wrong number on every one of
    them, so it stays out until the week is over.

    Nothing in the product passes `include_in_progress`; the front page
    says "Week 2 in progress" from `week_states` instead. It is here so a
    caller that wants the provisional numbers has to ask for them by name
    rather than by forgetting to filter.
    """
    out: dict[int, list[tuple[int, float]]] = defaultdict(list)
    states = week_states(storage, league_id, through_week)
    for week in range(1, through_week + 1):
        state = states.get(week, UNPLAYED)
        if state == UNPLAYED or (state == IN_PROGRESS and not include_in_progress):
            continue
        # A row with no matchup_id is not a game. analyze_week and the
        # points-against tally both drop those already; this did not, so a
        # week Sleeper returned unpaired showed up in the standings, the
        # streaks and the form while the Common Tactical Picture rendered it
        # as empty.
        rows = [r for r in storage.get_matchups(league_id, week)
                if r.get("matchup_id") is not None]
        for r in rows:
            out[r["roster_id"]].append((week, float(r.get("points") or 0)))
    return out


def median_game(league_data: dict) -> bool:
    """Does this league play its weekly median as a second game?

    Sleeper calls the setting `league_average_match` and computes the
    result internally: it is folded into `settings.wins/losses` on the
    roster and appears nowhere in the matchup payload, so a product that
    pairs matchup rows and counts them sees only half of each week.

    Disco has it on and The Surfeit does not, which is why reading one
    league is not enough to see this.
    """
    return bool(((league_data or {}).get("settings") or {}).get("league_average_match"))


def credit_median_game(wins: dict[int, int], week_scores: dict[int, float],
                       median: bool) -> None:
    """Add one simulated week's median result to a running win tally.

    Both playoff simulations seed from the real record and then add one
    win per remaining week. On Disco that starts a team on a history of
    two results a week and projects a future of one, so a fourteen-week
    season simulates fifteen results where the league plays twenty-eight
    -- and it drops the half of the format that rewards scoring, which is
    the half that separates the teams.
    """
    if not median or not week_scores:
        return
    line = statistics.median(week_scores.values())
    for rid, pts in week_scores.items():
        if pts > line:
            wins[rid] = wins.get(rid, 0) + 1


def derived_records(storage: Storage, league_id: str,
                    through_week: int) -> dict[int, dict]:
    """roster_id -> {wins, losses, ties, fpts, pa} over COMPLETED weeks only.

    `team_record` reads Sleeper's own counters, and Sleeper advances wins
    and losses on its own schedule. Measured on Disco this week: five
    rosters carry 2-0 while `settings.fpts` still holds week 1 alone, so
    the front page printed "The Dude Abides 2-0 · 169.2" under a caption
    reading "after week 1" -- one table, two different weeks.

    That was half the story, and acting on half of it published a wrong
    table. Disco also plays a median game, so after one week its records
    really are 2-0 and 0-2: the counter was running one week ahead AND
    carrying a result this function did not know existed. Counting only
    the pairs replaced a number that was early with a number that was
    wrong, on all twelve rows. The median is computed here, from the same
    completed weeks as everything else, when the league's synced settings
    say the league plays one.

    Points against are here rather than in the caller because they have to
    come from the same games as everything else. They did not: the
    standings shipped The Dude Abides at 1-0, 169.2 PF and 150.9 PA under
    a caption reading "through week 1", against an opponent who had scored
    126.2 in it. The rest was a week nobody had finished playing.

    A roster Sleeper returns unpaired scored what it scored -- the points
    are real even though there is no result -- so its points count and its
    record does not move.

    Every roster in the league is present, at 0-0 before anything has been
    played. The caller used to get an empty dict for week 0 and read the
    missing roster as a reason to fall back to Sleeper's counter, so a
    week-1 preview announced the result of the game it was previewing:
    "The Dude Abides (2-0) vs. Goff'n with the Boys (0-2)", written before
    either team had played.
    """
    scores = weekly_scores(storage, league_id, through_week)
    played = sorted({wk for rows in scores.values() for wk, _ in rows})
    blank = dict(ZERO_RECORD)
    out: dict[int, dict] = {r["roster_id"]: dict(blank)
                            for r in storage.get_rosters(league_id)}
    for rid in scores:
        out.setdefault(rid, dict(blank))
    median = median_game(storage.get_league(league_id) or {})
    for week in played:
        rows = [r for r in storage.get_matchups(league_id, week)
                if r.get("matchup_id") is not None]
        by_mid: dict[int, list[dict]] = defaultdict(list)
        for r in rows:
            by_mid[r["matchup_id"]].append(r)
        if median:
            # The median is over the rosters that played a game, and only
            # those rosters get a result from it -- the same rule the pairs
            # follow, so an unpaired roster's record still does not move.
            # Sleeper's own week-1 Disco line, 136.49, is the mean of the
            # 6th and 7th of twelve scores, and crediting it reproduces all
            # twelve of its records exactly. Whether Sleeper would also give
            # an unpaired roster a median game is not something this data
            # can answer: both leagues pair every roster every week.
            played_rows = [r for pair in by_mid.values() if len(pair) == 2
                           for r in pair]
            for rid, outcome in median_results(played_rows).items():
                rec = out.setdefault(rid, dict(blank))
                rec[_RECORD_KEY[outcome]] += 1
        for pair in by_mid.values():
            if len(pair) == 1:
                rec = out.setdefault(pair[0]["roster_id"], dict(blank))
                rec["fpts"] += float(pair[0].get("points") or 0)
                continue
            if len(pair) != 2:
                continue
            a, b = pair
            pa, pb = float(a.get("points") or 0), float(b.get("points") or 0)
            for me, mine, theirs in ((a, pa, pb), (b, pb, pa)):
                rec = out.setdefault(me["roster_id"], dict(blank))
                rec["fpts"] += mine
                rec["pa"] += theirs
                key = "wins" if mine > theirs else "losses" if mine < theirs else "ties"
                rec[key] += 1
    for rec in out.values():
        rec["fpts"] = round(rec["fpts"], 2)
        rec["pa"] = round(rec["pa"], 2)
    return out


def median_results(played_rows: list[dict]) -> dict[int, str]:
    """roster_id -> W/L/T against the week's median score.

    `played_rows` are the rows of rosters that played a paired game that
    week; the median is over exactly those, and only they get a result.
    One definition for this season's records and for every past season's.
    """
    if not played_rows:
        return {}
    line = statistics.median(float(r.get("points") or 0) for r in played_rows)
    return {r["roster_id"]: _outcome(float(r.get("points") or 0), line)
            for r in played_rows}


def all_play(scores: dict[int, list[tuple[int, float]]]) -> dict[int, dict]:
    """For each roster: record if it had played every other roster every week."""
    by_week: dict[int, dict[int, float]] = defaultdict(dict)
    for rid, rows in scores.items():
        for week, pts in rows:
            by_week[week][rid] = pts
    result: dict[int, dict] = defaultdict(lambda: {"wins": 0, "losses": 0, "ties": 0})
    for week, pts_by_roster in by_week.items():
        for rid, pts in pts_by_roster.items():
            for other, opts in pts_by_roster.items():
                if other == rid:
                    continue
                if pts > opts:
                    result[rid]["wins"] += 1
                elif pts < opts:
                    result[rid]["losses"] += 1
                else:
                    result[rid]["ties"] += 1
    for rid, rec in result.items():
        games = rec["wins"] + rec["losses"] + rec["ties"]
        rec["pct"] = round(rec["wins"] / games, 3) if games else None
        # A team on a bye played fewer all-play games than the rest of the
        # league, and a percentage over a smaller denominator was being
        # ranked against one over a larger. Report the denominator so a
        # caller can say so, or decline to compare.
        rec["games"] = games
        rec["weeks"] = len([1 for _w, pbr in by_week.items() if rid in pbr])
    return dict(result)


def optimal_points(roster_positions: list[str], players: list[dict]) -> float | None:
    """Best achievable starter total given slots and per-player points.
    players: [{position, points}]. None if no data.

    Greedy, and greedy is not always optimal: flex slots are filled in
    `roster_positions` order, which is only correct when the narrower slot
    comes first. Given FLEX then REC_FLEX, the FLEX can take a receiver the
    REC_FLEX needed and leave a running back on the bench -- about 10% low
    on a constructed case. Both live leagues order their slots safely
    (Disco FLEX x4 then SUPER_FLEX, Surfeit FLEX, FLEX, K, DEF), but that
    is a property of what Sleeper returns, not of this function, so the
    result is a lower bound rather than a guaranteed maximum."""
    if not players:
        return None
    pool = sorted(players, key=lambda p: -p["points"])
    used = [False] * len(pool)
    total = 0.0
    slots = [s for s in roster_positions if s != "BN"]
    fixed = [s for s in slots if s not in FLEX_ELIGIBLE]
    flex = [s for s in slots if s in FLEX_ELIGIBLE]
    for slot in fixed:
        for i, p in enumerate(pool):
            if not used[i] and p["position"] == slot:
                used[i] = True
                total += p["points"]
                break
    for slot in flex:
        eligible = FLEX_ELIGIBLE[slot]
        for i, p in enumerate(pool):
            if not used[i] and p["position"] in eligible:
                used[i] = True
                total += p["points"]
                break
    return round(total, 2)


def lineup_efficiency(storage: Storage, roster_positions: list[str], row: dict) -> dict | None:
    """Actual starter points vs optimal lineup for one matchup row."""
    players_points = row.get("players_points") or {}
    if not players_points or not any(v > 0 for v in players_points.values()):
        return None
    players = []
    unresolved = 0
    for pid, pts in players_points.items():
        p = storage.get_player(pid) or {}
        pos = p.get("position") or "?"
        if pos == "?":
            unresolved += 1
        players.append({"position": pos, "points": float(pts)})
    if unresolved:
        # A rostered player missing from the cached players dict has no
        # position, so no slot will take him and he is left out of the
        # optimal lineup. The `actual > optimal` guard below only catches
        # this when he was STARTED. If he sat, `optimal` is quietly short by
        # whatever he scored and the efficiency inflates toward 100% -- a
        # 25-point ghost on the bench turned a real 84% into a reported
        # 100%. There is no lineup to compare against; say so.
        return None
    optimal = optimal_points(roster_positions, players)
    actual = float(row.get("points") or 0)
    if not optimal:
        return None
    if actual > optimal + 0.01:
        # The best legal lineup cannot score less than the one that was
        # actually started. When it does, our reconstruction is wrong.
        # An efficiency of 214% is worse than no efficiency at all.
        return None
    return {"actual": actual, "optimal": optimal,
            "efficiency": round(actual / optimal, 3) if optimal else None}


def season_efficiency(storage: Storage, roster_positions: list[str],
                      league_id: str, through_week: int) -> dict[int, dict]:
    """Cumulative actual-vs-optimal starter points, per roster.

    One week's efficiency is mostly luck: everybody has a Sunday where the
    bench guy went off. A season's is a claim about how somebody sets a
    lineup, which is why this sums the numerator and the denominator across
    played weeks rather than averaging the weekly ratios. Averaging ratios
    would let a 40-point week and a 140-point week count the same.

    Returns per roster: actual, optimal, pct, left_on_bench, weeks.
    """
    totals: dict[int, dict] = {}
    for week in range(1, through_week + 1):
        rows = storage.get_matchups(league_id, week)
        if not rows or not any((r.get("points") or 0) > 0 for r in rows):
            continue
        for row in rows:
            eff = lineup_efficiency(storage, roster_positions, row)
            if not eff:
                continue
            t = totals.setdefault(row["roster_id"],
                                  {"actual": 0.0, "optimal": 0.0, "weeks": 0})
            t["actual"] += eff["actual"]
            t["optimal"] += eff["optimal"]
            t["weeks"] += 1
    out = {}
    for rid, t in totals.items():
        if not t["optimal"]:
            continue
        out[rid] = {
            "actual": round(t["actual"], 1),
            "optimal": round(t["optimal"], 1),
            "pct": round(100 * t["actual"] / t["optimal"], 1),
            "left_on_bench": round(t["optimal"] - t["actual"], 1),
            "weeks": t["weeks"],
        }
    return out


WIN, LOSS, TIE = "W", "L", "T"
_RECORD_KEY = {WIN: "wins", LOSS: "losses", TIE: "ties"}


def _outcome(mine: float, theirs: float) -> str:
    """A drawn game is not a loss for both teams.

    `pts > opp` made 100.0 against 100.0 read as False on both sides, so a
    tie printed as L1 for each of them -- and the take engine, asking the
    same question, recommended BUSTED on a game nobody lost."""
    if mine > theirs:
        return WIN
    if mine < theirs:
        return LOSS
    return TIE


def _streak(scores_and_results: list[tuple[int, str]]) -> str | None:
    """[(week, outcome)] chronological -> e.g. 'W3' / 'L2' / 'T1'."""
    if not scores_and_results:
        return None
    last = scores_and_results[-1][1]
    n = 0
    for _, outcome in reversed(scores_and_results):
        if outcome == last:
            n += 1
        else:
            break
    return f"{last}{n}"


def head_to_head(storage: Storage, league_id: str, a: int, b: int, through_week: int) -> dict:
    """H2H within the synced league's history (this league id only)."""
    meetings = []
    for week in range(1, through_week + 1):
        rows = storage.get_matchups(league_id, week)
        pair = {r["roster_id"]: r for r in rows
                if r.get("matchup_id") is not None and r["roster_id"] in (a, b)}
        if len(pair) == 2 and pair[a].get("matchup_id") == pair[b].get("matchup_id"):
            pa, pb = float(pair[a].get("points") or 0), float(pair[b].get("points") or 0)
            if pa > 0 or pb > 0:
                meetings.append({"week": week, "points": {a: pa, b: pb},
                                 "winner": a if pa > pb else (b if pb > pa else None)})
    wins_a = sum(1 for m in meetings if m["winner"] == a)
    wins_b = sum(1 for m in meetings if m["winner"] == b)
    return {"meetings": meetings, "record": {a: wins_a, b: wins_b},
            "last_meeting": meetings[-1] if meetings else None}


def recent_transactions(storage: Storage, league_id: str, roster_ids: set[int],
                        week: int, weeks_back: int = 2) -> list[dict]:
    out = []
    for w in range(max(1, week - weeks_back), week + 1):
        for t in storage.get_transactions(league_id, w):
            if t.get("status") != "complete":
                continue
            touched = set((t.get("adds") or {}).values()) | set((t.get("drops") or {}).values())
            if touched & roster_ids:
                out.append({
                    "week": w, "type": t.get("type"),
                    "adds": t.get("adds"), "drops": t.get("drops"),
                    "faab": faab_cost(t) or None,
                    "evidence": [f"sleeper:transaction:{t.get('transaction_id')}"],
                })
    return out


def faab_cost(tx: dict) -> int:
    """What a transaction actually cost in FAAB.

    Sleeper puts a waiver claim's price in `settings.waiver_bid`. The
    `waiver_budget` list is budget moving BETWEEN teams in a trade, and it
    is empty on an ordinary claim — so code that reads only `waiver_budget`
    sees every waiver claim in the league as free. Read both.
    """
    bid = (tx.get("settings") or {}).get("waiver_bid") or 0
    bid += sum(x.get("amount", 0) for x in (tx.get("waiver_budget") or []))
    return int(bid)


def analyze_week(
    storage: Storage,
    league: League,
    week: int,
    *,
    managers: dict[str, dict] | None = None,
) -> dict | None:
    """All matchups for a league-week with computed context. None if the week
    has no matchup rows at all."""
    league_data = storage.get_league(league.league_id) or {}
    season = str(league_data.get("season") or "")
    rows = storage.get_matchups(league.league_id, week)
    if not rows:
        return None
    rosters = storage.get_rosters(league.league_id)
    users = {u["user_id"]: u for u in storage.get_league_users(league.league_id)}
    roster_positions = league_data.get("roster_positions") or []
    # Records and points as they stood GOING INTO this week, from the
    # games that finished. Sleeper's counters already carry the week being
    # previewed, so the preview header read "2-0 vs 1-1" for a game that
    # had not been played.
    prior = derived_records(storage, league.league_id, week - 1)
    standings = _standings(rosters, prior)
    scores = weekly_scores(storage, league.league_id, week - 1)
    ap = all_play(scores)

    fpts_rank = {
        r["roster_id"]: i + 1
        for i, r in enumerate(sorted(
            rosters,
            key=lambda r: -prior[r["roster_id"]]["fpts"]))
    }

    # Human-facing labels resolve through the public-name precedence
    # (commissioner override > Sleeper name > neutral Roster N); slugs stay
    # on the Sleeper-name-or-roster-N rule for stability (they land in git
    # paths and URLs and must not churn on display renames).
    from leaguepage.team_names import resolve_public_names

    try:
        public = resolve_public_names(storage, league)
    except Exception:
        public = {}

    teams: dict[int, dict] = {}
    used_slugs: set[str] = set()
    for r in rosters:
        identity = _team_identity(league, r, users, managers or {})
        # Privacy: same fallback rule as the draft layer — unnamed teams slug
        # to roster-N, never to a Sleeper handle (slugs land in git paths/URLs).
        base = slugify(identity["team_name"]) if identity["team_name"] else f"roster-{r['roster_id']}"
        slug = base if base not in used_slugs else f"{base}-{r['roster_id']}"
        used_slugs.add(slug)
        identity["team_slug"] = slug
        identity["display_name"] = ((public.get(r["roster_id"]) or {}).get("name")
                                    or identity["team_name"]
                                    or f"Roster {r['roster_id']}")
        rec = prior[r["roster_id"]]
        history = scores.get(r["roster_id"], [])
        results = []
        for wk, pts in history:
            # win/loss inferred from that week's pair
            pair = [x for x in storage.get_matchups(league.league_id, wk)
                    if x.get("matchup_id") is not None]
            mid = next((x.get("matchup_id") for x in pair if x["roster_id"] == r["roster_id"]), None)
            opp = next((x for x in pair if x.get("matchup_id") == mid and x["roster_id"] != r["roster_id"]), None)
            if opp is not None:
                results.append((wk, _outcome(pts, float(opp.get("points") or 0))))
        margins = []
        for wk, pts in history:
            pair = [x for x in storage.get_matchups(league.league_id, wk)
                    if x.get("matchup_id") is not None]
            mid = next((x.get("matchup_id") for x in pair if x["roster_id"] == r["roster_id"]), None)
            opp = next((x for x in pair if x.get("matchup_id") == mid and x["roster_id"] != r["roster_id"]), None)
            if opp is not None:
                margins.append(pts - float(opp.get("points") or 0))
        identity.update({
            "record": rec,
            "standing": standings[r["roster_id"]],
            "points_rank": fpts_rank[r["roster_id"]],
            "recent_scores": [pts for _, pts in history[-3:]],
            "streak": _streak(results),
            "avg_margin": round(sum(margins) / len(margins), 2) if margins else None,
            "all_play": ap.get(r["roster_id"]),
        })
        teams[r["roster_id"]] = identity

    pairs: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        if row.get("matchup_id") is not None:
            pairs[row["matchup_id"]].append(row)

    matchups = []
    played = any((r.get("points") or 0) > 0 for r in rows)
    for mid, pair in sorted(pairs.items()):
        if len(pair) != 2:
            continue
        pair.sort(key=lambda r: r["roster_id"])
        a, b = pair
        ta, tb = teams[a["roster_id"]], teams[b["roster_id"]]
        slug = f"{ta['team_slug']}-vs-{tb['team_slug']}"
        h2h = head_to_head(storage, league.league_id, a["roster_id"], b["roster_id"], week - 1)
        unavailable = ["projected_score: no projection source (Sleeper's public API "
                       "does not expose projections); never fabricated"]
        if not played:
            unavailable.append("actual_points: games not yet played")
        if not scores:
            unavailable.append("all_play/streaks/margins: no completed weeks yet")
        matchups.append({
            "league": league.slug,
            "season": season,
            "week": week,
            "matchup_id": mid,
            "matchup_slug": slug,
            "teams": [
                {**t, "points": float(r.get("points") or 0) if played else None,
                 "starters": r.get("starters"),
                 "lineup_efficiency": lineup_efficiency(storage, roster_positions, r) if played else None}
                for t, r in ((ta, a), (tb, b))
            ],
            "projection": {"a": None, "b": None, "margin": None,
                           "source": None},
            "h2h": h2h,
            "recent_transactions": recent_transactions(
                storage, league.league_id, {a["roster_id"], b["roster_id"]}, week),
            "unavailable": unavailable,
            "evidence": [
                evidence.league_ref(league.league_id),
                f"sleeper:matchup:{league.league_id}:{week}:{mid}",
                evidence.roster_ref(league.league_id, a["roster_id"]),
                evidence.roster_ref(league.league_id, b["roster_id"]),
            ],
        })

    return {
        "league": league.slug,
        "league_name": league_data.get("name"),
        "season": season,
        "week": week,
        "total_teams": league_data.get("total_rosters") or len(rosters),
        # playoff shape comes from the league payload, never hardcoded
        "playoff_teams": int((league_data.get("settings") or {})
                             .get("playoff_teams") or 6),
        "playoff_week_start": int((league_data.get("settings") or {})
                                  .get("playoff_week_start") or 15),
        "weeks_played": len({wk for rows_ in scores.values() for wk, _ in rows_}),
        "matchups": matchups,
        "teams": {t["team_slug"]: t for t in teams.values()},
    }
