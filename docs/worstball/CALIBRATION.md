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


## Tranche 2: v0.4 candidates (2026-12-01)

Full tables: `data/worstball/backtests/ruleset-compare-2026-12-01/report.md`
(`scripts/compare_worstball_rulesets.py --leagues 6`, rerun from commit
129d15c after the critic fixes; the numbers below are that run's). Specialist reports A (opportunity
credit), B (balance, DST, K, TDs), C (roster caps), E (vacancy) are
summarized here; their scripts were read-only and their key numbers were
reproduced independently by the in-repo comparison.

**Disclosures.** 2022-24 are the tuning seasons. 2025 was already used to
evaluate v0.3 and 2026 weeks 1-12 have been looked at, so neither is a clean
holdout; only B's 2023 and 2024 rolling-origin folds are independent. The
volume criteria V1-V8 were drafted after the data was seen: they are
PROPOSED, not pre-registered, and should be frozen or amended by the
Commissioner before anything is adopted. A's D2 offense had two coefficients
(carry 1.20, attempt credit +0.08) adjusted after seeing pooled 2022-25
results.

**Simulator fix.** `calibration.simulate_season` and `empty_roster_exploit`
now charge vacancies as production does (policy C over everyone who
played, passed to the optimizer). Before, they used the milder usage-pool
minimum and could leave the wrong slot empty; tranche-1 numbers above that
depend on simulated vacancies (spread, QB weight, K+DST weight, the
empty-roster table) predate the fix. With the fix, v0.2 now fails `spread`
in 2022-24 and 2025.

**What a per-opportunity credit is.** Targets = receptions + targets without
a catch, and attempts = completions + incompletions, so a credit per target
is exactly the same credit on both receiving rules. "Credit or no credit"
only moves each position's break-even efficiency and its slopes; v0.4 states
the credit as its own rule (`target`, `pass_attempt`, category
`opportunity_credit`) so category reports stay honest.

**The low-usage problem, measured.** Under v0.3 a WR breaks even at 5.5
yards per target and a TE at 4.3 (the median real workload is 7.5 and 7.0),
so an every-week WR or TE with below-median efficiency scored less per
scheduled week than a part-timer (-0.98 vs -0.09, -1.01 vs -0.15). Balanced
v0.4 puts the break-even at the median (WR 7.57, TE 6.77 on 2022-24) and the
same regulars now beat part-timers (+0.67, +0.50 per scheduled week).

| Ruleset | Acceptance | 2022-24 orig / revised / V | 2025 | 2026 |
|---|---|---|---|---|
| v0.2 (shadow) | 24/24 | 4/7, 1/3, 2/8 | 3/7, 1/3, 2/8 | 5/7, 1/3, 2/8 |
| v0.3 | 24/24 | 5/7, 2/3, 2/8 | 5/7, 2/3, 2/8 | 5/7, 1/3, 1/8 |
| opportunity seed | 24/24 | 3/7, 2/3, 0/8 | 2/7, 2/3, 0/8 | 5/7, 2/3, 0/8 |
| **BALANCED v0.4** | 24/24 | **5/7, 2/3, 7/8** | **5/7, 2/3, 6/8** | **5/7, 1/3, 6/8** |
| VOLUME v0.4 | 24/24 | 4/7, 2/3, 6/8 | 4/7, 1/3, 5/8 | 5/7, 2/3, 6/8 |
| DISASTER v0.4 | 24/24 | 4/7, 2/3, 4/8 | 4/7, 2/3, 3/8 | 4/7, 2/3, 4/8 |

The acceptance matrix does not discriminate: every ruleset passes all 24
controlled comparisons. It is a floor, not a ranking.

The seed as written fails: its +0.20 attempt credit makes 92% of efficient
QB lines gain from extra volume, only 76-79% of elite QB weeks stay
negative, and it fails QB weight and (2025) VOR parity.

