"""The wire ledger: what the waiver market did, as facts with fixed labels.

Sleeper shows a manager his own claims and nobody else's losing bids. The
league's synced transactions carry every claim, completed and failed, so
the ledger can say what the market actually said: what a player cleared
at and by how much, which drops were reversed by the same roster, who has
not touched a roster since the draft, and what a winning bid usually
costs. Every line is a count or a price. No line names a losing bidder:
the price is the target, never the buyer, and whether a manager's losing
bids are anyone else's business is the Commissioner's call, not a build
step's.

Labels are fixed vocabulary (Outbid, Won on priority, Round trip,
Untouched, Top spenders) and never a verdict; "arsonist" and "heist" stay in the
Desk's own awards.
"""
from __future__ import annotations

from collections import defaultdict
from statistics import median

from leaguepage.config import League
from leaguepage.matchup_analysis import derived_records, weekly_scores
from leaguepage.storage import Storage

MAX_SCAN_WEEK = 18
# Sleeper's own text on a failed claim, which is the only record of why.
# A claim that failed for any other reason (a full roster, most often)
# never competed.
OUTBID_NOTE = "claimed by another owner"


def _bid(tx: dict) -> int:
    return int(((tx.get("settings") or {}).get("waiver_bid")) or 0)


def _player_name(storage: Storage, pid: str) -> str:
    p = storage.get_player(pid) or {}
    return p.get("full_name") or " ".join(filter(None, [p.get("first_name"), p.get("last_name")])) or pid


def _all_transactions(storage: Storage, league: League) -> list[dict]:
    out = []
    for wk in range(0, MAX_SCAN_WEEK + 1):
        for tx in storage.get_transactions(league.league_id, wk):
            out.append(dict(tx, _week=wk))
    return out


def contested_claims(storage: Storage, league: League, names: dict[int, str]) -> list[dict]:
    """Every waiver claim somebody else also bid on, from the winner's side.

    Claims are paired by (player, moment the waiver run settled), never by
    week: Sleeper's leg rolls over on different days in the two leagues and
    a failed claim can carry the next week's number. A winning bid that a
    rival matched won on waiver priority, which is a different sentence
    from outbidding the field; a claim that failed for a full roster never
    competed and is not in here at all.

    Rivals are counted by roster, each at its highest bid, and never the
    winner's own roster. A winner whose bid is below a losing bid is a
    record this reading does not understand (a budget cap, a roster that
    changed mid-run) and is left out rather than explained wrongly."""
    txs = _all_transactions(storage, league)
    by_moment: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for tx in txs:
        if tx.get("type") != "waiver":
            continue
        adds = tx.get("adds") or {}
        if len(adds) != 1:
            continue
        pid = next(iter(adds))
        by_moment[(pid, int(tx.get("status_updated") or 0))].append(tx)
    out = []
    for (pid, moment), group in by_moment.items():
        winner = next((t for t in group if t.get("status") == "complete"), None)
        if winner is None:
            continue
        rid = int(next(iter((winner.get("adds") or {}).values())))
        rival_bid: dict[int, int] = {}
        for t in group:
            if t.get("status") != "failed" or \
                    OUTBID_NOTE not in ((t.get("metadata") or {}).get("notes") or ""):
                continue
            loser = int(next(iter((t.get("adds") or {}).values())))
            if loser == rid:
                continue
            rival_bid[loser] = max(rival_bid.get(loser, 0), _bid(t))
        if not rival_bid:
            continue
        w_bid = _bid(winner)
        best_losing = max(rival_bid.values())
        if w_bid < best_losing:
            continue
        out.append({
            "player": _player_name(storage, pid),
            "roster_id": rid,
            "team": names.get(rid, f"Roster {rid}"),
            "bid": w_bid,
            "margin": w_bid - best_losing,
            "rivals": len(rival_bid),
            "matched": sum(1 for b in rival_bid.values() if b == w_bid),
            "week": winner.get("_week"),
            "moment": moment,
            "label": "Outbid" if w_bid > best_losing else "Won on priority",
        })
    out.sort(key=lambda c: (-c["moment"], -c["bid"]))
    return out


def contested_line(c: dict) -> str:
    """One sentence about a contested claim, the winner's side only."""
    others = "one other bid" if c["rivals"] == 1 else f"{c['rivals']} other bids"
    if c["label"] == "Won on priority":
        matched = c.get("matched") or 1
        lower = c["rivals"] - matched
        tail = (f", and {'one other' if lower == 1 else f'{lower} others'} bid less"
                if lower else "")
        who = "one other bid" if matched == 1 else f"{matched} other bids"
        return (f"{c['team']} claimed {c['player']} at ${c['bid']} on waiver priority; "
                f"{who} matched it{tail}.")
    return (f"{c['team']} claimed {c['player']} at ${c['bid']}, ${c['margin']} clear of "
            f"the next bid ({others}).")


