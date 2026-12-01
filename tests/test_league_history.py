"""Past seasons: stored once, read back as one game log, viewed by person.

Three synthetic seasons with the shapes that broke or could break this:
two roster ids that change hands between seasons (Disco's 2021), a manager
who leaves and one who joins, a median game that switches on, a tie, a
current season with a half-played week, and brackets whose `w` means the
higher scorer on one side and the lower scorer on the other.

No network: the Sleeper client is a stub that counts its calls.
"""
from __future__ import annotations

import pytest

from leaguepage import league_history as lh
from leaguepage.ingest import FINAL_KEY, HISTORY_KEY, sync_history, sync_league
from leaguepage.sleeper import SleeperAPIError

from fixtures import TEST_LEAGUE

CUR, P25, P24 = TEST_LEAGUE.league_id, "P2025", "P2024"


def _league(lid, season, status, prev, *, median=False, playoff_start=3, last_scored=None):
    settings = {"num_teams": 4, "playoff_week_start": playoff_start, "playoff_teams": 2,
                "league_average_match": 1 if median else 0, "playoff_round_type": 0}
    if last_scored:
        settings["last_scored_leg"] = last_scored
    return {"league_id": lid, "name": "Test", "season": season, "status": status,
            "previous_league_id": prev, "total_rosters": 4,
            "scoring_settings": {"rec": 0.5}, "settings": settings}


def _rows(games):
    """[(roster, pts, roster, pts)] -> Sleeper matchup rows, one id per game."""
    rows = []
    for mid, (ra, pa, rb, pb) in enumerate(games, 1):
        rows += [{"roster_id": ra, "matchup_id": mid, "points": pa},
                 {"roster_id": rb, "matchup_id": mid, "points": pb}]
    return rows


def _final(t1, t2, w, p=1):
    return {"r": 1, "m": 1, "t1": t1, "t2": t2, "w": w, "l": t2 if w == t1 else t1, "p": p}


def _save(s, lid, season, status, prev, owners, weeks, *, median=False, playoff_start=3,
          winners=(), losers=(), marker=True):
    s.save_league(lid, _league(lid, season, status, prev, median=median,
                               playoff_start=playoff_start))
    # display_name is a login handle: nothing below may ever print it
    s.save_league_users(lid, [{"user_id": o, "display_name": f"handle_{o}",
                               "metadata": {"team_name": f"{o} team {season}"}}
                              for o in owners.values()])
    s.save_rosters(lid, [{"roster_id": r, "owner_id": o} for r, o in owners.items()])
    for wk, games in weeks.items():
        s.save_matchups(lid, wk, _rows(games))
    s.save_bracket(lid, "winners", list(winners))
    s.save_bracket(lid, "losers", list(losers))
    if marker:
        s.set_meta(HISTORY_KEY.format(league_id=lid), "2026-01-01T00:00:00+00:00")


def build_history(s, *, p24_marker=True):
    # 2024: four teams, no median. u1 wins the title, u4 loses the toilet bowl.
    _save(s, P24, "2024", "complete", None, {1: "u1", 2: "u2", 3: "u3", 4: "u4"}, {
        1: [(1, 120.0, 2, 100.0), (3, 90.0, 4, 95.0)],
        2: [(1, 110.0, 3, 80.0), (2, 130.0, 4, 70.0)],
        3: [(1, 140.0, 2, 135.0), (3, 85.0, 4, 60.0)],
    }, winners=[_final(1, 2, w=1)], losers=[_final(3, 4, w=4)], marker=p24_marker)
    # 2025: rosters 1 and 2 swap owners, u4 leaves, u5 joins, median on, a tie.
    _save(s, P25, "2025", "complete", P24, {1: "u2", 2: "u1", 3: "u3", 4: "u5"}, {
        1: [(1, 100.0, 2, 100.0), (3, 150.0, 4, 95.0)],
        2: [(2, 125.0, 3, 120.0), (1, 95.0, 4, 105.0)],
        3: [(2, 101.0, 3, 99.0), (1, 88.0, 4, 92.0)],
    }, median=True, winners=[_final(2, 3, w=2)], losers=[_final(1, 4, w=1)])
    # 2026: in season. Week 1 final, week 2 half-played, week 3 not started.
    _save(s, CUR, "2026", "in_season", P25, {1: "u1", 2: "u2", 3: "u3", 4: "u5"}, {
        1: [(1, 130.0, 2, 110.0), (3, 100.0, 4, 120.0)],
        2: [(1, 50.0, 2, 0.0), (3, 0.0, 4, 0.0)],
        3: [(1, 0.0, 3, 0.0), (2, 0.0, 4, 0.0)],
    }, playoff_start=15, marker=False)


