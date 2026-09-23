"""Who a claim is about.

Three separate failures put the wrong team's name on a published claim, and
all three shipped together on the Disco and Surfeit front pages:

    "Double has James Conner on IR..."
    -> George Kittle, James Conner are no longer on Statistical Anomalies's roster.
"""
from __future__ import annotations

from leaguepage.receipts import _distinctive_tokens, _names_one_team, extract_claims

NAME_TOKENS = {
    1: {"statistical", "anomalies", "mclovin"},
    7: {"goff'n", "with", "the", "boys", "sealed"},
    11: {"double", "tds"},
}


def test_a_function_word_in_a_team_name_does_not_identify_that_team():
    """"Goff'n with the Boys" contributed "with", unique among twelve names,
    so every sentence containing "with" named two teams and resolved to
    neither."""
    d = _distinctive_tokens(NAME_TOKENS)
    assert "with" not in d
    assert d["double"] == 11 and d["anomalies"] == 1 and d["boys"] == 7


def test_a_content_word_in_a_team_name_still_identifies_it():
    d = _distinctive_tokens({5: {"love", "sutton", "brocks"}, 1: {"anomalies"}})
    assert d["love"] == 5


def test_a_matchup_heading_names_two_teams_and_scopes_nothing():
    assert not _names_one_team(
        "MJS HURT Locker (MJ) vs Statistical Anomalies (McLovin)",
        {1: {"statistical", "anomalies", "mclovin"}, 3: {"mjs", "hurt", "locker"}})
    assert _names_one_team("Statistical Anomalies (McLovin)",
                           {1: {"statistical", "anomalies", "mclovin"},
                            3: {"mjs", "hurt", "locker"}})


def _snap(body: str) -> list[dict]:
    return [{"issue_key": "week-02", "issue_label": "Week 02", "season": "2026",
             "href": "2026/week-02/index.html",
             "sections": [{"title": "Common Tactical Picture",
                           "module_key": "ctp", "content_md": body}]}]


def test_the_sentence_subject_outranks_the_heading_it_sits_under():
    """The claim published against Statistical Anomalies was about Double."""
    body = ("### Statistical Anomalies (McLovin) vs Double TDs (Double)\n\n"
            "Double has James Conner on IR and George Kittle questionable "
            "with an Achilles, so the backfield that was thin in August is "
            "thinner now.\n")
    claims = extract_claims(_snap(body), "disco", NAME_TOKENS,
                            player_positions={"James Conner": "RB",
                                              "George Kittle": "TE"})
    assert claims, "the sentence carries a claim word and two players"
    assert {c["roster_id"] for c in claims} == {11}


# ------------------------------------- a terminator inside a quote is not an end

def test_an_exclamation_inside_a_quote_does_not_end_the_sentence():
    """A Surfeit team page published "...and Mike Evans (year 13!" as a
    verbatim quote. Measured across the published issues and the 55 archive
    files, the old expression left 178 of 3,795 sentences unbalanced."""
    from leaguepage.receipts import _sentences

    got = _sentences(
        'Borat showed up with a beautiful full-term baby: Christian '
        'McCaffrey in year 13! That is the whole plan.')
    assert got[0].endswith("year 13!"), got
    got = _sentences(
        'He is starting a kicker (who is on a bye, incredibly!) against '
        'the best defence in the league. That will not go well for him '
        'at all this weekend.')
    assert len(got) == 2, got
    assert got[0].count("(") == got[0].count(")"), got[0]


def test_a_bracket_that_never_closes_does_not_swallow_the_issue():
    """"(50/50" appears in the real corpus with no closing bracket. The
    splitter has to give up rather than return the rest of the file."""
    from leaguepage.receipts import _sentences

    text = "He took the (50/50 shot. " + ("Another ordinary sentence here. " * 30)
    got = _sentences(text)
    assert len(got) > 1, "the unbalanced bracket suspended everything"
    assert all(len(s) < 500 for s in got)


def test_an_unpunctuated_tail_is_still_not_a_sentence():
    from leaguepage.receipts import _sentences

    # `_sentences` also drops anything under 30 characters, so both of
    # these are comfortably long enough to be judged on punctuation alone.
    got = _sentences("This first one ends properly and is long enough. "
                     "This second one just trails off with no terminator")
    assert got == ["This first one ends properly and is long enough."]
