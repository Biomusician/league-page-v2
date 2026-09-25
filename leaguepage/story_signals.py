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
from leaguepage.draft_value import SPECIAL_TEAMS  # noqa: E402
from leaguepage.sleeper import OUT_STATUSES  # noqa: E402


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def lopsided_rooms(profile: dict, rid: int, *, superflex: bool = False) -> dict | None:
    """The one reading of "this roster is built lopsided", or None.

    A top-two room beside a bottom-two room, among the skill rooms the
    reference board actually rated; the best and the worst of them when
    there are several, because the whole spread is the story. The front
    page used to run its own search beside this one -- widest spread across
    every skill position, a threshold of half the league, the author
    excluded -- and the two named different teams on the same data. This
    is the only definition now; `construction_items` and the front page
    both read it.

    `superflex_hole` is the league-specific twist: a bottom QB room in
    Superflex costs a second starting slot every week.
    """
    from leaguepage.team_analytics import is_rated

    n = profile.get("n") or 0
    if n < 4:
        return None
    ranks = {pos: r for pos, r in (profile.get("ranks") or {}).items()
             if pos not in SPECIAL_TEAMS}
    rated = [(pos, r[rid]) for pos, r in ranks.items()
             if r.get(rid) is not None and is_rated(profile, pos, rid)]
    tops = [pr for pr in rated if pr[1] <= 2]
    bottoms = [pr for pr in rated if pr[1] >= n - 1]
    if not tops or not bottoms:
        return None
    top_pos, top_rank = min(tops, key=lambda pr: pr[1])
    bot_pos, bot_rank = max(bottoms, key=lambda pr: pr[1])
    return {"top_pos": top_pos, "top_rank": top_rank,
            "bot_pos": bot_pos, "bot_rank": bot_rank,
            "gap": bot_rank - top_rank, "n": n,
            "superflex_hole": bool(superflex and bot_pos == "QB")}