@pytest.fixture
def hist(storage):
    build_history(storage)
    return storage


# ------------------------------------------------------------ the log

def test_seasons_walk_back_oldest_first(hist):
    assert [x.season for x in lh.seasons(hist, CUR)] == ["2024", "2025", "2026"]


def test_a_past_season_without_its_marker_is_not_read(storage):
    """The marker is written in the same transaction as the season, so a
    season without one is half-written and stays out -- with everything
    behind it, so the history never has a hole in the middle."""
    build_history(storage, p24_marker=False)
    assert [x.season for x in lh.seasons(storage, CUR)] == ["2025", "2026"]


def test_the_current_season_counts_completed_weeks_only(hist):
    games = lh.game_log(hist, CUR)
    current = [g for g in games if g.season == "2026"]
    assert {g.week for g in current} == {1}, "the half-played week 2 is not a result"
    assert min(g.points for g in games) == 60.0, "a 0.00 from an unplayed week is not a low score"


def test_bracket_games_are_classified_and_dated_by_round(hist):
    games = lh.game_log(hist, CUR)
    kinds = {(g.season, g.week, g.kind) for g in games}
    assert ("2024", 3, lh.PLAYOFF) in kinds and ("2024", 3, lh.CONSOLATION) in kinds
    assert not any(g.kind != lh.REGULAR for g in games if g.week < 3)


def test_every_game_is_in_the_log_from_both_sides(hist):
    games = lh.game_log(hist, CUR)
    by_ref: dict[tuple, list] = {}
    for g in games:
        by_ref.setdefault((g.evidence, g.week), []).append(g)
    assert all(len(v) == 2 for v in by_ref.values())


# ------------------------------------------------------------ people, not rosters

def test_head_to_head_follows_the_person_across_seat_changes(hist):
    """u1 was roster 1 in 2024, roster 2 in 2025 and roster 1 again in 2026.
    A roster-keyed history would hand his 2025 games to u2."""
    games = lh.game_log(hist, CUR)
    h = lh.head_to_head(games, "u1", "u2")
    assert [(g.season, g.week) for g in h["meetings"]] == [
        ("2024", 1), ("2024", 3), ("2025", 1), ("2026", 1)]
    assert h["record"] == {"W": 3, "L": 0, "T": 1}


def test_matchup_history_keys_every_meeting_by_this_seasons_rosters(hist):
    out = lh.matchup_history(hist, CUR, 1, 2, through_week=1)
    assert out["record"] == {1: 3, 2: 0} and out["ties"] == 1
    tie = next(m for m in out["meetings"] if m["season"] == "2025")
    assert tie["points"] == {1: 100.0, 2: 100.0} and tie["winner"] is None
    final = next(m for m in out["meetings"] if m["kind"] == lh.PLAYOFF)
    assert final["points"] == {1: 140.0, 2: 135.0} and final["winner"] == 1
    assert out["last_meeting"]["season"] == "2026"
    assert out["seasons"] == ["2024", "2025", "2026"]


def test_matchup_history_stops_at_the_week_before_this_one(hist):
    out = lh.matchup_history(hist, CUR, 1, 2, through_week=0)
    assert [m["season"] for m in out["meetings"]] == ["2024", "2024", "2025"]


def test_an_ownerless_roster_gets_this_seasons_meetings_only(hist):
    rosters = hist.get_rosters(CUR)
    for r in rosters:
        if r["roster_id"] == 2:
            r["owner_id"] = None
    hist.save_rosters(CUR, rosters)
    out = lh.matchup_history(hist, CUR, 1, 2, through_week=1)
    assert [m["season"] for m in out["meetings"]] == ["2026"]


def test_names_are_team_names_never_handles(hist):
    names = lh.owner_names(hist, CUR)
    assert names["u1"]["name"] == "u1 team 2026" and names["u1"]["active"]
    assert names["u4"] == {"name": "u4 team 2024", "seasons": ["2024"], "active": False,
                           "last_season": "2024"}
    text = lh.history_md(hist, CUR, display_name="TEST")
    assert "handle_" not in text


def test_the_products_own_public_name_wins_for_the_current_season(hist):
    names = lh.owner_names(hist, CUR, {1: "The Confirmed Name"})
    assert names["u1"]["name"] == "The Confirmed Name"


