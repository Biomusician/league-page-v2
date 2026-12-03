# Worst Ball v0.5 rule card (DRAFT, not adopted)

Candidate files: `config/worstball/candidates/clear_v0.5_candidate.json`
(recommended) and `clear_alt_v0.5_candidate.json`. Every number below is a
coefficient in those files; `tests/worstball/test_wb_v05_candidates.py`
checks the labels and the worked examples against the engine. Nothing here
is official until the Commissioner adopts a ruleset.

Higher score wins. Good football costs you points; bad football pays.
Negative scores are normal. Every stat is final when the game's box score
is (no charted stats), so a score is final when the box score is.

## Passing (any player who throws)

| Event | Points |
|---|---|
| Incompletion | +1 each |
| Passing yards | -1 per 20 |
| Interception thrown | +4 |
| Sacked | +1 |
| Touchdown pass thrown | -2 |

## Rushing and receiving (every player, QBs too)

| Event | Clear v0.5 | Clear v0.5 alt |
|---|---|---|
| Carry (kneel-downs don't count) | +1.25 | +1.5 |
| Rushing yards | -1 per 4 | -3 per 10 |
| Target not caught | +2 | +2 |
| Catch | +0.5 | +0.5 |
| Receiving yards | -1 per 10 | -1 per 10 |
| Rushing, receiving or return touchdown | -6 | -6 |
| Fumble lost | +4 | +3 |

A carry breaks even at 5 yards in both versions. Shorter carries pay and
longer carries cost.

## Kicker

| Event | Points |
|---|---|
| Missed field goal under 40 yards | +4 |
| Missed field goal 40+ yards | +3 |
| Missed extra point | +4 |
| Made field goal | -1 |

Made extra points and blocked kicks score 0.

## Defense / special teams

| Event | Points |
|---|---|
| Points allowed (by the opponent's offense and kicker) | +1 per 4 |
| Yards allowed | +1 per 100 |
| Sack, interception, fumble recovery | -1 each |
| Defensive or special-teams touchdown | -6 |

## Worked examples (Clear v0.5; the alt in brackets where it differs)

- **QB** 22 of 38, 241 yards, 2 TD, 1 INT, sacked 3 times, 5 carries for 22:
  16 incompletions +16, 241 yards -12.05, INT +4, sacks +3, TDs -4,
  carries +6.25, rushing yards -5.50 = **+7.70** [+7.85].
- **RB** 19 carries for 71 and a TD, 3 of 4 targets for 18: carries +23.75,
  yards -17.75, TD -6, one target not caught +2, catches +1.50, yards -1.80
  = **+1.70** [+2.90].
- **WR** 5 of 10 targets for 52: five not caught +10, catches +2.50,
  yards -5.20 = **+7.30**.
- **K** 2 field goals made, one 45-yarder missed, 3 extra points: miss +3,
  made -2 = **+1.00**.
- **DST** 27 points and 365 yards allowed, 2 sacks, 1 interception:
  +6.75 +3.65 -2 -1 = **+7.40**.

## Fine print

Points allowed leaves out points the opponent's defense scores (a
defensive touchdown and its conversion, a defensive two-point return, a
safety), as most fantasy scoring does. Kneel-downs count neither as carries
nor as rushing yards.

## Not scored

Drops (charted days later, so a score could not be final at the box score),
two-point conversions, safeties, blocked kicks, made extra points, and a
pass attempt or target as such: an incompletion or uncaught target already
counts it.
