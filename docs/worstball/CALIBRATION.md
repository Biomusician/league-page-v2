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

## Tranche 4 (2026-12-02/03): Clear v0.5, for excitement, gradeability and clarity

The Commissioner asked for scoring that is more exciting, easier for the
architecture to grade, and easy for each manager to understand. The approved
framework r2 pins the engine, so every v0.5 candidate is a ruleset file only:
new coefficients over Balanced v0.4's rule ids, no new stats, no code. That
is also what keeps it gradeable: the frozen framework and the weekly pipeline
score it exactly as they score v0.4.

**Result: two candidates, recorded before week 13's kickoff.**
`config/worstball/candidates/clear_v0.5_candidate.json` (recommended) and
`clear_alt_v0.5_candidate.json`. Rule card: `RULE_CARD_v0.5.md`. Neither is
adopted.

### Method

- A new lab, `scripts/candidate_lab_worstball.py` (metrics in
  `leaguepage/worstball/candidate_lab.py`, not pinned, not gating), grades a
  candidate on the framework's own statistics (point estimates on 2022-24,
  2025 and 2026 weeks 1-12; `--full` gives the bootstrap verdicts) plus:
  - **clarity**: nonzero rules, round numbers, rules that restate another
    (pass attempts beside completions and incompletions, targets beside
    catches, fumbles beside fumbles lost), terms in a typical score line;
  - **gradeability**: charted rules (a score cannot be final at the box
    score), acceptance comparisons under CORE and CHARTED;
  - **excitement**: 24 simulated 2025 leagues played the way the framework
    plays them (distinct drafts, streaming, points_first, policy G; not the
    same draft seeds as C2/C3), replayed kickoff slot by kickoff slot: late
    flips (the leader after Sunday's early games loses), last-slot flips,
    lead changes, upsets, swing events (single plays worth 3+ points). Each
    comes in a raw and a projected form; projected means "leading" counts
    the season-to-date average of every starter still to play.
- Six designers worked independently (clarity, excitement, gradeability,
  simple-and-spicy, radical minimalism, manager understanding): 96
  candidate files under `config/worstball/candidates/v05/` (exploration,
  kept for the record; a few share a ruleset key, so tell them apart by
  fingerprint). Four judges then scored the 12 finalists: a first-time
  manager scoring box scores by hand, an excitement skeptic (three seeds),
  a gradeability judge (every `--full` run repeated), and an exploit
  hunter. Seven synthesis variants then combined the judges'
  recommendations on top of the gradeability designer's `grade_final_b`;
  the two filed candidates are `synth_s1` and `synth_s3`, relabelled.
- An adversarial review of the lab and these docs found and fixed: a DST
  baseline counted as a swing event in every team-week (v0.4's swing count
  was 4.43, really 3.43), half-PPR's swing count reported as 0 rather than
  not measured, lead changes through an exact tie not counted, and an
  uninvalidated population cache. Numbers below are from the fixed code.

**Selection history (honesty note).** About 100 more rulesets were scored on
2022-26 data, after the framework's tuning periods and 2026 weeks 1-12 had
been seen. Nothing in this section is independent evidence. Only weeks after
the candidates' commit are.

### Findings

**Raw scoreboard drama is an illusion of half-PPR.** Balanced v0.4 looks
far less dramatic on the raw scoreboard: late flips 0.18 against half-PPR's
0.31, lead changes 0.63 against 1.07. That is because half-PPR points only go
up, so a lead with fewer players left looks shaky. Projected (win
probability), the two are the same: late flips 0.206 against 0.197, last-slot
flips 0.097 against 0.091 (three-seed means). Treat differences under about
0.02 on these measures as ties: seed ranges reach 0.03 (lead changes 0.05).

**v0.4 paid a QB for not playing.** A QB appearance with 5 or fewer plays
(an early exit, or a backup's cameo) beat the median full-game starter in
82-93% of weeks (2022-26), because v0.4's full-game QB median is negative.
Most of the 12 finalists did not fix it (0.63-0.92 in 2025). The QB block
that does (incompletion +1, sacked +1, interception +4, touchdown pass -2,
from `grade_final_b`) is in both filed candidates: 16-48% for Clear v0.5,
16-51% for the alt.

**Excitement from memorable plays, not from noise.** Raising mistake and
touchdown values does add swing plays. It also turns K and DST into a
lottery: the excitement-first finalist put 24% of team variance on those two
slots and had the most do-nothing heroes. Card-style receiving (catch +1, not
caught +3, -1 per 5 yards) made every overthrow worth an interception, and
high-target receivers then averaged less than cameo receivers. A misses-only
kicker scores exactly 0 in 72-83% of weeks, so skipping the kicker becomes
nearly free; a made-FG penalty (in both filed candidates) brings that to 11%.

### Clear v0.5 against Balanced v0.4

Excitement rows are three-seed means of 24 simulated 2025 leagues; framework
sims are the quick 8-league run (`--full` 24-league values in brackets).

| | Balanced v0.4 | Clear v0.5 | Clear v0.5 alt |
|---|---|---|---|
| Rules (nonzero) | 41 | 28 | 28 |
| Round numbers | 41% | 96% (carry +1.25) | 100% |
| Distinct values | 23 | 11 | 12 |
| Rules restating another | 3 | 0 | 0 |
| Terms in a typical QB / RB / WR line | 8.5 / 5.7 / 4.7 | 6.1 / 4.6 / 3.4 | same |
| Final at the box score | no (charted drops) | yes | yes |
| Acceptance (T3) failures | 0 (1 under CORE) | 1: the drop check, by design | same |
| Framework `--full`, 2022-24 | all PASS | all PASS | all PASS |
| Framework `--full`, 2026 wk 7-12 stand-in | C1 QB, C5 TE INCONCLUSIVE | C1 QB INCONCLUSIVE (1.76, [1.46, 2.09]) | all PASS (QB C1 1.65, [1.37, 1.97]) |
| Sims 2025: C2 / QB / K+DST | 0.91 / 0.26 / 0.11 | 0.90 / 0.26 / 0.12 [0.92 / 0.26 / 0.12] | 0.99 / 0.23 / 0.11 [0.97 / 0.23 / 0.11] |
| Late flip, projected (half-PPR 0.197) | 0.206 | 0.208 | 0.207 |
| Last-slot flip, projected (half-PPR 0.091) | 0.097 | 0.102 | 0.100 |
| Lead changes, projected (half-PPR 0.669) | 0.642 | 0.673 | 0.673 |
| Upset rate (half-PPR 0.395) | 0.440 | 0.443 | 0.436 |
| Swing plays per team-week | 3.45 | 2.84 | 2.86 |
| Team-week mean / negative team-weeks | +7.4 / 30% | +15.5 / 19% | +16.4 / 18% |
| QB with 5 or fewer plays beats the median starter (2022-26) | 82-93% | 16-48% | 16-51% |
| Surfeit shadow wk 1-12: results differing from v0.4 | - | 4 of 60 | 4 of 60 |
| Surfeit shadow week 12 on 2026-12-03 | PROVISIONAL (5 players wait for drop charting) | DATA_COMPLETE | DATA_COMPLETE |

On win-probability terms the excitement is a tie with v0.4 and half-PPR,
a little ahead on lead changes and within noise. There are fewer swing
plays than v0.4, because a touchdown pass falls to -2. In exchange, fewer of the swings come from players who did nothing. The excitement judge
measured the base design (`grade_final_b`) with the fewest do-nothing heroes
of any finalist (cameo_top 0.040 against v0.4's 0.076). That measure was not
repeated on the two filed files. The two candidates differ only in carry
+1.25 / -1 per 4 against +1.5 / -3 per 10, and fumble lost +4 against +3.
Clear v0.5 is better on the low-usage QB check and reads "every turnover
+4"; the alt keeps every framework check clean on the stand-in weeks.

**Known limits, unchanged by any coefficient.**
- High-volume TEs still average below cameo TEs (-1.6 against 0.0 in
  2025).
- TE-eligible rushers top the TE pool: Taysom Hill is 2025's best TE under
  both candidates. That is a position-eligibility question for the league
  config.
- For the 12 finalists measured, prior-week form predicted an RB, WR or
  TE's week far less than in half-PPR (start/sit edge 0.2-0.8 points
  against 3-5).

### What would count as evidence

Both files were committed before 2026 week 13's first kickoff.
`config/worstball/evaluation/v05_candidates_2026-12-03.json` records their
fingerprints; it is a record, not an amendment of framework r2. Using r2's
checks and code unchanged, they can be judged on 2026 weeks 13-18 (C1,
C4-C6) and on 2027. The two Surfeit shadow competitions
(`shadow_surfeit_2026_v0.5_clear` and `_clear_alt`, weeks 13-17) are named
only in that record, not in r2. The excitement, clarity and gradeability
measures above are not part of the framework and gate nothing.

**Two acceptance tests amended for box-score rulesets** (`tests/worstball/test_wb_acceptance.py`).
v0.5 nets the target credit into the catch, so a catch is +0.5 (filed as
volume credit, not a competence penalty). The sign test now checks the
game's actual sign for such rulesets: a catch pays less than a target not
caught. The controlled-comparison test exempts only "two drops score
higher", and only for rulesets with no charted rule, where no drop is
scored by design. Every other comparison must still hold.

## Tranche 5 (2026-12-03/04): red team of Clear v0.5, graded kicking, drops

The Commissioner asked for a deeper red team of the scoring, graded field
goal ranges, a small penalty for a made extra point, and drops scored
differently from other uncaught targets "if that could be accurately
adjudicated with AI using open-source data".

**Timing.** This work finished after 2026 week 13's first kickoff
(2026-12-04 01:15 UTC). The three v0.6 candidates below can be judged on
weeks 14-18 and 2027 only (`config/worstball/evaluation/v06_candidates_2026-12-04.json`).
Both v0.5 files were recorded before week 13 and keep it.

### Red team

Ten adversarial lenses (exploits, draft strategy, kicker and DST, edge
cases, stat corrections, manager comprehension, integrity incentives,
playoffs, excitement, positional balance). Every finding needed real
player-weeks or measured rates, and every medium-or-higher finding went to
an independent refuter who re-measured it. A synthesis merged about 30
survivors into 16 ranked items. Five matter most:

1. **Volume barely pays at RB/WR/TE under v0.5.** Once touchdowns count,
   an average target or carry is worth about 0. A 1-2-target WR beats the
   week's top-30 WR median 51% of the time, season usage correlates
   negatively with Worst Ball points (WR Spearman -0.21), and season-to-
   season player value is weak (r 0.22-0.30 against half-PPR's 0.68-0.70).
   This is the design working as written: a ruleset that breaks even at the
   median efficiency (target T1) charges the typical high-volume receiver,
   who is more efficient than the median. The volume candidate below is
   the Commissioner's lever.
2. **The policy-G empty-slot charge (about -30 a week for RB/WR/TE/FLEX,
   set by one star's big game) outweighs scoring skill,** so availability
   decides drafts. Proposed league setting, not a coefficient: worst minus
   2, never below -20 (about the 1st percentile of starts). Not changed
   here.
3. **A real line can be INVALID and block settlement forever:** 5 of
   84,818 lines in 2022-26 (replay-reversed plays typed no_play, a fake
   punt) fail the pbp/box-score touch gate, and no Commissioner finalize
   path exists. Engine follow-up, not changed here.
4. **Cancelled or no-contest games** (2022 BUF-CIN, week 17) have no rule:
   every player in it is charged a vacancy. Commissioner rule text plus a
   cancelled-games list; follow-up.
5. **Kicking:** v0.5's two-step miss scale made a 50+ attempt positive
   expected value (+0.09 at 50-59, +1.10 at 60+), counted 50+ misses as
   swing plays, and gave a made extra point a free 0; 11.9% of kicker weeks
   scored exactly 0.

Smaller items (wording fixed on the v0.6 card): an interception also counts
as an incompletion and a target not caught; a spike counts as an
incompletion; fumble lost includes returns; a recovered-fumble touchdown is
not scored. Open for the Commissioner: DST streaming by opponent implied
total (correlation +0.36 against +0.10 for the DST's own form), a
kickoff-only kicker charged a vacancy instead of 0, Taysom Hill topping the
TE pool (QB-only ruling), opponent special-teams TDs counted in points
allowed, and a "subject to stat correction" flag for matchups decided by 4
points or less (11% of games, against half-PPR's 9%).

### Drops: the feasibility study

Verdict: **drops cannot be adjudicated accurately from open data.**

- Play-by-play text names a drop on 4 of 79,319 targets; no text rule (or
  AI reading the text, which sees the same words) beats the 74.7% base rate
  at telling a drop, an uncatchable ball and a defended ball apart. A
  hand-read sample of 40 plays found none the text could decide.
- FTN's charting is the only open per-play source. Against PFR's
  independent drop count: kappa 0.62; 72% of FTN drops are in PFR's count,
  60% of PFR's in FTN's.
- Drop rate is noise, not a receiver trait (reliability 0.19).
- FTN's "catchable" share of uncaught targets drifted from 34% (2022) to
  21-24%, so a three-way split (drop / uncatchable / catchable not caught)
  is not scored by any candidate; the split is stored as information.
- FTN lands 1.7-2.5 days after a week's last game; 3 games of 2024 week 7
  never passed the charting test.

So the drops candidate scores "FTN's charting is the ruling": a dropped
pass pays +2 more on top of the +2 for a target not caught, a score waits
about two days for FTN, and an uncharted game settles with no drop bonus.

### What changed in the data layer

New stats (validated on every 2022-26 line, `tests/worstball/test_wb_tranche5_stats.py`):
made field goals by distance (CORE; sum to `fg_made`) and the charted
split of uncaught targets (information only). Fixture lines fill unlisted
new stats consistently (`stats.make_line`), so the framework's pinned
acceptance fixtures keep working. No pinned file changed. The lab extracts
quantities with `config/worstball/lab/extraction_base.json` (v0.4's rules
plus one per new stat) and reproduced every Clear v0.5 number exactly.

### Clear v0.6 candidates

All three are Clear v0.5 plus graded kicking: misses +5/+4/+3/+2/+1 from
under 30 to 60+, makes -0.5/-1/-1.5/-2/-2, made extra point -0.5, missed
+4. Every field goal distance now has negative expected value for the
kicker (-0.41 to -0.91), and a kicker scores exactly 0 in 3% of weeks.

| | Clear v0.5 | Clear v0.6 | v0.6 + drops | v0.6 volume |
|---|---|---|---|---|
| Change on top of v0.6 kicking | (none) | none | drop +2 more (FTN) | catch +0.75 |
| Rules | 28 | 33 | 34 | 33 |
| Final at the box score | yes | yes | no (about 2 days) | yes |
| Acceptance failures (CHARTED) | 1, drop check | 1, drop check | 0 | 1, drop check |
| T1 largest break-even miss | 9% | 9% | 12% | 19% |
| `--full` 2022-24 | all PASS | all PASS | all PASS | all PASS |
| `--full` 2026 wk 7-12 stand-in | C1 QB INCONCLUSIVE | C1 QB INCONCLUSIVE | all PASS | C1 QB INCONCLUSIVE |
| Sims 2025 (full): C2 / QB / K+DST | 0.92 / 0.26 / 0.12 | 0.93 / 0.27 / 0.13 | 0.93 / 0.25 / 0.12 | 0.90 / 0.26 / 0.12 |
| Kicker weeks scoring exactly 0 | 11% | 3% | 3% | 3% |
| 2025: WR with 8+ usage vs 2 or fewer | +0.10 vs -0.17 | same | +0.85 vs -0.09 | +1.64 vs +0.04 |
| 2025: TE with 8+ usage vs 2 or fewer | -1.63 vs -0.06 | same | -0.89 vs +0.09 | +0.11 vs +0.19 |
| C5 cameo share 2025, WR / TE | 0.46 / 0.49 | same | 0.43 / 0.47 | 0.34 / 0.39 |
| Late flip, projected (3 seeds) | 0.208 | 0.209 | 0.210 | 0.215 |
| Lead changes, projected | 0.673 | 0.675 | 0.673 | 0.677 |
| Upset rate | 0.443 | 0.428 | 0.435 | 0.438 |
| Team-week mean / negative team-weeks | +15.5 / 19% | +13.9 / 21% | +16.8 / 18% | +18.5 / 16% |

Read it this way:

- **Clear v0.6** is v0.5 with the Commissioner's kicking and nothing else:
  same identity (inefficiency is what pays), still final at the box score.
- **+ drops** answers the drops request in its only defensible form and,
  in-sample, is the only candidate that passes every framework check on the
  stand-in weeks and every acceptance comparison. It gives back box-score
  finality and rests on a judgment call two charting services agree on at
  kappa 0.62.
- **volume** answers red-team item 1: a busy receiver beats a cameo, at the
  price of breaking even 16-19% above the median efficiency.

Excitement does not separate them: every projected measure is within the
three-seed noise of the others and of v0.5.

**Selection history.** 17 more rulesets (`config/worstball/candidates/v06/`)
were scored on 2022-26 data, after the red team had seen it. None of this
is independent evidence.
