from __future__ import annotations

from leaguepage.matchup_analysis import (COMPLETE, IN_PROGRESS, UNPLAYED, analyze_week,
                                         credit_median_game, derived_records,
                                         optimal_points, week_states, weekly_scores)

from fixtures import TEST_LEAGUE, populate_league, populate_matchups, set_records


def test_ten_team_week_pairs_five_matchups(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10)
    a = analyze_week(storage, TEST_LEAGUE, 1)
    assert len(a["matchups"]) == 5
    assert a["total_teams"] == 10


def test_twelve_team_week_pairs_six_matchups(storage):
    populate_league(storage, teams=12, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=12)
    a = analyze_week(storage, TEST_LEAGUE, 1)
    assert len(a["matchups"]) == 6


def test_no_matchup_data_returns_none(storage):
    populate_league(storage, teams=10, rounds=3, picks="none")
    assert analyze_week(storage, TEST_LEAGUE, 1) is None


def test_projection_unavailable_is_declared_not_fabricated(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10)
    a = analyze_week(storage, TEST_LEAGUE, 1)
    m = a["matchups"][0]
    assert m["projection"]["a"] is None and m["projection"]["margin"] is None
    assert any("projected_score" in u for u in m["unavailable"])
    assert any("games not yet played" in u for u in m["unavailable"])


def test_co_managed_team_appears_in_matchup(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete", co_managed_roster=1)
    populate_matchups(storage, week=1, teams=10)
    a = analyze_week(storage, TEST_LEAGUE, 1)
    t = a["matchups"][0]["teams"][0]
    assert t["co_managed"] and len(t["display_names"]) == 2


def test_history_and_streaks_from_played_weeks(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    # weeks 1-3 played: roster 1 beats roster 2 every time
    for wk in range(1, 4):
        populate_matchups(storage, week=wk, teams=10,
                          scores={rid: (150 - rid) if rid != 2 else 80 for rid in range(1, 11)})
    populate_matchups(storage, week=4, teams=10)  # upcoming
    set_records(storage, records={1: (3, 0, 447.0), 2: (0, 3, 240.0)})
    a = analyze_week(storage, TEST_LEAGUE, 4)
    m = a["matchups"][0]
    assert m["h2h"]["record"] == {1: 3, 2: 0}
    assert m["h2h"]["last_meeting"]["week"] == 3
    t1 = m["teams"][0]
    assert t1["streak"] == "W3"
    assert t1["all_play"]["wins"] == 27  # beat all 9 others, 3 weeks running
    assert t1["record"]["wins"] == 3
    assert a["weeks_played"] == 3


def test_no_history_states_absence(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10)
    a = analyze_week(storage, TEST_LEAGUE, 1)
    m = a["matchups"][0]
    assert m["h2h"]["meetings"] == [] and m["h2h"]["last_meeting"] is None


def test_optimal_points_greedy_with_flex():
    roster = ["QB", "RB", "WR", "FLEX", "BN", "BN"]
    players = [
        {"position": "QB", "points": 20.0},
        {"position": "RB", "points": 15.0},
        {"position": "RB", "points": 12.0},
        {"position": "WR", "points": 10.0},
        {"position": "TE", "points": 8.0},
    ]
    # QB20 + RB15 + WR10 + best flex remaining (RB12) = 57
    assert optimal_points(roster, players) == 57.0
    assert optimal_points(roster, []) is None


def test_every_matchup_has_evidence(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10)
    a = analyze_week(storage, TEST_LEAGUE, 1)
    prefixes = ("sleeper:", "adp:", "computed:", "archive:", "editorial:", "take:")
    for m in a["matchups"]:
        assert m["evidence"]
        assert all(e.startswith(prefixes) for e in m["evidence"])


# ------------------------------------------------- a week that is half played

def _full(teams=10, base=100.0):
    return {rid: base + rid for rid in range(1, teams + 1)}


def test_a_thursday_night_score_is_not_a_finished_week(storage):
    """Six of twelve teams on 0.00 is Sunday morning, not a final table.

    The old predicate counted a week as played the moment ANY roster had
    points, so the front page called a 39.82 to 0.00 fragment a final
    score and the standings crowned a leader on half a slate."""
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores=_full())
    populate_matchups(storage, week=2, teams=10, scores={1: 39.82, 2: 14.2})
    states = week_states(storage, TEST_LEAGUE.league_id, 3)
    assert states[1] == COMPLETE
    assert states[2] == IN_PROGRESS
    assert states[3] == UNPLAYED
    scores = weekly_scores(storage, TEST_LEAGUE.league_id, 3)
    assert max(len(v) for v in scores.values()) == 1, "week 2 is not in the record"


def test_the_half_played_week_is_available_when_asked_for(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores=_full())
    populate_matchups(storage, week=2, teams=10, scores={1: 39.82, 2: 14.2})
    scores = weekly_scores(storage, TEST_LEAGUE.league_id, 3, include_in_progress=True)
    assert max(len(v) for v in scores.values()) == 2


def test_a_week_everybody_played_is_complete(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores=_full())
    populate_matchups(storage, week=2, teams=10, scores=_full(base=90.0))
    states = week_states(storage, TEST_LEAGUE.league_id, 2)
    assert states == {1: COMPLETE, 2: COMPLETE}


def test_a_stalled_early_week_is_closed_by_a_later_one(storage):
    """A team on a bye, or a week Sleeper never finished writing, must not
    leave the site permanently reporting an in-progress week 1 in December."""
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores={1: 101.0, 2: 98.0})
    populate_matchups(storage, week=2, teams=10, scores=_full())
    states = week_states(storage, TEST_LEAGUE.league_id, 2)
    assert states[1] == COMPLETE, "an older half-week is over, whatever it looks like"
    assert states[2] == COMPLETE


