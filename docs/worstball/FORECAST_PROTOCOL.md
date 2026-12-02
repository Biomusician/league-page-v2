# Worst Ball — prospective forecast protocol (pre-registered)

Written and committed on 2026-12-02, before 2026 week 13's first kickoff
(2026-12-04 01:15 UTC) and before any week-13 outcome exists. It fixes how the
week-13 to week-18 forecast batches will be judged, so a result cannot be
re-framed afterwards. Forecasts are private, experimental research; they are
not league facts, and the old ROADMAP item rejecting predictions (#31) is a
Commissioner decision this tranche's brief overrides only for research.

## What exists

| Batch | Method | Ruleset | Recorded (UTC) | Players |
|---|---|---|---|---|
| 1 | wb-baseline-1 | Balanced v0.4 | 2026-12-02 06:22 | 543 |
| 2 | wb-baseline-1 | Volume v0.4 | 2026-12-02 06:22 | 543 |
| 3 | wb-baseline-1 | v0.2 | 2026-12-02 06:22 | 543 |
| 4 | wb-forecast-0.1 | Balanced v0.4 | 2026-12-02 06:57 | 419; batch sha256 944d3704d5814591de3b9f3896dfb94b9710b7e1a8d3dd080745cabf68c0919a |
| 5 | wb-forecast-0.1 | Volume v0.4 | 2026-12-02 06:57 | 419; batch sha256 159b9344d8ae1154069d50d2be70a374cc6ffedcd6d93f9b60cc2d8a1d75f865 |
| 6 | wb-forecast-0.1 | v0.2 | 2026-12-02 06:57 | 419; batch sha256 6c9bab8b1aef7e358433bf419068daf0c1987018203ad9a3ed91e2c8e574f1e2 |

Batches 4-6 were made from a clean tree at a96cc62 (recorded in their meta
rows). wb-forecast-0.1 covers fewer players by design (usage-pool players in
their last 3 games plus every K and DST); evaluation compares the methods on
the players both cover.

Batches 1-3 were recorded before the store kept a meta row (code version,
ruleset body, input fingerprint): their inputs are the week-1-12 records of
the cache revision listed in `revisions_json`, and their method is the
committed code at 7fd8bcd. Later batches carry the meta row.

**Primary method: wb-baseline-1.** wb-forecast-0.1 batches, if recorded, are
secondary and compared against it. One batch per (week, method, ruleset); the
database refuses a second one and any edit.

## Rules

- A batch is made before the week's first kickoff or not at all. Players on
  bye are not forecast. The set of players judged is fixed when the batch is
  made: a player with no eligible appearance counts as unavailable, never
  dropped.
- Outcomes are recorded once, after the week is FINAL, under the batch's own
  ruleset (by fingerprint), from the stats as of that moment, and never
  re-scored after later corrections.
- Retrospective runs of a method on past weeks are back-tests and are never
  called forecasts.

## How it will be judged (decided now)

1. **Availability**: Brier score, against the position base rate.
2. **Points given an appearance**: squared error and MAE, 80% interval
   coverage and interval score, Spearman rank correlation by position.
3. **Skill score** against "position mean x availability" computed from the
   same inputs.
4. **Per scheduled week** (absent = 0): MAE, secondary.
5. Week-clustered intervals; no claim about relative skill before 4 weeks of
   outcomes; no claim of calibration from one week.

## Stated in advance

Back-tests (2025 weeks 5-17, 2026 weeks 5-12; never forecasts) say:
availability is predictable (Brier about 0.15 against a base rate of about
0.23), while points given an appearance are close to unpredictable (weekly
Spearman about 0 to 0.1 at RB/WR/TE, 0.14-0.27 at QB; conditional MAE barely
better than a constant). **The points component is expected to show no
meaningful skill.** A null result there confirms the back-tests; it is not a
failure to explain away. Season-level ranking (where back-tests show real
signal) is judged in 2027.

## Never claimable

A batch made at or after kickoff; back-test numbers presented as forecasts; a
batch chosen from several; scores under a different ruleset body; "calibrated"
from one week. `created_at` is the local clock's word: a commit of a batch's
`batch_sha256` pushed before kickoff would be the only third-party timestamp,
and pushing is the Commissioner's call.

## Addendum, 2026-12-02 (still before week 13's first kickoff)

A critic found that the store and the scoring code did not yet match this
protocol. Fixed before any outcome exists; nothing about the forecasts
changed.

**Pinned digests (version 2: every column of every forecast row and of the
batch row).** Computed from the database on 2026-12-02 before kickoff;
`forecast.verify_batch` and `scripts/forecast_worstball.py --evaluate`
recompute them. Batches 1-3 had no digest at all before this.

| Batch | v2 digest |
|---|---|
| 1 | 0bedea97d0527bdb2f0f26fe5d355b8b661541267c90627a77f8bd96eabc20e3 |
| 2 | 22c01daeacf7b72cf8ab942c8e66d469ed41b21a5d865046c92d575a6fe0d2ba |
| 3 | dc0cf65533fc91cfc15ca6c5908db9f071a1c059142ccd0603bebd58967333a0 |
| 4 | 8f19c21211cab71565e3a53eb4661818d9a00a08c239213ed8de4bc75321ba12 |
| 5 | 1eebe16782a98d73d80356c9d50422c3f76f08a14a0acb726c60e36bf6987fb4 |
| 6 | 3b086e0c7ab5b76a380a56db77bc370abaf2bf7bed68ae574669a82cbae2c4cd |

Batches 4-6 also keep their original (version 1) digests above, which still
verify.

**Store.** `INSERT OR REPLACE` could rewrite a row without firing the
no-delete triggers (SQLite fires delete triggers on REPLACE only with
`recursive_triggers`, now on for every connection). One batch per (week,
method, ruleset key) as well as per fingerprint, so a notes-only edit of a
ruleset file cannot open a second batch. The method must be one of the two
named here. The three rulesets' exact bodies are stored (`ruleset_bodies`);
a batch is scored from its stored body, never from a file that may have
been edited since.

**When outcomes are recorded.** Only when the week would be FINAL: every
game final with stat and play-by-play rows, the stat file newer than the
last game's end, 72 hours after that end, every forecast player who has a
stat row scorable, and no forecast player's line missing charting.
Otherwise nothing is written (an outcome is written once and never revised,
so recording early would have marked every player unavailable for good).

**Exact measures** (`forecast.evaluate`):

- Availability: Brier score; base rate = the evaluated week's own rate per
  position (climatology); skill = 1 - Brier / base-rate Brier.
- Given an appearance: squared error, MAE, 80% coverage, interval score
  (alpha 0.2: width + 10 x the distance outside), Spearman by position (at
  least 5 players).
- Reference ("position mean x availability", from the same inputs): per
  position, the mean Worst Ball points per eligible appearance over the same
  season's earlier weeks, and the share of team games with an eligible
  appearance among players who appeared. Skill = 1 - MSE / reference MSE;
  the per-week MAE is compared with the reference's.
- The two methods are compared on the players both batches cover.
- Across weeks: a week-block bootstrap 80% interval of the per-week skill;
  "no claim" before 4 weeks.

**Known limitation of the primary method, kept as registered.**
wb-baseline-1 reads no roster status: on week 13, ten players cut or on
reserve by week 12 (Rodgers 0.68, Dobbins 0.68, Nacua 0.53) are forecast to
appear, and four carry a stale team. It is judged as registered; a player
who does not appear counts as unavailable, which is the method's own error.
Changing it now would be choosing a method after seeing its forecasts. The
features report now shows only the primary method's batch, never "the newest".
