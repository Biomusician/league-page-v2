# Worst Ball — scoring

The ruleset is data (`config/worstball/balanced_v0.2.json`); the engine is
`leaguepage/worstball/scoring.py::score_line`, a pure function of a
normalized stat line, an immutable ruleset and a profile.

## Balanced v0.2 (status PROPOSED — the baseline, not approved league rules)

| Group | Statistic | Coefficient | Category |
|---|---|---|---|
| Passing | Incompletion (attempts − completions; INTs included) | +0.75 | inefficient volume |
| | Completion | −0.15 | competence penalty |
| | Passing yard | −0.02 | competence penalty |
| | Interception thrown | +4.00 | mistake bonus |
| | Sack suffered | +1.00 | mistake bonus |
| | Passing TD | −6.00 | touchdown penalty |
| Rushing | Non-kneel rushing attempt | +0.85 | inefficient volume |
| | Non-kneel rushing yard | −0.20 | competence penalty |
| | Rushing TD | −7.00 | touchdown penalty |
| Receiving | Target without reception | +1.25 | inefficient volume |
| | Reception | −0.25 | competence penalty |
| | Receiving yard | −0.07 | competence penalty |
| | Charted drop (additional) | +2.00 | mistake bonus (CHARTED tier) |
| | Receiving TD | −7.00 | touchdown penalty |
| Misc | Fumble | +2.00 | mistake bonus |
| | Fumble lost (additional) | +2.00 | mistake bonus |
| | Successful 2-pt conversion | −2.00 | touchdown penalty |
| | Individual return TD | −7.00 | touchdown penalty |
| Kicking | Missed FG 0–29 / 30–39 / 40–49 / 50–59 / 60+ | +6 / +5 / +4 / +3 / +1 | mistake bonus |
| | Missed XP | +5 | mistake bonus |
| | Blocked FG or XP (instead of the miss bonus; candidate) | +1 | mistake bonus |
| | Made FG / made XP | −3 / −1 | competence penalty |
| DST | Point allowed | +0.45 | inefficient volume |
| | Opponent net offensive yard | +0.02 | inefficient volume |
| | Per-game baseline | −7.00 | baseline/adjustment |
| | Sack / INT / opp. fumble recovery / safety / blocked kick | −0.75 / −2 / −2 / −3 / −3 | competence penalty |
| | Defensive TD / special-teams TD / defensive conversion return | −6 / −6 / −2 | touchdown penalty |