def test_a_week_nobody_has_played_is_unplayed(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10)
    assert week_states(storage, TEST_LEAGUE.league_id, 1) == {1: UNPLAYED}


# ------------------------------------- the table agrees with its own caption

def test_a_half_played_week_does_not_advance_the_record(storage):
    """Sleeper's counter can already carry a week nobody has finished. Live
    on Disco: five rosters showed 2-0 while settings.fpts still held week 1
    alone, so the front page printed "The Dude Abides 2-0 · 169.2" under a
    caption reading "after week 1" -- one table, two different weeks.

    The counter being early is a separate matter from the counter being
    wrong; see the median-game tests below for the other half."""
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores=_full())
    populate_matchups(storage, week=2, teams=10, scores={1: 39.82, 2: 14.2})
    # Sleeper says everybody is 2-0; only week 1 has actually finished.
    set_records(storage, records={rid: (2, 0, 999.0) for rid in range(1, 11)})

    got = derived_records(storage, TEST_LEAGUE.league_id, 3)
    played = sum(r["wins"] + r["losses"] + r["ties"] for r in got.values())
    assert played == 10, "one game each, from the one week that finished"
    assert all(r["wins"] + r["losses"] <= 1 for r in got.values())
    # points agree with the same week
    assert got[1]["fpts"] == 101.0


def test_a_tie_is_a_tie(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10,
                      scores={rid: 100.0 for rid in range(1, 11)})
    got = derived_records(storage, TEST_LEAGUE.league_id, 1)
    assert got[1] == {"wins": 0, "losses": 0, "ties": 1, "fpts": 100.0, "pa": 100.0}


def test_no_completed_week_means_every_team_is_0_0(storage):
    """Not an empty dict. A caller reading the empty dict as "I have no
    record for this roster" fell back to Sleeper's counter, and that is how
    a week-1 preview came to announce the result of week 1."""
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores={1: 39.82, 2: 14.2})
    set_records(storage, records={rid: (1, 0, 999.0) for rid in range(1, 11)})
    got = derived_records(storage, TEST_LEAGUE.league_id, 2)
    assert len(got) == 10
    assert all(r == {"wins": 0, "losses": 0, "ties": 0, "fpts": 0.0, "pa": 0.0}
               for r in got.values())


