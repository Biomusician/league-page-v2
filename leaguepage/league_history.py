"""Every season Sleeper still holds, as one game log, and the views on it.

Disco has played on Sleeper since 2019. Each season is its own Sleeper
league, linked to the one before by `previous_league_id`; `ingest` stores
every finished season once, in the same tables as the current one. This
module reads them back as one list of games and builds the season-long and
all-time views on that list:

  all_time_records   per manager: regular season, median game, playoffs
  season_finishes    champion, runner-up, toilet bowl, regular-season first/last
  head_to_head       two managers, every meeting
  streaks            current and longest, across seasons
  record_book        named records with their definitions, one season or all
  matchup_history    the h2h dict matchup_analysis returns, across seasons

RULES THESE VIEWS KEEP

* People, not rosters. A manager is a Sleeper owner_id. A roster id is a
  seat number inside one season: two of Disco's changed hands in 2021, so
  a roster-keyed history would credit one person's games to another.
* Each season by its own settings. Disco went from ten teams to twelve in
  2022, added the median game in 2024, and started its playoffs in week 14
  through 2020 and week 15 after. Every one of those is read from that
  season's payload.
* The median game is its own record, never folded into head-to-head.
* Results come from points. The brackets say which game was which, but
  not who won in one consistent way: Sleeper's losers bracket marks the
  team that LOST the toilet-bowl game as `w`, because losing is how a team
  advances there. Every past Disco season shows it, 4 or 7 games of 4 or 7.
* The current season counts completed weeks only (matchup_analysis.week_states).
* Ownership is as Sleeper reports it at the end of each season. A manager
  who took a team over mid-season is credited with all of its games that
  season; the API keeps no record of the handover.
* Names are Sleeper team names, never login handles.

KINDS OF GAME
  regular      a paired regular-season week (before playoff_week_start)
  playoff      a winners-bracket game on the path to the title
  consolation  every other bracket game: third and fifth place, the toilet bowl
"""
from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass

from leaguepage.ingest import HISTORY_KEY
from leaguepage.matchup_analysis import (COMPLETE, LOSS, TIE, WIN, _outcome, median_game,
                                         median_results, week_states)
from leaguepage.storage import Storage

logger = logging.getLogger(__name__)

# The week packet's file, beside ownership.md: generated/league_history.md
FILE_NAME = "league_history.md"

REGULAR, PLAYOFF, CONSOLATION = "regular", "playoff", "consolation"
KINDS = (REGULAR, PLAYOFF, CONSOLATION)
LAST_NFL_WEEK = 18


@dataclass
class Season:
    season: str
    league_id: str
    data: dict          # the stored Sleeper league payload

    @property
    def complete(self) -> bool:
        return self.data.get("status") == "complete"

    @property
    def settings(self) -> dict:
        return self.data.get("settings") or {}

    @property
    def playoff_week_start(self) -> int:
        return int(self.settings.get("playoff_week_start") or 15)


@dataclass(frozen=True)
class Game:
    """One team's side of one game. Every game is in the log twice, once
    from each side, so a per-team question never has to ask which side."""
    season: str
    week: int
    kind: str
    league_id: str
    roster_id: int
    owner_id: str | None
    opp_roster_id: int
    opp_owner_id: str | None
    points: float
    opp_points: float
    median: str | None      # W/L/T against the week's median; None when no median game
    evidence: str

    @property
    def result(self) -> str:
        return _outcome(self.points, self.opp_points)

    @property
    def margin(self) -> float:
        return round(self.points - self.opp_points, 2)


# ------------------------------------------------------------ the log

def seasons(storage: Storage, league_id: str) -> list[Season]:
    """Oldest first: this league and every past season stored behind it.

    A past season counts only once `ingest` has marked it complete on disk,
    so a half-written season never reaches a view.
    """
    out: list[Season] = []
    lid, data, seen = league_id, storage.get_league(league_id), set()
    while data is not None and lid not in seen:
        seen.add(lid)
        out.append(Season(str(data.get("season")), lid, data))
        lid = data.get("previous_league_id")
        if not lid or not storage.get_meta(HISTORY_KEY.format(league_id=lid)):
            break
        data = storage.get_league(lid)
    return out[::-1]


def game_log(storage: Storage, league_id: str) -> list[Game]:
    """Every completed game in every stored season, oldest first."""
    games: list[Game] = []
    for season in seasons(storage, league_id):
        games.extend(_season_games(storage, season))
    return games