# ------------------------------------------------------------ the views

def test_the_median_game_is_its_own_record(hist):
    recs = lh.all_time_records(lh.game_log(hist, CUR))
    assert recs["u1"]["median"] == {"W": 1, "L": 0, "T": 1}
    assert recs["u2"]["median"] == {"W": 0, "L": 1, "T": 1}
    assert recs["u4"]["median"] == {"W": 0, "L": 0, "T": 0}, "2024 had no median game"
    assert lh.record_str(recs["u1"][lh.REGULAR]) == "4-0-1", "head-to-head never includes it"
    assert lh.record_str(recs["u1"][lh.PLAYOFF]) == "2-0"


def test_finishes_come_from_points_and_the_brackets_two_meanings_of_w(hist):
    games = lh.game_log(hist, CUR)
    fin = {f["season"]: f for f in lh.season_finishes(hist, CUR, games)}
    assert set(fin) == {"2024", "2025"}, "the season in progress has no finish"
    assert (fin["2024"]["champion"], fin["2024"]["runner_up"]) == ("u1", "u2")
    assert fin["2024"]["toilet_bowl"] == "u4"
    assert fin["2025"]["toilet_bowl"] == "u2"
    assert not fin["2024"]["notes"] and not fin["2025"]["notes"]
    # wins (head-to-head plus median) then points for
    assert (fin["2025"]["regular_first"], fin["2025"]["regular_last"]) == ("u3", "u2")
    assert lh.titles(list(fin.values())) == {"u1": ["2024", "2025"]}


def test_a_bracket_that_contradicts_the_points_is_noted_not_obeyed(hist):
    hist.save_bracket(P24, "winners", [_final(1, 2, w=2)])
    fin = lh.season_finishes(hist, CUR, lh.game_log(hist, CUR))[0]
    assert fin["champion"] == "u1"
    assert any("do not match" in n for n in fin["notes"])


def test_streaks_run_across_seasons_and_a_tie_ends_one(hist):
    st = lh.streaks(lh.game_log(hist, CUR))
    u1 = st["u1"]
    assert u1["current"] == "W3"
    # 2024 wk1-3 and 2025 wk2 to 2026 wk1 are both three long; the later one is kept
    best = u1["longest_win"]
    assert best["length"] == 3
    assert (best["start"].season, best["start"].week) == ("2025", 2)
    assert (best["end"].season, best["end"].week) == ("2026", 1)
    assert st["u4"]["current"] == "L2" and st["u4"]["longest_win"]["length"] == 1


def test_record_book_definitions(hist):
    book = {r["key"]: r for r in lh.record_book(lh.game_log(hist, CUR), top=5)}
    worst = book["worst_loss"]["entries"][0]
    assert (worst.owner_id, worst.margin) == ("u4", -60.0)
    assert book["high_score"]["entries"][0].points == 150.0
    closest = book["closest_game"]["entries"]
    assert closest[0].margin == 0.0
    assert len({(g.evidence, g.week) for g in closest}) == len(closest), "no game twice"
    assert book["unluckiest_loss"]["entries"][0].points == 135.0
    # every kind of game counts: the 2024 toilet bowl was won with 85
    assert book["luckiest_win"]["entries"][0].points == 85.0


def test_record_book_for_one_season(hist):
    book = {r["key"]: r for r in lh.record_book(lh.game_log(hist, CUR), season="2026")}
    assert [g.points for g in book["high_score"]["entries"]] == [130.0, 120.0, 110.0]


def test_rules_notes_read_each_seasons_own_settings(hist):
    notes = lh.rules_notes(hist, CUR)
    assert "2025: median game off -> on" in notes
    assert "2026: median game on -> off" in notes
    assert "2026: playoffs from week 3 -> 15" in notes


def test_one_season_league_says_there_is_no_history(storage):
    _save(storage, CUR, "2026", "in_season", None, {1: "u1", 2: "u2"},
          {1: [(1, 100.0, 2, 90.0)]}, playoff_start=15, marker=False)
    text = lh.history_md(storage, CUR, display_name="TEST")
    assert "no earlier history" in text


def test_no_seasons_at_all_says_so(storage):
    assert "No seasons synced" in lh.history_md(storage, CUR, display_name="TEST")


# ------------------------------------------------------------ cross-checks

