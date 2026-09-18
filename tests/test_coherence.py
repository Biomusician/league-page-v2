"""Cross-section coherence: the checks that ask whether the issue was
assembled by one editor.

Each detector gets a true positive and the false positive it must not
raise. Warnings only, all of them: the Commissioner reads and rules.
"""
from __future__ import annotations

from leaguepage import coherence
from leaguepage.coherence import (callsigns_from_names, check, normalize_paragraph,
                                  other_league_paragraphs)

PUBLIC = {1: "Statistical Anomalies (McLovin)", 5: "Love Sutton Brocks (EMCO)",
          4: "Stafford and Sons (Fingers)", 12: "Secret Asian Man (POP)",
          7: "Wild SeeKats (Seebass/Kats)"}
SLEEPER = {1: "Statistical Anomalies", 5: "Love Sutton Brocks", 4: "Stafford&Son",
           12: "Secret Asian Man", 7: "Wild SeeKats"}
PLAYERS = {
    "Josh Jacobs": {"rid": 5, "position": "RB", "status": "NA"},
    "Kyle Pitts": {"rid": 12, "position": "TE", "status": None},
    "Jeremiyah Love": {"rid": 12, "position": "RB", "status": "Questionable"},
    "Saquon Barkley": {"rid": 5, "position": "RB", "status": None},
}


def cctx(**over):
    base = {"format": "superflex", "public_names": PUBLIC, "sleeper_names": SLEEPER,
            "players": PLAYERS, "callsigns": callsigns_from_names(PUBLIC),
            "former_names": {"George & Friends": 4}}
    base.update(over)
    return base


def sec(key, text):
    return {"module_key": key, "title": key, "content_md": text}


def titles(findings):
    return [f["title"] for f in findings]


# ---------------------------------------------------------------- format

def test_1qb_advice_in_a_superflex_league_is_flagged():
    fs = coherence.format_mismatch([sec("fades", "Sit in normal 1QB formats if you can.")],
                                   cctx(format="superflex"))
    assert titles(fs) == ["Copy written for the other lineup format"]
    assert "Superflex" in fs[0]["detail"]


def test_superflex_consensus_in_a_1qb_league_is_flagged():
    fs = coherence.format_mismatch([sec("tracks", "FantasyPros' Week 1 Superflex consensus has him QB5.")],
                                   cctx(format="1qb"))
    assert len(fs) == 1


def test_the_right_format_is_never_flagged():
    assert not coherence.format_mismatch([sec("tracks", "Still usable in Superflex.")],
                                         cctx(format="superflex"))
    assert not coherence.format_mismatch([sec("tracks", "A fine 1QB start.")], cctx(format="1qb"))
    assert not coherence.format_mismatch([sec("tracks", "Sit him in 1QB.")], cctx(format=None))


# -------------------------------------------------------------- identity

def test_the_raw_sleeper_name_is_flagged_when_the_public_name_differs():
    fs = coherence.stale_team_names([sec("hardware", "-Stafford&Son — 27.3")], cctx())
    assert titles(fs) == ["Team named by a name the paper does not use"]
    assert fs[0]["suggestion"] == "Stafford and Sons (Fingers)"


def test_a_former_name_is_flagged():
    fs = coherence.stale_team_names([sec("hardware", "-George & Friends — 25.6")], cctx())
    assert len(fs) == 1 and "former name" in fs[0]["detail"]


def test_a_sleeper_name_that_matches_the_public_name_is_fine():
    fs = coherence.stale_team_names([sec("power", "Secret Asian Man leads.")], cctx())
    assert not fs


def test_a_player_attributed_to_the_wrong_owner_is_flagged():
    fs = coherence.owner_attribution([sec("fades", "Kyle Pitts, TE (EMCO) — Atlanta at Pittsburgh")],
                                     cctx())
    assert titles(fs) == ["Player attributed to the wrong roster"]
    assert "Secret Asian Man" in fs[0]["detail"]