def _season_games(storage: Storage, season: Season) -> list[Game]:
    lid = season.league_id
    owners = {r["roster_id"]: r.get("owner_id") for r in storage.get_rosters(lid)}
    if season.complete:
        def done(_week: int) -> bool:
            return True
    else:
        states = week_states(storage, lid, LAST_NFL_WEEK)

        def done(week: int) -> bool:
            return states.get(week) == COMPLETE

    def side(week, kind, me, opp, pts, med, evidence) -> Game:
        return Game(season.season, week, kind, lid, me, owners.get(me), opp, owners.get(opp),
                    pts[me], pts[opp], med, evidence)

    games: list[Game] = []
    has_median = median_game(season.data)
    for week in range(1, season.playoff_week_start):
        if not done(week):
            continue
        by_mid: dict[int, list[dict]] = defaultdict(list)
        for r in storage.get_matchups(lid, week):
            if r.get("matchup_id") is not None:
                by_mid[r["matchup_id"]].append(r)
        pairs = {mid: p for mid, p in by_mid.items() if len(p) == 2}
        med = median_results([r for p in pairs.values() for r in p]) if has_median else {}
        for mid, (a, b) in sorted(pairs.items()):
            pts = {a["roster_id"]: float(a.get("points") or 0),
                   b["roster_id"]: float(b.get("points") or 0)}
            ref = f"sleeper:matchup:{lid}:{week}:{mid}"
            for me, opp in ((a["roster_id"], b["roster_id"]), (b["roster_id"], a["roster_id"])):
                games.append(side(week, REGULAR, me, opp, pts, med.get(me), ref))

    if int(season.settings.get("playoff_round_type") or 0) != 0:
        # Two-week playoff rounds put one bracket round across two weeks.
        # Disco has never played them; rather than guess the mapping, the
        # season's bracket games are left out and said so.
        logger.warning("%s %s: playoff_round_type %s is not modelled; bracket games omitted",
                       lid, season.season, season.settings.get("playoff_round_type"))
        return games
    for bracket in ("winners", "losers"):
        for g in sorted(storage.get_bracket(lid, bracket), key=lambda g: (g.get("r"), g.get("m"))):
            t1, t2 = g.get("t1"), g.get("t2")
            if not isinstance(t1, int) or not isinstance(t2, int):
                continue                    # a slot not yet decided
            week = season.playoff_week_start + int(g["r"]) - 1
            if not done(week):
                continue
            pts = {r["roster_id"]: float(r.get("points") or 0)
                   for r in storage.get_matchups(lid, week)}
            if t1 not in pts or t2 not in pts:
                continue
            kind = PLAYOFF if bracket == "winners" and g.get("p") in (None, 1) else CONSOLATION
            ref = f"sleeper:bracket:{lid}:{bracket}:{g.get('m')}"
            for me, opp in ((t1, t2), (t2, t1)):
                games.append(side(week, kind, me, opp, pts, None, ref))
    games.sort(key=lambda g: g.week)        # stable: regular weeks, then rounds
    return games


def owner_names(storage: Storage, league_id: str,
                current_names: dict[int, str | None] | None = None) -> dict[str, dict]:
    """owner_id -> {name, last_season, seasons, active}.

    The name is the Sleeper team name the person used in their latest
    season. For the current season the caller may pass the product's own
    public names (roster_id -> name), so a commissioner-confirmed name wins
    over the raw Sleeper one, as it does everywhere else. Never a handle.
    """
    out: dict[str, dict] = {}
    all_seasons = seasons(storage, league_id)
    for season in all_seasons:
        is_current = season.league_id == league_id
        users = {u["user_id"]: u for u in storage.get_league_users(season.league_id)}
        for r in storage.get_rosters(season.league_id):
            oid = r.get("owner_id")
            if not oid:
                continue
            name = ((users.get(oid) or {}).get("metadata") or {}).get("team_name")
            if is_current and current_names and current_names.get(r["roster_id"]):
                name = current_names[r["roster_id"]]
            entry = out.setdefault(oid, {"name": None, "seasons": [], "active": False})
            entry["seasons"].append(season.season)
            entry["name"] = (name or "").strip() or entry["name"] or f"Roster {r['roster_id']}"
            entry["last_season"] = season.season
            entry["active"] = is_current
    return out


