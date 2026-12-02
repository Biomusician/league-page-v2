# Worst Ball — data sources

Authorized for Worst Ball only (DECISIONS 2026-12-01). The conventional Disco
and Surfeit analytics do not read any of this.

Machine-readable inventory: `config/worstball/stat_feasibility.json` (one row
per scoring statistic: source field or derivation, unit, class, requirement,
missing-value semantics, notes).

## Sources

All from GitHub release assets of `nflverse/nflverse-data`, cached under
`data/worstball/cache/nflverse/<tag>/` (gitignored), recorded in
`manifest.json` with the asset's `updated_at`, size and sha256.

| Key | Asset | Used for | Licence |
|---|---|---|---|
| stats_player | `stats_player_week_{season}.csv.gz` | every player stat except drops, kneels, return TDs | CC-BY 4.0 |
| stats_team | `stats_team_week_{season}.csv.gz` | DST yards allowed, sacks, INT, recoveries, safeties, blocks, def 2-pt | CC-BY 4.0 |
| pbp | `play_by_play_{season}.csv.gz` | kneel-downs, return TDs, scoring-play classification (points allowed, def/ST TDs), targets for drop attribution, kicker involvement | CC-BY 4.0 |
| ftn_charting | `ftn_charting_{season}.csv` | drops (CHARTED profile) | **CC-BY-SA 4.0**, attribute "FTN Data via nflverse" |
| snap_counts | `snap_counts_{season}.csv.gz` | participation (PFR snap counts) | CC-BY 4.0 (PFR origin) |
| weekly_rosters | `roster_weekly_{season}.csv` | Sleeper↔GSIS crosswalk, gameday INA status | CC-BY 4.0 |
| players | `players.csv.gz` | PFR id → GSIS for snap counts | CC-BY 4.0 |
| schedules | `games.csv.gz` | completed games, final scores, kickoff times (roster lock) | CC-BY 4.0 |

Not used: PFR advanced stats (drops, bad throws). PFR data is scraped with no
data licence, disagrees with FTN on 53–59% of player-games with a drop, has no
play id, and arrives later in the week.

`scripts/sync_worstball.py` makes one GitHub API call per release tag (9 a
run; the unauthenticated limit is 60/hour) and downloads only changed assets,
to `.part` then `os.replace`, checking size and the published sha256 digest.

## What was verified (2026-12-01, recon A–D)

- **stats_player is exact.** Every scoring stat was rebuilt from play-by-play
  for every 2025 and 2026 player-game and matched, apart from a handful of
  plays with three or more laterals/fumblers where pbp itself cannot record
  the play.
- **Kneel-downs are inside `carries` and `rushing_yards`.** Worst Ball
  subtracts the rusher's `qb_kneel==1 & rush_attempt==1` plays and their
  yards (matched on all 255 / 152 affected player-games). ~410–430 kneels a
  season at about −1.1 yards each.
- **Fumbles:** `fumbles_total` and `fumbles_lost_total` count every fumble
  once, including botched snaps and return fumbles. The per-type fields miss
  98–178 rows a season and are not used.
- **Spikes** count as attempts and incompletions (1.0–1.6% of non-INT
  incompletions, at most 5 per QB-season). Kept in the official baseline as
  the brief asks; impact is small enough that no adjustment is proposed.
- **2-pt conversions** credit passer and receiver; failed tries are not
  recorded anywhere.
- **Laterals:** nflverse credits a lateral receiver's yards and TD without a
  reception. Five 2026 lines do this; the validator accepts it.
- **Kicking:** `fg_missed`, every `fg_missed_<bucket>` and `pat_missed`
  exclude blocked kicks; blocks are only in `fg_blocked` / `pat_blocked`.
  `att == made + missed + blocked` on every kicker row. Buckets use
  `kick_distance`, which matched the play text on all 1,892 FGs. Kicks
  wiped out by penalty (`no_play`) are not counted.
- **DST points allowed** is derived from classified scoring plays. The
  classification reproduces every final score (285/285 in 2025, 179/179 in
  2026); if it ever fails for a game, that DST's `points_allowed` is INVALID
  and the week cannot finalize.
