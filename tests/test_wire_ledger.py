"""The wire ledger: prices and counts, fixed labels, no losing bidder named.

Claims are paired by (player, settlement moment), never by week; an equal
bid lost on priority, not on price; a claim that bounced off a full roster
never competed; a round trip is a drop the same roster reversed; untouched
means no completed move and every draftee still here.
"""
from __future__ import annotations

from leaguepage import wire_ledger
from leaguepage.config import League

from fixtures import add_players, populate_league, populate_matchups

LG = League(slug="disco", display_name="DISCO CHAT", league_id="WL1", theme="disco",
            subtitle="t", adp_source="")
NAMES = {rid: f"Team {rid}" for rid in range(1, 13)}


def _tx(tid, *, typ="waiver", status="complete", adds=None, drops=None, bid=0,
        moment=1000, notes=None, leg=1, rids=None):
    return {"transaction_id": tid, "type": typ, "status": status,
            "adds": adds, "drops": drops, "leg": leg,
            "roster_ids": rids or sorted({*(adds or {}).values(), *(drops or {}).values()}),
            "settings": {"waiver_bid": bid}, "status_updated": moment, "created": moment - 5,
            "metadata": {"notes": notes} if notes else None}


def _world(storage):
    populate_league(storage, LG, teams=12, season="2027", rounds=2)
    add_players(storage, {"lock": ("Drew Lock", "QB", 300), "waller": ("Darren Waller", "TE", 200),
                          "jacobs": ("Josh Jacobs", "RB", 40), "kolar": ("Charlie Kolar", "TE", 400)})
    storage.save_transactions(LG.league_id, 1, [
        _tx("t1", adds={"lock": 2}, bid=25, moment=1000),
        _tx("t2", status="failed", adds={"lock": 8}, bid=19, moment=1000,
            notes="This player was claimed by another owner."),
        _tx("t3", status="failed", adds={"lock": 5}, bid=25, moment=1000,
            notes="This player was claimed by another owner."),
        _tx("t4", status="failed", adds={"kolar": 1}, bid=9, moment=1001,
            notes="Roster will have too many players."),
        _tx("t5", adds={"kolar": 8}, drops={"jacobs": 8}, bid=0, moment=1002),
    ])
    storage.save_transactions(LG.league_id, 2, [
        _tx("t6", adds={"waller": 8}, bid=11, moment=2000, leg=2),
        _tx("t7", status="failed", adds={"waller": 3}, bid=5, moment=2000, leg=3,
            notes="This player was claimed by another owner."),
        _tx("t8", adds={"jacobs": 8}, drops={"kolar": 8}, bid=6, moment=2100, leg=2),
        _tx("t9", typ="trade", adds={"lock": 4, "waller": 2}, drops={"lock": 2, "waller": 4},
            moment=2200, leg=2, rids=[2, 4]),
    ])
    # every roster holds exactly what it drafted, then the movers moved
    drafted: dict[int, list[str]] = {}
    for d in storage.get_drafts_for_league(LG.league_id):
        for p in storage.get_draft_picks(d["draft_id"]):
            drafted.setdefault(int(p["roster_id"]), []).append(str(p["player_id"]))
    rosters = storage.get_rosters(LG.league_id)
    for r in rosters:
        r["players"] = list(drafted.get(r["roster_id"], []))
        r["settings"] = dict(r.get("settings") or {},
                             waiver_budget_used={2: 25, 8: 17}.get(r["roster_id"], 0))
        if r["roster_id"] == 8:
            r["players"] += ["jacobs", "waller"]
        if r["roster_id"] == 2:
            r["players"] += ["lock"]
    storage.save_rosters(LG.league_id, rosters)