def round_trips(storage: Storage, league: League, names: dict[int, str]) -> list[dict]:
    """A roster that dropped a player and later got him back. The strict
    add-then-drop-then-add shape occurs nowhere in the data; drop-then-
    re-acquire is the thing that actually happens, and it is a fact about
    a decision, not about a person."""
    txs = sorted((t for t in _all_transactions(storage, league)
                  if t.get("status") == "complete" and t.get("type") != "trade"),
                 key=lambda t: int(t.get("status_updated") or t.get("created") or 0))
    dropped_at: dict[tuple[str, int], dict] = {}
    out = []
    for tx in txs:
        for pid, rid in (tx.get("adds") or {}).items():
            prior = dropped_at.pop((pid, int(rid)), None)
            if prior is not None:
                out.append({"player": _player_name(storage, pid), "roster_id": int(rid),
                            "team": names.get(int(rid), f"Roster {rid}"),
                            "dropped_week": prior["_week"], "back_week": tx.get("_week"),
                            "bid": _bid(tx)})
        for pid, rid in (tx.get("drops") or {}).items():
            dropped_at[(pid, int(rid))] = tx
    return out


def round_trip_line(r: dict) -> str:
    price = f" for ${r['bid']}" if r["bid"] else " for nothing"
    return (f"{r['team']} dropped {r['player']} in week {r['dropped_week']} and "
            f"claimed him back in week {r['back_week']}{price}.")


def untouched(storage: Storage, league: League, names: dict[int, str]) -> list[dict]:
    """Teams with no completed move since the draft and every draftee still
    on the roster, with the record that decision has earned so far."""
    moved = set()
    for tx in _all_transactions(storage, league):
        if tx.get("status") != "complete":
            continue
        for rid in (tx.get("roster_ids") or []):
            moved.add(int(rid))
    drafted: dict[int, set[str]] = defaultdict(set)
    for d in storage.get_drafts_for_league(league.league_id):
        for p in storage.get_draft_picks(d.get("draft_id")):
            if p.get("roster_id") is not None and p.get("player_id"):
                drafted[int(p["roster_id"])].add(str(p["player_id"]))
    scores = weekly_scores(storage, league.league_id, MAX_SCAN_WEEK)
    played = max((len(v) for v in scores.values()), default=0)
    records = derived_records(storage, league.league_id, played) if played else {}
    out = []
    for r in storage.get_rosters(league.league_id):
        rid = r["roster_id"]
        if rid in moved or not drafted.get(rid):
            continue
        have = set(r.get("players") or [])
        if not drafted[rid] <= have:
            continue
        rec = records.get(rid) or {}
        out.append({"roster_id": rid, "team": names.get(rid, f"Roster {rid}"),
                    "kept": len(drafted[rid]),
                    "record": f"{rec.get('wins', 0)}-{rec.get('losses', 0)}" if played else None})
    return out


def spend(storage: Storage, league: League, names: dict[int, str]) -> dict:
    """Spent of budget per team and the league's market price: the median
    winning bid above zero (thirteen of Disco's thirty-two winning bids were
    zero, and a median that counts them says the market is free)."""
    data = storage.get_league(league.league_id) or {}
    budget = int((data.get("settings") or {}).get("waiver_budget") or 100)
    bids = []
    for tx in _all_transactions(storage, league):
        if tx.get("status") == "complete" and tx.get("type") == "waiver":
            bids.append(_bid(tx))
    rows = []
    for r in storage.get_rosters(league.league_id):
        rid = r["roster_id"]
        used = int((r.get("settings") or {}).get("waiver_budget_used") or 0)
        rows.append({"roster_id": rid, "team": names.get(rid, f"Roster {rid}"),
                     "spent": used, "budget": budget})
    rows.sort(key=lambda x: (-x["spent"], x["team"]))
    paid = [b for b in bids if b > 0]
    return {
        "budget": budget,
        "teams": rows,
        "league_spent": sum(x["spent"] for x in rows),
        "league_budget": budget * len(rows),
        "won": len(bids),
        "free": len(bids) - len(paid),
        "market": median(paid) if paid else None,
    }


def ledger(storage: Storage, league: League, names: dict[int, str]) -> dict:
    """Everything the Force Flow page prints under "The wire ledger"."""
    sp = spend(storage, league, names)
    return {
        "spend": sp,
        "spend_line": (f"${sp['league_spent']} of ${sp['league_budget']} spent across the league; "
                       f"{sp['won']} waiver claims won, {sp['free']} of them for nothing"
                       + (f"; the median winning bid above zero is ${sp['market']:g}"
                          if sp["market"] is not None else "") + "."),
        "top_spenders": [t for t in sp["teams"] if t["spent"] > 0][:5],
        "contested": [dict(c, line=contested_line(c))
                      for c in contested_claims(storage, league, names)],
        "round_trips": [dict(r, line=round_trip_line(r))
                        for r in round_trips(storage, league, names)],
        "untouched": untouched(storage, league, names),
    }