def test_the_right_owner_by_callsign_or_team_name_is_fine():
    fs = coherence.owner_attribution(
        [sec("fades", "Kyle Pitts, TE (POP) — Atlanta at Pittsburgh"),
         sec("tracks", "Kyle Pitts, TE — Secret Asian Man (POP) — ATL at PIT")], cctx())
    assert not fs


def test_a_two_manager_callsign_resolves():
    players = {"Jayden Daniels": {"rid": 7, "position": "QB", "status": None}}
    fs = coherence.owner_attribution([sec("tracks", "Jayden Daniels, QB — Wild SeeKats (Seebass/Kats) — WAS at PHI")],
                                     cctx(players=players))
    assert not fs


# ------------------------------------------------------------- freshness

def test_an_na_player_praised_as_a_strength_is_flagged():
    fs = coherence.unavailable_players_cited(
        [sec("ctp", "Six running backs, led by Saquon Barkley and Josh Jacobs, good for the 2nd-ranked RB room.")],
        cctx())
    assert titles(fs) == ["Player with an out-type designation is written up as available"]
    assert "'NA'" in fs[0]["detail"]


def test_a_paragraph_that_knows_he_is_hurt_is_not_flagged():
    fs = coherence.unavailable_players_cited(
        [sec("lowdown", "The one with Josh Jacobs was born with birth defects, and Jacobs is out anyway.")],
        cctx())
    assert not fs


def test_questionable_is_not_an_out_designation():
    fs = coherence.unavailable_players_cited([sec("tracks", "Jeremiyah Love gets the start.")], cctx())
    assert not fs


# ------------------------------------------------------------- coherence

def test_two_sections_disagreeing_on_a_rank_are_flagged():
    claims = [{"module_key": "ctp", "rid": 5, "pos": "RB", "claimed": 2},
              {"module_key": "power", "rid": 5, "pos": "RB", "claimed": 4}]
    fs = coherence.rank_claim_conflicts(claims, cctx())
    assert titles(fs) == ["Sections disagree about a positional rank"]
    assert "#2 in ctp" in fs[0]["detail"] and "#4 in power" in fs[0]["detail"]


def test_agreeing_sections_are_fine():
    claims = [{"module_key": "ctp", "rid": 5, "pos": "RB", "claimed": 2},
              {"module_key": "power", "rid": 5, "pos": "RB", "claimed": 2}]
    assert not coherence.rank_claim_conflicts(claims, cctx())


def test_a_player_in_three_sections_is_flagged_and_in_two_is_not():
    three = [sec("lowdown", "Kyle Pitts again."), sec("ctp", "Kyle Pitts starts."),
             sec("tracks", "Kyle Pitts, TE (POP)")]
    fs = coherence.subject_saturation(three, cctx())
    assert titles(fs) == ["One player carries several sections"]
    assert "ctp, lowdown, tracks" in fs[0]["detail"]
    assert not coherence.subject_saturation(three[:2], cctx())


def test_a_single_word_name_never_saturates():
    players = {"Love": {"rid": 5, "position": "QB", "status": None}}
    fs = coherence.subject_saturation(
        [sec("a", "love"), sec("b", "Love"), sec("c", "LOVE")], cctx(players=players))
    assert not fs


PARA = ("Pitts finally delivered the season people had been drafting for years, "
        "finishing 2025 as the PPR TE2 with career highs in catches and touchdowns, "
        "and Pittsburgh allowed the second-most fantasy points to tight ends.")


def test_a_paragraph_copied_from_the_other_league_is_flagged():
    other = other_league_paragraphs([f"<b>Kyle Pitts</b>\n\n{PARA}\n\nThe play: TE1."])
    fs = coherence.cross_league_duplicates(
        [sec("tracks", f"Header\n\n{PARA.upper()}")],
        cctx(other_league_paragraphs=other, other_league_label="Disco Chat week-01"))
    assert titles(fs) == ["Paragraph also appears in the other league's issue"]
    assert "Disco Chat week-01" in fs[0]["detail"]


