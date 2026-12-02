"""Deterministic weekly awards, computed only from stored starter contributions.

Starters only: only their points counted. Every rate-style award has an
opportunity floor, so one bad carry never wins THE BRICK WALL. An award
nobody qualifies for is omitted. Ties break on the stated secondary metric,
then on name, so the same week always gives the same winners.
"""
from __future__ import annotations

from decimal import Decimal

ZERO = Decimal(0)

FLOORS = {"brick_wall_carries": 12, "incompletionist_attempts": 25, "butterfinger_targets": 4}


def _pts(p, *rule_ids) -> Decimal:
    return sum((c["points"] for c in p["contributions"] if c["rule_id"] in rule_ids), ZERO)


def _q(p, rule_id) -> int:
    for c in p["contributions"]:
        if c["rule_id"] == rule_id:
            return c["quantity"] or 0
    return 0


def weekly_awards(starters: list[dict], teams: list[dict]) -> list[dict]:
    """starters: [{name, team_name, nfl_team, position, total, contributions:[{rule_id, quantity, points,
    category}]}]; teams: [{name, categories}]. Returns [{award, winner, detail}]."""
    out = []
    won: set = set()

    def best(rows, key, label, detail):
        # one award per player per week: a player who already won is skipped and
        # the next qualifier inherits (priority = the order the awards are listed)
        rows = [r for r in rows if (r["name"], r["team_name"]) not in won]
        if not rows:
            return
        top = sorted(rows, key=lambda r: (key(r), r["name"]))[0]
        won.add((top["name"], top["team_name"]))
        out.append({"award": label, "winner": f"{top['name']} ({top['team_name']})", "detail": detail(top)})

    players = [p for p in starters if p["total"] is not None]
    best(players, lambda p: (-p["total"],), "MOST VALUABLE LIABILITY",
         lambda p: f"{p['total']:.2f} points, the week's highest starter score")
    drops = [p for p in players if _q(p, "drop") >= 1 and _q(p, "target_no_catch") + _q(p, "reception") >=
             FLOORS["butterfinger_targets"]]
    # ties on drops go to the higher drop rate (fewer targets), then name
    best(drops, lambda p: (-_q(p, "drop"), _q(p, "target_no_catch") + _q(p, "reception")),
         "THE BUTTERFINGER AWARD",
         lambda p: f"{_q(p, 'drop')} charted drops on {_q(p, 'target_no_catch') + _q(p, 'reception')} targets")
    rush = [p for p in players if _q(p, "rush_attempt") >= FLOORS["brick_wall_carries"]
            and _pts(p, "rush_attempt", "rush_yard") > 0]
    best(rush, lambda p: (-_pts(p, "rush_attempt", "rush_yard"), -_q(p, "rush_attempt")), "THE BRICK WALL",
         lambda p: f"{_q(p, 'rush_attempt')} carries for {_q(p, 'rush_yard')} yards "
                   f"(+{_pts(p, 'rush_attempt', 'rush_yard'):.2f} from rushing volume)")
    passing = [p for p in players if _q(p, "pass_incompletion") + _q(p, "pass_completion") >=
               FLOORS["incompletionist_attempts"] and _pts(p, "pass_incompletion", "pass_completion", "pass_yard") > 0]
    best(passing, lambda p: (-_pts(p, "pass_incompletion", "pass_completion", "pass_yard"),
                             -_q(p, "pass_incompletion")), "THE INCOMPLETIONIST",
         lambda p: f"{_q(p, 'pass_completion')}/{_q(p, 'pass_completion') + _q(p, 'pass_incompletion')} for "
                   f"{_q(p, 'pass_yard')} yards (+{_pts(p, 'pass_incompletion', 'pass_completion', 'pass_yard'):.2f})")
    miss_ids = ("fg_miss_0_29", "fg_miss_30_39", "fg_miss_40_49", "fg_miss_50_59", "fg_miss_60_plus", "xp_miss",
                "fg_blocked", "xp_blocked")
    kick = [p for p in players if _pts(p, *miss_ids) > 0]
    best(kick, lambda p: (-_pts(p, *miss_ids),), "WIDE LEFT",
         lambda p: f"+{_pts(p, *miss_ids):.2f} from missed kicks")
    dst = [p for p in players if p["position"] == "DEF" and p["total"] > 0]
    best(dst, lambda p: (-p["total"],), "OPEN DOOR POLICY",
         lambda p: f"{p['total']:.2f}: {_q(p, 'dst_points_allowed')} points and "
                   f"{_q(p, 'dst_yards_allowed')} yards allowed")
    neg = [p for p in players if p["total"] < 0]
    best(neg, lambda p: (p["total"],), "ACCIDENTAL COMPETENCE",
         lambda p: f"{p['total']:.2f}, the week's lowest starter score")
    taxed = [t for t in teams if t["categories"]["competence_penalty"] + t["categories"]["touchdown_penalty"] < 0]
    if taxed:
        top = sorted(taxed, key=lambda t: (t["categories"]["competence_penalty"]
                                           + t["categories"]["touchdown_penalty"], t["name"]))[0]
        c, td = top["categories"]["competence_penalty"], top["categories"]["touchdown_penalty"]
        out.append({"award": "THE COMPETENCE TAX", "winner": top["name"],
                    "detail": f"{c + td:.2f} surrendered to productive football ({td:.2f} of it touchdowns)"})
    fum = [p for p in players if _pts(p, "fumble", "fumble_lost") > 0]
    best(fum, lambda p: (-_pts(p, "fumble", "fumble_lost"),), "THE FUMBLE DIVIDEND",
         lambda p: f"+{_pts(p, 'fumble', 'fumble_lost'):.2f} from {_q(p, 'fumble')} fumble(s) "
                   f"({_q(p, 'fumble_lost')} lost)")
    return out


def hall_of_shame(history: list[dict], top: int = 5) -> list[dict]:
    """history: every stored starter-week [{week, name, team_name, total}] of the competition."""
    rows = sorted((h for h in history if h["total"] is not None), key=lambda h: (-h["total"], h["week"], h["name"]))
    return rows[:top]
