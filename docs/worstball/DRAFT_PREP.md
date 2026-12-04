# Worst Ball draft prep: the tiered pre-draft board

Private drafting aid for the Commissioner (ROADMAP step 11). It ranks every
player and DST by expected Worst Ball VALUE under any candidate ruleset and
the official league format, then tiers them. It is never a league fact and
never published (ROADMAP #31). The Commissioner is also a participant: the
tool uses only public data, and whether to share it with the league is his
call.

Code: `leaguepage/worstball/draftprep/` (model, sources, projections,
history, blend, value, tiers, board, backtest, pipeline) and
`scripts/draft_prep_worstball.py`, whose docstring is the step-by-step
runbook. Tests: `tests/worstball/test_wb_draftprep_*.py` (offline).

## How a player is valued

Worst Ball scoring is linear, so expected points per game is the ruleset
applied to an expected per-game stat line.

1. **Projection.** Rotowire's projections as Sleeper serves them
   (unofficial, read-only endpoint `/projections/nfl/<season>[/<week>]`),
   snapshotted once per fetch with a sha256 and never refetched by the board.
   Season rows are totals; Sleeper's `gp` counts weeks (18 for a full-time
   starter), so totals are spread over min(gp, 17) games.
2. **History.** nflverse lines from every season before the target season:
   per-player rates (completion, yards per attempt, INT, sack, TD, catch,
   yards per target, fumbles lost per touch, kicker distance mix and miss
   rates, DST allowed) shrunk hard toward the position mean by empirical
   Bayes, because inefficiency barely persists year to year; availability
   (share of team games played); expected QB kneel-downs, which Sleeper counts
   as carries and the engine does not.
3. **Blend.** Volume from the projection, rates as a weighted mix of the
   projection's implied rate and the shrunk history rate; anything the
   projection lacks (sacks, drops, kicker distance split) from history.
   Weights per stat group are in `config/worstball/draftprep/weights.json`,
   fitted by the backtest.
4. **Value.** Expected ppg, expected games, replacement level from the
   league's starters plus FLEX (same definition as the retrospective VALUE in
   `valuation.py`, so the two are comparable), VALUE per scheduled week, and
   a per-position uncertainty from held-out backtest residuals.
5. **Tiers.** Optimal one-dimensional k-means (ckmeans) with the number of
   tiers chosen by BIC, never splitting two groups less than 0.5 combined SD
   apart (`tiers.MIN_SEPARATION`, set from the backtest's tier-monotonicity
   check).
6. **Board.** One self-contained HTML page (overall and per-position tabs)
   plus a CSV, with flags and a provenance footer (snapshot sha, weights
   version, ruleset fingerprint).

## Backtest (2023-2026, Clear v0.6)

Each season's preseason board is rebuilt from that season's **week-1**
projections (season rows for past years were revised through the season, so
they would leak) and history strictly before it, then compared with the
season's realised VALUE. Every past week-1 set was saved after its games
(2025's a month later, admitted only with `--allow-late 2025`); a regrade on
weeks 2+ only gives the same numbers, so that does not drive the result.
The graded pool is the week-1 set plus every prior-season regular it left
out, so a player missing from week 1 (injured, cut) still counts.

Held-out (leave-one-season-out) rank correlation with realised VALUE, mean
over positions:

| Method | Mean | QB | RB | WR | TE | K | DEF |
|---|---|---|---|---|---|---|---|
| Board (blend) | **+0.21** | +0.42 | +0.13 | +0.23 | +0.11 | +0.12 | +0.26 |
| Projection only | +0.19 | | | | | | |
| History only | +0.19 | | | | | | |
| Last season's VALUE | +0.17 | | | | | | |
| ADP (PPR draft order) | -0.11 | | | | | | |
| Half-PPR projected points | -0.13 | | | | | | |

By season the board scored 0.23 / 0.14 / 0.22 / 0.26. The fitted weights take
volume mostly from the projection (0.75), efficiency mostly from history
(0.25), and mistakes from the projection (1.0); DST volume from history (0.0).

What this means for a draft:

- The board beats every simple alternative, and the market orders are
  backwards, as Worst Ball intends: a good real-world player is a bad Worst
  Ball pick. The edge over projection-only or history-only is small (about
  +0.02) and not established in every season.
- **QB is where the board knows the most** (+0.42). RB, WR and TE values are
  close to a lottery within the draftable group, which matches the red team.
- **Tiers.** At RB, WR and TE the model's honest uncertainty makes each
  position's draftable group one statistical tier. QB, K, DEF and the overall
  board split into 2-3. A single tier means "no evidence one of these is
  better", not "they are equal"; use rank and the flags inside it.
- Calibration: about two thirds of players land within one SD of their
  predicted ppg. QB is still predicted 0.6-0.9 ppg too high on average.

## Before the 2027 draft

1. In August, run `fetch --season 2027` every few days; the board refuses
   to build while Sleeper serves placeholders (today: 0 of 310 players carry
   projected stats).
2. In draft week, also run `fetch --season 2027 --week 1` **before** the
   first kickoff, the first week-1 set that can be graded without doubt.
3. Build the board under the adopted ruleset; read the flags column
   (unresolved identities, gp capped, players valued from history alone,
   rookies with no history) and the source mix.
4. Judgment calls the backtest could not make: the weights were learned on
   week-1 rows, and `dst_volume = 0.0` reflects a single-opponent weekly DST
   row; for season rows consider 0.5. Refit (`backtest --fit`, about 20
   minutes) after any change to blend, value or history.

## Decisions recorded here

- **Fit objective: rank correlation over the common pool,** not over each
  method's own top players. The union of "board's top or realised top" is
  selected on the outcome and scores every method negative (Berkson's
  bias); it is still reported, as comparison only.
- **Week-1 projections are the preseason proxy for past seasons.** Season
  rows for past years are revised through the season and are never used to
  grade.
- **No three-way split of uncaught targets and no drop modelling beyond
  history,** for the reasons in CALIBRATION.md "Tranche 5".
