"""Pull everything both leagues need from Sleeper and persist it locally.

Adapted from Fantasy Bot's sync.py, extended with draft ingestion. Weekly runs
re-fetch only what can change; the ~5MB players dictionary is refreshed at most
once every 20 hours (Sleeper asks for at most once a day).

Past seasons come along too. Each Sleeper league carries the id of the season
before it (`previous_league_id`), and Disco's chain runs back to 2019. A
finished season cannot change, so it is fetched once, written in one
transaction, and never asked for again: after the first run the history walk
makes no requests at all.
"""
from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field

from leaguepage.config import LEAGUES, League
from leaguepage.sleeper import SleeperClient, SleeperAPIError
from leaguepage.storage import Storage

logger = logging.getLogger(__name__)

PLAYERS_REFRESH_INTERVAL = dt.timedelta(hours=20)

# meta keys, one row per Sleeper league id (a season is a league id)
FINAL_KEY = "weeks_final_through:{league_id}"
HISTORY_KEY = "history_synced:{league_id}"


@dataclass
class SyncResult:
    league: League
    ok: bool
    rosters: int = 0
    users: int = 0
    drafts: int = 0
    picks: int = 0
    weeks_synced: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    history: HistoryResult | None = None


@dataclass
class HistoryResult:
    league: League
    fetched: list[str] = field(default_factory=list)   # seasons pulled this run
    stored: list[str] = field(default_factory=list)    # seasons already on disk
    warnings: list[str] = field(default_factory=list)


def ensure_players_cached(client: SleeperClient, storage: Storage, *, force: bool = False) -> None:
    last_updated = storage.players_last_updated()
    is_stale = force or last_updated is None or (
        dt.datetime.now(dt.timezone.utc) - last_updated > PLAYERS_REFRESH_INTERVAL
    )
    if not is_stale:
        logger.info("Players cache fresh as of %s (%d players)", last_updated, storage.player_count())
        return
    logger.info("Fetching /players/nfl (~5MB)...")
    players = client.get_all_players()
    if not players:
        if storage.player_count() > 0:
            logger.warning("Players fetch returned empty; keeping stale cache")
            return
        raise RuntimeError("Players fetch returned no data and no local cache exists")
    storage.save_players(players)
    logger.info("Cached %d players", len(players))


def current_week(client: SleeperClient) -> tuple[int, str]:
    """Return (week, season_type). Sleeper's week counter runs during the
    preseason too ("week 3" in August means preseason week 3), so outside the
    regular season we clamp to fantasy week 1."""
    state = client.get_nfl_state()
    season_type = state.get("season_type") or "regular"
    if season_type != "regular":
        return 1, season_type
    week = state.get("display_week") or state.get("week") or 1
    return max(1, int(week)), season_type


