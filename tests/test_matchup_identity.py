"""What a matchup is called, and whose words the board shows.

A game had been identified three ways and two of them moved. The packet
slug is built from display names before public names resolve, so it churns
the moment a team is named -- The Surfeit's week 1 holds seven
`matchup_state` rows for five games because two were stranded that way. The
public anchor churns on a rename. Both are display strings doing a key's
job.

The two roster ids do not move, and that is what everything here keys on.

The second half of the file is the authority rule: after an issue ships,
what the board shows is what the published snapshot says he wrote. It used
to ask Desk workflow state, which publishing never advances -- Disco's
week-2 rows still read `packet_ready`, stamped nine seconds before that
issue published -- so all eleven cards showed a machine-written Scout View
while 14,637 characters of his previews were already public inside the
issue.
"""
from __future__ import annotations

import pytest

from leaguepage.matchup_identity import (excerpt_of, key_of_matchup, matchup_key,
                                         previews_from_snapshot, resolve_side,
                                         split_ctp)

NAMES = {1: "Statistical Anomalies (McLovin)", 2: "Swanson", 3: "Wild SeeKats (Seebass/Kats)",
         4: "Dave", 5: "Gary", 6: "MJS HURT Locker (MJ)",
         7: "SHACtin' a Fool \U0001f43b (SHAC)", 8: "L’entente Discordiale (Borat/Jack)",
         9: "Swifty Mahomey (Pappie)", 10: "Los Bandidos (Bandit)"}


def snapshot(ctp: str, *, matchups=None, names=NAMES) -> dict:
    """An issue as the build holds it: its own frozen `teams`, and the
    frozen `matchups` when publication could place the headings."""
    snap = {"league": "surfeit", "season": "2026", "issue_key": "week-02",
            "published_at": "2026-09-18T12:23:00+00:00",
            "teams": [{"roster_id": rid, "public_name": nm} for rid, nm in names.items()],
            "sections": [{"module_key": "lowdown", "title": "The Lowdown",
                          "content_md": "Not a matchup section."},
                         {"module_key": "ctp", "title": "Common Tactical Picture",
                          "content_md": ctp}]}
    if matchups is not None:
        snap["matchups"] = matchups
    return snap


# ------------------------------------------------------------------ the key

def test_the_key_is_the_two_rosters_and_does_not_care_which_is_first():
    assert matchup_key(2, [7, 3]) == matchup_key(2, [3, 7]) == "2:3:7"


def test_a_different_week_is_a_different_game():
    assert matchup_key(2, [3, 7]) != matchup_key(13, [3, 7])


def test_renaming_a_team_does_not_change_the_key():
    """The whole point. A display slug would have changed here."""
    m = {"teams": [{"roster_id": 6, "display_name": "Roster 6"},
                   {"roster_id": 9, "display_name": "Swifty Mahomey"}]}
    before = key_of_matchup(1, m)
    m["teams"][0]["display_name"] = "MJS HURT Locker (MJ)"
    assert key_of_matchup(1, m) == before == "1:6:9"


def test_an_unpaired_roster_has_no_matchup_key():
    assert key_of_matchup(1, {"teams": [{"roster_id": 4}]}) is None
    assert key_of_matchup(1, {"teams": []}) is None


# ----------------------------------------------------------- resolving names

@pytest.mark.parametrize("side,expected", [
    ("Statistical Anomalies (McLovin)", 1),        # exactly the public name
    ("Statistical Anomalies (McLovin; 0-1)", 1),   # with the record appended
    ("Swanson (0-1)", 2),                          # record in its own bracket
    ("Statistical Anomalies", 1),                  # callsign dropped
    ("Dave", 4),
    ("SHACtin' a Fool \U0001f43b (SHAC; 1-0)", 7),  # emoji and a record
    ("L’entente Discordiale (Borat/Jack; 1-0)", 8),   # curly apostrophe
    ("L'entente Discordiale (Borat/Jack)", 8),     # straight one
])
def test_every_heading_shape_the_issues_actually_use(side, expected):
    assert resolve_side(side, NAMES) == expected


def test_a_name_that_matches_nobody_is_not_guessed():
    assert resolve_side("Some Team That Left The League", NAMES) is None


