# Worst Ball — handoff

Updated 2026-12-01. Nothing published, deployed or pushed; no scheduled task
installed; no LLM keys; Disco and Surfeit untouched (critic 7: main database
byte-identical, no imports from existing modules, audits unchanged).
Jonathan's uncommitted week-02 editorial files and published week-02 JSON
were not touched or staged.

## State

- **Engine**: Balanced v0.2 implemented exactly; all section-10 fixtures and
  section-11 invariants pass. Exact decimal arithmetic, nothing rounded.
- **Data**: nflverse 2022–2026 cached and fingerprinted under
  `data/worstball/cache/` (gitignored). 2026 REG weeks 1–12 present.
- **Shadow league** (`shadow-surfeit-2026`, The Surfeit's real rosters,
  RECONSTRUCTED locks): weeks 1–11 FINAL, week 12 PROVISIONAL (Monday-night
  game not yet charted; settlement window to 2026-12-04 01:15 UTC). Weeks
  13–14 are refused because League Page's Sleeper copy of them predates the
  games. Reports for weeks 1–12 in `data/worstball/reports/shadow-surfeit-2026/`.
- **Database**: `data/worstball/worstball.sqlite3`. Three backups from this
  session's rebuilds (`worstball.sqlite3.pre-*.bak`) can be deleted; they
  only hold superseded shadow runs.
- **Calibration**: `data/worstball/backtests/calibration-2026-12-01/`;
  summary in CALIBRATION.md; candidates in `config/worstball/candidates/`.
- **Tests**: `tests/worstball/` (222, offline, socket-blocked).

## Commands

See OPERATIONS.md. Weekly: `scripts/sync.py`, then
`scripts/worstball_week.py --league shadow_surfeit_2026 --week N`.

## Decisions waiting on the Commissioner

1. **Ruleset**: approve the Balanced v0.3 candidate (recommended; passes 5 of
   7 pre-registered bands on held-out 2025 vs v0.2's 3), keep v0.2, or
   commission v0.4 with critic 2's per-opportunity credit (so low-usage
   players stop beating heavy-usage ones per start).
2. **Profile**: CHARTED (recommended) or CORE.
3. **Vacancy policy**: C (recommended) / A / B / D.
4. **Settlement and correction freeze**: when a week's W/L stops changing
   (proposed: FINAL 72 h after the last kickoff, corrections after that are
   shown but do not flip results — not built; today a correction after FINAL
   is stored as CORRECTED and does change standings).
5. **Scoring conventions** where the brief left a choice (all implemented as
   recommended, all one-line changes): offensive safeties not counted as
   points allowed; the try after an excluded defensive TD excluded too;
   blocked punts count as blocked kicks; muffed-punt recoveries count as
   opponent fumble recoveries; blocked FG/XP worth +1 to the kicker; drops on
   intercepted tipped passes count; spikes stay incompletions; an
   interception also counts as an incompletion (+4.75 in total).
6. **League format** (GAME_DESIGN.md): 12 teams, lineup, roster limits for
   extra QB/K/DST (a second QB is worth about +6.5 a week), FAAB.
7. **Presentation**: a per-team starting stake (about +30) so most team
   scores are positive, without changing any result.
8. **Task Scheduler**: install the proposed job (OPERATIONS.md) or not.

## Known limits

- Official leagues need a pre-kickoff SNAPSHOT lock command (not built);
  reconstruction is for shadow use and recovery.
- Lineup search is exact and fast for the 9-slot format (milliseconds), but
  exponential in the worst case; a 12-slot superflex lineup can take
  seconds per team (critic 3). Fine for the proposed format.
- Sleeper fantasy positions come from today's player record.
- Yards allowed are cross-checked against play-by-play, not an official box
  score.
- Within the usage pool Worst Ball correlates −0.8 to −0.9 with half-PPR:
  it is distinctive at the margins (turnovers, drops, misses, bad defenses),
  not across the bulk of the ranking.

## Next tranche

ROADMAP.md, "Next development tranche".