def sync_league(
    client: SleeperClient,
    storage: Storage,
    league: League,
    *,
    week: int,
    weeks_back: int = 1,
) -> SyncResult:
    result = SyncResult(league, ok=False)
    try:
        league_data = client.get_league(league.league_id)
        if league_data is None:
            result.error = "league not found (404)"
            return result
        storage.save_league(league.league_id, league_data)

        rosters = client.get_rosters(league.league_id)
        storage.save_rosters(league.league_id, rosters)
        result.rosters = len(rosters)

        users = client.get_league_users(league.league_id)
        storage.save_league_users(league.league_id, users)
        result.users = len(users)

        for r in rosters:
            if not r.get("owner_id"):
                result.warnings.append(f"roster {r.get('roster_id')} has no owner")

        for draft in client.get_drafts(league.league_id):
            storage.save_draft(draft)
            result.drafts += 1
            picks = client.get_draft_picks(draft["draft_id"])
            if picks:
                storage.save_draft_picks(draft["draft_id"], picks)
                result.picks += len(picks)
            elif draft.get("status") == "complete":
                result.warnings.append(f"draft {draft['draft_id']} complete but no picks returned")

        # Sleeper publishes the whole regular season's pairings up front and
        # fills the points in as they are scored, so asking for a future week
        # returns real matchup_ids with zero points. Fetching them is what
        # lets the playoff model simulate the schedule that will actually be
        # played instead of pairing the league at random every simulated
        # week. Future weeks are fetched once and then left alone -- their
        # pairings do not change -- so a re-sync stays cheap.
        playoff_start = int((league_data.get("settings") or {})
                            .get("playoff_week_start") or 15)
        # Every week that is not yet final on disk is fetched, however long
        # ago it was. `weeks_back` alone left a hole for every week nobody
        # synced: the database sat at week 2 while Sleeper reached week 12,
        # and nothing said so.
        final_through = _final_through(storage, league.league_id)
        first = max(1, min(week - weeks_back + 1, final_through + 1))
        failed: list[int] = []
        for w in range(first, max(week, playoff_start - 1) + 1):
            future = w > week
            if future and _has_pairings(storage, league.league_id, w):
                continue
            try:
                storage.save_matchups(league.league_id, w, client.get_matchups(league.league_id, w))
                if not future:   # a week nobody has played has no transactions
                    storage.save_transactions(
                        league.league_id, w, client.get_transactions(league.league_id, w))
                result.weeks_synced.append(w)
            except SleeperAPIError as exc:
                failed.append(w)
                result.warnings.append(f"week {w} skipped: {exc}")
        # Final means fetched after the week that followed it had begun.
        # The week just before this one is not final yet -- stat corrections
        # land in the days after a game -- so it is fetched again next time.
        settled = min([week - 2] + [w - 1 for w in failed])
        if settled > final_through:
            storage.set_meta(FINAL_KEY.format(league_id=league.league_id), str(settled))

        if week >= playoff_start:
            storage.save_bracket(league.league_id, "winners",
                                 client.get_winners_bracket(league.league_id))
            storage.save_bracket(league.league_id, "losers",
                                 client.get_losers_bracket(league.league_id))

        result.ok = True
        return result
    except SleeperAPIError as exc:
        logger.error("Failed syncing %s: %s", league.slug, exc)
        result.error = str(exc)
        return result


def _has_pairings(storage: Storage, league_id: str, week: int) -> bool:
    """Whether a future week's schedule is already stored."""
    rows = storage.get_matchups(league_id, week)
    return bool(rows) and any(r.get("matchup_id") is not None for r in rows)


def _final_through(storage: Storage, league_id: str) -> int:
    """Weeks 1..N of this league are final on disk. 0 when never recorded,
    which fetches the whole season once -- the safe reading of a database
    that predates the marker."""
    raw = storage.get_meta(FINAL_KEY.format(league_id=league_id))
    return int(raw) if raw else 0


def sync_history(client: SleeperClient, storage: Storage, league: League) -> HistoryResult:
    """Walk back through the league's past seasons and store any not yet held.

    Starts from the current season's stored payload, so it needs one
    ordinary sync first. A season is skipped without a request when its
    marker is present; the marker is written in the same transaction as the
    season's data, so a run that dies halfway leaves no marker and the next
    run fetches that season again from the start.
    """
    result = HistoryResult(league)
    current = storage.get_league(league.league_id)
    if current is None:
        result.warnings.append("current season not synced yet; history needs one ordinary sync first")
        return result
    prev_id = current.get("previous_league_id")
    seen = {league.league_id}
    while prev_id and prev_id not in seen:
        seen.add(prev_id)
        stored = storage.get_league(prev_id)
        if stored is not None and storage.get_meta(HISTORY_KEY.format(league_id=prev_id)):
            result.stored.append(str(stored.get("season")))
            prev_id = stored.get("previous_league_id")
            continue
        data = client.get_league(prev_id)
        if data is None:
            result.warnings.append(f"league {prev_id} not found (404); the history stops here")
            break
        season = str(data.get("season"))
        if data.get("status") != "complete":
            # A past season that is not finished is not something to guess
            # about, and every view walks the chain through stored seasons,
            # so stopping here is what keeps the history contiguous.
            result.warnings.append(f"{season} ({prev_id}) has status {data.get('status')!r}, "
                                   "not 'complete'; the history stops here")
            break
        _store_past_season(storage, prev_id, data, _fetch_past_season(client, prev_id, data))
        result.fetched.append(season)
        prev_id = data.get("previous_league_id")
    return result