def test_short_and_different_paragraphs_are_not_duplicates():
    other = other_league_paragraphs(["The play: TE1.\n\n" + PARA])
    fs = coherence.cross_league_duplicates(
        [sec("tracks", "The play: TE1.\n\nA different paragraph about a different player entirely, "
                       "long enough to count as prose and not a heading, written for these readers.")],
        cctx(other_league_paragraphs=other))
    assert not fs


def test_normalisation_ignores_markup_and_case():
    assert normalize_paragraph("<b>Kyle</b> **Pitts**, TE.") == normalize_paragraph("kyle pitts te")


# ------------------------------------------------------------------ check

def test_check_runs_every_detector_and_returns_only_warnings():
    fs = check([sec("fades", "Sit in 1QB formats. Kyle Pitts, TE (EMCO) plays."),
                sec("hardware", "-Stafford&Son — 27.3")], cctx())
    assert {f["severity"] for f in fs} == {"warning"}
    assert len(fs) >= 3


def test_a_team_opening_the_next_sentence_is_not_an_attribution():
    """"my reward was Juwan Johnson. Swifty Mahomey at least got paid" names
    two subjects in two sentences; the second is not the first's owner."""
    cctx = {"players": {"Juwan Johnson": {"rid": 3, "position": "TE", "status": ""}},
            "callsigns": {"Pappie": 5, "McLovin": 3},
            "public_names": {3: "Statistical Anomalies (McLovin)", 5: "Swifty Mahomey (Pappie)"}}
    sections = [{"module_key": "lowdown", "content_md":
                 "my reward was Juwan Johnson. Swifty Mahomey at least got paid for waiting."}]
    assert coherence.owner_attribution(sections, cctx) == []
    wrong = [{"module_key": "tracks", "content_md": "Juwan Johnson, TE (Pappie) is a start."}]
    assert len(coherence.owner_attribution(wrong, cctx)) == 1


# ------------------------------------------- the week's matchup package

PROV = '<p class="prov" role="note">AI AI-generated · Commish edited Originally generated by Claude Code</p>'


def _ctp(*bodies, headings=None, intro=""):
    heads = headings or [f"Team {i} (GM{i}; 1-0) vs. Team {i}b (GM{i}b; 0-1)"
                         for i in range(len(bodies))]
    parts = [intro] if intro else []
    for h, b in zip(heads, bodies):
        parts.append(f"### {h}\n\n{PROV}\n\n{b}")
    return sec("ctp", "\n\n".join(parts))


def test_three_previews_opening_the_same_way_are_flagged():
    fs = coherence.ctp_package_repetition([_ctp(
        "This is a matchup between two contenders. More.",
        "This is a matchup between the cellar and the attic. More.",
        "This is a matchup between regret and hope. More.",
        "Gary set the tidiest lineup in the league. More.")], cctx())
    assert titles(fs) == ["Matchup previews open the same way"]
    assert fs[0]["module_key"] == "ctp" and fs[0]["severity"] == "warning"
    assert len(fs[0]["evidence"]) == 3


def test_distinct_openers_and_the_provenance_badge_do_not_fire():
    """Every preview opens with the same provenance badge; the check must
    read past it, or it would flag every issue ever published."""
    fs = coherence.ctp_package_repetition([_ctp(
        "Double TDs is 0-2.", "Here is the number worth your attention.",
        "Two 2-0 teams, third against fifth.", "The two most talented 0-2 teams meet.",
        "On the face of it, nothing is wrong.")], cctx())
    assert fs == []


def test_legacy_headings_and_an_intro_are_handled():
    fs = coherence.ctp_package_repetition([_ctp(
        "Week 1 showed a lot. More.", "Week 1 showed nothing. More.",
        "Week 1 showed enough. More.",
        headings=["A vs B", "C vs D", "E vs F"],
        intro="Week 1 showed us the intro should be ignored.")], cctx())
    assert titles(fs) == ["Matchup previews open the same way"]
    assert len(fs[0]["evidence"]) == 3