def scoring_changes(storage: Storage, league_id: str) -> list[dict]:
    """[{season, keys}] for each season whose scoring settings differ from
    the season before -- what an all-time score record is compared across."""
    out, prev = [], None
    for season in seasons(storage, league_id):
        cur = season.data.get("scoring_settings") or {}
        if prev is not None:
            keys = sorted(k for k in set(prev) | set(cur) if prev.get(k) != cur.get(k))
            if keys:
                out.append({"season": season.season, "keys": keys})
        prev = cur
    return out


# ------------------------------------------------------------ views

def _blank_bucket() -> dict:
    return {WIN: 0, LOSS: 0, TIE: 0, "pf": 0.0, "pa": 0.0}


def all_time_records(games: list[Game]) -> dict[str, dict]:
    """owner_id -> {seasons, regular, playoff, consolation, median}.

    Each of regular/playoff/consolation is {W, L, T, pf, pa}; median is
    {W, L, T}, counted only in seasons that played one.
    """
    out: dict[str, dict] = {}
    for g in games:
        if not g.owner_id:
            continue
        rec = out.setdefault(g.owner_id, {"seasons": set(), **{k: _blank_bucket() for k in KINDS},
                                          "median": {WIN: 0, LOSS: 0, TIE: 0}})
        rec["seasons"].add(g.season)
        bucket = rec[g.kind]
        bucket[g.result] += 1
        bucket["pf"] += g.points
        bucket["pa"] += g.opp_points
        if g.median:
            rec["median"][g.median] += 1
    for rec in out.values():
        rec["seasons"] = sorted(rec["seasons"])
        for k in KINDS:
            rec[k]["pf"] = round(rec[k]["pf"], 2)
            rec[k]["pa"] = round(rec[k]["pa"], 2)
    return out


def regular_season_order(games: list[Game], season: str) -> list[str]:
    """owner_ids in regular-season finishing order: wins (head-to-head plus
    median) then points for, Sleeper's default tiebreak."""
    table: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
    for g in games:
        if g.season != season or g.kind != REGULAR or not g.owner_id:
            continue
        table[g.owner_id][0] += (g.result == WIN) + (g.median == WIN)
        table[g.owner_id][1] += g.points
    return sorted(table, key=lambda o: (-table[o][0], -table[o][1]))


def season_finishes(storage: Storage, league_id: str, games: list[Game]) -> list[dict]:
    """One row per completed season, oldest first.

    champion / runner_up: the two sides of the winners bracket's title game
    (p=1), by points. toilet_bowl: the side that lost the losers bracket's
    final (p=1) -- the team that lost its way to the bottom. Where Sleeper's
    own `w` disagrees with the points, the row says so in `notes` rather
    than picking one.
    """
    out = []
    for season in seasons(storage, league_id):
        if not season.complete:
            continue
        lid = season.league_id
        owners = {r["roster_id"]: r.get("owner_id") for r in storage.get_rosters(lid)}
        row = {"season": season.season, "league_id": lid, "champion": None,
               "runner_up": None, "toilet_bowl": None, "notes": [], "evidence": []}
        for bracket, hi_key, lo_key, w_is in (("winners", "champion", "runner_up", "higher"),
                                              ("losers", None, "toilet_bowl", "lower")):
            final = next((g for g in storage.get_bracket(lid, bracket) if g.get("p") == 1), None)
            if not final or not isinstance(final.get("t1"), int) or not isinstance(final.get("t2"), int):
                row["notes"].append(f"no {bracket} final in the stored bracket")
                continue
            week = season.playoff_week_start + int(final["r"]) - 1
            pts = {r["roster_id"]: float(r.get("points") or 0)
                   for r in storage.get_matchups(lid, week)}
            t1, t2 = final["t1"], final["t2"]
            if pts.get(t1) == pts.get(t2):
                row["notes"].append(f"{bracket} final tied on points; not decided here")
                continue
            hi, lo = (t1, t2) if pts.get(t1, 0) > pts.get(t2, 0) else (t2, t1)
            if hi_key:
                row[hi_key] = owners.get(hi)
            row[lo_key] = owners.get(lo)
            if final.get("w") != (hi if w_is == "higher" else lo):
                row["notes"].append(f"Sleeper's {bracket} bracket marks roster {final.get('w')} "
                                    f"as w, which the points do not match")
            row["evidence"].append(f"sleeper:bracket:{lid}:{bracket}:{final.get('m')}")
        order = regular_season_order(games, season.season)
        row["regular_first"] = order[0] if order else None
        row["regular_last"] = order[-1] if order else None
        out.append(row)
    return out