All player categories apply regardless of fantasy position (a WR's thrown
INT scores +4; a QB's rushing TD scores −7). A lost fumble is +4 in total,
never more: `fumbles_total` and `fumbles_lost_total` each count every fumble
once. A pass TD penalizes both passer and receiver; a pick-six charges the
QB +4 and the scoring DST −2 and −6.

## Contributions and categories

`score_line` returns the total and one `Contribution` per rule:
rule id, statistic, label, quantity, coefficient, points, category, source
evidence (field or derivation plus the line's fingerprint), and completeness
status. Categories: volume credit (`opportunity_credit`, tranche 2),
inefficient volume, mistake bonuses, competence penalties, touchdown
penalties, baseline and adjustments (the DST baseline and, at team level,
vacancy adjustments). Reports group them as Volume (credit + inefficient
volume), Mistakes, Competence tax, TD tax, DST baseline and Vacancy.

## Balanced v0.4 candidate (tranche 2, EXPERIMENTAL, recommended, not adopted)

`config/worstball/candidates/balanced_v0.4_candidate.json`. Each position
breaks even at the median efficiency of real workloads (about 4.1 yards per
carry, 7.5 yards per WR target, 7.0 per TE target, 7.0 yards per attempt),
with the opportunity paid explicitly.

| Group | Rule | v0.4 | v0.3 | v0.2 |
|---|---|---|---|---|
| Passing | Attempt (volume credit) | +0.08 | - | - |
| | Incompletion / completion | +0.65 / -0.11 | +0.65 / -0.11 | +0.75 / -0.15 |
| | Passing yard | -0.03 | -0.02 | -0.02 |
| | INT / sack | +3.00 / +0.75 | +3.00 / +0.75 | +4.00 / +1.00 |
| | Passing TD | -4.00 | -3.38 | -6.00 |
| Rushing | Carry (volume credit) / yard | +1.20 / -0.25 | +0.98 / -0.20 | +0.85 / -0.20 |
| | Rushing TD | -5.00 | -5.25 | -7.00 |
| Receiving | Target (volume credit) | +0.60 | - | - |
| | Target without catch / reception / yard | +1.25 / -0.25 / -0.10 | +1.44 / -0.25 / -0.07 | +1.25 / -0.25 / -0.07 |
| | Drop / receiving TD | +2.00 / -5.00 | +2.00 / -5.25 | +2.00 / -7.00 |
| Misc | Fumble / lost / 2-pt / return TD | +2 / +2 / -1.50 / -5.00 | +2 / +2 / -1.50 / -5.25 | +2 / +2 / -2 / -7 |
| Kicking | Missed FG 0-29 / 30-39 / 40-49 / 50-59 / 60+ | 4.50 / 3.75 / 3.00 / 2.25 / 0.75 | 3.60 / 3.00 / 2.40 / 1.80 / 0.60 | 6 / 5 / 4 / 3 / 1 |
| | Missed XP / blocked FG or XP | 3.75 / 0.75 | 3.00 / 0.60 | 5 / 1 |
| | Made FG / made XP | -1.20 / -0.60 | -1.80 / -0.60 | -3 / -1 |
| DST | Point / yard allowed | +0.27 / +0.01 | +0.27 / +0.01 | +0.45 / +0.02 |
| | Baseline (presentation only) | -4.20 | -4.20 | -7.00 |
| | Sack / INT / fumble rec | -0.45 / -1.20 / -1.20 | same | -0.75 / -2 / -2 |
| | Safety / blocked kick | -1.80 / -1.80 | same | -3 / -3 |
| | Def or ST TD / conversion return | -5.00 / -1.20 | -2.70 / -1.20 | -6 / -2 |

Volume v0.4 multiplies the opportunity and efficiency rules by about 1.25;
Disaster v0.4 multiplies mistakes by 1.5 and the opportunity and
efficiency rules by about 0.8. Coefficients are kept to cents, so the
multiples are rounded (Volume's passing yard is -0.04, not -0.0375;
Disaster's is -0.02, not -0.024), which moves QB and receiving break-evens
slightly. The break-even figures above are fitted on real workloads with
touchdowns and turnovers included; the opportunity layer alone breaks even
at about 7.9 yards per attempt for a 65% passer. Evidence and the
comparison are in CALIBRATION.md.

## Exact arithmetic and rounding

Quantities are integers; coefficients are decimal strings with at most
`precision` (2) places; floats are refused when a ruleset loads. Every
product and sum is therefore exact at two places, so **nothing is ever
rounded**: a contribution, a player total, a category subtotal and a team
total are the same exact `Decimal`s, and reports are checked to reconcile
to the cent before they are written. `scoring.fmt` raises rather than round.

## Profiles

A league uses one ruleset version and one profile for a whole season, fixed
when the competition is created (a different fingerprint is refused).

- **CORE** — official box-score and play-by-play statistics.
- **CHARTED** — CORE plus FTN charted drops. Recommended inaugural profile:
  2022–2025 fully charted, 2026 178/179 games at fetch time.
- **EXPERIMENTAL** — anything under evaluation; nothing is built in this tier
  yet (candidates in `config/worstball/stat_feasibility.json`).

Missing charting never becomes zero drops: the score is INCOMPLETE and the
week stays PROVISIONAL. A league never switches profile to finalize a week.

## Fixtures (brief section 10) — all reproduced exactly

Rushing 2/4 = 0.90; 20/40 = 9.00; +1 TD = 2.00; +2 TD = −5.00; 20/100 = −3.00.
Receiving 3 tgt 1 rec 7 yds = 1.76; 9/3/21 = 5.28; + 2 drops = 9.28; + 1 TD =
2.28; 8/5/60/1 TD = −8.70. Passing 38/17/190/1 TD/3 INT/5 sacks = 20.40; + a
lost fumble = 24.40. Kicking (miss 28, miss 42, missed XP, made FG, made XP)
= 11.00. DST 31 pts / 420 yds / 1 sack = 14.60; shutout / 150 yds / 5 sacks /
3 INT / 1 def TD = −19.75. `tests/worstball/test_wb_scoring.py`.

## Invariants (section 11) — tested

Proportional scaling of inefficient workloads; each TD applies exactly its
coefficient; an INT adds exactly +4; a fumble raises the score and a loss adds
only +2 more; shorter misses outrank longer ones; productive yards lower the
score; points allowed raise and defensive TDs lower DST scores; identical
inputs give identical results; no event, no points; a missing stat earns
nothing and blocks finality.

## Attribution edge cases (section 12)

| Case | Treatment | Evidence |
|---|---|---|
| QB kneel-downs | excluded with their yards (pbp `qb_kneel`) | nflverse includes them in `carries`; subtraction verified on every affected 2025–26 game |
| Spikes | counted as incompletions (official stat) | 1.0–1.6% of non-INT incompletions, ≤5 per QB-season; no adjustment proposed |
| Throwaways | ordinary incompletions | not separately charted reliably |
| Sack fumbles / rushing / receiving / return fumbles, muffed punts | all in `fumbles_total`; lost once in `fumbles_lost_total` | per-type fields miss 98–178 rows a season |
| Aborted plays | counted as nflverse does (carry to the ball carrier, fumble to the fumbler) | recon A |
| Laterals | lateral yards/TDs to the lateral receiver without a reception | validator allows it |
| Nullified / penalty-only plays | not counted (`no_play`) | recon A, C |
| Blocked kicks | separate from misses (+1 to the kicker), −3 to the blocking DST; blocked punts count as blocked kicks | att = made + missed + blocked on every row |
| Own-fumble recoveries | not a DST event | `fumble_recovery_opp` only |
| Pick-sixes, scoop-and-scores | def TD from pbp (stats_team `def_tds` misses fumble returns) | recon C |
| Safeties | −3 to the DST that scored it; conceded offensive safeties do not count as points allowed | DECISION pending (recommended) |
| Defensive 2-pt returns | −2 to the DST; not points allowed by the other DST | `def_2pt_made` verified |
| Multi-player conversions | 2-pt credited to passer and receiver | nflverse |
| Duplicate TD attribution | one rule per statistic; DST TDs only from classified pbp plays | ruleset validation forbids two rules on one stat |
| Overtime | included like any quarter | recon A |

## DST points allowed (section 13)

Counted: the opponent's offensive scoring (TDs, FGs, conversions) and its
special-teams scoring (return TDs, blocked-kick returns). Not counted:
touchdowns the opponent's defense scored against this team's own offense
(pick-sixes, fumble returns) and the try after them, defensive conversion
returns, and safeties conceded by this team's offense. The classification
must reproduce the opponent's final score exactly (it does for every 2025
and 2026 game); otherwise `points_allowed` is INVALID and the week cannot be
FINAL. Yards allowed are opposing net offensive yards: passing yards minus
sack yardage plus rushing yards (kneels included, as box scores do); return
yards are not included.