def test_a_name_two_teams_share_is_refused_rather_than_picked():
    """Attaching his writing about one game to another is worse than
    falling back to Scout View, so ambiguity resolves to nothing."""
    dupes = {1: "Statistical Anomalies", 2: "Statistical Anomalies"}
    assert resolve_side("Statistical Anomalies", dupes) is None


# --------------------------------------------------------------- the section

CTP = """Some scene-setting before any game, which belongs to no game.

### Swanson (0-1) vs. Dave (0-1)

Ninth meets eighth, both 0-1, and the loser will own the fantasy doghouse.

More about that game.

### MJS HURT Locker (MJ; 1-0) vs. Wild SeeKats (Seebass/Kats; 1-0)

The best score of Week 1 meets the most lopsided win.
"""


def test_the_section_splits_into_one_block_per_game():
    blocks = split_ctp(CTP)
    assert len(blocks) == 2
    assert blocks[0][0] == "Swanson (0-1) vs. Dave (0-1)"
    assert "fantasy doghouse" in blocks[0][1]


def test_prose_before_the_first_heading_belongs_to_no_game():
    assert "scene-setting" not in "".join(b for _, b in split_ctp(CTP))


def test_a_published_issue_hands_each_game_its_own_preview():
    got, unmapped = previews_from_snapshot(snapshot(CTP), 2)
    assert not unmapped, "no frozen list: the headings were matched by the frozen names"
    assert set(got) == {matchup_key(2, [2, 4]), matchup_key(2, [6, 3])}
    assert "doghouse" in got[matchup_key(2, [2, 4])]["body"]


def test_a_heading_that_cannot_be_placed_is_reported_not_guessed():
    ctp = CTP + "\n### Some Ghost Team vs Another Ghost\n\nWords.\n"
    got, unmapped = previews_from_snapshot(snapshot(ctp), 2)
    assert unmapped == ["Some Ghost Team vs Another Ghost"]
    assert len(got) == 2, "the two real games are unaffected"


def test_a_frozen_matchup_list_beats_name_matching():
    """An issue published from now on records which rosters each heading
    was about, while the names were still current. Then a later rename
    cannot reach it at all."""
    frozen = [{"heading": "Swanson (0-1) vs. Dave (0-1)", "roster_ids": [2, 4]},
              {"heading": "MJS HURT Locker (MJ; 1-0) vs. Wild SeeKats (Seebass/Kats; 1-0)",
               "roster_ids": [6, 3]}]
    renamed = {rid: f"Totally Different {rid}" for rid in NAMES}
    got, unmapped = previews_from_snapshot(snapshot(CTP, matchups=frozen, names=renamed), 2)
    assert not unmapped
    assert set(got) == {matchup_key(2, [2, 4]), matchup_key(2, [6, 3])}


def test_an_issue_with_no_common_tactical_picture_yields_nothing():
    snap = {"sections": [{"module_key": "lowdown", "content_md": "Words."}]}
    assert previews_from_snapshot(snap, 2) == ({}, [])


# ----------------------------------------------------------------- excerpts

def test_the_excerpt_is_his_sentence_and_nothing_else():
    body = ("Ninth meets eighth, both 0-1, and the loser will own the fantasy "
            "doghouse.\n\nA second paragraph that must not appear.")
    ex = excerpt_of(body)
    assert ex == ("Ninth meets eighth, both 0-1, and the loser will own the "
                  "fantasy doghouse.")
    assert "second paragraph" not in ex


def test_the_excerpt_is_always_a_substring_of_what_he_wrote():
    """The one property that makes this safe to put on a public page: no
    summarising, no rewriting, no generated replacement copy."""
    for body in [
        "Double TDs is 0-2. He set the best lineup in Disco and finished last anyway.",
        "Eek. That is a roster with a hole you could drive a bus through, twice.",
        "Two 2-0 teams, third against fifth, and the two cleanest Week 1 performances.",
    ]:
        ex = excerpt_of(body)
        assert ex and ex in " ".join(body.split())


def test_a_very_short_opener_takes_the_next_sentence_with_it():
    """"Eek." is a real thing he writes, and it is not a card."""
    ex = excerpt_of("Eek. That roster has a hole you could drive a bus through.")
    assert ex.startswith("Eek.") and "bus" in ex