- **DST yards allowed** = opponent `passing_yards − |sack_yards_lost| +
  rushing_yards` (kneels included, as box scores do). Matches pbp on 569/570
  and 357/358 team-games. Not cross-checked against an official box score
  (no supported download).
- **Defensive TDs** come from pbp: `stats_team.def_tds` counts INT returns
  only and missed 18 fumble-return TDs in 2025.
- **Coverage:** 2026 REG weeks 1–12 present (179 completed games, both teams
  in every game, pbp for every game). 2025: all 285 games.
- **Missing rows:** a player with no stat in a game has no stats_player row.
  That is a zero line only when snap counts show he played; 636 2026
  player-games had snaps and no row.
- **Blank values** occur only in EPA/CPOE/PACR/RACR and percentage/long
  columns, none of which Worst Ball scores. A blank scoring field would be
  NULL, never zero.

## Drops (CHARTED profile)

FTN joins pbp on `(nflverse_game_id, nflverse_play_id) = (game_id, play_id)`
for 100% of rows, 2022–2026. A drop counts only on the receiver's own
uncompleted real target (2-pt tries and nullified plays excluded; a drop
flagged on an intercepted tipped ball does count — a Commissioner decision).

`is_drop` is FALSE by default on every row, so a FALSE is not proof of no
drop. `2024_07_BAL_TB` has 181 FTN rows, zero catchable balls on 48
completions, and zero drops: uncharted in practice. A game is charted only
when it passes all four tests: FTN rows exist; every pbp target has an FTN
row; at least 80% of completions are flagged catchable; at least 50% of FTN
rows carry a defenders-in-box count. Otherwise every targeted player's drops
are NOT_YET_AVAILABLE (no rows) or COVERAGE_INCOMPLETE (rows fail the test),
the score is INCOMPLETE and the week cannot be FINAL. Drops are never
zero-filled.

2022–2025: every completed game charted. 2026: 178/179 (`2026_12_CAR_TB`,
Monday night, absent at fetch). First pulls land 1–3 days after a week; FTN
re-pulls earlier weeks, so charted values can change after release — handled
as stat corrections.

## Identity

Sleeper → GSIS by three independent methods: the nflverse weekly roster's
`sleeper_id`, Sleeper's own `gsis_id` (stripped; 20 values carry stray
spaces), and an exact third-party id (`rotowire_id`, `sportradar_id`) on an
nflverse roster row. A mapping is used only when every method that says
anything names the same GSIS id and no other Sleeper id claims it; anything
else is a CONFLICT that blocks scoring until `config/worstball/identity_overrides.json`
settles it with a written reason. Both sources have real errors (recon D:
one TE's gsis on two Sleeper ids in roster files; two players' gsis swapped
in the Sleeper dict). No name join anywhere.

2026 result: all 330 rostered or matchup Sleeper players in both leagues
resolve, with zero conflicts; the two rookie kickers missing from roster
files resolve through `rotowire_id`. DSTs map by team abbreviation, with
Sleeper `LAR` = nflverse `LA` the only difference.

PFR id → GSIS for snap counts goes through `players.csv` (5,060 of 5,074
fantasy-position rows; 14 unmappable). PFR ids that map to two GSIS ids are
dropped as evidence rather than guessed.

## Participation evidence

See `leaguepage/worstball/eligibility.py`. Snap counts first, then the stat
line, then pbp kicker involvement; gameday INA from the weekly roster file.
Recon D: INA matched zero participation on all 2,242 2026 rows. Teams on bye
have no roster rows. Week 12 snap counts, Monday night included, were present
the next morning (one observation).

## Remaining data limitations

- No official box-score cross-check for yards allowed.
- FTN's revision size after first release is unmeasured (one snapshot).
- The nflverse weekly roster status is a weekly snapshot; when INA is
  captured relative to kickoff is not documented.
- Sleeper fantasy positions come from today's player record, not a
  historical one (position changes are rare; reconstructed weeks say so).