**Bands revisited (none loosened).** Specialist B showed three of the seven
mostly measure vacancies: empty slots explain about 57% of simulated Worst
Ball team-week variance (2% in half-PPR). The revised bands are reported
beside the original seven, never instead of them: `spread_streaming`
(team-week SD on sims whose empty slots are filled by the best undrafted
player by prior-season value, not knowing whether he plays that week),
`volume_strict` (>= 80%; 60% is chance) and `predictable_skill` (skill
positions only; K/DST are noise in both games). `negatives` is shift-
dependent (a DST baseline moves it 0% -> 58% with no result changing): treat
it as presentation. On that measure (2022-24 / 2025 / 2026) v0.3
is 0.78 / 0.76 / 0.61, Balanced v0.4 0.79 / 0.83 / 0.64, Volume v0.4
0.95 / 1.12 / 0.73 and v0.2 1.01 / 1.05 / 0.79: scoring alone makes
Balanced's team-weeks about 80% as dispersed as half-PPR's, and 2026 to
date is tighter for every ruleset. (Specialist B's version of this sim also
let streamers see who played; that hindsight is removed here.) Every candidate fails `negatives` and
`predictable`; no change here re-grades an earlier failure as a pass.

**DST.** A per-game baseline cannot change value over replacement or any
head-to-head result (it cancels against the replacement DST and the vacancy
floor; measured, 0 matchups reversed). Points allowed is the dial (61% of DST
value). v0.3's slopes were the rolling-origin pick in every fold (DST value
0.99-1.08x half-PPR on test seasons). Def/ST TD -5 gives TDs 20% of DST
variance (half-PPR 22%).

**Kickers.** Under v0.3 every kick type had negative expected value, so made
kicks explained 67% of kicker variance: the slot rewarded a kicker on a bad
offense, not a bad kicker. Balanced v0.4's values (made FG -1.20, XP -0.60,
misses 4.50 / 3.75 / 3.00 / 2.25 / 0.75, XP miss 3.75, blocked 0.75) were the
rolling-origin pick in every fold: misses carry 54-56% of kicker variance,
kicker value 0.95-0.98x half-PPR.

