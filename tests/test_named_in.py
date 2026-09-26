"""Which sections of an issue name a team: the index behind "Named in".

It says where, never what. Structural where the issue is structural (a
preview heading resolves to two rosters through the frozen matchups), by
name in free prose, and never by a word that is really a player's name.
"""
from __future__ import annotations

from leaguepage import named_in
from leaguepage.named_in import add_heading_ids, game_anchor, sections_naming

SNAP = {
    "matchups": [
        {"heading": "Boutte QBs (DIP; 1-1) vs. Corn-Fed Fatties (Babe; 2-0)",
         "key": "3:8:10", "roster_ids": [8, 10],
         "names": ["Boutte QBs (DIP)", "Corn-Fed Fatties (Babe)"]},
    ],
    "sections": [
        {"module_key": "lowdown", "title": "The Lowdown",
         "content_md": "DIP started the wrong quarterback again. Dave Canales would not."},
        {"module_key": "ctp", "title": "Common Tactical Picture",
         "content_md": "### Boutte QBs (DIP; 1-1) vs. Corn-Fed Fatties (Babe; 2-0)\n\nA game."},
        {"module_key": "fades", "title": "Fades",
         "content_md": "Nobody here. A quick dip in scoring for the league."},
        {"module_key": "power", "title": "Peer and Near-Peer Competition",
         "content_md": "**3. Corn-Fed Fatties** · was 5"},
    ],
}


def test_a_preview_heading_resolves_through_the_frozen_pair_and_lands_on_the_game():
    out = sections_naming(SNAP, 8, name="Boutte QBs (DIP)", distinctive={"boutte", "qbs"})
    game = {"title": "Game preview", "game": True, "section": "ctp", "anchor": "game-8-10"}
    assert game in out
    out10 = sections_naming(SNAP, 10, name="Corn-Fed Fatties (Babe)", distinctive={"corn", "fed", "fatties"})
    assert game in out10
    assert {"title": "Peer and Near-Peer Competition", "anchor": "power"} in out10


def test_the_callsign_counts_as_a_whole_word_in_its_own_case():
    out = sections_naming(SNAP, 8, name="Boutte QBs (DIP)", distinctive={"boutte", "qbs"})
    titles = [o["title"] for o in out]
    assert "The Lowdown" in titles          # DIP
    assert "Fades" not in titles            # "dip" the verb


def test_a_bare_name_that_is_a_players_first_name_does_not_count_in_his_name():
    snap = {"matchups": [], "sections": [
        {"module_key": "tracks", "title": "Tracks of Interest",
         "content_md": "Dave Canales called a good game and so did Dave, who started nobody."},
        {"module_key": "fades", "title": "Fades",
         "content_md": "Dave Canales called a bad game."},
    ]}
    players = {"Dave Canales"}
    out = sections_naming(snap, 4, name="Dave", distinctive={"dave"}, player_names=players)
    assert [o["anchor"] for o in out] == ["tracks"]


def test_a_two_part_callsign_matches_either_half():
    snap = {"matchups": [], "sections": [
        {"module_key": "lowdown", "title": "The Lowdown", "content_md": "Kats bought a kicker twice."},
    ]}
    out = sections_naming(snap, 7, name="Wild SeeKats (Seebass/Kats)", distinctive={"wild", "seekats"})
    assert out and out[0]["anchor"] == "lowdown"


def test_heading_ids_follow_the_frozen_pair_and_never_touch_the_prose():
    html = ("<p>Opening.</p>\n<h3>Boutte QBs (DIP; 1-1) vs. Corn-Fed Fatties (Babe; 2-0)</h3>\n"
            "<p>A game.</p>\n<h3>Somebody vs. Nobody</h3>\n<p>Unplaced.</p>")
    out = add_heading_ids(html, SNAP["matchups"])
    assert '<h3 id="game-8-10">Boutte QBs (DIP; 1-1) vs. Corn-Fed Fatties (Babe; 2-0)</h3>' in out
    assert "<h3>Somebody vs. Nobody</h3>" in out
    assert out.replace(' id="game-8-10"', "") == html


def test_heading_ids_survive_smart_quotes_and_entities():
    frozen = [{"heading": "Goff'n with the Boys (Sealed; 0-2) vs. Double TDs (Double; 1-1)",
               "roster_ids": [6, 11]}]
    html = "<h3>Goff’n with the Boys (Sealed; 0-2) vs. Double TDs (Double; 1-1)</h3>"
    assert 'id="game-6-11"' in add_heading_ids(html, frozen)
    assert game_anchor([11, 6]) == "game-6-11"


def test_nothing_frozen_means_nothing_added():
    html = "<h3>A vs. B</h3>"
    assert add_heading_ids(html, []) == html
    assert named_in.sections_naming({"sections": [], "matchups": []}, 1, name="X", distinctive=set()) == []


def test_a_possessive_callsign_still_names_the_team():
    snap = {"matchups": [], "sections": [
        {"module_key": "lowdown", "title": "The Lowdown", "content_md": "DIP's bench outscored his starters."},
        {"module_key": "fades", "title": "Fades", "content_md": "DIP'd out early, nobody here."},
    ]}
    out = sections_naming(snap, 8, name="Boutte QBs (DIP)", distinctive=set())
    assert [o["anchor"] for o in out] == ["lowdown"]


def test_a_team_word_inside_a_players_name_in_any_position_is_the_player():
    """Kats is half a callsign and a rostered player's surname; the first
    guard only looked at the word after the term."""
    snap = {"matchups": [], "sections": [
        {"module_key": "tracks", "title": "Tracks", "content_md": "Travis Kats caught two passes."},
        {"module_key": "fades", "title": "Fades", "content_md": "Kats bought a kicker twice."},
    ]}
    out = sections_naming(snap, 7, name="Wild SeeKats (Seebass/Kats)", distinctive=set(),
                          player_names={"Travis Kats"})
    assert [o["anchor"] for o in out] == ["fades"]


def test_heading_ids_survive_emphasis_dashes_and_other_levels():
    frozen = [{"heading": "*Boutte QBs* (DIP) -- Corn-Fed Fatties (Babe)", "roster_ids": [8, 10]}]
    html = "<h2><em>Boutte QBs</em> (DIP) – Corn-Fed Fatties (Babe)</h2>"
    out = add_heading_ids(html, frozen)
    assert '<h2 id="game-8-10">' in out and out.endswith("</h2>")
    assert named_in.placed_ids(out) == {"game-8-10"}