def test_the_provenance_banner_is_not_the_story():
    """Published bodies open with the AI-authorship note. A card that led
    with it would show the reader the scaffolding."""
    body = ('<p class="prov" role="note"><span class="prov-mark">AI</span>'
            '<span class="prov-label">AI-generated · Commish edited</span></p>\n\n'
            "Here is the number worth your attention before anything else. "
            "Across Disco's twelve rosters there are 33 injuries.")
    ex = excerpt_of(body)
    assert ex.startswith("Here is the number")
    assert "AI-generated" not in ex and "<" not in ex


def test_a_player_name_does_not_end_a_sentence():
    """The card read "The Dude has Amon-Ra St." and stopped there."""
    ex = excerpt_of("Four key starters tonight, two a side. "
                    "The Dude has Amon-Ra St. Brown and Dalton Kincaid.")
    assert ex.endswith("Dalton Kincaid.")
    ex2 = excerpt_of("Two on each side of this one. A.J. Brown is the one to watch here.")
    assert ex2.endswith("watch here.")


def test_a_decimal_point_does_not_end_a_sentence():
    """His previews are number-dense: the cap fell on "lost to DIP by 23."
    with the 76 cut off behind it, a wrong margin under his byline."""
    body = ("Sealed lost to DIP by 23.76 last week and the roster has not moved since, "
            "which is the whole story of a team that drafted three tight ends and started "
            "the wrong one twice in a row. Still, a win is a win.")
    ex = excerpt_of(body, names=("Sealed", "DIP"))
    assert "23.76" in ex
    assert not ex.endswith("23.")
    short = excerpt_of("POP scored 111.86 with Bryce Young's 24.08 doing the work. Eek.",
                       names=("POP",))
    assert short.startswith("POP scored 111.86 with Bryce Young's 24.08")


def test_a_terminator_inside_a_quote_does_not_end_the_sentence():
    ex = excerpt_of('He called it "the worst roster I have ever seen!" and then '
                    "drafted three kickers on purpose.")
    assert ex.endswith("on purpose.")


def test_a_body_with_no_prose_has_no_excerpt():
    assert excerpt_of("") is None
    assert excerpt_of('<p class="prov">AI</p>') is None


# ------------------------------------------- the card has to be about the game

FRAMED = ("Here is the number worth your attention before anything else. "
          "Across Disco's twelve rosters there are 33 players carrying an "
          "injury designation this week. Corn-Fed Fatties owns zero of them. "
          "No questionable, no IR, nothing on PUP.")


def test_the_excerpt_keeps_going_until_it_names_one_of_the_two_teams():
    """A character count cannot tell whether a card is about its own game.

    This stopped at 154 characters on the live Disco feature card, on two
    true sentences about the other eleven teams, with the sentence naming
    Corn-Fed Fatties cut off behind them. He opens with a framing line
    often enough that the length rule alone will do it again.
    """
    ex = excerpt_of(FRAMED, names=("VHS Cowboys", "Corn-Fed Fatties"))
    assert "Corn-Fed Fatties owns zero of them." in ex


def test_it_still_stops_at_the_first_boundary_once_a_team_is_named():
    """Not the whole paragraph. The rule adds a condition to the minimum;
    it does not remove the minimum."""
    ex = excerpt_of(FRAMED, names=("VHS Cowboys", "Corn-Fed Fatties"))
    assert "No questionable" not in ex


def test_a_preview_that_names_a_team_immediately_is_unchanged():
    body = ("Double TDs is 0-2. He set the best lineup in Disco, one point "
            "off the theoretical maximum, and finished last in scoring anyway.")
    assert (excerpt_of(body, names=("Statistical Anomalies", "Double TDs"))
            == excerpt_of(body))


def test_a_preview_that_names_neither_team_is_bounded_by_the_cap():
    """It describes the game in other terms -- "Ninth meets eighth, both
    0-1" -- which is fine, and a card is not the place to lose an argument
    about what counts as on-topic."""
    body = " ".join(f"Sentence number {i} about nobody in particular."
                    for i in range(40))
    ex = excerpt_of(body, names=("Swanson", "Dave"))
    assert ex and len(ex) <= 260
    assert ex in body


def test_the_excerpt_is_still_never_rewritten():
    """The whole rule is selection. Whatever it returns is a span of what
    he typed, names or no names."""
    for names in ((), ("Corn-Fed Fatties",), ("Nobody At All",)):
        ex = excerpt_of(FRAMED, names=names)
        assert ex and ex in FRAMED, names