def test_first_sentence_keeps_initials_and_short_openers():
    assert coherence.first_sentence("A.J. Brown vs. St. Brown is 2-0. Next.") == \
        "A.J. Brown vs. St. Brown is 2-0."
    assert coherence.first_sentence("Double TDs is 0-2.") == "Double TDs is 0-2."
    assert coherence.first_sentence(
        "Pappie has finally (apparently?) settled on one. Then.") == \
        "Pappie has finally (apparently?) settled on one."


def test_the_theme_named_in_most_previews_is_flagged():
    theme = "The Confidence Game"
    named = coherence.ctp_package_repetition([_ctp(
        "The confidence game starts here.", "Nobody plays the confidence game better.",
        "A different riff entirely.", "It is the confidence game again.")],
        cctx(ctp_theme=theme))
    assert "The week's theme is named in most previews" in titles(named)
    once = coherence.ctp_package_repetition([_ctp(
        "The confidence game starts here.", "Quiet discipline at 1-0.",
        "Panic buying on waivers.", "A bench that outscored the lineup.")],
        cctx(ctp_theme=theme))
    assert "The week's theme is named in most previews" not in titles(once)


def test_a_catchphrase_in_two_previews_is_flagged_once():
    phrase = "rearranging deck chairs on the titanic"
    three = coherence.ctp_package_repetition([_ctp(
        f"Alpha opens. The manager is {phrase} again.",
        f"Beta opens. Another roster {phrase} today.",
        f"Gamma opens. Still {phrase} here.")], cctx())
    assert titles(three) == ["The same phrase recurs across previews"]
    two = coherence.ctp_package_repetition([_ctp(
        f"Alpha opens. The manager is {phrase} again.",
        f"Beta opens. Another roster {phrase} today.",
        "Gamma opens. Something else entirely happens.")], cctx())
    # a punchline lands once; the overlapping runs of it are one finding
    assert titles(two) == ["The same phrase recurs across previews"]
    assert len(two[0]["evidence"]) == 2
    assert ";" not in two[0]["detail"]


def test_stock_phrasing_twice_is_not_a_catchphrase():
    fs = coherence.ctp_package_repetition([_ctp(
        "Alpha opens. On the other hand, the bench scored 40.",
        "Beta opens. On the other hand, nobody started a kicker.",
        "Gamma opens. Something else entirely happens.")], cctx())
    assert fs == []


def test_a_short_image_in_three_previews_is_flagged_and_two_is_not():
    img = ["Alpha opens. The roster is a house of cards in a breeze.",
           "Beta opens. Another house of cards waiting for Tuesday.",
           "Gamma opens. That lineup, house of cards, full stop."]
    assert "The same phrase recurs across previews" in titles(
        coherence.ctp_package_repetition([_ctp(*img)], cctx()))
    assert coherence.ctp_package_repetition(
        [_ctp(*img[:2], "Gamma opens. Something else entirely.")], cctx()) == []


def test_a_one_word_theme_is_matched_as_a_word():
    named = coherence.ctp_package_repetition([_ctp(
        "Triage starts at quarterback.", "Call it triage with a bench.",
        "A different riff entirely.", "More triage, less hope.")],
        cctx(ctp_theme="Triage"))
    assert "The week's theme is named in most previews" in titles(named)
    # "triaged" is a different word, and an article never blocks the match
    assert "The week's theme is named in most previews" not in titles(
        coherence.ctp_package_repetition([_ctp(
            "Everyone triaged the roster.", "Triaged again.",
            "A different riff entirely.", "The triaged bench.")],
            cctx(ctp_theme="Triage")))
    article = coherence.ctp_package_repetition([_ctp(
        "It is a confidence game.", "Confidence game, round two.",
        "A different riff entirely.", "Pure confidence game.")],
        cctx(ctp_theme="The Confidence Game"))
    assert "The week's theme is named in most previews" in titles(article)
    f = next(x for x in article if x["title"].startswith("The week's theme"))
    assert "weekly theme" in f["detail"] and "angle" not in f["detail"]


