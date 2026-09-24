"""The two story families the Command Brief had and the Change Inbox did not.

Both surfaces used to decide for themselves what the week was about. The
Inbox scored its items with `significance` -- named components, evidence
attached, penalties that keep the list short. The Brief carried five
hand-rolled integer formulas (`40 + 5 * (bot_rank - top_rank)` and the
like) over signals the Inbox had never heard of, and the two orderings
disagreed materially: measured on the live data, the Brief's top story sat
at Inbox rank 3 on Disco and rank 12 on The Surfeit.

That mattered because the Brief's ranking is the one that wins. It is what
`top_story_lines` writes into the Lowdown's PREP.md, so it is the ranking a
Claude Code authoring session actually reads.

So the signals move here, emitted in the shape `significance.score_item`
reads, and both surfaces rank one stream. What each surface then chooses to
show is presentation -- the Inbox shows everything open for triage, the
Brief shows the top few with its own per-kind cap -- and neither decides
importance on its own any more.

Nothing here is new analysis. `_construction` and the story half of
`_injured_starters` are lifted from `command_brief` with their reasoning
intact; what changed is that the integers became normalized signals.
"""
from __future__ import annotations

from leaguepage.config import League
from leaguepage.storage import Storage

# A kicker or defense room is not a construction story on either side of
# the ledger; the same calibration the draft page's headline reaches use.
SPECIAL_TEAMS = {"K", "DEF", "DST"}
OUT_STATUSES = {"IR", "Out", "Doubtful", "PUP", "Sus", "NA"}


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def construction_items(profile: dict, names: dict[int, str], *,
                       superflex: bool) -> list[dict]:
    """Rosters built lopsided: a top-two room beside a bottom-two room.

    The Superflex twist is real and league-specific: a bottom QB room costs
    a second starting slot every week, so it counts for more there. That
    used to be `score += 10`; it is now a consequence, which is the same
    claim said in the vocabulary every other item uses.
    """
    from leaguepage.team_analytics import is_rated

    n = profile.get("n") or 0
    if n < 4:
        return []
    out = []
    ranks = {pos: r for pos, r in (profile.get("ranks") or {}).items()
             if pos not in SPECIAL_TEAMS}
    for rid, nm in names.items():
        tops = [(pos, r[rid]) for pos, r in ranks.items()
                if r.get(rid) is not None and r[rid] <= 2 and is_rated(profile, pos, rid)]
        bottoms = [(pos, r[rid]) for pos, r in ranks.items()
                   if r.get(rid) is not None and r[rid] >= n - 1 and is_rated(profile, pos, rid)]
        if not tops or not bottoms:
            continue
        top_pos, top_rank = tops[0]
        bot_pos, bot_rank = bottoms[0]
        gap = bot_rank - top_rank
        twist = ""
        consequence, consequence_label = 0.0, None
        if superflex and bot_pos == "QB":
            twist = " In Superflex that hole costs a second starting slot every week."
            consequence, consequence_label = 0.6, "a second starting slot every week"
        out.append({
            "item_id": f"signal:construction:{rid}",
            "category": "strength",
            "headline": f"{nm}: #{top_rank} at {top_pos}, #{bot_rank} of {n} at {bot_pos}",
            "what_changed": "A roster built to win at one position and lose at "
                            f"another.{twist}",
            "before": None, "after": None,
            # The whole spread is the story. A #1 room beside a #12 is a
            # different roster from a #2 beside an #11.
            "magnitude": _clamp01(gap / max(1, n - 1)),
            "magnitude_label": f"{gap} places between his best and worst room",
            "consequence": consequence, "consequence_label": consequence_label,
            "teams": [nm], "facts": [f"Basis: {profile.get('stage')}."],
            "evidence": [f"positional ranks: {top_pos} #{top_rank}, "
                         f"{bot_pos} #{bot_rank} of {n}",
                         f"basis: {profile.get('stage')}"],
            "sections": ["forceflow", "tracks"],
            # No week, deliberately. The rule the ranker applies is that a
            # week closes when the issue about it ships, and that is a
            # claim about EVENTS: a game, a trade, a bye. A roster built
            # lopsided is not an event of week 2, it is the shape of the
            # roster as it stands, and it is still true the morning after
            # the week-2 issue goes out. Stamping the observation week on
            # it had the paper's own publication retire a hole that is
            # still there. Recurrence is handled where it belongs, by the
            # repetition penalty on the lane.
            "source": "signal", "kind": "construction",
        })
    return out


def availability_items(storage: Storage, league: League, week: int | None,
                       profile: dict, names: dict[int, str],
                       season: str) -> tuple[list[dict], list[str]]:
    """(stories, watch lines) for starters carrying an out designation or a bye.

    The watch list is every one of them and is not a story; the stories are
    the ones on a room the league rates highly, where the rank the product
    prints is counting a player who will not play.
    """
    from leaguepage.nfl_schedule import teams_on_bye

    if week is None:
        return [], []
    byes = teams_on_bye(season, week) or set()
    ranks = profile.get("ranks") or {}
    n = profile.get("n") or 0
    stories, watch = [], []
    for row in storage.get_matchups(league.league_id, week):
        rid = row.get("roster_id")
        for pid in (row.get("starters") or []):
            p = storage.get_player(pid) or {}
            status = (p.get("injury_status") or "").strip()
            on_bye = (p.get("team") or "") in byes
            if status not in OUT_STATUSES and status != "Questionable" and not on_bye:
                continue
            pos = (p.get("position") or "").upper()
            name = p.get("full_name") or pid
            rank = (ranks.get(pos) or {}).get(rid)
            tag = "BYE" if on_bye else status.upper()
            if status == "Questionable" and not on_bye and (not rank or rank > 2
                                                            or pos in SPECIAL_TEAMS):
                continue        # preseason marks half the league questionable
            nm = names.get(rid, f"Roster {rid}")
            watch.append(f"{tag}: {pos} {name}, starting for {nm}"
                         + (f" (#{rank} {pos} room)" if rank else ""))
            if (status in OUT_STATUSES or on_bye) and rank and rank <= max(2, n // 3):
                stories.append({
                    "item_id": f"signal:availability:{rid}:{pid}",
                    "category": "strength",
                    "headline": f"{nm} is starting {name} ({tag}) on a #{rank} {pos} room",
                    "what_changed": "A strength on paper with a hole in it on Sunday; "
                                    "the room rank still counts him.",
                    "before": None, "after": None,
                    # The better the room, the more the rank is overstating it.
                    "magnitude": _clamp01(1.0 - (rank - 1) / max(1, n - 1)),
                    "magnitude_label": f"a #{rank} of {n} room",
                    "consequence": 0.5 if rank <= 2 else 0.3,
                    "consequence_label": f"the {pos} rank the paper prints counts him",
                    "expectation": 0.5,
                    "expectation_label": "the room rank says one thing, Sunday says another",
                    "teams": [nm],
                    "facts": [f"injury_status: {status or 'bye'}",
                              f"{pos} room #{rank} of {n}"],
                    "evidence": [f"injury_status: {status or 'bye'}",
                                 f"{pos} room #{rank} of {n}",
                                 "starter on the synced week lineup"],
                    "sections": ["ctp", "forceflow"],
                    "source": "signal", "kind": "availability", "week": week,
                })
    hard = [w for w in watch if not w.startswith("QUESTIONABLE")]
    soft = [w for w in watch if w.startswith("QUESTIONABLE")][:4]
    return stories, hard + soft