**Touchdowns.** Pass TD is the QB-balance dial (each -1 adds about 0.06 to
QB's value ratio; QB weight starts failing at -5/-6): -4. Rush/rec/return
-5 was the declared rule's pick in every fold. Every grid cell flips 14-23%
of matchups when TD penalties are removed, near half-PPR's own 17-19%: TDs
decide no more Worst Ball games than normal ones.

**Structural.** QB value is 1.44-1.90x half-PPR in every variant (inside the
0.5-2x parity band, outside a 0.67-1.5x target). It comes from the attempt,
sack and interception terms, not touchdowns. Opportunity credits halve the
share of negative QB starts at a consistent cost in weekly predictability.

**Recommendation: BALANCED v0.4** (`config/worstball/candidates/balanced_v0.4_candidate.json`,
fingerprint af6bfc52a576...), with these caveats stated beside it:

- On the original seven bands it ties v0.3 (5/7 in every period, QB weight
  passing). What separates it from v0.3 is the volume criteria (6-7 of 8 vs
  1-2), and those criteria were drafted by the same specialist who designed
  the offense to put break-even at the median, after seeing the data: V4 is
  that design target. Treat this as "it does what it was designed to do",
  not as independent confirmation.
- Several deciding margins are noise-level: Balanced's QB weight is 0.288 /
  0.298 / 0.277 against a 0.30 limit (the limit Disaster fails), QB V7 fails
  at 0.507 vs 0.50, RB V6 passes at 0.863 vs 0.85, and 2025's V3 rests on 16
  QB and 9 TE regulars. No uncertainty interval is computed anywhere.
- Volume v0.4 is a close second. The file is not an exact x1.25 of Balanced:
  coefficients are kept to cents, so passing yards round from -0.0375 to
  -0.04 and receiving yards from -0.125 to -0.13; scored with the exact
  multiples, Volume matches Balanced's 7/8 on 2022-24 (Specialist critic).
  Volume widens team spread (0.95x half-PPR on 2022-24) but overshoots in
  2025 (1.12x) and fails the original spread band twice.
- Disaster v0.4 as filed is likewise not an exact x0.8 (passing yards round
  from -0.024 to -0.02, moving QB's break-even), and fails QB weight in every
  period.

Not adopted: approval is the Commissioner's, after freezing the criteria.

**Roster caps (Specialist C).** Bench 7 with at most 2 QB, 2 K and 2 DST:
under v0.2/v0.3 the caps cost a value-maximizing drafter nothing; under the
seed they remove the one hoarding edge found (a third QB, +1.42 +/- 0.87 a
week). Bench 8 opens QB hoarding (+2.2 to +2.9). Low-usage "gadget" benches
lose 10-13 points a week under every ruleset; handcuffs and same-game pairs
gain nothing measurable.

**Vacancy and monotonicity (Specialist E).** The filled-first optimizer is
not monotone even under policy C (exhaustive search, 603,568 fixtures;
minimal counterexample in tests/worstball/test_wb_monotonic.py; real case:
shadow week 9, Gary, 6.65 points). Simulated, 1.26% of team-weeks and 0.13%
of games are affected. The fix is the `points_first` lineup objective
(monotone by construction), now required for official configs. Keep policy
C per slot: it is the only rule with no real start below its vacancy; B and
max(C, B) put 3.8% of real starts below the vacancy and change 9.3% of
simulated games.


## Tranche 3 (2026-12-02): red team, frozen framework, no v0.5

### What the tranche-2 recommendation can and cannot claim (Specialist H)

- **"Balanced v0.4 over Volume v0.4" is not supported.** The 7/8 vs 6/8
  volume-criteria lead is noise: a week-block bootstrap gives a mean of 5.99
  vs 5.82 criteria passed on 2022-24, and P(all 8) of 5% vs 2%.
- **The QB-weight pass/fail is an artifact.** `calibration.draft` shuffles
  only seat order and every seat drafts from one deterministic board, so every
  simulated league holds the same 12 rosters with the labels swapped (verified:
  `qb_weight` identical to 16 digits across seeds and league counts). The
  effective sample is one draft per season, and 2022-24 is two simulated
  seasons. Per season, Balanced's QB weight is .253/.324/.298/.277
  (2023/24/25/26): 2024 alone fails the 0.30 limit. Draft noise (SD
  0.02-0.03) exceeds every margin against that limit. The same caveat applies
  to every "N/20 leagues" figure in this file.
- **Forking paths.** About 250 rulesets were scored against the bands (the
  tranche-1 grid, DST/K/TD grids, opportunity-credit variants, four candidate
  files) plus about 180 one-at-a-time perturbations, against about 60
  thresholds. Most criteria were written after the data was seen; 2025 was
  used to judge v0.3; every candidate was replayed on 2026 weeks 1-12. **No
  clean holdout exists before 2026 week 13.**
- **What survives:** every ruleset fails `negatives` and `predictable`; K+DST
  weight passes easily for v0.3 and v0.4; under v0.4 inefficient volume pays
  and efficient volume costs (V1/V2); RB/WR regulars beat part-timers (V3); the
  paired QB-weight ordering Disaster > Balanced > Volume holds every season.

### V1-V8 reviewed (Specialist A)

V1, V2 and V4 are the Balanced v0.4 design restated (V4 is the design
target itself); V3, V4 and V6 can be pushed past their thresholds by changes
that alter no matchup (scaling every coefficient by 1.25 changes no result
but moves 2026 from 6/8 to 7/8; +1 per appearance cancels in every game under
policy C but drops 2022-24 to 5/8). V7 counts sacks and drops as opportunity
(a definitional defect). Kept: V5 and V8 (level- and scale-invariant), and a
level-invariant replacement for V6 (I1: share of each week's top-10 half-PPR
games scoring below that week's usage-pool median; Balanced 0.85-0.96 by
position and period, chance 0.50).

### Proposed frozen framework

`config/worstball/evaluation/frozen_framework_2026-12-02.json`, recorded
before week 13's first kickoff (2026-12-04 01:15 UTC). **Status: PROPOSED,
pending Commissioner approval**; weeks 13-18 count as out of sample only if
it is approved unchanged, and an amended framework counts only weeks that
start after its own record.

- **Design targets, not evidence** (a ruleset file must do what it says):
  T1 break-even within 10% of the 2022-24 median (V4); T2 V1/V2 sign only; T3
  24/24 controlled comparisons.
- **Independent, gating checks**: C1 VOR parity 0.5-2.0x half-PPR (weekly);
  C2 team-week spread 0.7-1.1x half-PPR (season sims); C3 QB and K+DST weight
  <= 0.30 (season sims); C4 volume-strict >= 0.80 (weekly); C5 V5 cameo share
  <= 0.60, QB 0.75 (weekly); C6 I1 >= 0.80 at QB/RB/WR/TE (weekly); C7 V8
  part-timers <= 0.25, QB 0.10 (season).
- **Rules**: every gating check reports a week-block bootstrap 80% interval;
  an interval straddling its threshold is INCONCLUSIVE. After approval nothing
  changes: coefficients, criteria, thresholds and the code blobs pinned in the
  file. Not held out: 2022-24 (tuning), 2025 (judged v0.3), 2026 weeks 1-12
  (inspected).
- **Out of sample**: 2026 weeks 13-18 (C1, C4, C5, C6 and the Surfeit shadow
  weeks 13-17 under the v0.4 files); 2027 (everything, plus the forecast
  batches as a predictability record).
- The file also records the code blobs, ruleset fingerprints, efficiency cut
  points, the selection history above and the data revisions used.

**Amended (r2), APPROVED unchanged by the Commissioner on 2026-12-02 at
13:17 UTC** (`config/worstball/evaluation/approval_2026-12-02-r2.json`):
`config/worstball/evaluation/frozen_framework_2026-12-02-r2.json`, recorded
07:24 UTC on 2026-12-02, still before week 13's kickoff. A critic found the
first file was not executable as written: its pinned simulation code played
filled_first lineups with per-slot C and a -15 fallback while declaring
points_first; C6 (I1) and the bootstrap rule existed only in the JSON; the
simulations drew one draft per season and the freeze would have forbidden
the fix. r2 pins `leaguepage/worstball/evaluation.py`, which computes every
check exactly: a seeded week-block bootstrap (1,000 resamples, 80%
percentile interval), PASS / FAIL / INCONCLUSIVE, C2/C3 from 24 simulated
leagues with distinct drafts (board noise 2.0), points_first and policy G.
The first file stays as recorded; r2 names it and its sha256.

Measured before kickoff, Balanced v0.4 on 2022-24 passes every gating check;
on 2026 weeks 7-12 (a six-week stand-in for weeks 13-18) C4 and C6 pass, C1
at QB and C5 at TE are INCONCLUSIVE. Six weeks will likely leave several
checks INCONCLUSIVE; 2027 is the real test. Volume v0.4's 2025 spread (C2,
1.07, interval 1.02-1.12) is INCONCLUSIVE against the 1.1 limit.

### Balanced vs Volume, and why there is no v0.5 (Specialist A)

Volume v0.4 is Balanced v0.4 at a higher volume weight: rankings agree at
Spearman 0.99+, 1 of 60 shadow results differs, about 2% of simulated games
differ (v0.3 changes 4-7%), and the draft board barely moves. What Volume
actually changes: team-week spread about 13% wider, touchdowns carry 5-8
points less of each skill position's variance, RBs move up slightly. Cents
rounding is not what separates them (exact x1.25 gives the same matchup
results as the filed Volume).

No v0.5: the remaining weakness, how hard weekly player value is to
forecast, comes from the inversion (value comes from inefficiency, and
inefficiency persists only weakly). A coefficient change cannot fix it
without paying for efficient volume. It is a Commissioner call, measured out
of sample, not a reason to tune again.

### Lineup objective and vacancy (Specialist B)

Per-slot policy C lets the score-maximizing lineup leave a fillable slot
empty through FLEX (exact condition: a position with a spare player who
played, another with no spare, and that position's vacancy above the spare's
score). Rates: 1 team-week in 120 in each shadow competition, 1.0-1.1% of
simulated team-weeks, 12% of all vacancies with streaming; 0.11-0.16% of game
results change. Group C (policy G: one value for RB/WR/TE/FLEX) removes it
entirely (0 of 32,000 exhaustive fixtures, 0 of 31,680 simulated team-weeks)
and changes 1.0% of simulated results with streaming (3.2% without). Policy
comparison table and proofs: Specialist B's report (summarized in
GAME_DESIGN.md, "Tranche 3").

Real replays (`scripts/compare_objectives_worstball.py`):
- v0.2 shadow, filled_first vs points_first: 1 of 120 team-weeks differs
  (week 9, Gary, -0.02 to +6.63), 0 results change.
- Balanced v0.4 shadow, per-slot C vs group C (both points_first): 0
  fillable slots left empty under G, 6 team scores differ, 0 results change.
