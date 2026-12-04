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

Coverage under that test (corrected in tranche 5): 2022, 2023 and 2025
every completed game; 2024 282/285 (`2024_07_BAL_TB`, `2024_07_LAC_ARI`,
`2024_07_SEA_ATL` still fail in the file re-pulled 2025-09-01, ten months
later, so some games may never become gradeable); 2026 178/179
(`2026_12_CAR_TB`, Monday night, absent at fetch). Weekly pulls in 2026
weeks 6-12 and 2024 weeks 10-20 landed 1.7-2.5 days after the week's last
kickoff. FTN re-pulls earlier weeks (2026 week 1 about 7 weeks later; all
of 2025 in September 2026), and `date_pulled` is overwritten, so first-pull
lags before that are not measurable and charted values can change after
release, handled as stat corrections.

### Tranche 5: the rest of an uncaught target, and how far a drop can be trusted

`uncatchable_targets` and `catchable_misses` (CHARTED, same gate as drops)
split each player's uncompleted targets with drops: a drop, else a ball FTN
marks not catchable, else a catchable ball not caught. The three always sum
to targets minus receptions in a charted game (validated). They are
information only: no candidate scores them, because FTN's "catchable" share
of uncaught targets drifted from 34% (2022) to 21-24% (2023-26) and
look-alike plays get opposite labels.

Drops against PFR's independent count (advanced receiving, per player-game,
2022-26 charted regular-season games, n=19,929): Cohen's kappa 0.62 on "any
drop"; 72% of FTN drops are also in PFR's count and 60% of PFR's in FTN's;
PFR counts 21% more in total (2022-24). Drop rate is not a stable receiver
trait (reliability 0.19, year to year 0.14). Play-by-play text names a drop
on 4 of 79,319 targets and does no better than the 74.7% base rate at
telling the three kinds apart, so neither text rules nor an AI reading the
text can adjudicate drops; scoring them means "FTN's charting is the
ruling". Study scripts: `.logs/redteam/feasibility/` (local).

Made field goals by distance, `fg_made_0_29` ... `fg_made_60_plus` (CORE),
come from stats_player's distance columns and must sum to `fg_made`, or the
buckets are INVALID.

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

## Tranche 2: completion times, evidence bundles, Sleeper captures

No new data source was added. Three new uses of existing ones:

- **When a game ended.** The settlement clock starts at the latest
  play-by-play `time_of_day` of the week's last game (the END GAME row has a
  blank time, so the maximum is taken). Present for 285/285 games in 2025
  and 179/179 in 2026 through week 12. Games end 2.6-5.3 h after kickoff
  (2026 CLE-TB had a 2 h 14 m weather delay), so a kickoff-based proxy
  would settle weeks early.
- **Evidence bundles.** Each new score run slices the week's rows of every
  source it read (stats, team stats, play-by-play, charting, snaps, weekly
  rosters, schedule, player ids) into
  `data/worstball/evidence/<season>/week-NN/<bundle id>/` (about 2.2 MB a
  week, content-addressed, gitignored). `pipeline.recompute_run` rescores a
  stored run from its bundle after nflverse has replaced the full file;
  a fault-injection test proves the old score is recomputed exactly and a
  tampered bundle is refused. Runs stored before bundles existed are
  reproducible from their stored stat lines but not recomputable from source.
- **Sleeper captures (official leagues only).** Rosters, every transaction
  leg and Sleeper's server time, read-only, for the Worst Ball league only,
  stored insert-only with owner, co-owner and creator ids removed before
  storage (`snapshots.py`). Transactions are placed by `status_updated`
  (real millisecond precision; waiver batches share one millisecond), never
  by `leg`, which is the week a transaction was created, not processed.
  Sleeper's matchup `players` array is not a point-in-time roster (it matched
  no single moment in 11 of 24 weeks checked) and is used only as an audit.

## Remaining data limitations

- No official box-score cross-check for yards allowed.
- FTN's revision size after first release is unmeasured (one snapshot).
- The nflverse weekly roster status is a weekly snapshot; when INA is
  captured relative to kickoff is not documented.
- Sleeper fantasy positions come from today's player record, not a
  historical one (position changes are rare; reconstructed weeks say so).
- A full source revision that nflverse replaces is gone from the cache: the
  revision archive designed by Specialist H (ROADMAP) is not built.
- Sleeper behaviour behind snapshot certification (status_updated never
  changes, /rosters reflects a processed transaction promptly) is inferred
  from stored data, not documented by Sleeper; the proof's checks P2 and P5
  detect a violation at run time.


## Tranche 3: what a run stores, and source revision retention

Runs created since bc7878f store, in `source_revisions`: the code version
(git HEAD and whether `leaguepage/worstball` or `scripts` were dirty), the
data `as_of` time, the week's pairings, and the ruleset fingerprint. The
ruleset's exact canonical JSON is stored once in `ruleset_bodies` (insert
only), so a stored fingerprint can always be re-derived from a stored body.
Older runs have only the fingerprint.

Specialist F separated four reproducibility guarantees; each can pass while
the one below it is wrong:

| Level | Proves | Needs | Today |
|---|---|---|---|
| (a) reproduce stored totals | stored lines x ruleset = totals | DB rows plus the ruleset body | yes (1,557/1,557 team-weeks; ruleset body stored for new runs) |
| (b) recompute from normalized inputs | lineup, vacancy and result logic | per run: rostered and vacancy-pool lines, participation, identity, locks, code version (about 150 KB gzipped per week) | partial: code version and pairings now stored; vacancy-pool lines are not |
| (c) rebuild from raw provider evidence | derivation from provider bytes | every revision set an official run used, digest-verifiable, plus code version | partial: evidence bundles hold provider rows, but a slice cannot be checked against a digest once the full file is replaced |
| (d) audit provider revisions | what changed, when, whether it was rescored | every distinct content revision plus an append-only manifest history | no: `os.replace` and the manifest overwrite destroy it |

Measured 2026-12-02: `data/worstball` is 438.8 MB (nflverse cache 210.9,
evidence 30.3, DB 38.4, DB backups 106, reports 80.5). The 2026 revision set
is 31.6 MB (17.7 MB gzipped). Design (not built): a content-addressed store
`data/worstball/revstore/` of gzipped chunks keyed by the sha256 of the
decompressed chunk (gzip timestamp churn deduplicates), week-contiguous files
split at week boundaries, others at content-defined row boundaries, with an
append-only manifest history. Estimated 70-100 MB a season for (c) and
0.16-0.6 GB for (d). Retention: every revision set an official or corrected
run used, at least until next season's week-1 lock; (d) for the season plus
one year.