def construction_items(profile: dict, names: dict[int, str], *,
                       superflex: bool, starters: dict[str, int] | None = None) -> list[dict]:
    """Rosters built lopsided, as ranked items. One per roster that
    `lopsided_rooms` says is.

    The headline says what the signal is (the two ranks); the detail says
    why it matters, from the league's own roster positions: how many
    starting slots the weak room has to fill every week, which the strong
    room cannot cover. `starters` is position -> dedicated starting slots.
    The Superflex twist used to be `score += 10`; it is a consequence.
    """
    out = []
    for rid, nm in names.items():
        shape = lopsided_rooms(profile, rid, superflex=superflex)
        if not shape:
            continue
        top_pos, top_rank = shape["top_pos"], shape["top_rank"]
        bot_pos, bot_rank = shape["bot_pos"], shape["bot_rank"]
        gap, n = shape["gap"], shape["n"]
        twist = ""
        consequence, consequence_label = 0.0, None
        if shape["superflex_hole"]:
            twist = " In Superflex that hole costs a second starting slot every week."
            consequence, consequence_label = 0.6, "a second starting slot every week"
        slots = int((starters or {}).get(bot_pos) or 0)
        if slots:
            detail = (f"The {bot_pos} room fills {slots} starting slot{'s' if slots != 1 else ''} "
                      f"every week and ranks #{bot_rank} of {n}; the #{top_rank} {top_pos} "
                      f"room cannot cover it.{twist}")
        else:
            detail = (f"The {bot_pos} room ranks #{bot_rank} of {n} beside a #{top_rank} "
                      f"{top_pos} room.{twist}")
        out.append({
            "item_id": f"signal:construction:{rid}",
            "category": "strength",
            "headline": f"{nm}: #{top_rank} at {top_pos}, #{bot_rank} of {n} at {bot_pos}",
            "what_changed": detail,
            "before": None, "after": None,
            # The whole spread is the story. A #1 room beside a #12 is a
            # different roster from a #2 beside an #11.
            "magnitude": _clamp01(gap / max(1, n - 1)),
            "magnitude_label": f"{gap} places between his best and worst room",
            "consequence": consequence, "consequence_label": consequence_label,
            "teams": [nm], "roster_ids": [rid],
            "facts": [f"Basis: {profile.get('stage')}."],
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
                    "what_changed": f"The #{rank} {pos} room counts {name}, who is "
                                    f"{tag} this week.",
                    "before": None, "after": None,
                    # The better the room, the more the rank is overstating it.
                    "magnitude": _clamp01(1.0 - (rank - 1) / max(1, n - 1)),
                    "magnitude_label": f"a #{rank} of {n} room",
                    "consequence": 0.5 if rank <= 2 else 0.3,
                    "consequence_label": f"the {pos} rank the paper prints counts him",
                    "expectation": 0.5,
                    "expectation_label": "the room rank says one thing, Sunday says another",
                    "teams": [nm], "roster_ids": [rid],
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


# The three families the front page used to score for itself. They are
# produced here, in the shape the one ranker reads, so the inbox and the
# front page see the same items with the same score. None of them carries a
# week: each describes the league as it stands this morning, and the
# horizon rule treats that as current until the shape itself changes.

def form_items(form: dict[int, dict] | None, names: dict[int, str]) -> list[dict]:
    """Who is scoring and who is not, over the recent window. Rank 1 and
    2 on points are running hot; the last two are in trouble. Scoring, not
    record: the two disagree more often than anyone admits."""
    if not form:
        return []
    n = len(form)
    if n < 4:
        return []
    out = []
    for rid, f in form.items():
        rank = int(f.get("rank") or 0)
        hot, cold = rank in (1, 2), rank >= n - 1
        if not (hot or cold):
            continue
        nm = names.get(rid, f"Roster {rid}")
        window = f.get("window_label") or f"{f.get('window', '?')} weeks"
        mag = (1 - (rank - 1) / (n - 1)) if hot else (rank - 1) / (n - 1)
        out.append({
            "item_id": f"signal:form:{rid}", "category": "standings",
            "headline": (f"{nm}: #{rank} scoring over the last {window}" if hot
                         else f"{nm}: #{rank} of {n} over the last {window}"),
            "what_changed": f"Averaging {f.get('avg')} per week over the last {window}.",
            "before": None, "after": f"{f.get('avg')} per week",
            "magnitude": _clamp01(mag), "magnitude_label": f"#{rank} of {n} on points",
            "teams": [nm], "roster_ids": [rid],
            "facts": [f"Average {f.get('avg')} over the last {window}."],
            "evidence": [f"recent_form: rank {rank} of {n} over {f.get('window')} weeks"],
            "sections": ["tracks", "power"],
            "source": "signal", "kind": "form",
            "direction": "hot" if hot else "trouble",
        })
    return out


def cutline_item(outlook: dict | None, names: dict[int, str]) -> dict | None:
    """The last playoff seed against the first team outside it, when the
    outlook has odds at all. Too early is None, not a forecast."""
    teams = (outlook or {}).get("teams") or {}
    spots = int((outlook or {}).get("playoff_teams") or 0)
    if not teams or not spots:
        return None
    rows = sorted(((int(rid), float(v.get("odds") or 0.0)) for rid, v in teams.items()),
                  key=lambda kv: -kv[1])
    if len(rows) <= spots:
        return None
    (in_rid, in_odds), (out_rid, out_odds) = rows[spots - 1], rows[spots]
    in_nm, out_nm = names.get(in_rid, f"Roster {in_rid}"), names.get(out_rid, f"Roster {out_rid}")
    gap = in_odds - out_odds
    return {
        "item_id": "signal:cutline", "category": "playoff",
        "headline": f"{in_nm} vs {out_nm} for the last playoff spot",
        "what_changed": (f"Seed {spots} and the first team outside it: "
                         f"{in_odds:.0%} against {out_odds:.0%}."),
        "before": None, "after": None,
        # The closer the two, the bigger the story.
        "magnitude": _clamp01(1.0 - gap), "magnitude_label": f"{gap:.0%} between them",
        "consequence": 1.0, "consequence_label": "a playoff spot",
        "teams": [in_nm, out_nm], "roster_ids": [in_rid, out_rid],
        "facts": [f"Playoff odds {in_odds:.0%} against {out_odds:.0%}."],
        "evidence": [f"playoff_outlook: stage {(outlook or {}).get('stage')}, "
                     f"{spots} spots"],
        "sections": ["lowdown", "tracks"],
        "source": "signal", "kind": "cutline",
    }


def draft_items(analysis: dict | None, names: dict[int, str], *,
                weeks_played: int) -> list[dict]:
    """The boldest call and the best value in the draft, while the draft
    is still the news. After the opening weeks it is furniture."""
    from leaguepage.draft_value import classify_pick, headline_deviations
    from leaguepage.front_page import OPENING_WEEKS

    if not analysis or not analysis.get("picks") or weeks_played >= OPENING_WEEKS:
        return []
    league_size = int(analysis.get("total_teams") or 0) or 10
    rid_by_slug = {t["team_slug"]: t["roster_id"] for t in (analysis.get("teams") or [])}
    hd = headline_deviations(analysis["picks"], league_size)
    out = []
    for kind, picks in (("reach", hd.get("skill_reaches") or []),
                        ("steal", hd.get("skill_steals") or [])):
        if not picks:
            continue
        p = picks[0]
        dv = classify_pick(p.get("delta"), league_size,
                           off_board=bool(p.get("off_board"))) or {}
        rid = rid_by_slug.get(p.get("team_slug"))
        nm = names.get(rid, p.get("team_slug") or "a team") if rid is not None             else (p.get("team_slug") or "a team")
        off = abs(int(round(p.get("delta") or 0)))
        share = _clamp01(off / (4.0 * league_size))
        reach = kind == "reach"
        out.append({
            "item_id": f"signal:draft:{kind}:{p.get('pick_no')}", "category": "draft",
            "headline": f"{nm} took {p.get('name')}" if reach else f"{nm} got {p.get('name')}",
            "what_changed": (f"{dv.get('label') or f'{off} picks early'} against the "
                             "consensus board." if reach
                             else f"{dv.get('label') or f'{off} picks late'} against the "
                                  "consensus board."),
            "before": f"consensus {p.get('adp')}", "after": f"pick {p.get('pick_no')}",
            "magnitude": share, "magnitude_label": f"{off} picks off the consensus board",
            "expectation": share,
            "expectation_label": ("the largest departure from the market in this draft"
                                  if reach else "the largest value the room left"),
            "teams": [nm], "roster_ids": [rid] if rid is not None else [],
            "facts": [f"Pick {p.get('pick_no')}, consensus {p.get('adp')}."],
            "evidence": [f"draft pick {p.get('pick_no')}: delta {p.get('delta')}",
                         f"adp: {analysis.get('adp_source')}"],
            "sections": ["draft-capsules", "lowdown"],
            "source": "signal", "kind": f"draft-{kind}",
        })
    return out