def test_a_week_one_preview_does_not_contain_its_own_result(storage):
    """The going-into-week-1 record is 0-0 for everybody, however loudly
    Sleeper's counter disagrees. This reached the authoring packet: the
    Common Tactical Picture heading told the writer a team was 2-0 in a
    preview of the game that made it so."""
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores=_full())
    set_records(storage, records={rid: (2, 0, 999.0) for rid in range(1, 11)})
    teams = analyze_week(storage, TEST_LEAGUE, 1)["teams"]
    assert len(teams) == 10
    for t in teams.values():
        assert (t["record"]["wins"], t["record"]["losses"]) == (0, 0), t["display_name"]
        assert t["record"]["fpts"] == 0.0


# ------------------------------------------------- leagues that play a median

def test_a_median_league_gets_two_results_a_week(storage):
    """Sleeper computes `league_average_match` internally and folds it into
    the roster counter; it is nowhere in the matchup payload. Counting only
    the pairs published 1-0 for a team the league had at 2-0, on every row
    of the Disco standings."""
    populate_league(storage, teams=10, rounds=3, picks="complete", median_game=True)
    populate_matchups(storage, week=1, teams=10, scores=_full())
    got = derived_records(storage, TEST_LEAGUE.league_id, 1)
    played = sum(r["wins"] + r["losses"] + r["ties"] for r in got.values())
    assert played == 20, "ten head-to-head results plus ten against the median"
    # _full() is 101..110 against pairs (1,2) (3,4) ..., median 105.5, so the
    # odd rosters lose their game and the top five clear the line.
    assert got[10] == {"wins": 2, "losses": 0, "ties": 0, "fpts": 110.0, "pa": 109.0}
    assert got[1] == {"wins": 0, "losses": 2, "ties": 0, "fpts": 101.0, "pa": 102.0}


def test_the_median_can_disagree_with_the_head_to_head(storage):
    """The interesting case, and the one that reorders the table: beat your
    opponent and lose the median, or lose your game and clear the median.
    Both happened on Disco in week 1."""
    populate_league(storage, teams=4, rounds=3, picks="complete", median_game=True)
    # pairs are (1,2) and (3,4); the median of 90/80/200/150 is 120.0, and
    # it cuts across both games rather than along them
    populate_matchups(storage, week=1, teams=4,
                      scores={1: 90.0, 2: 80.0, 3: 200.0, 4: 150.0})
    got = derived_records(storage, TEST_LEAGUE.league_id, 1)
    assert (got[1]["wins"], got[1]["losses"]) == (1, 1)   # beat 2, missed the median
    assert (got[4]["wins"], got[4]["losses"]) == (1, 1)   # lost to 3, cleared it
    assert (got[3]["wins"], got[3]["losses"]) == (2, 0)
    assert (got[2]["wins"], got[2]["losses"]) == (0, 2)


def test_a_league_without_the_setting_is_untouched(storage):
    """The Surfeit is the control: same code, one game a week."""
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores=_full())
    got = derived_records(storage, TEST_LEAGUE.league_id, 1)
    assert sum(r["wins"] + r["losses"] + r["ties"] for r in got.values()) == 10


def test_a_median_score_exactly_on_the_line_is_a_tie(storage):
    populate_league(storage, teams=4, rounds=3, picks="complete", median_game=True)
    # median of 100/100/100/100 is 100.0: four pair ties and four median ties
    populate_matchups(storage, week=1, teams=4,
                      scores={rid: 100.0 for rid in range(1, 5)})
    got = derived_records(storage, TEST_LEAGUE.league_id, 1)
    assert all(r["ties"] == 2 and r["wins"] == 0 and r["losses"] == 0
               for r in got.values())


