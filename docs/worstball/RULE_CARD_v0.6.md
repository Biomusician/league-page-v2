# Worst Ball v0.6 rule card (DRAFT, not adopted)

Three candidate files, identical except where the tables say otherwise:

- `config/worstball/candidates/clear_v0.6_candidate.json` (**Clear v0.6**),
- `clear_drops_v0.6_candidate.json` (**+ drops**),
- `clear_volume_v0.6_candidate.json` (**volume**).

Every number below is a coefficient in those files.
`tests/worstball/test_wb_v06_candidates.py` checks the labels and the worked
examples against the engine. Nothing here is official until the Commissioner
adopts a ruleset. What changed from v0.5: graded kicking, a made extra point
costs a little, and the two optional receiving variants.

Higher score wins. Good football costs you points; bad football pays.
Negative scores are normal.

## Passing (any player who throws)

| Event | Points |
|---|---|
| Incompletion | +1 each |
| Passing yards | -1 per 20 |
| Interception thrown | +4 |
| Sacked | +1 |
| Touchdown pass thrown | -2 |

An interception also counts as an incompletion, and a spike counts as an
incompletion.

## Rushing and receiving (every player, QBs too)

| Event | Clear v0.6 | + drops | volume |
|---|---|---|---|
| Carry (kneel-downs don't count) | +1.25 | +1.25 | +1.25 |
| Rushing yards | -1 per 4 | -1 per 4 | -1 per 4 |
| Target not caught | +2 | +2 | +2 |
| ...and FTN charts it as a drop | 0 | +2 more | 0 |
| Catch | +0.5 | +0.5 | +0.75 |
| Receiving yards | -1 per 10 | -1 per 10 | -1 per 10 |
| Rushing, receiving or return touchdown | -6 | -6 | -6 |
| Fumble lost, anywhere including returns | +4 | +4 | +4 |

A carry breaks even at 5 yards. An intercepted pass is also a target not
caught for the intended receiver.

## Kicker

| Distance | Missed field goal | Made field goal |
|---|---|---|
| Under 30 yards | +5 | -0.5 |
| 30-39 | +4 | -1 |
| 40-49 | +3 | -1.5 |
| 50-59 | +2 | -2 |
| 60+ | +1 | -2 |

| Extra point | Points |
|---|---|
| Missed | +4 |
| Made | -0.5 |

Blocked kicks score 0. The shorter the kick, the more a miss pays and the
less a make costs.

## Defense / special teams

| Event | Points |
|---|---|
| Points allowed (by the opponent's offense and kicker) | +1 per 4 |
| Yards allowed | +1 per 100 |
| Sack, interception, fumble recovery | -1 each |
| Defensive or special-teams touchdown | -6 |

## Worked examples (Clear v0.6; the others in brackets where they differ)

- **QB** 22 of 38, 241 yards, 2 TD, 1 INT, sacked 3 times, 5 carries for 22:
  16 incompletions +16, 241 yards -12.05, INT +4, sacks +3, TDs -4,
  carries +6.25, rushing yards -5.50 = **+7.70**.
- **RB** 19 carries for 71 and a TD, 3 of 4 targets for 18: carries +23.75,
  yards -17.75, TD -6, one target not caught +2, catches +1.50, yards -1.80
  = **+1.70** [volume +2.45].
- **WR** 5 of 10 targets for 52, one of the misses charted as a drop: five
  not caught +10, catches +2.50, yards -5.20 = **+7.30** [+ drops +9.30,
  volume +8.55].
- **K** made a 25-yarder and a 42-yarder, missed a 45-yarder, made 3 extra
  points: miss +3, makes -0.50 and -1.50, extra points -1.50 = **-0.50**.
- **DST** 27 points and 365 yards allowed, 2 sacks, 1 interception:
  +6.75 +3.65 -2 -1 = **+7.40**.

## Fine print

Points allowed leaves out points the opponent's defense scores (a
defensive touchdown and its conversion, a defensive two-point return, a
safety on an offensive play), as most fantasy scoring does. Clear v0.6 and
volume read only box-score stats, so a score is final when the box score is.
The drops version waits for FTN's weekly charting (about two days after the
week's last game) and FTN's call is the ruling, even where another charting
service disagrees; a game FTN never charts is settled with no drop bonus.

## Not scored

Two-point conversions, safeties, blocked kicks, a touchdown on a recovered
fumble, and a pass attempt or target as such (an incompletion or uncaught
target already counts it).
