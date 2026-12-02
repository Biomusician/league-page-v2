# Worst Ball — specification

Worst Ball is a separate fantasy football game mode. It rewards heavily used
NFL starters who play badly — inefficient volume, turnovers, sacks, drops,
missed kicks, defenses that give up points — and penalizes competent
production, especially touchdowns. Inactivity is never an advantage.

It lives in this repository but shares nothing mutable with Disco Chat or The
Surfeit: separate packages, a separate gitignored database, its own configs,
scripts, tests and docs. Jonathan's brief (2026-12-01, 40 sections) is the
approved plan; this file records what was built against it.

## Boundaries

| Owned by | What |
|---|---|
| Sleeper (read-only, through League Page's synced DB) | managers, drafts, rosters, transactions, waivers, trades, regular-season pairings |
| Worst Ball | player scores, automatic optimal lineups, team scores, H2H results, PF/PA, standings, seeding, playoffs |

Worst Ball never uses Sleeper's points: `league_source.py` opens
`data/league.sqlite3` with `mode=ro` and returns no points field (tested).
Sleeper operations that still follow Sleeper's own standings — its playoff
bracket and playoff pairings, its median win, possibly its FAAB tiebreak
(`waiver_position`, unverified), next season's draft order — must be handled
by configuration (FAAB waivers, Worst Ball's own bracket, commissioner-set
draft order). See GAME_DESIGN.md.

## Layout

```
leaguepage/nfl_stats/   sources, fetch, derive, identity, normalize       (nflverse, Worst Ball only)
leaguepage/worstball/   stats (contract), rules, scoring, eligibility, vacancy, lineup,
                        weekly, competition, db, standings, league_source, pipeline,
                        reports, awards, mirror, calibration, backtest
config/worstball/       balanced_v0.2.json, candidates/, half_ppr_reference.json,
                        shadow_surfeit_2026.json, league_example.json,
                        stat_feasibility.json, identity_overrides.json (when needed)
scripts/                sync_worstball, score_worstball, report_worstball,
                        worstball_week (single weekly entrypoint), backtest_worstball,
                        calibrate_worstball, scoring_lab_worstball
tests/worstball/        offline, socket-blocked; file names test_wb_*.py
data/worstball/         worstball.sqlite3, cache/, reports/, backtests/, last_run.json  (gitignored)
```

## Data flow

nflverse release files → `fetch` (changed assets only, verified) → `derive`
(kneels, return TDs, scoring plays, targets, charting) → `normalize` (one
stat line per player-game / DST-game, every value with a status) →
`scoring.score_line` (contributions) → `eligibility` (participation) →
`lineup.optimal_lineup` → `weekly.compute_week` (vacancies, totals,
results) → `competition.record_week` (insert-only runs, corrections) →
`reports` (rendered only from stored rows).

## Competition semantics

- **Lock.** Rosters freeze at the week's first scheduled kickoff (nflverse
  schedule, US Eastern, stored in UTC). Locks are immutable; a different
  roster needs an audited correction reason and becomes a new version.
  Past weeks are RECONSTRUCTED from Sleeper's own weekly roster record with
  post-lock transactions reversed; a record fetched before the week was
  played is refused.
- **Eligibility.** Only PLAYED (snaps plus a scoring opportunity) may start.
- **Lineups.** Exact, under a configured objective: `filled_first` (fill
  slots, then maximize points; the Surfeit shadow league) or `points_first`
  (maximize points including vacancy costs, then fill slots; required for an
  official league because it is monotone: a healthy player can never cost a
  team points). Ties go to a fixed id order.
- **Vacancies.** A slot nobody eligible can fill takes the configured
  vacancy rule (experimental default C: the worst score of anyone who played
  at that slot's positions that week, minus 2.00).
- **States.** SCHEDULED, IN_PROGRESS, INCOMPLETE, PROVISIONAL, FINAL,
  CORRECTED. FINAL needs every game final, source rows for every game, no
  unresolved identity or UNKNOWN/PENDING participation, no INVALID line,
  complete charting for rostered targets, a valid lock, the settlement
  window (72 h after the last kickoff) elapsed, and stat files dated after
  the week.
- **Corrections.** A rerun writes a new run only when the content
  fingerprint changes. A changed FINAL week is stored as CORRECTED with an
  itemized diff (players, stat changes, lineups, totals, result flips); the
  original run is kept. A FINAL week cannot be downgraded by worse coverage.
- **Settlement (tranche 2).** Three separate facts: DATA COMPLETE (every
  source present; run status DATA_COMPLETE while the window is open),
  SETTLED (72 h after the week's last game actually ended, by its last
  play-by-play timestamp; run status FINAL) and OFFICIAL RESULT LOCKED
  (`settlement.settle_week`, insert-only). After the lock a correction still
  stores a statistically accurate CORRECTED run and a notice of whether it
  would have flipped a result, but the official result moves only by
  `commissioner_ruling` (reason and decider required, audited, refused once
  playoff seeding rests on that week).
- **Standings.** Official locked runs where they exist, current runs
  (labelled provisional) elsewhere: W/L/T, PF/PA, all-play, streak,
  optional median game. Playoff seeding is frozen once every regular week
  is locked and never re-seeded; each round is decided from official
  results, stored once, and never regenerated by a later correction (ties to
  the higher seed).
- **Roster locks.** Shadow leagues reconstruct the lock from Sleeper's weekly
  record. An official league (`lock_policy: "snapshot"`) observes it:
  pre-lock and post-lock captures and a six-part proof (`snapshots.py`);
  without a certified lock the week is INCOMPLETE until an audited
  Commissioner reconstruction. Positions are frozen at the lock.
- **Reports.** Three products from one view model (`products.py`): A, a
  one-message league scoreboard; B, one compact scorecard per team; C, the
  full audit. A test asserts every team's score string is identical in all
  three.

## Shadow competition

`config/worstball/shadow_surfeit_2026.json`: The Surfeit's real 2026 rosters
(10 teams; they roster K and DEF) scored under Balanced v0.2 / CHARTED with
the proposed 1QB/2RB/2WR/1TE/1FLEX/1K/1DST lineup. Weeks 1–11 FINAL, week 12
PROVISIONAL at 2026-12-01 (Monday night not yet charted; settlement window).
Weeks 13–14 are refused: League Page's copy of those Sleeper records was
fetched in preseason. Labelled SHADOW / RECONSTRUCTED everywhere; not an
official result of any league, and The Surfeit's own data is untouched.

Tranche-2 replays of the same rosters under v0.3 and the three v0.4
candidates are separate competitions (`shadow_surfeit_2026_v0.3.json`,
`..._v0.4_balanced.json`, `..._v0.4_volume.json`, `..._v0.4_disaster.json`);
the original shadow competition's rules were never changed in place.

## Public integration (future)

A `/worstball/` section would render the same view model the reports use
(`reports.week_view`): league home, scoreboard, team pages, player
leaderboard, rules, Hall of Shame. Nothing is built into the public site;
no raw provider payloads or Sleeper ids would be exposed.