def test_a_median_leagues_derived_record_matches_sleepers_own_counter(storage):
    """The one external check available. Sleeper computes the median itself
    and writes the answer into settings.wins/losses, so if the derivation
    here is right the two agree exactly -- and if the setting is ever read
    wrongly again, they stop agreeing.

    Reproduced on the real data before this test existed: all twelve Disco
    rosters and all ten Surfeit rosters matched their Sleeper record.
    """
    populate_league(storage, teams=10, rounds=3, picks="complete", median_game=True)
    populate_matchups(storage, week=1, teams=10, scores=_full())
    # what Sleeper's own counter says after that week. The odd rosters lose
    # their game and the bottom five miss the 105.5 line, and those are two
    # different five -- rosters 7 and 9 lose and still clear it, which is
    # the whole reason a record here cannot be read off either half alone.
    sleeper = {1: (0, 2), 2: (1, 1), 3: (0, 2), 4: (1, 1), 5: (0, 2),
               6: (2, 0), 7: (1, 1), 8: (2, 0), 9: (1, 1), 10: (2, 0)}
    set_records(storage, records={rid: (w, l, 0.0) for rid, (w, l) in sleeper.items()})
    got = derived_records(storage, TEST_LEAGUE.league_id, 1)
    assert {rid: (r["wins"], r["losses"]) for rid, r in got.items()} == sleeper


def test_credit_median_game_adds_one_win_to_everybody_above_the_line():
    """The simulations' half of the format. A week where four teams score
    90/80/200/150 has a median of 120, so two of them bank a second win and
    two do not, and a team exactly on the line banks nothing."""
    wins = {1: 5, 2: 5, 3: 5, 4: 5}
    credit_median_game(wins, {1: 90.0, 2: 80.0, 3: 200.0, 4: 150.0}, True)
    assert wins == {1: 5, 2: 5, 3: 6, 4: 6}

    on_the_line = {1: 0, 2: 0, 3: 0}
    credit_median_game(on_the_line, {1: 100.0, 2: 100.0, 3: 100.0}, True)
    assert on_the_line == {1: 0, 2: 0, 3: 0}


def test_credit_median_game_does_nothing_to_a_league_without_one():
    wins = {1: 5, 2: 5}
    credit_median_game(wins, {1: 200.0, 2: 80.0}, False)
    assert wins == {1: 5, 2: 5}
    credit_median_game(wins, {}, True)          # a week nobody played
    assert wins == {1: 5, 2: 5}


def test_an_unpaired_roster_gets_no_median_result_either(storage):
    """A roster Sleeper returns without an opponent has real points and no
    result, and the median follows the same rule the pairs do. It is also
    kept out of the line itself, so a bye week cannot drag the median the
    other eight teams are measured against."""
    populate_league(storage, teams=4, rounds=3, picks="complete", median_game=True)
    rows = [
        {"roster_id": 1, "matchup_id": 1, "points": 120.0, "starters": [], "players_points": {}},
        {"roster_id": 2, "matchup_id": 1, "points": 80.0, "starters": [], "players_points": {}},
        # roster 3 has a matchup_id nobody else shares: a game with no opponent
        {"roster_id": 3, "matchup_id": 9, "points": 500.0, "starters": [], "players_points": {}},
    ]
    storage.save_matchups(TEST_LEAGUE.league_id, 1, rows)
    got = derived_records(storage, TEST_LEAGUE.league_id, 1)

    assert got[3] == {"wins": 0, "losses": 0, "ties": 0, "fpts": 500.0, "pa": 0.0}
    # the line is 100.0, the median of the pair alone -- not 120.0, which is
    # what a 500-point unpaired roster would have made it
    assert (got[1]["wins"], got[1]["losses"]) == (2, 0)
    assert (got[2]["wins"], got[2]["losses"]) == (0, 2)
    # roster 4 never appears in the week at all
    assert got[4] == {"wins": 0, "losses": 0, "ties": 0, "fpts": 0.0, "pa": 0.0}