def titles(finishes: list[dict]) -> dict[str, list[str]]:
    """owner_id -> seasons won."""
    out: dict[str, list[str]] = defaultdict(list)
    for row in finishes:
        if row["champion"]:
            out[row["champion"]].append(row["season"])
    return dict(out)


def head_to_head(games: list[Game], owner_a: str, owner_b: str) -> dict:
    """Every meeting between two managers, from A's side, oldest first."""
    meetings = [g for g in games if g.owner_id == owner_a and g.opp_owner_id == owner_b]
    record = {WIN: 0, LOSS: 0, TIE: 0}
    for g in meetings:
        record[g.result] += 1
    return {"meetings": meetings, "record": record,
            "last": meetings[-1] if meetings else None}


def streaks(games: list[Game]) -> dict[str, dict]:
    """owner_id -> {current, longest_win, longest_loss}.

    Head-to-head games of every kind, in order, across seasons; the median
    game is not a game against anyone and does not count. A tie ends any
    streak. Each longest streak is {length, start: Game, end: Game}, the
    most recent one when two are the same length.
    """
    by_owner: dict[str, list[Game]] = defaultdict(list)
    for g in games:
        if g.owner_id:
            by_owner[g.owner_id].append(g)
    out = {}
    for owner, gs in by_owner.items():
        longest = {WIN: None, LOSS: None}
        run_start = 0
        for i, g in enumerate(gs):
            if i and gs[i - 1].result != g.result:
                run_start = i
            length = i - run_start + 1
            best = longest.get(g.result)
            if g.result in longest and (best is None or length >= best["length"]):
                longest[g.result] = {"length": length, "start": gs[run_start], "end": g}
        last = gs[-1].result
        current = len(gs) - run_start
        out[owner] = {"current": f"{last}{current}", "longest_win": longest[WIN],
                      "longest_loss": longest[LOSS]}
    return out


@dataclass(frozen=True)
class RecordDef:
    key: str
    label: str
    definition: str


RECORDS = (
    RecordDef("high_score", "Highest score", "most points by one team in one game"),
    RecordDef("low_score", "Lowest score", "fewest points by one team in one game"),
    RecordDef("worst_loss", "Worst loss", "largest margin of defeat"),
    RecordDef("closest_game", "Closest game", "smallest margin between the two scores"),
    RecordDef("unluckiest_loss", "Unluckiest loss", "most points scored in a loss"),
    RecordDef("luckiest_win", "Luckiest win", "fewest points scored in a win"),
)


def record_book(games: list[Game], *, season: str | None = None, top: int = 3) -> list[dict]:
    """[{key, label, definition, entries: [Game]}] over every kind of game.

    Per-team records (scores) read every side; per-game records read one
    side per game -- the loser's for a loss, the winner's (or either, for a
    tie) for the closest game -- so no game is listed twice.
    """
    pool = [g for g in games if season is None or g.season == season]
    winners_side = [g for g in pool if g.result == WIN or (g.result == TIE and g.roster_id < g.opp_roster_id)]
    losses = [g for g in pool if g.result == LOSS]
    wins = [g for g in pool if g.result == WIN]
    picks = {
        "high_score": sorted(pool, key=lambda g: -g.points),
        "low_score": sorted(pool, key=lambda g: g.points),
        "worst_loss": sorted(losses, key=lambda g: g.margin),
        "closest_game": sorted(winners_side, key=lambda g: abs(g.margin)),
        "unluckiest_loss": sorted(losses, key=lambda g: -g.points),
        "luckiest_win": sorted(wins, key=lambda g: g.points),
    }
    return [{"key": r.key, "label": r.label, "definition": r.definition,
             "entries": picks[r.key][:top]} for r in RECORDS]