def test_ledger_crosscheck_verdicts(hist):
    games = lh.game_log(hist, CUR)
    finishes = lh.season_finishes(hist, CUR, games)
    ledger = [{"season": "2024", "champion": "Uno", "last_place": "Four"},
              {"season": "2025", "champion": "Tres", "last_place": "Nobody Knows"}]
    rows = {r["season"]: r for r in lh.ledger_crosscheck(
        ledger, finishes, {"uno": "u1", "four": "u4", "tres": "u3"})}
    assert rows["2024"]["champion_check"] == "agrees"
    assert rows["2024"]["toilet_bowl_check"] == "agrees"
    assert rows["2025"]["champion_check"] == "DISAGREES"
    assert rows["2025"]["toilet_bowl_check"] == "unchecked"


def test_schedule_pins_names_the_aliases_do_not_cover(hist):
    games = lh.game_log(hist, CUR)
    pairs = [(1, "one", "two"), (1, "three", "four"), (2, "one", "three"), (2, "two", "four")]
    pinned, bad = lh.infer_by_schedule(pairs, games, "2024", {"one": "u1"})
    assert pinned == {"one": "u1", "two": "u2", "three": "u3", "four": "u4"} and not bad


def test_schedule_exposes_a_seed_that_cannot_be_true(hist):
    games = lh.game_log(hist, CUR)
    pairs = [(1, "one", "two"), (1, "three", "four"), (2, "one", "three"), (2, "two", "four")]
    # u1 played u2 in week 1, so "one" cannot be u1 if "two" is u3
    _pinned, bad = lh.infer_by_schedule(pairs, games, "2024", {"one": "u1", "two": "u3"})
    assert bad


def test_reconstruction_crosscheck_counts_agreement(hist):
    games = lh.game_log(hist, CUR)
    rec = {"season": "2024", "names": {"one": "One", "two": "Two", "three": "Three", "four": "Four"},
           "results": [{"week": 1, "winner": "one", "loser": "two"},
                       {"week": 1, "winner": "four", "loser": "three"},
                       {"week": 2, "winner": "one", "loser": "three"},
                       {"week": 2, "winner": "four", "loser": "two"}]}   # wrong: u2 won
    out = lh.reconstruction_crosscheck(rec, games, {"one": "u1"})
    assert len(out["agree"]) == 3 and len(out["disagree"]) == 1
    assert out["by_alias"] == ["one"] and set(out["by_schedule"]) == {"two", "three", "four"}


# ------------------------------------------------------------ ingest

class StubSleeper:
    """Answers from dicts, counts every call, fails where told to."""

    def __init__(self, leagues, matchups=None, fail=()):
        self.leagues, self.matchups, self.fail = leagues, matchups or {}, set(fail)
        self.calls: list[tuple] = []

    def _call(self, *key):
        self.calls.append(key)
        if key in self.fail:
            raise SleeperAPIError(f"stub failure {key}")

    def get_league(self, lid):
        self._call("league", lid)
        return self.leagues.get(lid)

    def get_rosters(self, lid):
        self._call("rosters", lid)
        return [{"roster_id": r, "owner_id": f"u{r}"} for r in (1, 2)]

    def get_league_users(self, lid):
        self._call("users", lid)
        return [{"user_id": f"u{r}", "metadata": {"team_name": f"T{r}"}} for r in (1, 2)]

    def get_matchups(self, lid, week):
        self._call("matchups", lid, week)
        return self.matchups.get((lid, week), _rows([(1, 0.0, 2, 0.0)]))

    def get_transactions(self, lid, week):
        self._call("transactions", lid, week)
        return []

    def get_winners_bracket(self, lid):
        self._call("winners", lid)
        return [_final(1, 2, w=1)]

    def get_losers_bracket(self, lid):
        self._call("losers", lid)
        return []

    def get_drafts(self, lid):
        self._call("drafts", lid)
        return []

    def get_draft_picks(self, draft_id):
        self._call("picks", draft_id)
        return []


def _chain():
    return {P25: _league(P25, "2025", "complete", P24, last_scored=3),
            P24: _league(P24, "2024", "complete", None, last_scored=3)}


