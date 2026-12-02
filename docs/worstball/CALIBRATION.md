# Worst Ball — historical calibration

Reproduce: `.venv/Scripts/python.exe scripts/calibrate_worstball.py` (about 10
minutes; writes `data/worstball/backtests/calibration-<date>/report.md` and
`results.json`, and the candidate rulesets to `config/worstball/candidates/`).
Numbers below are from the run of 2026-12-01 on the final engine.

## Method (fixed before tuning)

- **Population**: every 2022–2026 regular-season player-game with a stats
  row (33,001 player and DST games), scored by the real engine. The calibration
  fast path (quantity × coefficient) was checked equal to the engine on every
  line, for every ruleset evaluated (0 mismatches).
- **Fantasy-relevant starters by opportunity, not outcome**: each week's
  usage pool is QB top 32 by dropbacks+carries, RB top 48 by carries+targets,
  WR top 72 and TE top 36 by targets, every K with an attempt, every DST.
- **Positional balance (HINDSIGHT, labelled)**: a 12-team week starts the
  best 12 QB / 24 RB / 24 WR / 12 TE / 12 K / 12 DST from the pool, then FLEX
  takes the next 12 RB/WR/TE. Replacement = best pool player not started;
  VOR = score − replacement, summed per position and compared with half-PPR
  on the same players and weeks.
- **No hindsight for team-level results**: simulated 12-team snake drafts
  rank players by their PREVIOUS season's Worst Ball points per game (only
  players who were in the usage pool 6+ weeks last season); teams then play
  the season with the real eligibility rules, vacancy rule and optimizer.
  2022 is training only. Predictability = correlation of a player's
  season-to-date average with his next score.
- **Held out**: candidates are tuned on 2022–2024 only, checked once on 2025,
  and 2026 (weeks 1–12) is reported, never tuned on.
- **Pass bands** (pre-registered in `leaguepage/worstball/backtest.py`):
  VOR share per position within 0.5–2× half-PPR's; ≤35% of hindsight starters
  negative at every position; ≥65% of each week's top-24 RB/WR/TE scores from
  the usage pool; simulated team-week SD 0.7–1.1× half-PPR's; QB ≤30% and
  K+DST ≤30% of team-week variance; predictability ≥0.6× half-PPR's.

## Balanced v0.2 (the brief's ruleset)

Tuning seasons 2022–2024 (2025 held-out within ±1 point everywhere):

| Pos | top-12 mean | top-24 mean | replacement | VOR share | half-PPR VOR share | hindsight starters < 0 | corr. with half-PPR |
|---|---|---|---|---|---|---|---|
| QB | 7.75 | 1.75 | 0.58 | 20% | 11% | 3% | −0.82 |
| RB | 3.98 | 1.80 | −2.45 | 23% | 29% | 31% | −0.87 |
| WR | 4.22 | 2.54 | −1.52 | 23% | 34% | 28% | −0.90 |
| TE | 1.60 | −0.17 | −1.63 | 10% | 10% | 36% | −0.87 |
| K | −1.47 | −4.35 | −5.07 | 10% | 7% | 72% | −0.89 |
| DST | 10.96 | 6.60 | 5.74 | 14% | 9% | 0% | −0.93 |

- FLEX: RB 4%, WR 60%, TE 35% (half-PPR: RB 17%, WR 78%, TE 5%).
- Simulated team-week: mean −26.3, SD 27.6 (half-PPR 23.4); median margin
  25.1; 3% of games within 1 point, 6% within 2; 11% of lineup slots vacant
  (one K and one DST on each roster; byes and injuries).
- Pool players below zero in a week: QB 63%, RB 64%, WR 68%, TE 73%, K 90%,
  DST 28% (2025).
- Season-to-season player ppg correlation: QB 0.41, RB 0.42, WR 0.51, TE 0.45,
  K 0.14, DST 0.28 (half-PPR 0.49 / 0.68 / 0.70 / 0.70 / 0.22 / 0.27).
- Weekly predictability is about half of half-PPR's at RB/WR/TE (RB 0.11 vs
  0.37, WR 0.17 vs 0.37 in 2025).
- **Bands passed: 4 of 7 on 2022–24, 3 on 2025** (fails negatives, spread,
  predictability; QB weight on 2025).

Within the usage pool, Worst Ball correlates −0.82 to −0.93 with half-PPR.
That is the honest headline: for players who all get real work, Worst Ball
mostly ranks them as half-PPR upside down, because touchdowns and yards
dominate both. The distinctive part is at the margins — interceptions, sacks,
drops, missed kicks, bad defenses — not the bulk of the ranking.

### Category variance (share of each position's score variance, 2022–24)

| Pos | Inefficient volume | Mistakes | Competence | Touchdowns |
|---|---|---|---|---|
| QB | 7% | 23% | 18% | 53% |
| RB | −16% | 4% | 64% | 48% |
| WR | 10% | 5% | 35% | 51% |
| TE | 9% | 5% | 29% | 58% |
| K | — | 33% | 67% | — |
| DST | 61% (points/yards allowed) | — | 27% | 12% |

