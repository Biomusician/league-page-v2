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
  Balanced v0.4 and Volume v0.4 are candidates. **Tranche 4 (2026-12-03)
  added Clear v0.5 (recommended) and Clear v0.5 alt**: 28 rules with round
  numbers, CORE stats only (final at the box score), no restated rules, and
  a QB with 5 or fewer plays no longer beats most full-game starters (16-51%
  of weeks, 82-93% under v0.4). Rule card `RULE_CARD_v0.5.md`; evidence
  CALIBRATION.md "Tranche 4"; fingerprints recorded before week 13 in
  `config/worstball/evaluation/v05_candidates_2026-12-03.json`. Shadow
  competitions `shadow_surfeit_2026_v0.5_clear` and `_clear_alt` are scored
  through week 12 (local DB; competition ids `shadow-surfeit-2026-clear-v05`
  and `-clear-alt-v05`). The local DB also holds two stale draft shadows,
  `shadow-surfeit-2026-v05-clear` and `-v05-clear-alt`, registered under the
  candidates' pre-commit fingerprints before a category fix; no config
  points at them, ignore them. Exploration files: `config/worstball/candidates/v05/`.
  Lab: `scripts/candidate_lab_worstball.py`.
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
- **Tests**: `tests/worstball/` 439, offline.

## Thursday 2026-12-03 (Commissioner, supervised)

Week 13 lock validation: LOCK_VALIDATION.md, step by step, starting Thursday
morning ET; lock at 20:15 ET. Nothing in it writes an official row.

## Decisions waiting on the Commissioner

1. ~~Evaluation framework r2~~: approved unchanged 2026-12-02.
2. **Ruleset**: Clear v0.5 (recommended in tranche 4), Clear v0.5 alt, or
   one of tranche 5's Clear v0.6 (v0.5 plus graded kicking), v0.6 + drops
   (FTN-ruled, scores wait about 2 days) or v0.6 volume (catch +0.75), or
   Balanced/Volume v0.4; judged under the framework on later weeks and 2027,
   not before. v0.5 files count weeks 13-18; v0.6 files count 14-18 only.
   Score the v0.5 and v0.6 shadows each week alongside the others.
2a. **Game identity** (tranche 5 red team, item 1): should a busy receiver
   beat a cameo (the volume candidate) or should only inefficiency pay
   (v0.5/v0.6)? The two cannot both hold, because volume correlates with
   efficiency.
2b. **League settings from the red team** (CALIBRATION.md "Tranche 5"):
   empty-slot floor of -20; a cancelled-games rule; kickoff-only kickers at
   0; Taysom Hill QB-only; DST streaming by opponent total.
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

## Draft prep (2026-12-04)

Private tiered pre-draft board: `scripts/draft_prep_worstball.py`
(fetch / board / backtest), `leaguepage/worstball/draftprep/`, runbook and
backtest in DRAFT_PREP.md. Week-1 snapshots for 2023-2026 and a 2027
placeholder snapshot are in `data/worstball/draftprep/snapshots/` (local).
Held-out rank correlation with realised VALUE +0.21 (QB +0.42); the 2027
board refuses to build until Sleeper's season projections land.

## Tranche 5 engine follow-ups (red team, not done)

- Five real 2022-26 lines are INVALID because pbp drops no_play rows that
  still carry an attempt (replay reversals, a fake punt); such a line blocks
  settlement and there is no Commissioner finalize. Fix in derive_pbp, plus
  an audited finalize.
- Cancelled or no-contest games have no code path (2022 BUF-CIN).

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