def matchup_history(storage: Storage, league_id: str, a: int, b: int, through_week: int,
                    games: list[Game] | None = None) -> dict:
    """matchup_analysis.head_to_head's dict, across every stored season.

    `a` and `b` are this season's roster ids; their managers are matched in
    every season, so a meeting from 2021 counts for the people who play this
    week whatever seat numbers they had then. Points and winners stay keyed
    by today's roster ids, which is what every consumer of that dict reads.
    This season counts through `through_week` only. A roster with no owner
    can only be matched by its seat, so it gets this season's meetings alone.
    """
    if games is None:
        games = game_log(storage, league_id)
    owners = {r["roster_id"]: r.get("owner_id") for r in storage.get_rosters(league_id)}
    oa, ob = owners.get(a), owners.get(b)
    meetings = []
    for g in games:
        current = g.league_id == league_id
        if current and g.week > through_week:
            continue
        if oa and ob:
            if (g.owner_id, g.opp_owner_id) != (oa, ob):
                continue
        elif not (current and (g.roster_id, g.opp_roster_id) == (a, b)):
            continue
        winner = a if g.result == WIN else b if g.result == LOSS else None
        meetings.append({"season": g.season, "week": g.week, "kind": g.kind,
                         "points": {a: g.points, b: g.opp_points}, "winner": winner,
                         "evidence": g.evidence})
    wins_a = sum(1 for m in meetings if m["winner"] == a)
    wins_b = sum(1 for m in meetings if m["winner"] == b)
    return {"meetings": meetings, "record": {a: wins_a, b: wins_b},
            "ties": sum(1 for m in meetings if m["winner"] is None),
            "last_meeting": meetings[-1] if meetings else None,
            "seasons": sorted({m["season"] for m in meetings})}


# ------------------------------------------------------------ cross-checks

# Two readings of the archive were built while the project believed Sleeper
# reached back one season: the masthead's Seasons Past ledger and the 2021
# season recovered from consecutive previews. Sleeper now covers both, so
# each can be checked against the real results. These are verification
# reports for the Commissioner, not facts for a page: a name the archive
# uses is matched to a Sleeper account by CONFIRMED alias, and anything else
# is reported as unchecked or as inferred, never resolved quietly.

def ledger_crosscheck(ledger: list[dict], finishes: list[dict],
                      alias_owner: dict[str, str]) -> list[dict]:
    """One row per ledger season: what the masthead said against Sleeper.

    `alias_owner` maps a lower-cased confirmed alias to a Sleeper user id.
    Each of champion / last place is 'agrees', 'DISAGREES', 'unchecked'
    (the name has no confirmed alias) or 'no Sleeper result'. The ledger's
    last place is compared with the toilet bowl and with the regular-season
    last, because the masthead never says which it means.
    """
    by_season = {f["season"]: f for f in finishes}
    out = []
    for row in ledger:
        fin = by_season.get(str(row["season"]))
        champ = alias_owner.get(row["champion"].strip().lower())
        last = alias_owner.get(row["last_place"].strip().lower())

        def verdict(oid, sleeper_oid):
            if fin is None or sleeper_oid is None:
                return "no Sleeper result"
            if oid is None:
                return "unchecked"
            return "agrees" if oid == sleeper_oid else "DISAGREES"

        out.append({"season": str(row["season"]),
                    "champion": row["champion"], "last_place": row["last_place"],
                    "champion_check": verdict(champ, (fin or {}).get("champion")),
                    "toilet_bowl_check": verdict(last, (fin or {}).get("toilet_bowl")),
                    "regular_last_check": verdict(last, (fin or {}).get("regular_last")),
                    "sleeper": fin})
    return out