def test_history_is_fetched_once_and_then_never_again(storage):
    storage.save_league(CUR, _league(CUR, "2026", "in_season", P25, playoff_start=15))
    client = StubSleeper(_chain())
    first = sync_history(client, storage, TEST_LEAGUE)
    assert first.fetched == ["2025", "2024"] and not first.warnings
    assert storage.get_matchups(P24, 3) and not storage.get_matchups(P24, 4)
    assert storage.get_bracket(P24, "winners")
    assert [x.season for x in lh.seasons(storage, CUR)] == ["2024", "2025", "2026"]

    client.calls.clear()
    again = sync_history(client, storage, TEST_LEAGUE)
    assert client.calls == [], "a stored season costs no request"
    assert again.fetched == [] and again.stored == ["2025", "2024"]


def test_a_failed_season_leaves_nothing_half_written(storage):
    storage.save_league(CUR, _league(CUR, "2026", "in_season", P25, playoff_start=15))
    client = StubSleeper(_chain(), fail={("matchups", P24, 2)})
    with pytest.raises(SleeperAPIError):
        sync_history(client, storage, TEST_LEAGUE)
    assert storage.get_meta(HISTORY_KEY.format(league_id=P25)), "2025 finished before it"
    assert storage.get_league(P24) is None and not storage.get_matchups(P24, 1)
    assert not storage.get_meta(HISTORY_KEY.format(league_id=P24))

    client.fail.clear()
    client.calls.clear()
    out = sync_history(client, storage, TEST_LEAGUE)
    assert out.fetched == ["2024"] and ("league", P25) not in client.calls


def test_the_walk_stops_at_a_missing_or_unfinished_season(storage):
    storage.save_league(CUR, _league(CUR, "2026", "in_season", P25, playoff_start=15))
    missing = sync_history(StubSleeper({}), storage, TEST_LEAGUE)
    assert missing.fetched == [] and "404" in missing.warnings[0]

    chain = _chain()
    chain[P24]["status"] = "in_season"
    out = sync_history(StubSleeper(chain), storage, TEST_LEAGUE)
    assert out.fetched == ["2025"] and "not 'complete'" in out.warnings[0]


def test_history_needs_the_current_season_first(storage):
    out = sync_history(StubSleeper(_chain()), storage, TEST_LEAGUE)
    assert out.fetched == [] and "ordinary sync" in out.warnings[0]


# ------------------------------------------------------------ the week holes

def _current_client():
    return StubSleeper({CUR: _league(CUR, "2026", "in_season", None, playoff_start=15)})


def _weeks_fetched(client):
    return sorted({c[2] for c in client.calls if c[0] == "matchups"})


def test_a_first_sync_fetches_every_week_not_yet_final(storage):
    """The database sat at week 2 while Sleeper reached week 12, because a
    sync only ever looked one week back."""
    client = _current_client()
    sync_league(client, storage, TEST_LEAGUE, week=5, weeks_back=1)
    assert _weeks_fetched(client) == list(range(1, 15)), "played weeks plus the schedule"
    assert storage.get_meta(FINAL_KEY.format(league_id=CUR)) == "3"


def test_later_syncs_refetch_from_the_first_week_not_final(storage):
    client = _current_client()
    sync_league(client, storage, TEST_LEAGUE, week=5, weeks_back=1)
    client.calls.clear()
    sync_league(client, storage, TEST_LEAGUE, week=5, weeks_back=1)
    assert _weeks_fetched(client) == [4, 5], "last week is refetched for stat corrections"
    client.calls.clear()
    sync_league(client, storage, TEST_LEAGUE, week=9, weeks_back=1)
    assert _weeks_fetched(client) == [4, 5, 6, 7, 8, 9], "a skipped month is filled"
    assert storage.get_meta(FINAL_KEY.format(league_id=CUR)) == "7"


def test_a_week_that_failed_is_not_marked_final(storage):
    client = _current_client()
    client.fail = {("matchups", CUR, 2)}
    result = sync_league(client, storage, TEST_LEAGUE, week=5, weeks_back=1)
    assert result.ok and any("week 2" in w for w in result.warnings)
    assert storage.get_meta(FINAL_KEY.format(league_id=CUR)) == "1"
    client.fail.clear()
    client.calls.clear()
    sync_league(client, storage, TEST_LEAGUE, week=5, weeks_back=1)
    assert _weeks_fetched(client)[0] == 2


def test_brackets_are_kept_once_the_playoffs_start(storage):
    client = _current_client()
    sync_league(client, storage, TEST_LEAGUE, week=14, weeks_back=1)
    assert storage.get_bracket(CUR, "winners") == []
    sync_league(client, storage, TEST_LEAGUE, week=15, weeks_back=1)
    assert storage.get_bracket(CUR, "winners") == [_final(1, 2, w=1)]
