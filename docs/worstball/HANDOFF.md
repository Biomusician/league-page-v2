# Worst Ball — handoff

Updated 2026-12-02 (end of tranche 3). Nothing published, deployed or pushed;
no scheduled task installed; no Sleeper league created; no official rules
adopted; no LLM keys. Disco and Surfeit scoring, editorial files, published
snapshots, `archive/`, `refdata/`, `site/` and `data/league.sqlite3`
untouched (critic 3 verified every tranche-3 path is under
`leaguepage/worstball`, `config/worstball`, `docs/worstball`,
`tests/worstball` or `scripts/*worstball*`; the site build references
nothing in Worst Ball). Jonathan's uncommitted week-02 editorial files and
published week-02 JSON were not touched or staged.

## State

- **Rulesets**: Balanced v0.2 remains the original shadow league's ruleset.
  Balanced v0.4 (leading) and Volume v0.4 (same game at a higher volume
  weight; not separable on current evidence) are candidates. No v0.5.
- **Evaluation**: frozen framework r2
  (`config/worstball/evaluation/frozen_framework_2026-12-02-r2.json`,
  executable as `leaguepage/worstball/evaluation.py`) **APPROVED unchanged by
  the Commissioner 2026-12-02 13:17 UTC**, before week 13's kickoff
  (`approval_2026-12-02-r2.json`, pinned to the file's sha256). Weeks 13-18
  are out of sample; nothing in r2, its constants or its pinned code changes
  now. This approves the framework only, no ruleset. CALIBRATION.md
  "Tranche 3" has the red team.
- **Lineups and vacancies**: points_first; vacancy policy G (group C) in
  `official_sample.json`. A guard keeps every empty slot below every eligible
  rostered score (catches Sleeper/nflverse position mismatches and fallbacks);
  a player eligible in two slot groups joins them for the week.
- **Settlement**: accelerated settlement for the seeding week and the first
  two playoff rounds (rule text in GAME_DESIGN.md), enabled in
  `official_sample.json`; never forces incomplete data.
- **Forecasts**: six week-13 batches (wb-baseline-1 primary, wb-forecast-0.1
  secondary; Balanced v0.4, Volume v0.4, v0.2) recorded before kickoff,
  insert-only, every batch pinned by digest (FORECAST_PROTOCOL.md). Outcomes
  are recorded only once a week would be FINAL.
- **Player intelligence**: VALUE per scheduled week (retrospective), Liability
  Draft Board, Employment Premium v2, Unemployment Line v2 (ROLE REDUCTION),
  Liability Wire. All private.
- **Participant products**: weekly chat with four new features, scorecards,
  awards post, dashboard ordered by the participant's questions with
  Commissioner-only sections last (do not share the dashboard file as is:
  it bundles those sections). Public projection `public.py` prepared and
  disabled (refuses a week that is not FINAL/CORRECTED or a ruleset without
  recorded approval).
- **Shadow competitions** (all on the Surfeit's rosters): v0.2 filled_first
  (original), v0.2 points_first, v0.3, v0.4 balanced/volume/disaster, v0.4
  balanced with policy G. Weeks 1-11 FINAL, week 12 PROVISIONAL. 72/72 stored
  runs recompute identically under the current code.
- **Tests**: `tests/worstball/` 387, offline.

## Thursday 2026-12-03 (Commissioner, supervised)

Week 13 lock validation: LOCK_VALIDATION.md, step by step, starting Thursday
morning ET; lock at 20:15 ET. Nothing in it writes an official row.

## Decisions waiting on the Commissioner

1. ~~Evaluation framework r2~~: approved unchanged 2026-12-02.
2. **Ruleset**: Balanced v0.4 or Volume v0.4 (or keep v0.2/v0.3 as controls),
   judged under the framework, not before.
3. **Vacancy policy G** and its rule text (GAME_DESIGN.md, "Tranche 3").
4. **Accelerated settlement** rule text.
5. **Roster format**: bench 7, max 2 QB / 2 K / 2 DST (unchanged
   recommendation, now with draft-strategy evidence).
6. **Forecasts**: whether any forecast or VALUE ever reaches participants
   (ROADMAP #31 rejected predictions; this tranche reopened it as private
   research only).
7. **Push**: whether to push the forecast digests before kickoff (the only
   third-party timestamp available; pushing is the Commissioner's call).
8. **Scheduler and official league**: unchanged from tranche 2 (OPERATIONS.md).

## Known limits

- wb-baseline-1 ignores roster status (cut or reserve players forecast to
  appear); kept as registered, judged as is.
- Run reproducibility: new runs store code version, as_of, pairings and the
  ruleset fingerprint, and recompute from the stored body and pairings; no
  stored run predates that yet. Vacancy-pool lines are not stored (level (b)
  partial), and replaced nflverse revisions are not archived (levels (c)/(d);
  design in DATA_SOURCES.md).
- Week 12 of the original shadow league stores an old kickoff-based
  settlement reason; reports now show no time for it rather than a wrong one.
- `reconstruct_lock` selects transactions by `leg` (latent; the snapshot path
  is correct).
- The VALUE board is a season record, not a pre-draft tool; a 2027 pre-draft
  board from 2026 data is roadmap step 11.
- The Unemployment Line labels practice-squad (DEV) rows OFF ROSTER.

## Next

ROADMAP.md, "Roadmap to the 2027 inaugural league".