def _fetch_past_season(client: SleeperClient, league_id: str, data: dict) -> dict:
    """Everything one finished season has, fetched before anything is written."""
    settings = data.get("settings") or {}
    winners = client.get_winners_bracket(league_id)
    losers = client.get_losers_bracket(league_id)
    # The last week that counted. Sleeper records it, and the bracket's
    # depth says the same thing (2019: playoffs from week 14, three rounds,
    # last scored week 16). Later weeks are NFL weeks nobody played for.
    playoff_start = int(settings.get("playoff_week_start") or 15)
    rounds = max((int(g.get("r") or 0) for g in winners), default=0)
    last_week = max(int(settings.get("last_scored_leg") or 0), playoff_start - 1 + rounds)
    weeks = range(1, last_week + 1)
    return {
        "users": client.get_league_users(league_id),
        "rosters": client.get_rosters(league_id),
        "matchups": {w: client.get_matchups(league_id, w) for w in weeks},
        "transactions": {w: client.get_transactions(league_id, w) for w in weeks},
        "winners": winners,
        "losers": losers,
        "drafts": [(d, client.get_draft_picks(d["draft_id"]))
                   for d in client.get_drafts(league_id)],
    }


def _store_past_season(storage: Storage, league_id: str, data: dict, fetched: dict) -> None:
    with storage.transaction():
        storage.save_league(league_id, data)
        storage.save_league_users(league_id, fetched["users"])
        storage.save_rosters(league_id, fetched["rosters"])
        for w, rows in fetched["matchups"].items():
            storage.save_matchups(league_id, w, rows)
        for w, rows in fetched["transactions"].items():
            storage.save_transactions(league_id, w, rows)
        storage.save_bracket(league_id, "winners", fetched["winners"])
        storage.save_bracket(league_id, "losers", fetched["losers"])
        for draft, picks in fetched["drafts"]:
            storage.save_draft(draft)
            if picks:
                storage.save_draft_picks(draft["draft_id"], picks)
        storage.set_meta(HISTORY_KEY.format(league_id=league_id),
                         dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))


def sync_all(
    storage: Storage,
    *,
    weeks_back: int = 1,
    refresh_players: bool = True,
) -> list[SyncResult]:
    client = SleeperClient()
    if refresh_players:
        ensure_players_cached(client, storage)
    week, season_type = current_week(client)
    storage.set_meta("current_week", str(week))
    storage.set_meta("season_type", season_type)
    results = []
    for league in LEAGUES:
        logger.info("Syncing %s (%s)...", league.slug, league.league_id)
        result = sync_league(client, storage, league, week=week, weeks_back=weeks_back)
        if result.ok:
            result.history = _history_or_warning(client, storage, league)
        results.append(result)
    return results


def sync_history_all(storage: Storage) -> list[HistoryResult]:
    """Past seasons only. Touches no current-season row and no meta key the
    Desk reads, so it is safe to run in the middle of an issue."""
    client = SleeperClient()
    return [_history_or_warning(client, storage, league) for league in LEAGUES]


def _history_or_warning(client: SleeperClient, storage: Storage, league: League) -> HistoryResult:
    # A history failure must not fail the week's sync: the current season
    # is what the issue needs, and the walk picks up where it stopped next run.
    try:
        return sync_history(client, storage, league)
    except SleeperAPIError as exc:
        logger.error("History sync failed for %s: %s", league.slug, exc)
        return HistoryResult(league, warnings=[f"history sync failed: {exc}"])