**Touchdown penalties decide about half of every skill position's variance.**
The average pool QB loses 9.35 a week to TD penalties; RB 3.35, WR 2.41,
TE 1.70. Turnovers matter for QBs (mistakes 23%) and barely elsewhere.
Rushing volume has a negative variance share: more carries come with more
yards and TDs, so heavy RB usage is not, on balance, rewarded.

### Sensitivity (one coefficient at a time, ±25% / ±50%, 2022–24)

The carry value and the rushing-yard penalty are the knife edge: +50% on
the carry value moves a position's VOR share by 16 points and turns FLEX
from 4% RB to 65% RB; −50% on the yard penalty does about the same.
Next: target-without-reception (5 pp), DST points allowed (3.6 pp), passing
TD (2.4 pp). Negligible at ±50% (< 0.5 pp): every DST rule except points
allowed, most kicking rules, fumbles, completions, passing yards, receptions,
receiving TD, return TD, 2-pt. Touchdown values drive weekly variance but
barely move positional balance: they are the luck dial, break-even rates
are the balance dial.

### What-if scenarios (v0.2, as a share of the simulated team-week SD of 27.6)

| Scenario | Points | Team-week SDs |
|---|---|---|
| RB doubles inefficient volume (18-72 → 36-108) | +8.10 | 0.29 |
| RB gains one rushing TD | −7.00 | −0.25 |
| QB throws two more interceptions | +9.50 | 0.34 |
| WR records two more drops (on two more targets) | +6.50 | 0.24 |
| DST allows another 100 yards | +2.00 | 0.07 |
| K misses an easy FG instead of making it | +9.00 | 0.33 |

## Candidates

All preserve the signs: inefficient volume rewarded, production penalized,
TDs penalized strongly, turnovers rewarded, inactivity not rewarded (the
eligibility rule, not the coefficients, guarantees the last).

| Candidate | What changed | Bands 2022–24 | Bands 2025 (held out) | Team SD 2025 | Team mean 2025 |
|---|---|---|---|---|---|
| Balanced v0.2 | brief baseline | 4 | 3 | 30.1 | −31.9 |
| **Balanced v0.3 candidate** | volume ×1.15, kicker+DST ×0.6, TDs ×0.75, passing ×0.75 | **5** | **5** | 24.6 | −15.5 |
| Volume v0.1 | break-evens at ~75th-percentile efficiency (recon F) | 3 | 3 | 31.7 | −15.9 |
| Disaster v0.1 | turnovers/sacks/drops/misses ×1.5, DST 0.55 / −10.50 | 3 | 2 | 32.6 | −31.7 |

The v0.3 candidate was chosen by structural levers only (five knobs, 48
combinations, ranked by bands passed then distance from half-PPR VOR
shares), never by tuning single coefficients, and only on 2022–24. On the
held-out 2025 season it passes VOR parity, volume, spread, QB weight and
K+DST weight: VOR QB 17% / RB 29% / WR 28% / TE 10% / K 6% / DST 10%;
FLEX RB 18%, WR 63%, TE 19%; hindsight RB starters below zero 10% (v0.2 29%);
86% of top weekly RB/WR/TE scores come from real-volume players. It still
fails two bands: kickers are negative three weeks in four, and weekly
predictability stays about half of half-PPR's.

**Recommendation for Commissioner approval: Balanced v0.3 candidate, CHARTED
profile** (`config/worstball/candidates/balanced_v0.3_candidate.json`), with
two open questions: whether to accept kickers as a mostly-negative slot (or
soften made FG/XP further), and whether to add the per-opportunity credit
critic 2 proposed so low-usage players stop beating heavy-usage ones per
start. Nothing is locked; `balanced_v0.2.json` stays the official PROPOSED
baseline until approval.

## Vacancy policies (2025, simulated leagues, v0.2)

| Policy | Team mean | Team SD | Vacancy rate | Never-play roster's win rate |
|---|---|---|---|---|
| none (inactive = 0) | −4.5 | 19.6 | 14% | **54%** |
| A fixed −10 | −16.8 | 21.4 | 14% | 0% |
| B positional (10th percentile) | −20.3 | 22.5 | 14% | 0% |
| C dynamic (worst who played − 2) | −31.9 | 30.1 | 14% | 0% |
| D forfeit | −31.9 | 30.1 | 14% | 0% |

See GAME_DESIGN.md for why C is recommended despite its larger penalties.

## Limitations

- HINDSIGHT starters overstate how often a manager could avoid negative
  starts; the simulated drafts are the no-hindsight check.
- The draft heuristic (prior-season ppg) is crude; it is not ADP.
- DST and kicker values use the same coefficients for every team; no weather
  or opponent adjustment.
- 2026 is partial (weeks 1–12).