def test_contested_claims_pair_by_moment_and_tell_price_from_priority(storage):
    _world(storage)
    out = wire_ledger.contested_claims(storage, LG, NAMES)
    by_player = {c["player"]: c for c in out}
    lock = by_player["Drew Lock"]
    assert lock["team"] == "Team 2" and lock["bid"] == 25 and lock["rivals"] == 2
    assert lock["label"] == "Won on priority"        # a $25 rival matched it
    assert lock["matched"] == 1
    waller = by_player["Darren Waller"]
    assert waller["label"] == "Outbid" and waller["margin"] == 6
    assert waller["week"] == 2                       # the loser's leg says 3; the moment says week 2
    assert "Charlie Kolar" not in by_player          # bounced, never competed
    # the winner is named; the losing bidders never are
    lock_line = wire_ledger.contested_line(lock)
    assert "Team 2" in lock_line and "Team 8" not in lock_line and "Team 5" not in lock_line
    waller_line = wire_ledger.contested_line(waller)
    assert "Team 8" in waller_line and "Team 3" not in waller_line
    assert "$6 clear of the next bid" in waller_line
    # one rival matched and one bid less; "2 other bids matched it" was false
    assert "one other bid matched it, and one other bid less." in lock_line


def test_rivals_are_other_rosters_counted_once(storage):
    """A roster's own duplicate claim is not a rival, a roster that bid
    twice is one rival, and a winner below a losing bid is left out."""
    _world(storage)
    note = "This player was claimed by another owner."
    storage.save_transactions(LG.league_id, 3, [
        _tx("u1", adds={"kolar": 6}, bid=10, moment=3000, leg=3),
        _tx("u2", status="failed", adds={"kolar": 6}, bid=8, moment=3000, leg=3, notes=note),
        _tx("u3", status="failed", adds={"kolar": 9}, bid=4, moment=3000, leg=3, notes=note),
        _tx("u4", status="failed", adds={"kolar": 9}, bid=7, moment=3000, leg=3, notes=note),
        _tx("v1", adds={"jacobs": 3}, bid=2, moment=3100, leg=3),
        _tx("v2", status="failed", adds={"jacobs": 4}, bid=9, moment=3100, leg=3, notes=note),
    ])
    by_player = {c["player"]: c for c in wire_ledger.contested_claims(storage, LG, NAMES)}
    kolar = by_player["Charlie Kolar"]
    assert kolar["rivals"] == 1 and kolar["margin"] == 3 and kolar["label"] == "Outbid"
    assert "Josh Jacobs" not in by_player


def test_a_round_trip_is_a_drop_the_same_roster_reversed(storage):
    _world(storage)
    trips = wire_ledger.round_trips(storage, LG, NAMES)
    assert len(trips) == 1
    t = trips[0]
    assert t["player"] == "Josh Jacobs" and t["team"] == "Team 8"
    assert (t["dropped_week"], t["back_week"], t["bid"]) == (1, 2, 6)
    assert "claimed him back in week 2 for $6" in wire_ledger.round_trip_line(t)


def test_untouched_means_no_move_and_every_draftee_still_here(storage):
    _world(storage)
    populate_matchups(storage, LG, week=1, teams=12,
                      scores={rid: 100.0 + rid for rid in range(1, 13)})
    storage.set_meta("current_week", "2")
    rows = wire_ledger.untouched(storage, LG, NAMES)
    teams = {r["team"] for r in rows}
    assert "Team 2" not in teams and "Team 8" not in teams and "Team 4" not in teams
    assert "Team 7" in teams
    assert all(r["record"] in ("1-0", "0-1") for r in rows)


def test_spend_reads_the_roster_budget_and_prices_the_market_above_zero(storage):
    _world(storage)
    sp = wire_ledger.spend(storage, LG, NAMES)
    assert sp["teams"][0] == {"roster_id": 2, "team": "Team 2", "spent": 25, "budget": 100}
    assert sp["won"] == 4 and sp["free"] == 1
    assert sp["market"] == 11                        # median of 25, 11, 6


def test_the_ledger_lines_carry_no_failed_claim_notes(storage):
    _world(storage)
    led = wire_ledger.ledger(storage, LG, NAMES)
    text = " ".join([led["spend_line"]] + [c["line"] for c in led["contested"]]
                    + [r["line"] for r in led["round_trips"]])
    assert "claimed by another owner" not in text and "too many players" not in text