def test_one_copied_sentence_is_one_finding_and_leaves_room_for_another():
    copied = ("Sleeper projects this one as a coin flip, which tells you nothing "
              "useful about how Sunday actually goes, because projections never "
              "account for coaches making strange decisions late.")
    phrase = "rearranging deck chairs on the titanic"
    fs = coherence.ctp_package_repetition([_ctp(
        f"Alpha opens. {copied}", f"Beta opens. {copied}",
        f"Gamma opens. The manager is {phrase} again.",
        f"Delta opens. Another roster {phrase} today.")], cctx())
    assert titles(fs) == ["The same phrase recurs across previews"] * 2
    excerpts = " | ".join(f["excerpt"] for f in fs)
    assert "sleeper projects this one as a coin flip" in excerpts
    assert phrase in excerpts


def test_the_leagues_own_vocabulary_is_not_a_catchphrase():
    fs = coherence.ctp_package_repetition([_ctp(
        "Alpha opens. The only healthy starter at running back is gone.",
        "Beta opens. Thin at running back, and it shows. He came off the waiver wire.",
        "Gamma opens. Depth at running back is the story. Another add off the waiver wire.",
        "Delta opens. Kelce plays on Monday night against the Kansas City Chiefs.",
        "Eps opens. Allen plays on Monday night against the Kansas City Chiefs.")],
        cctx())
    assert fs == []


def test_names_the_context_knows_are_facts_not_catchphrases():
    body = "Alpha opens. Jahmyr Gibbs Amon-Ra St. Brown carried it."
    fs = coherence.ctp_package_repetition([_ctp(
        body, body.replace("Alpha", "Beta"))],
        cctx(players={"Jahmyr Gibbs": {}, "Amon-Ra St. Brown": {}}))
    assert fs == []


def test_a_records_first_formula_is_one_opener_whatever_the_records():
    fs = coherence.ctp_package_repetition([_ctp(
        "Two 2-0 teams meet in the game of the week.",
        "Two 1-1 teams meet with nothing settled.",
        "Two 0-2 teams meet in the basement.")], cctx())
    assert titles(fs) == ["Matchup previews open the same way"]
    assert "two n teams" in fs[0]["detail"]


def test_curly_and_straight_apostrophes_are_the_same_word():
    theme = coherence.ctp_package_repetition([_ctp(
        "Don’t panic yet.", "The advice is don’t panic.", "A different riff.",
        "Everyone says don’t panic.")], cctx(ctp_theme="Don't Panic"))
    assert "The week's theme is named in most previews" in titles(theme)
    openers = coherence.ctp_package_repetition([_ctp(
        "It's a coin flip on paper.", "It's a coin flip in the trenches.",
        "It’s a coin flip at kicker.")], cctx())
    assert "Matchup previews open the same way" in titles(openers)


def test_the_package_briefs_formula_openers_are_flagged_at_two():
    """Their first three words differ every time, so the shared-opener
    check alone would miss them."""
    fs = coherence.ctp_package_repetition([_ctp(
        "For the Wild Seekats, this week is about proving the opener. More.",
        "For Los Bandidos, this week is about the kicker. More.",
        "Gary set the tidiest lineup in the league. More.")], cctx())
    assert titles(fs) == ["Matchup previews share a formula opener"]
    assert len(fs[0]["evidence"]) == 2
    proved = coherence.ctp_package_repetition([_ctp(
        "If Sunday proved anything, it is that depth matters. More.",
        "If the opener proved anything, it is that kickers are chaos. More.",
        "If Week 1 proved anything, nobody reads the waiver wire. More.")], cctx())
    # one finding for one formula, never a second one for its words
    assert titles(proved) == ["Matchup previews share a formula opener"]
    one = coherence.ctp_package_repetition([_ctp(
        "There are two kinds of managers. More.",
        "Gary set the tidiest lineup in the league. More.")], cctx())
    assert one == []


def test_the_package_check_is_part_of_the_whole_check():
    fs = coherence.check([_ctp(
        "This is a matchup between two contenders.",
        "This is a matchup between the cellar and the attic.",
        "This is a matchup between regret and hope.")], cctx())
    assert "Matchup previews open the same way" in titles(fs)
    assert all(f["severity"] == "warning" for f in fs)
