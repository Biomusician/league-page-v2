# Worst Ball — handoff

Updated 2026-12-01 (end of tranche 2). Nothing published, deployed or pushed;
no scheduled task installed; no Sleeper league created; no LLM keys; Disco
and Surfeit scoring, editorial files and published snapshots untouched (the
reports critic verified: tranche-2 diffs touch only `leaguepage/worstball`,
`leaguepage/nfl_stats`, `config/worstball`, `docs/worstball`,
`tests/worstball`, `scripts/*worstball*`). No ruleset adopted. Jonathan's
uncommitted week-02 editorial files and published week-02 JSON were not
touched or staged.

## State

- **Rulesets**: Balanced v0.2 remains the shadow league's ruleset. Tranche-2
  candidates (EXPERIMENTAL, never overwriting anything):
  `config/worstball/candidates/{balanced,volume,disaster}_v0.4_candidate.json`.
  Recommendation and every caveat: CALIBRATION.md, "Tranche 2".
- **Lineups**: two objectives. `filled_first` (tranche 1; the original shadow
  league keeps it) is not monotone: a healthy player can cost points.
  `points_first` is monotone and required for official configs.
- **Official-league machinery** (built, never run against a real league):
  certified snapshot locks (`snapshots.py`), settlement with official result
  locks, audited rulings and a stored bracket (`settlement.py`), config
  validation and `scripts/init_worstball_competition.py`, and the
  unattended cycle `scripts/worstball_auto.py` (no week argument).
- **Reports**: three products from one view model (`products.py`): one-message
  scoreboard, per-team scorecards, full audit; plus season features
  (`scripts/features_worstball.py`) and a static dashboard
  (`scripts/dashboard_worstball.py`). All output under gitignored `data/`.
- **Shadow league** `shadow-surfeit-2026`: weeks 1-11 FINAL and officially
  locked (settlement ran), week 12 PROVISIONAL. Replays of the same rosters
  under v0.3 and the three v0.4 candidates are separate competitions;
  comparison in `data/worstball/reports/shadow-comparison.md`.
- **Database backups**: `data/worstball/worstball.sqlite3.pre-*.bak`
  (latest: `pre-auto-20261201`, taken before the first automatic run). They
  hold only superseded shadow state and can be deleted.
- **Tests**: `tests/worstball/` 326, offline. Full suite: see the final report.

## Decisions waiting on the Commissioner

1. **Ruleset**: approve Balanced v0.4 (recommended), Volume v0.4 (close
   second: wider weekly spread), v0.3, or keep v0.2. Before choosing, freeze
   or amend the proposed volume criteria V1-V8 (drafted after seeing data).
2. **Lineup objective**: `points_first` for any official league (recommended,
   monotone). Whether to replay the Surfeit shadow league under it.
3. **Roster format**: bench 7, max 2 QB / 2 K / 2 DST (recommended).
4. **Vacancy policy**: C (recommended).
5. **Playoff timing**: 72 h after Monday night lands after Thursday's lock;
   accept learning playoff opponents on Friday, or lock playoff results at
   min(settle, next lock - 1 h) once data is complete.
6. **Scheduler**: install the two `Register-ScheduledTask` jobs in
   OPERATIONS.md, or not.
7. **Official league**: create it on Sleeper, put its id and the ruleset
   approval (fingerprint) in a copy of `official_sample.json`, run
   `init_worstball_competition.py --check`, then do one supervised dry run of
   the lock job across a Thursday before trusting it unattended.

## Known limits

- A source revision that nflverse replaces is gone; runs since tranche 2 can
  be recomputed from their per-week evidence bundles, older runs only
  reproduced from stored stat lines. The fuller revision archive is designed
  (ROADMAP) but not built.
- Snapshot certification rests on Sleeper behaviour inferred from stored data
  (`status_updated` immutable, rosters reflect transactions promptly); the
  proof's checks detect a violation but it has never seen a live Thursday.
- The re-optimized TD counterfactual needs every slot's vacancy cost, stored
  only by runs created since commit 129d15c; for older runs it is withheld.
- QB value is 1.4-1.9x half-PPR under every ruleset tried (structural).
- Unemployment Line v2 is designed (G's report, ROADMAP) but not built.

## Next tranche

ROADMAP.md, "Tranche 2 additions" -> "Next tranche, recommended order".