def infer_by_schedule(pairs: list[tuple[int, str, str]], games: list[Game], season: str,
                      seeds: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Match archive names to Sleeper accounts by who played whom each week.

    `pairs` are (week, name, name) games the archive records; `seeds` are
    the names already matched by confirmed alias. A name's account must
    have played, in every week the archive pairs it, an account its
    opponent could be. That narrows each name to one account or shows a
    contradiction. Returns ({name: owner_id} for the names it pins, and the
    names whose candidates ran out -- a seed or a pairing that cannot be
    true).
    """
    opp = {(g.week, g.owner_id): g.opp_owner_id
           for g in games if g.season == season and g.kind == REGULAR}
    owners = {o for (_w, o) in opp}
    names = {n for _w, a, b in pairs for n in (a, b)}
    taken = {seeds[n] for n in names if n in seeds}
    cand = {n: ({seeds[n]} if n in seeds else set(owners) - taken) for n in names}
    changed = True
    while changed:
        changed = False
        for week, a, b in pairs:
            for x, y in ((a, b), (b, a)):
                allowed = {opp.get((week, o)) for o in cand[y]}
                narrowed = cand[x] & allowed
                if narrowed != cand[x]:
                    cand[x], changed = narrowed, True
        for n, c in cand.items():
            if len(c) == 1:
                (o,) = c
                for m in cand:
                    if m != n and o in cand[m]:
                        cand[m].discard(o)
                        changed = True
    pinned = {n: next(iter(c)) for n, c in cand.items() if len(c) == 1}
    return pinned, sorted(n for n, c in cand.items() if not c)


def reconstruction_crosscheck(rec: dict, games: list[Game],
                              alias_owner: dict[str, str]) -> dict:
    """Every result `archive_results` recovered for a season, against Sleeper.

    `rec` is one season from archive_results.season_results. Names are
    matched by confirmed alias first, then by schedule (infer_by_schedule).
    """
    season = str(rec["season"])
    seeds = {n: alias_owner[n] for n in rec["names"] if n in alias_owner}
    pairs = [(r["week"], r["winner"], r["loser"]) for r in rec["results"]]
    pinned, contradictions = infer_by_schedule(pairs, games, season, seeds)
    idx = {(g.week, g.owner_id, g.opp_owner_id): g
           for g in games if g.season == season and g.kind == REGULAR}
    agree, disagree, unchecked = [], [], []
    for r in rec["results"]:
        w, lo = pinned.get(r["winner"]), pinned.get(r["loser"])
        if not (w and lo):
            unchecked.append(r)
            continue
        g = idx.get((r["week"], w, lo))
        (agree if g is not None and g.result == WIN else disagree).append((r, g))
    return {"season": season, "agree": agree, "disagree": disagree, "unchecked": unchecked,
            "by_alias": sorted(seeds), "by_schedule": sorted(set(pinned) - set(seeds)),
            "pinned": pinned, "contradictions": contradictions}


# ------------------------------------------------------------ text

def record_str(bucket: dict) -> str:
    base = f"{bucket[WIN]}-{bucket[LOSS]}"
    return f"{base}-{bucket[TIE]}" if bucket[TIE] else base


def _games(bucket: dict) -> int:
    return bucket[WIN] + bucket[LOSS] + bucket[TIE]


def win_fraction(bucket: dict) -> float:
    """Wins plus half the ties, over games played; 0.0 with no games."""
    n = _games(bucket)
    return (bucket[WIN] + 0.5 * bucket[TIE]) / n if n else 0.0


def _win_pct(bucket: dict) -> str:
    return f"{win_fraction(bucket):.3f}" if _games(bucket) else "-"


def _when(g: Game) -> str:
    tag = "" if g.kind == REGULAR else f", {g.kind}"
    return f"{g.season} wk {g.week}{tag}"


def game_line(g: Game, names: dict[str, dict]) -> str:
    me = (names.get(g.owner_id) or {}).get("name") or f"Roster {g.roster_id}"
    them = (names.get(g.opp_owner_id) or {}).get("name") or f"Roster {g.opp_roster_id}"
    return f"{_when(g)}: {me} {g.points:.2f}, {them} {g.opp_points:.2f} (`{g.evidence}`)"


def _span(ss: list[str]) -> str:
    return f"{ss[0]}-{ss[-1]}" if len(ss) > 1 else (ss[0] if ss else "-")


def rules_notes(storage: Storage, league_id: str) -> list[str]:
    """What changed between seasons, read from each season's own payload."""
    lines = []
    prev = None
    for season in seasons(storage, league_id):
        s = season.settings
        cur = {"teams": s.get("num_teams") or season.data.get("total_rosters"),
               "median game": "on" if median_game(season.data) else "off",
               "playoffs from week": season.playoff_week_start,
               "playoff teams": s.get("playoff_teams")}
        if prev is not None:
            for k, v in cur.items():
                if prev[k] != v:
                    lines.append(f"{season.season}: {k} {prev[k]} -> {v}")
        prev = cur
    for ch in scoring_changes(storage, league_id):
        lines.append(f"{ch['season']}: scoring settings changed ({', '.join(ch['keys'])})")
    return lines


def history_md(storage: Storage, league_id: str, *, display_name: str,
               current_names: dict[int, str | None] | None = None,
               record_top: int = 3, games: list[Game] | None = None) -> str:
    """The league's history as a FACT-tier packet file."""
    all_seasons = seasons(storage, league_id)
    if not all_seasons:
        return "# League history\n\nNo seasons synced. Do not invent any history.\n"
    if games is None:
        games = game_log(storage, league_id)
    names = owner_names(storage, league_id, current_names)
    finishes = season_finishes(storage, league_id, games)
    won = titles(finishes)
    recs = all_time_records(games)
    current = all_seasons[-1]
    span = _span([s.season for s in all_seasons])
    played = sorted({g.week for g in games if g.league_id == current.league_id})

    def nm(oid):
        return (names.get(oid) or {}).get("name") or "-"

    lines = [
        f"# League history — {display_name} ({span})",
        "",
        "Source: Sleeper, every season on this league's `previous_league_id` chain,",
        "stored in data/league.sqlite3 by scripts/sync.py. **FACT** tier: state freely,",
        "phrased with its source. Every game line carries its Sleeper reference.",
        "",
        f"- {current.season} counts completed weeks only "
        f"({'through week ' + str(played[-1]) if played else 'none yet'}).",
        "- Managers are matched by Sleeper account across seasons, never by roster",
        "  number, and named by their Sleeper team name (latest season they played).",
        "  A team that changed hands mid-season counts for its end-of-season owner.",
        "- The median game is its own record. Head-to-head records never include it.",
        "- Game kinds: regular; playoff (winners bracket, title path); consolation",
        "  (third/fifth place and the toilet bowl).",
    ]
    if len(all_seasons) == 1:
        lines += ["", f"Only the {current.season} season is on Sleeper for this league. "
                  "There is no earlier history to cite; do not invent any.", ""]
    notes = rules_notes(storage, league_id)
    if notes:
        lines += ["", "## What changed between seasons", "",
                  *[f"- {n}" for n in notes],
                  "", "All-time score records compare across these changes; say so if it matters."]

    if finishes:
        lines += ["", "## Season finishes", "",
                  "| Season | Champion | Runner-up | Toilet bowl | Reg. season 1st | Reg. season last |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for row in finishes:
            lines.append(f"| {row['season']} | {nm(row['champion'])} | {nm(row['runner_up'])} | "
                         f"{nm(row['toilet_bowl'])} | {nm(row['regular_first'])} | "
                         f"{nm(row['regular_last'])} |")
        for row in finishes:
            for n in row["notes"]:
                lines.append(f"- {row['season']}: {n}")
        lines += ["", "Toilet bowl = lost the losers-bracket final. Regular-season order is",
                  "wins (head-to-head plus median) then points for."]

    lines += ["", "## All-time records", "",
              "| Manager | Seasons | Reg. season | Win % | Median game | Playoffs | Titles | PF/game |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    ranked = sorted(recs, key=lambda o: (-win_fraction(recs[o][REGULAR]),
                                         -recs[o][REGULAR]["pf"]))
    for oid in ranked:
        r = recs[oid]
        n = _games(r[REGULAR])
        med = record_str(r["median"]) if _games(r["median"]) else "-"
        po = record_str(r[PLAYOFF]) if _games(r[PLAYOFF]) else "-"
        ppg = f"{r[REGULAR]['pf'] / n:.2f}" if n else "-"
        tag = "" if (names.get(oid) or {}).get("active") else " (former)"
        lines.append(f"| {nm(oid)}{tag} | {_span(r['seasons'])} | {record_str(r[REGULAR])} | "
                     f"{_win_pct(r[REGULAR])} | {med} | {po} | "
                     f"{', '.join(won.get(oid, [])) or '-'} | {ppg} |")

    lines += ["", "## Streaks (head-to-head games of every kind, across seasons)", "",
              "| Manager | Current | Longest winning streak | Longest losing streak |",
              "| --- | --- | --- | --- |"]

    def run(s):
        if not s:
            return "-"
        return f"{s['length']} ({_when(s['start'])} to {_when(s['end'])})"

    st = streaks(games)
    for oid in ranked:
        if oid in st and (names.get(oid) or {}).get("active"):
            lines.append(f"| {nm(oid)} | {st[oid]['current']} | {run(st[oid]['longest_win'])} | "
                         f"{run(st[oid]['longest_loss'])} |")

    for title, season in ((f"Record book — {current.season} so far", current.season),
                          (f"Record book — all-time ({span})", None)):
        book = record_book(games, season=season, top=record_top)
        if not any(r["entries"] for r in book):
            continue
        lines += ["", f"## {title}", ""]
        for r in book:
            lines.append(f"### {r['label']} ({r['definition']})")
            for g in r["entries"]:
                lines.append(f"- {game_line(g, names)}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"
