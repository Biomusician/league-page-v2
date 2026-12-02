# HANDOFF

Updated 2026-09-24 (phase 4; see the first section below). Phase 3 state, 2026-09-23, follows it. Earlier state, 2026-09-10: Both manual steps are done: Auth is consolidated
onto the canonical project and 0008 is applied. The verification tranche
that follows them is complete and found one silent data-destroying bug in
the hosted configuration. **READY FOR JONATHAN'S APPROVAL. Nothing is cut
over.**
Companions: docs/SPEC.md (product spec), docs/DECISIONS.md,
docs/DEPLOY.md (deploy playbook), **docs/ROADMAP.md (ranked future
work)**, POST_MVP.md (backlog).

This file is IMPLEMENTATION STATE. Future features belong in ROADMAP.md.

## Worst Ball (2026-12-01)

A separate game mode, built from Jonathan's 40-section brief. Isolated
packages, its own gitignored database, nothing published or pushed. State,
commands and open Commissioner decisions: docs/worstball/HANDOFF.md.

## Sleeper history warehouse (2026-11-30)

Nothing published, deployed or pushed. Jonathan's uncommitted week-2
files are untouched.

**State of the data.** Disco's seven finished Sleeper seasons, 2019-2025,
are in `data/league.sqlite3` (pulled with `scripts/sync.py --history-only`,
about 300 requests, once). The Surfeit has no season before 2026. The
current season was backfilled on 2026-12-01 at Jonathan's word (one
ordinary `scripts/sync.py`): both leagues now hold weeks 1-12, all
complete, `current_week` = 12, `weeks_final_through` = 10 (weeks 11-12 are
refetched next sync for stat corrections). Derived records match Sleeper's
own counters exactly through week 11 in both leagues; the counters had
not yet taken week 12 when synced, the lag `derived_records` documents.
Weekly top scores are 124-199 throughout, so no partial week. A copy
of the database from before the history pull is at
`data/league.sqlite3.pre-history.bak` (gitignored; delete when happy).

**What exists.**
- `ingest.sync_history` walks `previous_league_id` and stores each finished
  season once, in one transaction with a `history_synced:<league_id>`
  marker; after that a run makes zero history requests. `sync_all` runs it
  after the current season; `scripts/sync.py --history-only` runs it alone.
- `sync_league` fetches from the first week not yet final
  (`weeks_final_through:<league_id>` in meta) and saves brackets once the
  playoffs start. The Tuesday `--weeks-back 2` habit is no longer needed.
- `leaguepage/league_history.py`: one game log across seasons (by owner_id,
  results from points, kinds regular/playoff/consolation, median separate)
  and the views: all-time records, season finishes, head-to-head, streaks,
  record book, plus the archive cross-checks. `history_md` renders it.
- The weekly packet writes `generated/league_history.md`; each matchup's
  `history.md` has this season and every season; the Lowdown and section
  briefs point at the file; the Desk brief's "these two, last time" judges
  the last meeting in any season. Public pages, interest scores and angles
  still read this season only (DECISIONS 2026-11-30).
- `scripts/league_history.py --league disco [h2h A B | book | crosscheck]`.

**Verified.** 34 new tests: 32 in `tests/test_league_history.py` (synthetic
seasons with seat changes, a tie, a median switch, both bracket meanings,
failed and partial fetches) and 2 regressions in
`tests/test_matchup_research.py` for the bugs below. Real
data: 1,274 team-games; champions agree with the masthead ledger 6 of 6;
the 2021 reconstruction agrees with Sleeper 52 of 52. A week-3 Disco
packet built from a copy of the database into the scratchpad wrote both
files; two of six briefs fired a callback (both decided by under 5).

**Bugs fixed on the way.** The brief's "these two, last time" had never
fired on real data (it could not read points keyed by roster id), and
`self_inflicted` raised TypeError on the lineup-efficiency dict, taking the
whole matchup brief down for any week with points (DECISIONS 2026-11-30).
And one test helper in `test_prose_repository.py` was reaching the live
database through the real `.env`; it no longer can.

## Product tranche: useful, fun, habit-forming (2026-09-26)

Nothing published, deployed or pushed. No historical prose touched. The
week-3 editorial package and Jonathan's uncommitted week-2 files are as
they were.

**What shipped (reader).** The Your Week card is about this week: Last
week, This week (with his published opening sentence), Named in (the
sections of the newest issue that name the team, deep-linked, his own
game first), and one of Changed (a ranking move, or a move from the
latest finished week that still holds) or Watch; the template
storyline, playoff placeholder and Strength/Concern rows are gone. Issue
pages give every preview heading `id="game-lo-hi"` and show a hidden "is
named in" line for the reader's chosen team; a heading the page cannot
place links to the section instead. Team pages carry "This is my team",
which becomes "Your team · see your week" once chosen. Team pages' Key
Moves are the newest three (they were the oldest three). The home page's chat
card uses his Lowdown opener. The power page shows the newest published
ranking with movement and the biggest climb and fall (it was stuck on
the Draft Issue), with his capsules and a link to the section he
published it in. Force Flow has The Wire Ledger (prices, never losing
bidders) and a "How it aged" line that only speaks when it has
something. The bench line on Disco names a swap that would have beaten
the median. Mobile: masthead 222px to 139px (Disco) and 272px to 167px
(Surfeit) at 390, a 12px label floor, a scroll hint on the phone nav,
full-cell sort targets, no horizontal scroll on any measured page at
320.

**What shipped (Commissioner).** A QA finding for a player who moved
after a section was saved, checked preview by preview, which the Room's
chip now reads (it used to clear itself on one page load). Desk home: true blockers only, triage
skipped when he does not triage, the publish link fixed (it 405'd). The
terminal sync records what the Desk sync records, and one league's
failure there no longer skips the other. Callbacks search the callsign
and scope by league inside the query; in a matchup only an issue naming
both sides is a strong callback.

**The model.** `leaguepage/h2h_model.py` + `h2h_inputs.py`, constants in
`refdata/h2h/constants_2026.json`, private stage only. Run
`scripts/derive_h2h_constants.py` after each completed week and
`scripts/h2h_forecast.py` before kickoff and again after; the ledger is
`data/h2h/forecasts_2026.json` (gitignored). The ledger is empty on
purpose: week 4's eleven forecasts had been recorded while week 3 was in
progress and were removed (a backup is in the session scratchpad, not
the repo); a week-N forecast now waits for week N−1 to be final and for
constants refitted through it. So the Tuesday routine is: sync (any
missed week is fetched automatically since 2026-11-30; `--weeks-back 2`
is no longer needed), `derive_h2h_constants.py`, then `h2h_forecast.py`.
Nothing public or in the authoring packets reads it.

**Removed.** The direct publish route, `static/surfeit-logo.jpg`,
`templates/public/full_issue.html`.

**Left for Jonathan.** The data-only refresh job (deploys); whether a
losing bidder may ever be named in the ledger; whether the model's
number may ever enter an immutable snapshot; the ROADMAP's next ten.

## Legacy identity, cleanup, performance, push readiness (2026-09-24, phase 5)

Decisions in docs/DECISIONS.md (2026-09-24, seven entries after phase 4's
twelve). Commits: `f83b0c8` (the old issues get their identity from a
manifest; the legacy allowance retired), `336ef6b` (the slug-keyed
`matchup_state` code goes), `e93aef3` (one request, one assembly, one
search; `requests` imported lazily; the stale-temp sweep tolerates an open
file), `c1f13a6` (one week parser, one label, thresholds named; four
compatibility paths removed with proof), `41194e4` (the construction
detail says why), `9757627` (week 3 drafted on one theme), `d1a79c2`
(the Disco Room opened its proposals into drafts), then the docs commit
(which also stops `legacy_identity.apply` stamping `identity_source` on
a snapshot it filled nothing into). Full suite at the final code tree:
2132 passed, 149 skipped, 0 failed (12 min 32 s); the same suite run
again from a fresh clone of the final HEAD is reported in the phase 5
report, not here.

**Nothing published, deployed or pushed. No history rewrite. No new
external data source. No editorial correction for metadata.** `main` is
ahead of `origin/main` by a fast-forward; Jonathan's uncommitted week-2
editorial edits and the two `published/*/2026/week-02.json` files are
exactly as he left them.

**Live database, phase 5.** Two maintenance writes: `award_decisions`
for Disco's Most Interesting Strategy (2026 Draft Issue) carries
`winner_roster_id=4` (three records agree; DECISIONS), and the 19-row
`matchup_state_legacy` was exported to
`data/matchup_state_legacy-export-2026-09-24.json` with its reader and
compat code removed. **The table itself is still there**: the session's
command classifier refused the drop, so `DROP TABLE matchup_state_legacy;`
is Jonathan's one manual statement. Then the weekly sync on 2026-09-24:
`scripts/sync.py --weeks-back 2`. The default `--weeks-back 1` refreshes
only the current week and had left week 2 as Thursday-night partials (a
"highest score" of 49.7); with two weeks back, week 2 is final in both
leagues and the week 3 packets were rebuilt on it.

- **Identity for the old issues, without a correction.**
  `published/legacy_identity.json` (version 1, eleven entries, each bound
  to its file's SHA-256) carries every pre-freeze issue's `teams` and
  `matchups`, from evidence dated at or before publication (overrides
  confirmed before the freeze, the packet's Sleeper name, the draft
  capsule's picks, the revision chain, the schedule). `site_build`
  applies it in memory; nothing writes the file; a hash mismatch is a
  note, and a file off the manifest warns with the backfill command.
  `LEGACY_NAME_MATCHING`, `admissible_names`, `reading_names` and the
  names-meta route are gone; `snapshot_names` reads a snapshot's own
  teams only. Historical HTML is byte-identical (draft and week-01 pages
  of both leagues; the week-02 pages differ only by the live "on the
  board" aside, which the final week 2 retired). Five live pages changed
  because draft capsules now name the roster that drafted the player.
- **Measured, then decided.** Storage construction is 3.35 ms an
  instance, seven per Room GET: not material, no request-scoped Storage,
  no singleton. The Room assembled the issue three times and ran 90
  archive searches (18 distinct) per GET; both memoised on the request
  scope, both pinned by tests.
- **Vocabulary.** `config.week_of` and `config.issue_label`;
  `BLOWOUT_LABEL_MARGIN` 40 (label) and `FLOORS["margin_blowout"]` 35
  (story floor) stay two; `PUBLISH_DATA_STALE_HOURS` 12 and
  `SYNC_STALE_HOURS` 20 stay two. `sleeper` still owns `OUT_STATUSES` and
  imports `requests` only where it builds a session.
- **Compatibility paths.** Removed with proof: the pre-lifecycle take
  words, `Storage.resolve_take`, the streak bool shim, the slug-keyed
  reader, the re-key script, `legacy_heading`. Kept because their input
  exists: `approval_legacy`, `prose_store.for_section`,
  `archive.legacy_redirects`, the auth/mailer/port fallbacks,
  `import_editorial_state`.

**Week 3 editorial state (2026-09-24).** Packets and research built for
both leagues (`COMMAND_BRIEF.md`, `lowdown/PREP.md`, every matchup
packet). Claude's drafts are on disk and committed: `lowdown/themes.md`,
`lowdown/outline.md`, `lowdown/rough-lowdown.md` (ROUGH DRAFT marker)
and `proposals/matchup--<slug>.md` for all eleven games, one theme
("Contested Logistics") with a different logistics riff per matchup. The
theme is NOT set on the Desk: candidates are in gitignored
`ctp/themes.md`, the riff plan in `ctp/plan.md`, the private theme plan
(sources, evidence, riff map) in `ctp/THEME_PLAN.md`. Saving exactly
`Contested Logistics` on the Issue Room's CTP card binds the plan to the
briefs. Nothing is accepted, nothing is published. Fantasy Bot and DFS
evidence were not on file (UNAVAILABLE); the package drafted on league
facts, all recomputed from the database (184 checks). One side effect of
the Desk verification: opening the Disco Issue Room did what any first
visit does and opened its six proposals into the editor as AI-origin
drafts (`matchups/<slug>/draft.md`, marker stripped by the editor,
provenance `proposal-opened`, all six listed as unreviewed); committed
as such. The Surfeit Room was not opened, so its five proposals are still
in `proposals/` and will open the same way on his first visit.

**Push readiness: SAFE WITH CAVEATS.** No secrets, no forbidden paths
(private audit clean), pack 1.38 MiB, origin/main is an ancestor of HEAD
so the push is a fast-forward. Caveats: (1) `cc06bb0` and `89a2ee6` do
not import on their own (`git bisect` needs `--skip`; a squash is a
history rewrite and needs Jonathan's explicit approval); (2) his week-2
editorial edits and the two week-2 publication files are uncommitted,
so the pushed tree would lack the week-2 publication until he commits
them; (3) `matchup_state_legacy` still exists locally (not a push
concern, a local one).

## Single source of truth and publication integrity (2026-09-24, phase 4)

Decisions in docs/DECISIONS.md (2026-09-24, twelve entries). The authority
map -- one owner per fact, with the views of it and the test that guards
it -- is in docs/COMMISSIONER_PORTAL_ARCHITECTURE.md ("AUTHORITY MAP").
Commits `8a094c9`, `1be934b`, `0934a8a`, `6cc2aa7`, `cc06bb0`, `89a2ee6`,
`c8afc99`, then the red-team round: `b882492` (a publication pins the sync it froze), `21dac9e` (what the red team found). Full suite at the final
tree: 2100 passed, 149 skipped, 0 failed (13 min 48 s).

**Nothing published, deployed or pushed. No historical rewrite. No new
external data source.** `main` is ahead of `origin/main` and stays that way
until Jonathan pushes.

**Live database.** Opened for two maintenance writes and nothing else:
`matchup_state` was renamed to `matchup_state_legacy` (19 rows, kept) and
re-keyed into the pair-keyed table (17 rows, two duplicates merged, the
merged rows' chosen angles re-homed); then the five Surfeit week-2 drafts
on disk, which had no row at all, were claimed under their own slugs
(`scripts/rekey_matchup_state.py --claim-drafts --apply`, 22 rows now;
that script went with the slug-keyed table in phase 5, and
`scripts/claim_matchup_drafts.py` is what claims drafts on disk now).
`story_decisions.featured` and `award_decisions.winner_roster_id` exist,
all zero / NULL. Nothing under `published/` or `editorial/` was touched by
any of this; Jonathan's uncommitted week-2 editorial and published files
are exactly as he left them.

- **A game is the two rosters that played it.** `matchup_state` keyed on
  `(league, season, week, roster_lo, roster_hi)`; the row owns its slug;
  `status` is gone; `covered_sha` is the only approval fact for a preview
  and CTP approval is the only approval. The per-preview approve endpoint
  answers 400. Postgres migration 0009.
- **A publish is a complete publication or it is not one.** Atomic file
  write (unique temp, refuses an existing target on every platform), then
  one transaction for the row and the inbox baseline; the file first,
  because it is the publication. The pin is bounded by week, by the sync
  the snapshot froze (`inputs.sync_snapshot`, resolved to a row id) and
  by kind (a correction and the Draft Issue pin nothing).
  `publish.is_published` reads the directory and every screen asks it. A
  crashed publish or correction is finished by publishing again; an
  identical republish compares prose only (`matchup_identity.ctp_prose`).
  `tests/test_publish_atomic.py` injects a fault at every boundary.
- **A heading is read with the names in force when it shipped.** Snapshots
  freeze `teams`; a re-save of the same name keeps its `confirmed_at`;
  legacy issues match previews only against admissible names, and their
  rankings, mentions and receipts read a roster with no admissible name on
  the one flagged allowance (`matchup_identity.reading_names`), which the
  build warning names. Awards fix the roster at decision time (migration
  0010); a winner box resolves exact forms only.
- **One importance model.** The front page curates the inbox's ranking
  through `public_stream` and `front_page.curate`; it scores nothing. Real
  data after the round: Disco leads with its biggest draft reach (Strong
  60), then the best value and a Built Lopsided; The Surfeit the same
  shape. The old Surfeit lead (a regex "receipt" with zero public takes)
  and a false "Blowout by 59.82" over a half-played game are both gone.
  `featured` is the one explicit front-page intent (migration 0011) and
  the Desk offers the box only on an item that may lead. "Built lopsided"
  has one definition, `story_signals.lopsided_rooms`.
- **A result is covered by the issue after its week** (`covered_week`);
  results are stored only for complete weeks and never with a side at
  0.00; an upset needs seeds that mean something.
- **One view of the week's games.** `matchup_view` feeds the board, the
  matchups page and the team pages, joined on roster ids; the issue for
  the week on the board carries the board marked live, scores only when
  final.
- **One request, one computation.** `request_memo`, GET-only on the Desk
  and one scope around the site build; the Issue Room's SQL fell 84-87%
  and its wall time from 1.7/5.3 s to 0.6/0.7 s; the build's SQL fell 85%
  with every page byte-identical. A test proves no GET writes to a
  memoised object.
- **One definition per fact.** `config.week_of`, `sleeper.OUT_STATUSES`,
  `draft_value.SPECIAL_TEAMS`, `prose` markers, `history` shown log;
  `tests/test_one_definition.py` guards it. Surfaced and left as two
  decisions: blowout 35 vs 40, review 12 h vs sync 20 h.

**Red team.** Four critics ran after the seven commits, each claim verified on a copy of the live database before any code changed. Critic 1 (authority) found eight real defects: a re-save of a public name overwrote its confirmation date, three readers of historical prose fell back to today's names silently, every Surfeit week-2 draft had no matchup_state row, an award given to a stale slug sat on no team page, a per-team heading that tied between two names took the first, takes were joined by slug, four Desk screens read the issue row, and Reopen posted an empty decision. Critic 2 (publication failure) found that an identical republish of a week issue with previews was refused, a crash between file and row could not be finished, corrections and the Draft Issue pinned the inbox baseline, the rename was not atomic and two writers could collide. Critic 3 (editorial) found upsets computed from 0-0 standings, half-played games stored as results, partial scores in the live strip, results retired a week before the issue that recaps them, alphabetical tie-breaks, the saved-in-week note and the engine's direction reaching the public page, the feature box offered on stale rows, and machine copy in his voice. Critic 4 (performance) found a NameError that took every Command Brief page down (a blocker introduced by the one-definition commit), the site build running outside the memo, a memoised object mutated in place, rooms profiled at zero weeks played, and two mid-series commits that do not import on their own. Everything was fixed except the construction detail restating its headline and the two unbisectable commits, both recorded in the roadmap. One critic claim changed the design after measurement: the strict admissible-names rule would have dropped both Draft Power Rankings from the site, because the cause was the overwritten date and not a rename, so the legacy allowance is explicit, warned and one flag instead.

**Left open, ranked, in docs/ROADMAP.md ("After phase 4"):** republish the
legacy issues as corrections so they freeze identity (retires the
allowance); re-decide the one award that names no team; drop
`matchup_state_legacy`; one Storage per Desk request; assemble the issue
once per Room request; the residual Room cost (archive FTS reads); the
inline `week-NN` parses; the two surfaced decisions.

## The editorial pipeline is consolidated (2026-09-23, phase 3)

Decisions in docs/DECISIONS.md (2026-09-23, six entries). Commits `c4e904f`,
`bc108c1`, `8c9606b`, `228007c`.

**The published issue is the authority.** The public matchup board reads his
previews out of `published/<league>/<season>/week-NN.json`, not
`matchup_state.status`. Before publication: Scout View. After: what he
wrote. All 11 week-2 cards flipped from "Scout view" to "His preview".

- `leaguepage/matchup_identity.py` is the new primitive. A matchup is
  `week:lo:hi` -- the two roster ids, which do not move. The packet slug and
  the public anchor are display strings and both churn.
- Publication freezes `matchups: [{heading, key, roster_ids, names}]` into
  the snapshot. Issues published before that fall back to name matching,
  which resolves **22 of 22** games across all four published issues.
- An unresolvable heading is a build warning and that card falls back to
  Scout View. Never a guess.
- Cards carry `excerpt`: whole sentences taken verbatim from the published
  preview. The test asserts it is a literal substring. **No summarisation at
  build time, nothing generated.**

**One story ranking.** `significance.score_item` is canonical and
`command_brief` no longer scores anything. Its two exclusive signal families
moved to `leaguepage/story_signals.py` and join the one stream; `_story`,
`_construction`, `_injured_starters` and `_move_stories` are deleted. The
Brief is a view: per-kind cap, grouping, his selections, supporting
material.

**A temporal model, not an age decay.** Items carry `week`. A week closes
when its issue publishes (`change_inbox.published_weeks`, read off disk). A
covered week loses `significance.COVERED_SHARE` (0.6) of what it was worth
-- demoted, never erased. A prior-week item with a `live_consequence` keeps
its whole score and states why; the one computed case is a waiver add who is
in this week's starting lineup. `fresh` is no longer awarded to a covered
week.

**The Story Board is deleted** (`templates/desk/stories.html`, routes
`story_board` / `story_decide`). It wrote the same three values to the same
`story_decisions` table through the same transaction as the Change Inbox.
Its tests moved to `inbox_decide`. Three pinned counts in
`test_hosted_mutation_audit.py` moved by one; `docs/HOSTED_SAFETY.md` was
regenerated.

**The Change Inbox is grouped**: Needs attention / This week / Context /
Handled (`change_inbox.group_items`). The last two are collapsed, never
dropped. Surfeit's inbox went from 14,102px to ~2,900px at 375px.

**Publication pins the baseline and freezes provenance.**
`publish_assembled_issue` now calls `mark_sync_reviewed` (after the snapshot
is on disk, never before) and writes `inputs` from
`source_health.frozen_inputs` -- timestamps, verdicts, content hashes, the
sync snapshot hash, and two standing caveats. Under 4KB; never the datasets.

**`leaguepage/source_health.py`** is the one source table: Sleeper, players,
reference board, Fantasy Bot, DFS Lab. CURRENT / STALE / UNAVAILABLE /
ERROR, with an action per row. On the Desk home, open only when something
needs doing.

**Team pages lead with Last Week** (`leaguepage/last_week.py`): result,
score, opponent, margin, where it sat against the week's median (half the
result on Disco), and the best bench swap. The per-team draft pick table is
deleted -- 35.2% of team-page bytes, duplicating the draft page. 262,991
bytes to 184,251.

### What the red team found afterwards (2026-09-23, commits `1f80799`, `6a576a3`)

Five fresh critics attacked the tranche above. Four of them landed on the
same joint: the temporal model was pinned at the leaf and unpinned
everywhere it was wired in. All of the following are FIXED, each with a
regression test verified to fail against the code it replaces.

- **`horizon_of` asked `week >= current_week` before it looked at what had
  published**, so a week could only close when Sleeper rolled the NFL week
  over. Both leagues had shipped their week-2 issue while `current_week`
  was still 2, and both boards still led with week-2 results. It also meant
  a lagging `current_week` (the fallback is 1) switched the model off
  silently. Publication is asked first now.
- **`weekly_signals._cand` had no `week` parameter**, so every candidate
  reached the ranker week-less and read as "right now". 22 of 47 live items
  were about an already-published week. Threaded -- and deliberately left
  off roster-construction signals, which describe state rather than an
  event.
- **The result-candidate de-dupe assumed the diff had covered them.** On
  Disco it had not, so the only triage surface carried none of the week's
  games. It checks that the covering item exists.
- **`_starting_now` pooled starters across every roster**, so routine churn
  produced a wrong-team sentence and a false `live_consequence` -- which is
  what exempts a closed week's item from the demotion.
- **`_pin_inbox_baseline` marked the newest snapshot in the season**, so
  shipping a late week-2 issue told the inbox weeks 3 and 4 had been seen.
  Bounded by the published week.
- **A crash in the one stream was published as an editorial verdict**
  ("nothing above the noise floor this week"). It says BROKEN now.
- **The Command Brief re-sorted the ranked stream** on a different tiebreak
  under a docstring saying it does not rank; **PREP.md's second list said
  "ranked" and was not**; **CI+SV cut to the top three games upstream of
  significance**. One scorer, one order, every game.
- **The inbox header counted rows the page did not render.** Counted over
  what is returned, with `hidden` when the backstop bites.
- **The covered-week demotion was not proportional** (it came off the
  unclamped positive subtotal, so a big raw score kept the overshoot: 25%
  against 60%). A covered item now tops out at 40 rather than 62.
- Smaller: `published_weeks` reads the file; the kept transaction row names
  the manager; one players-staleness window; `REFERENCE_STALE_DAYS` and
  `WORTH_A_LOOK` read from their owners; the cloud-security test posts to a
  route that exists; SPEC.md documents the Change Inbox.

### Known and deliberate

- The Disco week-2 `COMMAND_BRIEF.md` and its `analytics.json` still carry
  the false cross-league rivalry. The bug is fixed and **a regenerated brief
  is clean** (verified: rebuilt into a temp dir, no rivalry line). Those
  files are overwritten on the next build and are never read back as input,
  so nothing future inherits it. They are Jonathan's editorial artifacts and
  were not touched.
- nflverse is **not** integrated, by instruction. Approved as a future
  source only when a concrete feature consumes it. Verified numbers are in
  the 2026-09-23 data-source decision.
- No stale-prose count on the Desk home: the durable per-section state it
  would need does not exist yet and is its own backlog item.
- **Four editorial scorers survive outside `significance`**, found by the
  architecture critic and left alone on purpose: `front_page.py` (hand
  weights 94..64, and it picks the public lead story),
  `transaction_analysis._priority` (orders the public Force Flow page),
  `weekly_signals.tracks_and_fades._priority`, and `draft_stories.py`.
  Folding them in is a product decision, not a defect fix. Ranked in the
  backlog.
- **The author-feature rule reaches the public surfaces but not the shared
  stream.** `matchup_interest` and `front_page._team_to_watch` both exclude
  his own roster from promotional slots; `story_signals` does not know the
  rule, so Disco's #1 story in PREP.md is his own team. Related: "roster
  built lopsided" is implemented twice, in `front_page` and
  `story_signals`, with different thresholds, and they disagree.
- **The two published week-2 issues carry no frozen `matchups`.** They
  predate the field and published issues are immutable, so the board
  resolves them by name matching, which succeeds on 22 of 22 games. A name
  moving between rosters would defeat it; a `confirmed_at` vs
  `published_at` guard would close that and is a no-op on today's data.
- **`matchup_state` lost its authority over the public board but keeps its
  eight-value vocabulary on the Desk**, where it is visibly wrong: Surfeit
  week 1 has 7 rows for 5 games, Surfeit week 2 has none, Disco week 2
  reads `packet_ready` on an issue published on 2026-09-18.
- `OUT_STATUSES` is defined in four modules. `command_brief`'s dead copy is
  gone; the rest are live and untouched.

## Records are format-aware now; the Disco standings were wrong (2026-09-23)

Decisions in docs/DECISIONS.md (2026-09-23, four entries). Commits
`3d527c7`, `23449bc`, `bca9314`, `de4728b`, `8aab288`, and `70426ac`
(sentence splitter) / `557f17c` (inbox anchor) from earlier in the tranche.

**Disco plays a median game.** `league_average_match = 1`, so each week is
two results: the head-to-head and the league median. The phase-1 change that
derived records from the matchup rows saw only the pairs, and published 1-0
where the league had 2-0, on all twelve rows, with two teams in the wrong
order. `derived_records` now reads the setting out of the synced `/league`
payload. Both leagues match Sleeper's own standings roster for roster and in
order; a test pins the derived record against Sleeper's counter, which is
the only external oracle available.

- `matchup_analysis.median_game(league_data)` -> bool, and
  `credit_median_game(wins, week_scores, median)` for the simulations.
- **One record function.** Every season-to-date reader calls
  `derived_records`: standings, team pages, snapshots, change inbox, takes
  evidence, reality check, both playoff models. `team_record` is the raw
  Sleeper-counter accessor and has **no callers left in the analysis path** —
  if you find yourself adding one, that is the smell this tranche removed.
- `derived_records` now **zero-fills every roster**, so `x or team_record(r)`
  can never fire. That fallback made week-1 previews announce the result of
  the game they were previewing, on both leagues, into the authoring packet.
- Both playoff simulations now play the median when the league has one.
  Neither was live (the outlook opens at three played weeks).
- `tests/fixtures.py` and `tests/season.py` take `median_game=True`. Every
  fixture league had it off, which is why a green suite proved nothing here.

**A rivalry belongs to the league it was confirmed in.** `matchup_interest`
mapped coalitions to roster ids with no league filter. The one confirmed
relationship is between Surfeit rosters 8 and 7; Disco pairs its own 7 and 8
in weeks 2 and 13, so `editorial/2026/disco/week-02/COMMAND_BRIEF.md:50` and
that matchup's `analytics.json` both assert a rivalry between Goff'n with the
Boys and Boutte QBs, and scored the game MAJOR on it. It did not reach
published prose. **Those two generated files still carry the line** —
regenerating the week-2 brief is Jonathan's call, not something this tranche
touched.

**The archive keeps its line breaks.** 2,114 single newlines were being
dropped across the 55 issues; the worst issue shipped as one 15,886-char
paragraph with 72 breaks inside it, which were section headers and team
names. CSS only; the corpus is untouched.

### Open, with the evidence gathered and no code written

- **The public board shows none of the previews he wrote.** All 11 week-2
  matchup previews are already published — 8,356 chars of `ctp` on Disco,
  6,281 on Surfeit — while every card renders the computed Scout View. The
  board gates on `matchup_state.status`, which publishing never advances:
  Disco week 2 is `packet_ready`, stamped nine seconds before the issue
  published, and **Surfeit week 2 has no rows at all**. Re-gating on the
  published issue is a public-facing design decision, so it is his.
- **Slug churn orphans state rows.** Surfeit week 1 holds 7 rows for 5
  matchups: `roster-6-vs-swifty-mahomey` and `wild-seekats-vs-roster-10` were
  stranded when rosters 6 and 10 got public names. The key the board's gate
  depends on changes when a team is named.
- **Two rankings of the same week disagree.** The Command Brief's #1 story
  sits at Change Inbox rank 3 on Disco and rank **12** on Surfeit. The
  Brief's ranking is the one that reaches `lowdown/PREP.md`, so it is the one
  a Claude authoring session actually reads.
- **The inbox baseline is stale.** `sync_snapshots.reviewed_at` is NULL on
  every row, so the week-2 queue diffs against 2026-09-04. Surfeit's
  highest-scoring item of the week, at the ceiling of 100, is
  `change:upset:1:1` — a week-1 game whose issue published five days ago.
- **Data sources: nothing added, deliberately.** nflverse clears every
  technical bar (CC-BY-4.0; **232 of 232** rostered skill players join on
  `sleeper_id` alone, both `gsis_id` and `pfr_id` present; 2.5 MB in 0.41s;
  stdlib `csv`) and has no consumer in the product today. The file is under
  the `weekly_rosters` release tag. FantasyPros needs a paid subscription, so
  it is his decision. Weather and odds are closed rather than deferred again.

## Ownership attribution and outside evidence (2026-09-20)

Decision in docs/DECISIONS.md (2026-09-20). Inputs to future weeks; no
published issue and no current prose was rewritten.

- **Ownership** (`leaguepage/ownership.py`): player id -> roster -> the
  roster's public name, per league, from the current sync. `Player (GM)` for
  every section outside CTP, the richer `PLAYER, POS (GM - TEAM)` kept for
  Tracks and Fades, `(free agent)` for the unrostered, and no label at all
  for a name two players answer to. Written into every issue as gitignored
  `week-NN/generated/ownership.md`, which the briefs point at.
- **QA** (`coherence.py`, warnings only): a player named outside CTP with no
  manager; a rostered player called a free agent; an ambiguous name, with its
  candidate rosters. Plus `lowdown_echo`, which flags the Lowdown and a
  preview sharing a four-word line.
- **Outside sources**: `refdata/analytics/<league>-<season>-week-NN.json`
  (Fantasy Bot) and `refdata/dfs/<season>-week-NN.json` (DFS Tournament Lab),
  imported by `scripts/import_fantasy_bot.py` and `scripts/import_dfs.py`
  from export commands that now exist in those two repos. Tracked, like the
  other refdata. Read through `leaguepage/fantasy_bot.py` and
  `leaguepage/dfs_lab.py`; freshness through `leaguepage/research_sources.py`
  as CURRENT / STALE / UNAVAILABLE.
- **Synthesis** (`leaguepage/cross_source.py`): three named patterns where the
  sources disagree, written to gitignored `generated/CROSS_SOURCE.md` for the
  week and one per matchup. Nothing is compared unless both sources are
  CURRENT.
- **The weekly flow**, when the outside evidence is wanted:

      # in Fantasy Bot        scripts/export_league_evidence.py --league disco --week N
      # in DFS Tournament Lab dfs-lab export-week --season 2026 --week N --out ...
      .venv/Scripts/python.exe scripts/import_fantasy_bot.py --league disco --week N
      .venv/Scripts/python.exe scripts/import_dfs.py --week N
      # then Build on the Desk, or scripts/build_weekly_packet.py

  Every step is optional. With nothing imported the briefs say UNAVAILABLE
  and the week drafts exactly as it did before.
- **Known limits, from those tools' own docs**: the DFS slate is one Sunday
  main slate in DraftKings scoring, with no ownership, leverage or Vegas
  data, and it prices roughly 58% of that pool; Fantasy Bot's league-wide
  numbers carry its own documented distortions, which ride along in the
  snapshot's `caveats` and into the brief.

## Weekly CTP theme and package drafting (2026-09-18)

Decision in docs/DECISIONS.md (2026-09-18). For future weeks; no existing
prose was rewritten.

- **Set it** on the Issue Room's Common Tactical Picture card ("Weekly CTP
  theme": theme, optional guidance, Save). Route `set_ctp_theme`; stored via
  the research port at `week-NN/ctp/theme.md` (gitignored; a
  `research_artifacts` row on Postgres). `leaguepage/ctp_theme.py` owns the
  format, recent-theme lookup (previous 4 same-league weeks) and the brief
  blocks.
- **Briefs**: `build_weekly_packet` writes `week-NN/generated/CTP_PACKAGE.md`
  (theme, recent themes, method, matchups, week N-1 evidence) and a delimited
  theme block in each matchup AUTHORING.md. Saving the theme rewrites those
  blocks in place. AUTHORING_INDEX.md and the Matchup Lab / Claude prompts
  point at the package brief by path only.
- **Claude's files**: `ctp/themes.md` (3-5 suggestions when no theme is
  set; shown on the card, never auto-selected) and `ctp/plan.md` (a
  `Theme:` line, then one `## <slug>` riff per matchup, embedded into each
  brief on the next save or Build). A plan for a different theme, or with no
  Theme line, is set aside and the briefs and card say so.
- **Reads**: his theme is backend-aware (`ctp_theme.artifact`), the Postgres
  row or the file, whichever the route wrote. Claude's `themes.md` and
  `plan.md` are local files read from disk on every backend
  (`claude_file`). Route takes canonical `week-NN` and a four-digit ASCII
  season only; the SQLite research port rejects `..`, dotfiles and
  separators in every segment.
- **QA**: `coherence.ctp_package_repetition` (warnings only): shared
  openers, the brief's formula openers, the theme named in most previews,
  repeated phrases. Live finding: three Surfeit week 2 previews open P3 with
  "The pressure point is". Left for Jonathan; not rewritten.
- **Learning loop**: `CTP_VOICE_DELTA.md` has a "Weekly theme" method
  section and no rules yet. It is tracked, so notes there stay generic and
  never name a week's theme, riff or guidance.

## Review replaces approval; zero-click drafts; one ranking (2026-09-17)

Week 2, after Disco published. Decisions in docs/DECISIONS.md (2026-09-17).

- **Approval is gone.** No Approve/Unapprove/Approve-all-ready anywhere; old
  approval rows are audit history only. `assemble_issue(enforce=True)` raises
  only on `BLOCKING_KINDS` (unresolved-name, empty-issue, test-marker,
  malformed); pubqa privacy blockers still have no override.
- **Unreviewed content** (`leaguepage/review.py`, `_review_panel.html`): one
  list on the publish page and in the Room's drawer, Return to issue and
  Publish anyway. The Room's rail tokens read the same evidence.
- **Zero-click drafts** (`_open_drafts` in desk_editor): sections, matchup
  previews and the Peer ranking open into empty fields on page load, marker
  stripped, AI origin recorded in the same action. Never over his words.
  Skipped for published issues.
- **One ranking editor** (`ranking_board` + `_ranking_table.html`): the Room's
  power card and `/rankings/{label}` render and save the same table; tiers
  are a dropdown of the four named tiers; the intro box warns if it is itself
  a ranking.
- **CTP contract** in `matchup_packet.CTP_CONTRACT`: no heading, no odds, at
  most 3 paragraphs, P1 one sentence, season-started priority, callsign or
  "they". Word targets cut. `editorial/style/CTP_VOICE_DELTA.md` records what
  Jonathan's week-2 edits changed.
- **CTP header** `TEAM (GM; REC) vs. TEAM (GM; REC)`; the `|| L:R` odds slot is
  empty because no head-to-head model exists (STOP, reported).

Open for Jonathan:
- Disco week-02 published with fused Peer label rows and a Peer intro that
  repeats the ranking (canonicalizer bug, fixed at the root). A correction is
  his call.
- `published/disco/2026/week-02.json` is untracked; commit it or not is his call.
- `last_sync_at` was corrected to the real 2026-09-17T20:31Z fetch; the CLI
  sync now writes it.

## Both manual steps done, everything verified, one real bug (2026-09-10)

**Status: READY FOR JONATHAN'S APPROVAL. Nothing is cut over.**
`LEAGUEPAGE_PROSE_BACKEND` is unset, the filesystem is still
authoritative, nothing is published, nothing is deployed.
`docs/CUTOVER.md` is the document to read before deciding; this is the
state summary.

`.env` DID change this tranche, and only in the two ways Jonathan
intended: `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` now point at the
canonical project. Nothing else in it moved.

### The bug: every hosted form save was silently blanking its own page

`RequireCommissioner` looked for the CSRF token in a header, did not find
one, and called `await request.form()` -- which consumes the request body.
The route downstream then read `text` as `""`, saved the empty string, and
answered 303 as though it had worked.

That is all 40 Desk forms, in exactly the configuration Hosted Beta
requires and no other. It stayed invisible because this machine runs with
sign-in off (the middleware returns before that block), because
`static/desk.js` sets the header for `fetch` so every script-driven route
was fine, and because the reply was an ordinary redirect.

Fixed: the middleware caches the body and hands it back.
`tests/test_csrf_does_not_eat_the_form.py`, 8 tests, covers the regression
and the three refusals it must not have weakened.

Nothing caught it earlier because every test either ran with auth off or
posted JSON with the header. Driving a real form POST with sign-in ON is
something this tranche did for the first time.

### Both manual steps are done, and were verified rather than believed

**Auth** is on `mxlrmjapffjplxtnuzkd`, the project `DATABASE_URL` points
at. `project_check.describe()` returns `match`; the publishable key is
accepted by that project; `auth.users` there went from 0 rows to one
confirmed account created 2026-09-10, matching `app_commissioners` and the
allowlist exactly. `/health` still reports the verdict word only.

**0008** was applied on 2026-09-09 and the handoff was wrong to say
otherwise. Checked three ways: the migration's own assertion holds,
`pg_default_acl` carries its signature (`anon` gone, `authenticated`
reduced to `arwd`), and the five live tests that used to skip now run.
10/10 pass.

### What was run

19 authoring routes driven against the real cloud, each landing entirely
in Postgres as `authenticated` with no authoritative local write. Faults
at four seams and a proposal retirement, each leaving the database
byte-identical to a snapshot taken before. Six concurrency races, all
refused 409 with nothing written. 14 auth-chain tests from Supabase down
to the row. 842/842 editorial parity, 34/34 prose, 19 legacy approvals
with `approved_sha` NULL on both sides, 13 matchup rows with `covered_sha`
NULL on both sides, 8 provenance rows field-for-field identical, 650
revisions in 29 identical groups. Assembly, preview and the whole built
site identical between backends, with the negative control. A privacy
sweep over a cloud-built site. 4 issues, 0 blockers, 5 warnings. 103
pages.

### The rollback exists now, and it is three commands

`scripts/export_editorial_state.py` is the importer's inverse: 808 rows,
34 prose objects, `site_documents/about` back to
`editorial/site/about.md`, and `sections.state` back to
`section_prose_state` with matchups re-prefixed and `generated` recorded
as the absence of a row. `--verify` runs it into a temp directory and
checks it back.

A rollback is that, plus `import_archive.py` and `sync.py`, which rebuild
the newsletter index and the Sleeper cache -- data the cloud deliberately
does not carry. Skip the first and 77 archive pages are missing; skip the
second and 22 team pages are. Building the whole site from the restored
state is what made that visible.

### Three findings that are not blockers

- **Proposals change shape.** `proposal_action` reads the proposal from
  the selected repository, so on Postgres a file dropped into
  `proposals/` is invisible. The Claude Code handoff has to go through the
  store. Not a defect; a workflow change with no warning attached.
- **"Generated in origin" needs a provenance row**, not a ROUGH DRAFT
  marker in the text. Better behaviour, and worth keeping: text can be
  typed, a record cannot.
- **Archive permalinks move on a re-index.** `archive_issues.issue_id` is
  an autoincrementing integer and the public URL is built from it, so a
  rollback renumbers the archive. Nothing is lost; the addresses change,
  and they are public. Pinned by a test; making it stable is Jonathan's
  call because it changes public URLs.

### Two small fixes made along the way

`build_site(editorial_dir=...)` did not govern About -- every other
section honoured it and About read the process-wide tree, so a build
pointed at a restored tree rendered its own About. And
`docs/HOSTED_SAFETY.md` is now generated by
`scripts/hosted_safety_table.py` rather than maintained: 45 routes, 11
columns, 0 unresolved call targets, 36/36 authoring routes hosted-safe
after a cutover.

## 0007 verified, About on the cloud, and one Supabase project too many (2026-09-09)

**Status: READY IN DATA. Not READY FOR CUTOVER. Two manual steps are
open and both are Jonathan's.** `.env` untouched,
`LEAGUEPAGE_PROSE_BACKEND` unset, nothing published, nothing deployed.
`docs/CUTOVER.md` has the full account.

### 0007 is live and was checked, not believed

Table, four columns in order, types, `slug` primary key, `body` NOT NULL
default `''`, `updated_at` NOT NULL default `now()`, RLS enabled AND
forced, exactly one `commissioner_all` policy on `{authenticated}` with
`app_is_commissioner()` on both USING and WITH CHECK, anon holding
nothing, `leaguepage_app` holding CRUD, and the migration re-runnable over
existing content. Authorization proved as anon (refused outright), as an
authenticated stranger (zero rows, write refused) and as the Commissioner
(full round trip) -- never as the owner.

### Found while verifying: `authenticated` holds more than CRUD

All 22 tables grant `authenticated` **TRUNCATE, REFERENCES and TRIGGER**
on top of the four the migrations grant. Not 0007's doing: it is the
Supabase project default that grants ALL on every new table in `public`,
uniform since 0001, and the migrations only ever revoked `anon`.

**RLS does not apply to TRUNCATE**, so the policy that stops a
non-Commissioner deleting a row would not stop that role emptying the
table. Not reachable today -- PostgREST cannot issue TRUNCATE and a
direct connection needs the DSN -- but it is the gap between what the
migrations say and what the database does.

**`migrations/0008_least_privilege.sql` closed it and was applied on
2026-09-09.** (This paragraph said "written and NOT applied" until
2026-09-10; the database said otherwise and the database was right.) It
states the intended set rather than naming the surplus, fixes the default
privileges so the next table stays clean, and raises if any table still
grants more than CRUD afterwards. All ten tests in
`tests/test_least_privilege.py` now run and pass, none skip.

### About is wired, and the route table moved with it

`site_documents` is WRITTEN through `EditorialState.set_site_document`
and READ through `site_documents.read()`. There is no `site_document`
reader on the store, and the asymmetry is deliberate: a write belongs in
the Commissioner's transaction and a read does not, because the public
build reads About too and has no actor to authorize with. This file and
`docs/CUTOVER.md` both described a reader that was never kept; corrected
2026-09-10. On the
filesystem it is `editorial/site/about.md` exactly as before; on Postgres
it is the row, with `DEFAULT_ABOUT` as the fallback on both and **no file
written at all** in Postgres mode. One store action, no dual write, no
second code path. `read()` takes no actor because the public build reads
it too.

`about_save` in the route table is now `owner="store"`, `kind="authoring"`,
`cloud=("site_documents",)` and **`local=()`** -- the first authoring
route with no local remainder. Still `safe=False`, because the selected
backend today is the filesystem; the reason is now the setting rather than
the code.

### The route audit was over-reporting, and the safety table reads it

It resolved calls by bare name, so `about_preview` (four lines, returns
JSON) was reported as writing files via a nested `render` in `site_build`.
It now resolves module aliases from the calling module's imports, follows
every *method* of a name for an object it cannot type, never a nested
function, and prints what it could not resolve instead of dropping it.
Nine rows changed, all reductions, each corroborated against the driven
audit or the code. Now: **45 mutating routes, 0 unresolved calls.**

### Two Supabase projects, which was not intentional

`DATABASE_URL` -> `mxlrmjapffjplxtnuzkd`: every migration, all 842 rows,
`app_commissioners`, every policy. `SUPABASE_URL` ->
`kgxmdhkswdhjbcozcznv`: sign-in, and 0001's tables only.

RLS was never fooled -- `app_is_commissioner()` reads the claim this
application asserts from its own session, not a Supabase token -- so
nothing was at risk. What was wrong is that authentication and
authorization sat in two places with nothing linking them, and that it
made `verify_supabase_schema.py` explain six cross-project misses as a
stale PostgREST cache. **That explanation was recorded as fact in
CUTOVER.md and in this file, and both are corrected.**

`leaguepage/project_check.py` now compares the refs and **raises at
startup** when both halves are live (Postgres backend, or sign-in on),
warning otherwise. `/health` reports the verdict word only. 23 tests,
including the pooler shape a hostname-only check would have passed.

### MANUAL AUTH CONSOLIDATION STEP REQUIRED

Canonical project is **`mxlrmjapffjplxtnuzkd`**. Established rather than
assumed: Auth is provisioned there, `auth.users` is empty, the single
`app_commissioners` row already matches `LEAGUEPAGE_COMMISSIONER_EMAILS`,
`should_create_user: True` covers the bootstrap so **no user migration is
needed**, and **no Redirect URL or Site URL is needed** because the OTP
payload carries no `redirect_to`. Steps are in `docs/CUTOVER.md`.

### The privacy audit caught the tests it should have

`audit_repo_privacy.py` refused the new `project_check` tests: they carry
Supabase URLs and Postgres DSNs because that is what they parse. The fix
was not to reword them past the regex -- that defeats the guard and leaves
no marker -- but to make every value invented, exempt the two files by
path as `.env.example` already is, and add
`tests/test_repo_privacy_exemptions.py`, which checks each exempt file
against the LIVE configuration for the real refs and the real password.

Two other files were reworded, and neither was carrying a secret:
`project_check.py`'s docstring pasted two connection strings to show where
a ref sits and now names the field instead, and `test_about_store.py`'s
leak check now runs `PRIVATE_PATTERNS` rather than a hand-written list of
literals -- a better test than the one it replaced.

### What is proved of the chain, and what is not

From a signed Desk session downwards, end to end and observed inside the
writing transaction: `current_role = authenticated`, claims carrying the
Commissioner, `app_is_commissioner()` true, the row landing
(`tests/test_auth_chain_end_to_end.py`). The link above it -- Supabase
minting that identity in the canonical project -- is the manual step.

Everything in section 8 of the brief is gated on that step: full HTTP
route verification on imported state, faults, concurrency, the rebuilt
hosted-safe count, the parity harness, 27/27 assembly, preview parity,
negative control, privacy sweep, and the cloud -> fresh-local rollback
proof including `site_documents/about` -> `editorial/site/about.md`.

## Post-import verification, and the last filesystem write (2026-09-09)

**Status: READY IN DATA. Not READY FOR CUTOVER, and one manual step is
outstanding.** `.env` untouched, `LEAGUEPAGE_PROSE_BACKEND` unset, the
filesystem still authoritative, nothing published, nothing deployed, no
backend switched. `docs/CUTOVER.md` is the document to read; this is the
state summary.

### The import completed and was verified rather than believed

Jonathan ran the corrected `--apply`. It wrote 832 rows in one
transaction and did not rewrite the 4 `issues` rows that survived the
first attempt, because they were already identical.

Checked three ways, all agreeing:

- `import_editorial_state.py` dry run: insert 0, differs 0, cloud-only 0
- `editorial_state_diff.py`: 842 local, 842 cloud, 0 local-only, 0
  cloud-only, 0 differs
- `prose_tool.py verify`: same 34, filesystem-only 0, postgres-only 0,
  content-differs 0

Section state reconciled exactly: 28 `commissioner-edited` in both
stores, section for section, and the 6 with no local row still
`generated` -- two disco `all-city` sections and four surfeit proposals.

Legacy approvals came through as history, not as claims: 19 approved
modules, all 19 with `approved_sha` NULL on both sides, key sets
identical; `matchup_state.covered_sha` NULL on all 13 rows on both sides.
Nothing was signed, auto-approved or "repaired". The Desk already renders
that state honestly -- "approved before signatures" on the card,
"approved, unsigned" on the rail.

Idempotence: a second dry run has nothing to insert and nothing to
reconcile. The importer, atomicity and local-footprint tests were re-run
against the imported database (45 passed), and a byte-level fingerprint
of the local prose, the 9 published snapshots, all 15 editorial SQLite
tables and `.env` is identical before and after.

The only representational difference anywhere is timestamps: ISO strings
in SQLite, `timestamptz` in Postgres. Same instant; the diff normalises
them.

### Site -> About was the last route writing to this machine

Every other authoring route expresses intent to `EditorialStore` and
lands in a table. About persists to `editorial/site/about.md`, and
`site_build` reads the same file to build `about/index.html`. Hosted,
that file does not survive a restart -- so the page disclosing the AI
assistance is the one thing Hosted Beta would silently discard.

`migrations/0007_site_documents.sql` closes it:
`site_documents (slug, body, updated_at, updated_by)`. RLS enabled AND
forced, one `commissioner_all` policy, anon granted nothing, and the
migration raises rather than returning if any of that is untrue after it
runs. Why not `sections`, `research_artifacts` or `editorial_meta`, and
the named loss of About's git history, are in `docs/DECISIONS.md` under
2026-09-09.

**MANUAL MIGRATION REQUIRED: `migrations/0007_site_documents.sql` has not
been applied.** Paste it into the Supabase SQL Editor and Run.
`scripts/verify_supabase_schema.py` now knows about it (and about 0006's
three tables, which were missing from its map) and names it as genuinely
absent until it lands.

**Correction, 2026-09-09:** this file previously repeated the verifier's
explanation that six tables were invisible because "PostgREST's schema
cache is pinned to an older snapshot". That was wrong. The verifier asks
PostgREST over `SUPABASE_URL` and Postgres over `DATABASE_URL`, and those
were **two different Supabase projects**. The tables were not cached; they
were in the other project, which has never had them. See
`docs/CUTOVER.md`. The eight live tests in
`tests/test_site_documents_rls.py` skip with that reason and then assert
RLS, the single policy, anon's absence of grants, a Commissioner round
trip, a stranger refused, anon refused outright, and the migration being
re-runnable over existing content.

**The application wiring is deliberately not written.** `read_about` and
`write_about` still go to the filesystem. A Postgres store written
against a table that does not exist is code nothing has exercised, which
is the one thing this tranche is not for. It is the first work after 0007
lands.

### One thing found in passing: the route audit over-reports

`scripts/audit_route_writes.py` attributes `path.parent.mkdir,
path.write_text` to `about_preview`, which is four lines long, returns a
`JSONResponse` and writes nothing. The audit walks the call graph by
FUNCTION NAME, so `prose.render` collides with `publish.render_*`, which
does write files.

Nothing in the product is wrong; the diagnostic is. It matters because the
route safety table is meant to be derived from that audit, so the table
would inherit a false positive. Fix the resolution before building the
table, not after.

### What is still unrun, and why

Blocked on 0007 and the About wiring: HTTP route verification against
imported data, the About fault/concurrency gates, a rebuilt route safety
table with an honest hosted-safe count, the full parity harness, the
negative control, the privacy sweep against a complete schema, and the
cloud -> local rollback proof (which has to carry About back to
`editorial/site/about.md` losslessly).

## Import recovery — the first production import failed part-written (2026-09-08)

**Status: the production import is INCOMPLETE and the importer is
repaired. 4 of 808 rows are in the cloud, 804 are not, 0 differ, 0 are
remote-only. No cutover, no publish, no deploy, no `.env` change,
`LEAGUEPAGE_PROSE_BACKEND` still unset. The corrected `--apply` has NOT
been run and this tranche did not run it.** The full account is in
`docs/CUTOVER.md` under INCIDENT; this is the state summary.

### Two defects, and the second is the one that matters

**Boolean.** `issue_modules.included` and `.approved` are BOOLEAN in
Postgres and INTEGER 0/1 in SQLite, which has no boolean type. psycopg
refused to guess, correctly. Those two are the only boolean columns in
the entire import surface (5 bigint, 13 integer, 99 text, 18 timestamptz
besides).

**Transaction, and with it authorization.** `apply()` claimed *"One
transaction. Every table or none of them."* It was not one. `main()`
opens the connection `autocommit=True` for the read-only planning, and
under autocommit a bare `with pg.cursor()` is not a transaction. Probed
live rather than assumed:

- `set_config('request.jwt.claims', ..., true)` -- discarded, read back EMPTY
- `set local role authenticated` -- discarded, `current_role` stayed `postgres`
- a statement that succeeded before a later failure -- **survived**

So the tables committed one by one, and **the import never ran as the
Commissioner**. It ran as `postgres`, which carries `rolbypassrls`. RLS
did not apply to it at all. The policy itself is sound and was verified
live: as the allowlisted Commissioner 4 rows visible, as an authenticated
non-Commissioner 0, as `anon` refused outright. The import was simply
never inside it.

### What survived, verified three ways

The importer's own dry run, `editorial_state_diff.py`, and a
column-by-column read of the raw values all agree.

- **4 rows, the whole `issues` table**, all four identical to local:
  `(disco, 2026, draft)`, `(disco, 2026, week-01)`,
  `(surfeit, 2026, draft)`, `(surfeit, 2026, week-01)`.
  `published_at` -- the one cloud column nothing local fills -- is NULL on
  all four, so they are complete rows rather than half-written ones.
- **804 still to create, 0 differ, 0 remote-only.**
- **Prose 34/34 identical.** The import writes no prose; it verifies it.
- **Section state not reconciled**: all 34 cloud sections still
  `generated`, 28 still to mark. That step runs after every table.
- **Sequences not advanced.** Four never called;
  `prose_revisions_id_seq` sits at 84 from earlier live route tests whose
  rows were cleaned up, and the import setvals it to `max(id)` anyway.
- **No scratch rows.** Local, published snapshots and `.env` untouched.

Kept, not deleted: **outcome A**. Removing four correct rows to restore a
tidier notion of atomicity would be a write against production to make a
number look better, and the corrected importer already reads them as
`same`.

`editorial_state_diff.py` says 798 local-only where the importer says 804
to create, and neither is wrong: the diff keys `prose_revisions` on its
content, so six revisions with identical prior text collapse; the
importer keys on `id`, which is what it writes. **804 is the number of
rows the next run inserts.**

### The repair

- `apply()` runs inside `with pg.transaction()` -- an explicit block even
  on an autocommit connection, so the LOCAL settings live for exactly the
  write phase and one failure rolls back every table, the section-state
  reconciliation and the sequence setvals together.
- `apply()` reads `current_role` back and refuses to write as anything but
  `authenticated`. A rollback that runs as the owner is still the wrong
  thing succeeding.
- A normalisation layer keyed on the DESTINATION Postgres type. Only
  boolean is converted, and only 0/1/True/False/NULL: coercing by
  truthiness would turn a 2, an empty string or "false" into an answer the
  script invented.
- A preflight that checks every value against the column it would land
  in, on the dry run as well as the real one, so a datatype problem is
  `REFUSING BEFORE WRITE` with a table, column and destination type on it
  -- and never the value of a `text` column, which may be prose, a
  baseline draft or a private note.

### Tests

`tests/test_import_atomicity.py` (live, opt-in, scratch season 1901,
purged either side including the sequence): 14 tests. Failure injected at
the first table, a middle table, the last table, before the section-state
update, during it, and at the sequence setvals -- each requiring every
count exactly as before, the section still `generated`, the sequence
unmoved. Plus the boolean conversion end to end, idempotence, the actor
pinned during a real write, a non-Commissioner refused, and a proof that
the dry run issues no write at all.

`tests/test_import_types.py`: 29 tests with no database, so the
regression cannot hide behind an unset opt-in -- the conversion, the
preflight, and the role guard driven against a fake connection.

### Next

Nothing here should be run without reading `docs/CUTOVER.md`. The gate on
the next `--apply` is: `differs = 0`, `remote-only = 0`, surviving rows
understood, transaction tests green, preflight green. All five hold.

## Product UX closeout — disclosure and the heading model (2026-09-08)

Bounded cleanup after the overnight tranche, on Jonathan's product
decisions. No publish, no deploy, no Supabase, no cutover, no `.env`
change, and no published prose touched. Starting HEAD `d8710cf`.

### The AI disclosure now has a home of its own

The overnight tranche trimmed the front-page excerpt to clear the fold,
which moved the AI/process paragraph out of the Lowdown excerpt. **The
decision was to keep the improved hierarchy and give the disclosure a
standing place instead**, not to put the paragraph back.

- **A real About page.** `DEFAULT_ABOUT` in `leaguepage/desk_site.py` was
  three lines of placeholder — so the site's only standing statement about
  AI assistance was a paragraph inside one week's Lowdown, and it left with
  the excerpt. It is now a methodology page in five parts: who has final
  say, what AI assists with, what each of the six provenance labels means,
  where the numbers come from, and that published issues are frozen.
- **Written as the site's own note, not in his voice.** It is a disclosure
  about how the paper is made rather than a piece of editorial writing, so
  nothing in it is attributed to the Commissioner. It states only what is
  already visible on the site.
- **It is still his to replace.** This is the shipped default; the Desk's
  Site → About editor overrides it with `editorial/site/about.md`, and once
  he writes there this constant is never read again.
- **A quiet standing affordance.** One "How this is made" link in the
  colophon of every league page, beside "League select". Not a module.
- **Per-issue provenance is untouched.** The six labels, `_provenance.html`
  and everything that computes them are exactly as they were; the About
  page only explains what a reader is already seeing.

`test_landing_page.py` pins all three halves: that the page carries the
four disclosures and every label name, that the link is on every league
page, and — the one worth having — that the *copy* names none of
`prompt`, `writing brief`, `baseline`, `packet`, `rough draft`,
`Commissioner's Desk`, `localhost`, `sqlite`, `supabase`, `vercel`,
`github`, `claude`, `chatgpt`, `openai` or `anthropic`.

### One page, one H1, and it names the page

The two-H1 issue page was a symptom, not the problem. The audit found the
same defect on **eleven** pages: `base.html`'s masthead was an `<h1>`
carrying the league's name identically on all 101 built pages, so every
page claimed the league as its title and left its own subject at `<h2>`.
A heading list read "DISCO CHAT / Standings" on the standings page and
"DISCO CHAT / Week 01" on both the front page and the issue page.

The model:

- the persistent masthead is branding — `<div class="brand">`, with the
  `<h1>`'s own default `font-weight:bold` now stated rather than inherited,
  so it looks identical;
- each page owns one `<h1>`, and it is the page's own leading title
  heading promoted in place. The class carries all the styling and the CSS
  matches `h1` and `h2` alike, so **ten of the eleven pages did not move a
  pixel**;
- `teams.html` is the eleventh and the exception: it had no title heading
  at all, opening on a section of itself. It gets one, which is a visible
  addition and the user-facing reason is that it was the only page that
  never said where you were.

Two skips that predate all of this were fixed with it, because they are
the same defect: `matchups` went `h1 → h3` (a matchup is a top-level item
on that page, so it is an `h2` now and its parts are `h3`), and
`transactions` went `h2 → h4` under "Reading the Moves", which has no week
grouping between the section and the mover.

The `transactions` one is worth naming: four assertions in
`test_force_flow_team_first.py` matched `<h4 class="mover">` by literal
tag, so the tests were pinning the broken shape in place. They ask for the
class now, and one new test states the rule they were accidentally
encoding -- a mover is an `h4` under "Moves That Mattered", which groups by
week, and the `h3` itself under "Reading the Moves", which does not.

**101 of 101 built pages** now have exactly one `<h1>`, start at `<h1>`,
and skip no levels. `tests/test_heading_model.py` holds it against the
built site rather than the templates, because the failure is
compositional: a template correct on its own can still skip a level once
it is inside `base.html`.

### Morning summary corrected

`docs/MORNING_SUMMARY.md` said "five commits" and listed four plus a
"(docs)" row. The tranche was **nine**, `2111db9..d8710cf`, and it was
pushed. The commit table, the final-gate numbers and the push are now
accurate, and the one open decision in "What needs your eyes" is annotated
with how it was resolved. The narrative is otherwise untouched.

### Gates

Full pytest green. Public build 101 pages, built-output privacy audit
clean. Repo privacy audit clean. 0 broken links and 0 broken anchors across
101 pages. Publication QA 4 issues, 0 blockers, 5 warnings — the same
roster-drift warnings as before. **9/9 published snapshot hashes identical
to the recorded values and 34/34 prose records unchanged**; git reports
`published/`, `editorial/` and `archive/` clean, so nothing in the content
trees was touched at all.

### Deliberately not done

- **The stale team names in the published Week 1 prose.** "George &
  Friends" is a name that no longer exists, and it is in a frozen snapshot.
  That is a correction and a republication, which is the Commissioner's
  workflow and his act.
- Everything still listed under the overnight tranche's own "deliberately
  not done": the public reading measure, the Desk token layer, quieter
  chips, and the native `alert`/`confirm`/`prompt` calls.

### Cloud / cutover state: still unchanged

Untouched by this tranche as well. `docs/CUTOVER.md` continues to describe
the position exactly, `scripts/import_editorial_state.py --apply` has still
not been run, and every authoring route still claims `safe=False`.

**Recommended next work: resume the cloud-authoritative cutover sequence at
`docs/CUTOVER.md`.** The product UX work is closed out.

## Overnight product tranche — Desk workflow and reader experience (2026-09-08)

**Status: nothing published, nothing deployed, no cutover.
`LEAGUEPAGE_PROSE_BACKEND` still unset, `.env` untouched, Supabase not
mutated, `published/` `editorial/` and `archive/` byte-identical to the
commit this started from. `docs/CUTOVER.md` is unchanged and still the
thing to read before deciding anything about the cloud.**

Starting HEAD `2111db9`. Five commits, each green on its own.

### How the work was chosen

Three independent reviewers examined the running product at `2111db9` —
the Commissioner who ships it weekly, a league member reading it on a
phone, and a UI/UX systems reviewer — then each was given the other two's
conclusions and asked for a rebuttal. The rebuttal round changed the
implementation four times and is the reason several things below are
*not* what the first pass proposed. `claude-usage` is not on PATH, so
scope was set by task fitness, which is that tool's own stated rule.

**What the rebuttals overturned, before it shipped:**

- Dropping the front-page excerpt to one paragraph was the wrong lever.
  Measured against the real snapshots, the draft issue's first paragraph
  alone is 766 characters and would not have cleared the fold either. It
  is a character budget now.
- A bare first-sentence `og:description` would have made both leagues'
  Week 1 links preview *identically* in two different group chats, because
  both Lowdowns open with the same sentence. The week and league stay
  appended.
- Extracting `.compare` as written would have made proposal diffs render
  as two 190px columns in the Room, because its media query asks the
  viewport about a container.
- Widening the Room's context pane to "finally show the desktop preview"
  was vetoed on the grounds that the 368px iframe means the Commissioner
  has only ever proofed the phone render — which is what almost every
  reader gets. The surplus became margin instead.
- Two proposals were dropped for colliding with "do not remove
  functionality": deleting the Story Board, and stripping Approve from the
  Matchup Lab. The second turned out to be the only writer of the
  repetition log, so removing it would have silently stopped Story Memory
  ever learning a bit was stale. It was relabelled instead.

### What changed

**`templates/desk/_components.html` (new).** `_section_card.html` and
`_matchup_card.html` are rendered by five Desk surfaces and their entire
stylesheet lived inside `editor.html`, so exactly one of the five was
styled. Measured in the Issue Room at 1440x900 before: 41 chips at 16px
with no background or border, the writing box 191px wide in Georgia, and
`.ghost` — 2,661 characters of the **private writing brief** — printed
into the card as ordinary copy, because the rule that hides it was in the
other file. Included from `base.html` *after* its own block, because
`.chip` and `.warn` tie on specificity and source order decides them.

Four things fixed with the move rather than propagated by it: `.compare`
became container-relative; `.chip` states its colour instead of inheriting
`var(--muted)` at 4.26:1; `.chip.warn` — the "approved before signatures"
chip — gets an explicit rule, having never actually been yellow; and
`.chip.excluded` came off 4.35:1. `.visually-hidden` is defined for the
first time, so the two labels using it stop rendering as visible text.

**The Room's writing column: 405px → 672px** (about 40 characters of
Consolas to about 70). `main` capped the page at 70rem while the rail and
context panes are fixed, so it was 405px at 1440px *and* at 1920px. The
cap is `main.wide`, opt-in: a global change would have made the Lowdown
and matchup editors 1856px wide. The three-column layout used to engage at
1101px where it had 754px for two tracks whose minimums total 784px; it
now yields at the same width `main.wide` starts, so the 386px trough
between them is gone.

**One answer to "is this issue done?"** `mission_control.league_status`
skipped the blocker computation for a published issue, so Home said "0
would block publish" while the Room said "BLOCKED · 8" about the same
issue, in both leagues, live. Asked unconditionally now. The Room also
printed "8 would block publication" four lines above a panel titled
"Publication check" reading "READY · 0 blockers" — two different
questions both claiming the whole word. Each now says which it asks.

**"Next" stopped saying "Sync Sleeper" to everything.** Staleness was the
first rung and the data is over twenty hours old on any day that is not
the day he synced, so both leagues said it for two days while eight
sections sat unapproved on a published issue. It keeps its priority over
the work that *reads* the data — triaging an inbox built from three-day-old
rosters is work done twice — and loses it over the work that does not.

**`GET /issue/{k}/review` stopped writing to the repository.** It called
`build_review_packet`, which does `path.write_text`, so opening the review
screen modified a git-tracked file — and `_next_action` pointed at it, so
the Desk was routing him at its own side effect. Rendering and writing are
separate; writing is a button, because a Claude Code session reads that
file.

**The builder's approval bypass is closed.**
`/builder/module?action=approve` set `approved=1` **and computed a
signature** while applying none of the gates `/edit/approve` enforces, so
an empty or ROUGH-DRAFT-marked section could be signed into the
publication record from that screen and read as audited afterwards. The
gates moved to `issue_builder.approval_refusal`; both screens ask them,
inside the action, and a refusal writes nothing.

**The Room became the room.** Bulk approve (16 clicks → 3, using the
function that was already loaded and had no button), the Takes panel (one
`{% include %}`; its context was already in scope), week navigation (there
was none anywhere in the Desk — week 2 needed a hand-edited URL), and
links to the Command Brief and Force Flow, which were reachable from the
workspace only and from nowhere at all respectively.

**The rail says what needs him.** Eight of eleven sections read "needs
review", which is not a priority order. "Edited since approval" and "never
approved" were one label; an approval predating signatures showed as plain
green "approved" while the card said otherwise. On the real Disco week
that turns eight identical rows into eight that read "approved, unsigned"
— which is exactly the one-time re-approval `docs/CUTOVER.md` describes.

**The reader.** `og:description` was "Week 01 of DISCO CHAT." on every
issue — the one string with 100% reader reach. It carries his own opening
sentence now. "This week in 30 seconds" moved from y=904 to y=799 against a
900px fold, because the hero excerpt was taking the Lowdown's second
paragraph and that paragraph is the colophon about ChatGPT and Vercel. The
issue page got a heading, a contents list above the fold and prev/next
(the imported archive pages have had prev/next all along). Four opaque nav
labels carry plain-language subtitles on desktop and become a 44px-target
scrolling strip on a phone. My Team moves to just under the lede once
chosen, and only once chosen.

**Quote extraction.** `_sentences` feeds receipts, takes, history and the
team briefing; all four promise the Commissioner's sentence as written. 22
built files carried `**Swanson**`, 9 carried escaped `<b>` tags, and the
splitter ended a sentence at every period so a published quote read
`"Justin Herbert, QB — Gary — LAC vs."` and stopped. The third is the
worst: it changes what he said.

### Measured, before and after

| | before | after |
| --- | --- | --- |
| Room writing column @1440 | 405px | 672px |
| Room writing column @1920 | 405px | 672px |
| Room writing column @1101 | 386px | 770px (two-column) |
| Room textarea | 191px Georgia | 635px Consolas |
| Private writing brief visible in Room | yes, 2,661 chars | no |
| Approve 8 sections from the Room | 16 clicks | 3 |
| Home vs Room blocker count | 0 vs 8 | 8 vs 8 |
| Rail states over 11 sections | 8× "needs review" | 8× "approved, unsigned" |
| Desk home targets under 24px @390 | 14 | 0 |
| Room mode tabs @390 | 32px | 44px |
| "30 seconds" y @1440 (fold 900) | 904 | 799 (Surfeit 838) |
| Public home @390 | 7.0 screens | 5.5 |
| Public nav targets | ~18px | 44px |
| Public nav height @390 | ~85px wrapped | 55px, one row |
| "Your week" y @1440, team chosen | 1618 | 757 |
| Issue page contents list | none | above the fold, 7 anchors |
| `og:description` | "Week 01 of DISCO CHAT." | his own opening sentence |
| Markdown in built output | 23 files | 1 (archive footnote, correct) |
| Escaped HTML in built output | 9 files | 0 |
| standings/teams tables scrolling @390 | 1 each | 0 |

### Verified

Browser measurement at 390 / 768 / 1100 / 1199 / 1200 / 1440 / 1920 on the
running Desk and the built site, both leagues. No horizontal overflow at
any width on any surface touched. `/edit` is unchanged by the extraction —
1019px, Consolas, ghost hidden, `#savestate` still right-aligned — which
was the thing most at risk.

Screenshots only render at the browser pane's own size here, not at an
emulated viewport, so **the geometry evidence is DOM measurement**
(`getBoundingClientRect`, `getComputedStyle`, `scrollWidth` vs
`clientWidth`), which is stricter than eyeballing. Five surfaces were also
looked at as images and read correctly: the Desk home (both league cards,
the NEXT line, the two link rows), the Issue Room (rail chips, the button
hierarchy, the collapsed writing brief, the four context tabs, the live
preview), the public nav with its subtitles, and both the league home and
an issue page at an emulated 390px -- where the nav is one gold-underlined
scrolling row that has auto-scrolled to the current page, the hero carries
the lede with no colophon under it, and the issue opens with its own name
and an "In this issue" list of all seven sections. Nothing has been
inspected at a real 1440px or on physical hardware.

Gates: full pytest green; public build 101 pages, built-output privacy
audit clean; repo privacy audit clean at HEAD; publication QA 4 issues, 0
blockers, 5 warnings (roster-drift warnings, pre-existing kind); internal
link and anchor integrity 0 broken across 101 pages; hosted mutation audit
green with the one new route declared; 9/9 published snapshots and 34/34
prose records byte-identical (git reports `published/`, `editorial/` and
`archive/` clean).

### Deliberately not done

- **The public reading measure.** An opt-in `main.reading { max-width:42rem }`
  was specified and deferred: it changes bytes league members read, it
  costs ~25% scroll depth, and it is a no-op below a 698px viewport, so it
  earns nothing on the phone where most reading happens. Worth doing on its
  own with a `dist/` diff.
- **The Desk token layer.** Specified (spacing, type, one status vocabulary
  replacing seven). Not applied, because the remap would have to rename
  `.chip.approved`, and `desk-editor.js` treats that literal class as
  application state in three places — the chip patch after approve, the
  bulk-approve filter, and Collapse Approved. Doing it means changing CSS
  and JS in one commit, and it buys consistency rather than workflow.
- **Quieter chips.** Vetoed in the rebuttal: an unwritten matchup child
  drawn as absence is pixel-identical to a written one inside a collapsed
  `<details>`, which fails exactly when he is scanning on publish night.
- **The 15 native `alert()`/`confirm()`/`prompt()` calls**, including the
  rewrite request, which is a single-line `window.prompt` with no section
  context and no history of prior requests.
- **`/about/` is still "Information about the project will be added here."**
  It is linked from the league-select page. Related: the front-page excerpt
  change drops the **AI-disclosure paragraph** off the front page. It is
  still inside the issue, one click away, and nothing was rewritten — but
  if that disclosure should stay on the front page it needs somewhere to
  live, and the About page is the obvious somewhere. **This one needs a
  decision.**
- **The issue page carries two `<h1>`s** (league masthead, issue title).
  Standard site-name-plus-article-title practice and valid, but it makes
  the issue page inconsistent with the other 100.
- **Two teams named in the live Week 1 issue no longer exist** ("George &
  Friends" is DIP's old name). That is published prose in a frozen
  snapshot; correcting it is a republish and a Commissioner act.
- The archive buries the current season under the 2021 reconstruction;
  `/matchups/` is a strict superset of the issue's own matchup section;
  the Change Inbox's baseline has never been pinned (`reviewed_at` is NULL
  on every snapshot row, and Disco has exactly one, so its inbox diff is
  effectively off).

### Cloud / cutover state: unchanged

Untouched by this tranche. `docs/CUTOVER.md` still describes the position
exactly: ready in shape, not in data.
`scripts/import_editorial_state.py --apply` has **not** been run; its dry
run remains 808 rows to insert, 0 differ, prose identical, 28 sections to
mark commissioner-edited. Every authoring route still claims `safe=False`,
and `test_hosted_mutation_audit.py` still holds that gate. The one new
mutating route (`review_packet_save`) is declared operational, for the same
recomputable-research reason as `issue_build`.

### Exact recommended next action

Open the Issue Room for either league and look at it. If it reads right,
the next tranche is the public reading measure and then the token layer
with its JS rename, in that order and separately. The cutover decision is
independent of all of this and still waiting.

## Commissioner Portal, tranche 5C — the routes moved (2026-09-07)

**Status: NO CUTOVER. `LEAGUEPAGE_PROSE_BACKEND` is still unset, the
filesystem is still authoritative, `.env` is untouched, nothing was
published or deployed. Read `docs/CUTOVER.md` before deciding anything.**

### What shipped

- **All 35 authoring routes are store-owned.** Not one holds a
  transaction of its own. Proved twice: structurally, by reading each
  route's source and refusing it if it still writes anything itself; and
  behaviourally, by breaking a metadata seam mid-route and looking at
  what survived.
- **`EditorialState` widened from 12 operations to 30**, on both
  adapters, covering issues, rankings, story and award decisions, takes,
  team names, the rewrite queue, the repetition log, the inbox baseline
  and research.
- **Research has a port.** `rough-lowdown.md` is a file here and a
  `research_artifacts` row in the cloud. It used to be stat'd on disk,
  which on a hosted Desk answers "no draft, no AI help" for every
  section, silently and in the direction that looks like an honest
  absence.
- **Migration 0003 verified live** -- all 20 columns with the right
  types, defaults and nullability, both indexes including the partial
  predicate, and no rows left carrying the pre-lifecycle statuses.
- **`scripts/import_editorial_state.py`** -- dry run by default, one
  transaction on `--apply`, refuses to overwrite a cloud row that
  differs unless told to, and never invents an `approved_sha`.
- **`docs/CUTOVER.md`** -- what is ready, what is missing, the four
  steps a cutover would take and the one step rolling back would.

### Proved against the live database

| suite | drives | result |
| --- | --- | --- |
| `tests/test_editorial_store.py` | the store directly | 39 passed |
| `tests/test_routes_on_postgres.py` | the real routes over HTTP | 10 passed |
| `tests/test_import_leaves_this_machine_alone.py` | the import's local footprint | 2 passed |

The middle one is new and is the one that answers "do the routes
actually use it". It builds the app with the Postgres backend selected
IN THAT PROCESS ONLY, in a scratch namespace deleted either side.

### Waiting on Jonathan

**The import has not been run.** Its dry run is clean -- 808 rows to
insert, 0 differ, prose already identical, 28 sections to mark
commissioner-edited -- and the `--apply` run was refused by this
session's permission classifier. It needs to be run deliberately:

```
.venv/Scripts/python.exe scripts/import_editorial_state.py
.venv/Scripts/python.exe scripts/import_editorial_state.py --apply
```

### Known gaps, named rather than reclassified

- **`about_save`**: the About page's copy is still a file and is the
  last authoritative prose outside the store. A hosted Desk could not
  edit it. The blocker is that a `ProseKey` is (league, season, issue,
  section) and a site-wide page has none of those.
- **Research beyond the rough draft**: PREP, AUTHORING, themes and
  outline are read by screens that only display them, and can follow the
  same port when the hosted Desk needs them.
- **`issue_build`**: resolved as operational and out of hosted scope.
  Everything it writes is recomputable and it is a step in a Claude Code
  session that already needs the repository on the machine.

## Commissioner Portal, tranche 5B — the cloud transaction (2026-09-08)

**Status: NO CUTOVER. The filesystem is still authoritative and
`LEAGUEPAGE_PROSE_BACKEND` is still unset. `migrations/0006` is applied
and verified live; `EditorialStore` exists and is proved against the real
database; no route uses it yet. Nothing published, nothing deployed,
`.env` untouched.**

### What shipped

- **`migrations/0006_editorial_state.sql`**, applied by Jonathan and
  re-probed rather than assumed. Every check passed: three tables, four
  columns, primary keys, indexes, RLS enabled AND forced, one
  `commissioner_all` policy, no anon grant, and the PUBLIC execute grant
  on `app_is_commissioner()` finally removed.
- **`leaguepage/editorial_state.py`** — the metadata one prose action
  writes, behind a narrow port, with a SQLite adapter over `Storage` and
  a Postgres adapter that runs on a cursor somebody else owns.
- **`leaguepage/editorial_store.py`** — the transaction owner. Routes
  express intent; the backend decides what a transaction is. On Postgres
  a whole Commissioner action is one transaction.
- **The authorization boundary, asserted rather than inherited.** Every
  Postgres action runs `set local role authenticated` carrying the
  signed-in Commissioner's email, so `commissioner_all` evaluates on the
  half of the application that writes. An action with no actor raises
  rather than silently running as the owner.

### Proved against the live database

`tests/test_editorial_store.py`, **39 passed, 0 skipped** with the live
opt-in. Fault injection at every seam:

| seam | Postgres | filesystem |
| --- | --- | --- |
| provenance write fails | neither half survives | prose survives, undescribed |
| prose-state write fails | neither half survives | prose survives, undescribed |
| matchup write fails | neither half survives | prose survives, undescribed |
| proposal retirement fails | **neither half** | target moves, proposal stays |

Plus: a stale save changes nothing at all on either backend; two writers
from the same version and only one wins; approve-then-save leaves the
approval recording what it covered, which is what makes the signature
comparison work.

### Why there is no cutover

**27 of 35 authoring routes still write authoritative SQLite with no
cloud path.** Eight touch prose and could be wired to the store today;
the rest write `takes`, `story_decisions`, `award_decisions`,
`power_rankings`, `team_names`, `matchup_state`, `issues`,
`force_flow_notes` and `sync_snapshots`. Those tables exist in Postgres
and have no caller. A hosted Desk that cannot record an award decision is
not a hosted Desk.

`scripts/editorial_state_diff.py` is new and read-only: **726 authoritative
local rows, 0 in the cloud.**

### Two live findings

- **Migration 0003 has never been applied.** `takes` is missing all
  twenty columns it adds. Tranche 4 reported 0003 as applied and was
  wrong: the probe checked table presence, and `takes` has existed since
  0001. `scripts/verify_supabase_schema.py` now checks live COLUMNS as
  well as tables, so this class of miss cannot recur.
- **PostgREST's schema cache is pinned.** It sees every table from 0001
  and none created since, while all of them exist. A manual reload did
  not move it. Impact today is nil -- no data flows over PostgREST -- and
  the verifier now says so instead of guessing.

## Commissioner Portal, tranche 5A — atomic local mutations (2026-09-07)

**Status: local crash-consistency substantially improved, hosted-safe
still NO for every authoring route, and that is the intended outcome.
No cutover, no Supabase mutation, no 0006, no publication, no deployment.
`LEAGUEPAGE_PROSE_BACKEND` unset; the filesystem is still authoritative.**

### What changed

- **`Storage.transaction()`** — a depth-counted scope. Inside it, mutating
  methods stop committing on their own; the outermost scope commits once
  or rolls the whole thing back. Outside it, nothing changed. A body that
  swallows its own failure gets `TransactionAborted` and a rollback rather
  than a quiet half-commit.
- **Universal content-bound approval.** `module_signature()` gives every
  approvable module one canonical signature (CTP's composite, Power's
  saved entries, prose for everything else) and `module_approved()` means
  *he approved it AND what is there now is what he approved*.
- **Staleness is derived.** `_invalidate_approval`, `_mark_changed`,
  `_stale_key` and `_stale_sections` are deleted, along with the
  `approval-stale:` rows in `meta` and the raw `LIKE` scan that read
  them. The net change to `desk_editor.py` is **-20 lines**.
- **Three approve paths, not one.** The editor, the Lowdown screen and
  the issue builder each have an Approve control and each wrote a bare
  boolean. All three now sign through one helper. Found by the
  publication tests, not by reading.
- **`matchup_state.covered_sha`** records what each preview said when CTP
  was approved over all of them — so a card can name the preview that
  moved. Not a per-preview approval; CTP still has exactly one.
- **Proposal recovery.** A proposal whose text is already the section's
  text is recognised and shown as *already accepted*, with a button that
  only clears the file. Retirement is idempotent and no evidence is
  deleted to hide the ambiguity.
- **`REVISION_REQUESTS.md` is derived.** SQLite is authoritative for the
  queue; the file is regenerated on every change and again on Issue Room
  load, so a crash leaves it stale and the next page load repairs it.

### Fault injection: before and after

Same tests, opposite outcomes, all asserted on a **restarted** app.

| seam | before 5A | after 5A |
| --- | --- | --- |
| save | new text + approval still valid | new text, approval **not** valid: its signature does not describe it |
| restore | same | same protection |
| replace with my copy | section empty, still claims a machine wrote it | the authorship claim does not survive the text it described |
| accept proposal | proposal offered again, silently | recognised as already accepted; recoverable, not atomic |
| request rewrite | DB and file disagree, both look authoritative | DB is authoritative, file is derived and self-repairing |
| provenance | claimed nothing (already correct) | unchanged — it was the model |
| 409 save | nothing changed | nothing changed |

New: a fault at the **first** metadata write and at the **last** behave
identically, because the transaction is the unit either way.

### Commit counts

One fully coupled save is now **two** transaction owners, not five
transactions: one commit for the repository writing prose and its
revision, one for the route writing everything that describes it. The
second is exactly what 5B collapses into the first.

### A behaviour change worth knowing about

**A correction now requires re-approval.** Under the old boolean a
correction could republish changed words under the approval that covered
the words it replaced — the same failure as the crash case, arriving
through a different door.

### Legacy approvals

An approval with no signature predates signatures: we know he clicked, we
do not know what it said. For an editable issue that is not evidence
about the current text, so it reads as not-currently-approved. Published
snapshots are immutable files and never consult this. The two live CTP
approvals are in exactly this state.

### Route table

44 routes, unchanged in scope. The table now carries SQLite transaction
owner, content-signature protection, remaining filesystem dependency,
**locally crash-consistent** and **hosted-safe** as separate columns.
34 of 35 authoring routes are crash-consistent (accept proposal is the
exception, and says why); **0 of 35 are hosted-safe**.

## Commissioner Portal, tranche 4 — Supabase live validation (2026-09-06)

**Status: validated, populated, NOT authoritative.
`LEAGUEPAGE_PROSE_BACKEND` is still `filesystem` and the filesystem is
still the source of truth. The manual gate is complete — Jonathan applied
migrations 0001/0002/0004/0005 and seeded the allowlist — and everything
downstream of it has now been run against the real database. No
publication, no deployment, no snapshot touched, `.env` unmodified.**

The tranche was scoped to decide whether Postgres prose could become
authoritative. Prose itself is proved end to end. The answer is still no,
because a Commissioner click is not only prose, and that half has not
moved. Outcome B stands, now on live evidence rather than on reading.

### Live schema, re-probed rather than assumed

All four migrations applied. 18 tables, every one with RLS **enabled and
forced**, exactly one `commissioner_all` policy, no anon grant, an
`authenticated` grant. `sections` is keyed
`(league_slug, season, issue_key, kind, section)` — 0005 landed — and
`jobs`/`job_events` carry the full 0004 lease columns. `app_commissioners`
holds one row and it matches `LEAGUEPAGE_COMMISSIONER_EMAILS` exactly.

`change_inbox` is the *name* of migration 0002, not a table it creates;
the earlier report listed it as missing and that was my error.

Two live findings that were not in the migration's intent:

- **PostgREST's schema cache is stale.** `job_events` and `sync_snapshots`
  answer PGRST205 over the API while direct SQL shows both present.
  `NOTIFY pgrst` does not reach PostgREST through the connection pooler.
  Remedy is one click: Dashboard → Settings → API → Reload schema cache.
  Low severity — no data flows over PostgREST, `supabase_client` does
  authentication only — and `scripts/verify_supabase_schema.py` now names
  both possible causes instead of pointing at the wrong migration.
- **`revoke all on function app_is_commissioner() from anon` is
  ineffective.** PostgreSQL grants EXECUTE to PUBLIC by default and
  revoking from `anon` does not remove that. Nothing leaks: the function
  returns a boolean about the caller's own JWT, and anon has no JWT. The
  one-line fix is queued in the next tranche.

### RLS, proved from the application's roles

The DSN connects as `postgres`, which carries `BYPASSRLS`. A select on it
proves nothing and was not used as proof. Each probe assumed an
application role inside a rolled-back transaction — `set local role`, with
the JWT claims PostgREST would set — because RLS is fully in force for an
assumed role.

| caller | read `sections` | insert into `sections` |
| --- | --- | --- |
| `anon` | refused, 42501 | refused, 42501 |
| `authenticated`, not allowlisted | 0 rows | refused, policy violation |
| `authenticated`, allowlisted | **34 rows** | permitted |

Same query, same role, different JWT email. The anon half was confirmed
independently over PostgREST with the publishable key, which is the real
transport.

### Prose: proved end to end against the real database

| step | result |
| --- | --- |
| Postgres contract tests | **15 previously skipped now execute; 49 passed, 0 skipped** |
| import dry run | 34 create · 0 replace · 0 identical · 0 conflict · 0 postgres-only |
| import applied | 34 created |
| import re-run (dry and applied) | 0 create · 34 identical — idempotent |
| `prose_tool verify` | same=34 · filesystem-only=0 · postgres-only=0 · content-differs=0 |
| export to a fresh tree | 34 files · 0 differ · 0 missing in either direction |
| assemble every issue on Postgres | **27/27 module hashes identical** |
| render a preview on Postgres | **101 HTML files byte-identical**, privacy clean |
| workspace QA on Postgres | identical — 4 issues, 0 blockers, 5 warnings |

With a negative control, because "identical" is also what a backend
silently reading the same files would produce: the Postgres run was
repeated against a copy of the editorial tree with **all 34 prose files
emptied**. The filesystem backend's output changed; the Postgres
backend's did not.

**One real bug, findable only here.** `ProseConflict` is a sibling of
`ProseError`, not a subclass, and `_tx` re-raised only `ProseError` — so
every optimistic-concurrency refusal on Postgres surfaced as *the backend
is unreachable*. The Desk would have shown a stale save as an outage and
never reached the conflict screen. Four contract tests caught it the
moment they could run. Fixed.

**Backups** (kept out of git): SQLite copied and read back clean, 34 prose
objects exported, a manifest of 34 prose hashes and 9 snapshot hashes.

### What the import did not carry

| | Postgres | SQLite |
| --- | --- | --- |
| `sections.state` = `commissioner-edited` | 0 | **28** |
| `prose_revisions` | 0 | 650 |
| `issue_modules` (approvals) | 0 | 50 |
| `matchup_state` | 0 | 13 |
| `issue_revision_requests` | 0 | 1 |
| `issues` | 0 | 4 |
| `takes` | 0 | 3 |

`sections.state` is the sharpest. The column **exists** in Postgres and
holds exactly what `section_prose_state` holds in SQLite — and nothing
writes it, because `desk_editor` calls `s.set_prose_state()` against
SQLite while the repository writes only `content` and `version`. After a
cutover the Desk would report all 28 sections he wrote as generated
drafts. The gap is a caller, not a table.

And the approval that is done correctly is not in use: `approved_sha` is
null on both live CTP approvals, which were granted before the signature
existed and are grandfathered. Today no approval anywhere is actually
content-bound.

### The cutover decision: filesystem stays authoritative

Full reasoning in `docs/DECISIONS.md` (2026-09-06); the map is in
`docs/COMMISSIONER_PORTAL_ARCHITECTURE.md` under *The cutover boundary*.
In short: every editor operation but *request rewrite* writes prose **and**
editorial metadata in a second database with no shared transaction.

Two deterministic breaks were identified. One is fixed here:

- ~~**History and Restore read `prose_revisions` out of SQLite directly.**~~
  **Fixed.** Four call sites went around `ProseRepository`, which already
  had `history()` and `revision()` that nothing called. Invisible under the
  filesystem backend, since that backend keeps revisions in SQLite; after a
  cutover the History panel empties and Restore has nothing to restore. The
  counts are now one `revision_counts()` call for a whole issue instead of
  one connection per card, so the editor page also got faster.
- **An ordinary approval is a flag, not a signature.** Unfixed, and the
  blocker. `issue_modules.approved` is a boolean cleared by the save route
  *after* the prose write. Common Tactical Picture does it correctly with
  `approved_sha` — and that column does not exist in the Postgres schema.

`tests/test_schema_parity.py` is new and static (no database, no network).
It compares `storage.SCHEMA` plus the additive columns against
`migrations/*.sql` and declares every gap with its reason. It found three
missing tables (`section_prose_state`, `prose_provenance`,
`force_flow_notes`) and four missing columns, of which `issue_modules.
approved_sha`, `issues.theme` and `matchup_state.revision_requests` are
real and `issues.source_path`/`published_path` are deliberate.

### Hosted-beta readiness

**PASS** verified working in the shape it ships · **READY** built and
tested, waiting on a gate · **MANUAL** waiting on Jonathan · **BLOCKED**
needs work or a prerequisite · **DEFERRED** deliberately out of scope.

| area | status | basis |
| --- | --- | --- |
| Auth / RLS | **MANUAL** | RLS forced and verified refusing anon on all 16 live tables. Allowlist, OTP exchange and the private-route audit are green. Blocked only on the `app_commissioners` seed, which needs owner rights. |
| Prose | **READY** | One contract, two backends. 32 contract tests green on the filesystem; 13 Postgres ones BLOCKED on `DATABASE_URL`. Import is dry-run until told otherwise; verify never prints prose. |
| Concurrency | **PASS** | Enforced on every write path. A save that names no version is refused; 409 carries both versions and the stored text; nothing merges. Proved on the live filesystem backend. |
| Durable jobs | **READY** | Leased rows, heartbeats, atomic claim, four-source recovery — all exercised locally. `0004` is written and **not applied** to Supabase. |
| Other editorial state | **BLOCKED** | Seven tables/prefixes must commit with prose and do not. Three have no Postgres table. This is tranche 7. |
| Research inputs | **BLOCKED** | Two unrecomputable shapes, and both decide more than they look like they decide: `rough-lowdown.md`'s existence decides workflow status *and* whether provenance claims AI assistance. Proposal is one `research_artifacts` table. |
| Serverless filesystem writes | **BLOCKED** | `REVISION_REQUESTS.md` is rewritten inside the proposal action; `reset-generated`, `_ai_help_present` and `lowdown_state` read research files from disk. |
| Private Vercel config | **MANUAL** | Project not created, env vars not set. |
| Publication worker | **DEFERRED** | Out of scope by instruction. The build reads SQLite and `editorial/`; publication stays local and approved. |

### Auth residual, closed

Three separate questions, not one roadmap item. `_EPHEMERAL` already fails
closed when auth is required. `_LOGIN_ATTEMPTS` throttles an allowlist of
one address in front of Supabase's own OTP limit, and a shared counter
would buy a round trip and no security. `_USED_LOGIN_JTI` guards the only
real property — single-use redemption — on a path a hosted Desk never
takes, because a link is minted only when Supabase is *not* configured.

Fixed by enforcing that invariant instead of relying on it: a Desk with
`auth_required()` and no OTP provider refuses to mint a local magic link,
logs why, and returns the identical reply a stranger gets. One condition,
no infrastructure.

### Gates (code-only; live gates blocked, not failed)

| gate | result |
| --- | --- |
| pytest | see the closing note below |
| Postgres contract tests | **SKIPPED** — `DATABASE_URL` unset, by design rather than by failure |
| live Supabase validation, import, parity, cutover proofs | **BLOCKED** on the manual gate |

### The route audit, and killing the process mid-click (2026-09-07)

The cutover analysis had been built from nine editor routes. **The Desk
registers forty-four mutating routes.** Two new suites close that:

- `tests/test_hosted_mutation_audit.py` — drives each route with
  sqlite3's trace callback installed, recording every INSERT/UPDATE/
  DELETE by table, the COMMIT count, every file written inside the
  editorial tree, and every repository write; compares each against a
  declared claim; and fails if a registered mutating route is
  undeclared. **44 declared, 4 safe for hosted execution, 35 of 35
  authoring routes unsafe.**
- `tests/test_crash_between_coupled_writes.py` — arms a fault at one
  Storage method, drives the route, then discards the app and rebuilds it
  against the same database. Every assertion is on the restarted Desk.

What the fault injection showed, on a restarted process:

| seam | result |
| --- | --- |
| save, die before `set_prose_state` | new text stored, **approval survived**, no signature to detect it |
| restore, same seam | same |
| replace with my copy | section empty, provenance still claims a machine wrote it |
| accept proposal | accepted text in place **and the proposal still offered** |
| request rewrite | database has both requests, `REVISION_REQUESTS.md` has one |
| provenance | **claims nothing** — origin `unknown`. The pattern to copy |
| a refused (409) save | nothing; the seam is never reached |

And the structural finding underneath all of it: **`Storage._cursor()`
commits after every mutating method**, so no route is atomic today even
within SQLite. That is now step 0 of the next tranche, and it is fixable
on this machine without touching Postgres.

The full table is in `docs/COMMISSIONER_PORTAL_ARCHITECTURE.md`.

### Running the live tests

`tests/conftest.py` strips `DATABASE_URL` from every test, deliberately:
the suite must behave the same on a machine with credentials and one
without, and nothing should reach a live database because someone has a
`.env`. That also made the Postgres contract tests unrunnable rather than
merely skipped, so there is now an explicit second name:

    LEAGUEPAGE_TEST_DATABASE_URL="$(...)" pytest tests/test_prose_repository.py

Those tests write only to `__contract__/1900/week-99` and delete that
namespace either side of every test, so a killed run leaves nothing.

### Still waiting on Jonathan

One click, low priority: Dashboard → Settings → API → **Reload schema
cache**, so PostgREST can see `job_events` and `sync_snapshots`. Nothing
depends on it today.

## Commissioner Portal, tranche 3 — prose repository (2026-09-05)

**Status: 1,354 tests green (15 skipped: 13 are the Postgres contract, which
cannot be reached from this machine), real-data parity proved against the
pre-refactor commit, build clean, both privacy audits clean. Nothing
published, no snapshot touched, and the authoritative prose store is still
the filesystem. No cutover was performed and none will happen by itself.**

The application no longer knows that prose is a Markdown file.

- **`leaguepage/prose_store.py`** — `ProseKey(league, season, issue, kind,
  name)`, `Prose`, the `ProseRepository` protocol and the filesystem
  backend. Four kinds: `section`, `matchup`, `proposal`. One path builder
  where there were six, including the containment check only one of them
  used to do.
- **`leaguepage/prose_postgres.py`** — the same contract over the
  `sections` table. Writes are one guarded statement
  (`update ... where version = %s`); prose and its revision are one
  transaction. `migrations/0005_prose_keys.sql` adds the `kind` column it
  needs. **Never exercised against a live database:** `DATABASE_URL` is
  unset here, so its behavioural tests skip and only its SQL shape is
  pinned. That boundary is untested and is named as such.
- **Optimistic concurrency, made real.** The old check was
  `if base_sha and base_sha != current`, so a client that sent nothing
  overwrote whatever was there. Autosave may no longer write blind; a
  refusal returns 409 carrying the version he had, the version stored, and
  the stored text. The room shows both and he picks. Nothing merges.
- **Backend selection** via `LEAGUEPAGE_PROSE_BACKEND` (default
  `filesystem`), fail-closed, reported by `/health`.
- **`scripts/prose_tool.py`** — inventory, export, import (dry run by
  default), verify (nonzero on mismatch, and it never prints prose).

Measured, not asserted:

| check | result |
| --- | --- |
| assembly vs commit `7356f57` | 27/27 module hashes identical |
| export round-trip | 35/35 prose objects identical |
| published snapshots | 9 files, hashes unchanged |

Deliberate limits, so they are not mistaken for oversights:

- **The filesystem is still the source of truth.** Changing it is a
  supervised operation, not a side effect of pulling main.
- **Research stayed out.** Briefs, prep, command briefs and generated
  packets are evidence, not publication state. The architecture doc
  classifies each for the cloud tranche; only two shapes
  (`themes/outline/rough-lowdown.md`, `commissioner_notes.md`) will need a
  durable store, because they arrive from outside the Desk.
- **Four CLI correction scripts still edit Markdown directly.** They now
  refuse to run unless the filesystem is authoritative, so they cannot
  create a split brain; they would need migrating to be useful after a
  cutover.
- **Auth is still process-local** (`_LOGIN_ATTEMPTS`, `_USED_LOGIN_JTI`,
  `_EPHEMERAL`). Unchanged by this tranche and still a hosted blocker.

## Commissioner Portal, tranche 2 — durable jobs (2026-09-05)

**Status: 1,317 tests green (2 skipped; 30 new), migration verified against the
real 24MB database (additive, 3ms, no row count moved). Nothing published,
nothing deployed, no snapshot, no revision and no Commissioner prose
touched. No Supabase migration applied: `0004` is written and waits for
Jonathan.**

Job state moved out of module globals and daemon threads into rows. Why it
mattered: `scripts/launch_desk.py` runs uvicorn with
`reload_dirs=[leaguepage/]`, so editing any file in the package restarted
the Desk, discarded every running job's state, and left the
`npx vercel deploy` it had spawned running against production. Full
reasoning in DECISIONS; the architecture doc has the table of pieces.

What shipped:

- **`leaguepage/jobs.py`** — the control plane. `Job`, `JobEvent`,
  `JobSpec`, the `JobRepository` protocol, and `SQLiteJobRepository`.
  Leases (`claim` is one guarded UPDATE; every other write checks
  `lease_owner`), an append-only `job_events` table folded into the stage
  list the browser renders, idempotency keys held only while a job is
  live and enforced by a partial unique index, and `target_revision`
  binding a publish to the revision its snapshot froze.
- **`leaguepage/job_runner.py`** — the executor seam. Four stage outcomes
  (ok, hard failure, soft failure that keeps going, skip), a heartbeat
  thread so a six-minute deploy keeps a ninety-second lease, and a rule
  that a stage the log says succeeded is never run again.
- **`leaguepage/job_recovery.py`** — what a lost job actually did, from
  the event log, the checkpoints, the publish log file and production, in
  that order of proof. Four verdicts. It reports and never re-runs.
- **Sync and Publish migrated**, keeping every editorial meaning: the
  correction-note refusal, the unchanged-text no-op, `deploy_state`,
  `_mark_shipped_revisions`, the log redaction, the process tree kill.
  Publish additionally records `deployed-unverified` the moment the
  deployment goes out rather than when the job ends.
- **`migrations/0004_durable_jobs.sql`** — brings the Postgres placeholder
  from `0001` to the same shape, RLS forced, `anon` granted nothing.
  Registered in `verify_supabase_schema.py`.

Deliberate limits, so they are not mistaken for oversights:

- **Nothing auto-resumes.** Resumption is safe (completed stages are
  skipped) but no caller claims a job a second time. Recovering a lost
  publish means a person reading the finding and pressing the button, and
  the snapshot stage's unchanged-text branch already makes that a no-op
  rather than a second revision.
- **The worker is still a daemon thread** in the Desk process. A killed
  process still abandons work; the difference is that abandonment is now
  visible within ninety seconds instead of invisible forever.
- **The database was not switched to WAL.** That is a persistent change to
  a populated file. Per-connection `busy_timeout` and `BEGIN IMMEDIATE` on
  writes close the read-then-write window that actually bites here.
- **Auth rate limiting is still process-local** (`auth._LOGIN_ATTEMPTS`,
  `_USED_LOGIN_JTI`, `_EPHEMERAL`). It is the remaining piece of the old
  "jobs are process globals" blocker and belongs with identity, not jobs.
- **`jobs` is not in the export bundle.** `AUTHORITATIVE_TABLES` in
  `scripts/export_commissioner_state.py` is for state no sync can rebuild;
  job history is operational and is purged at 30 days / 50 jobs per type.

## Commissioner Portal, tranche 1 (2026-09-05)

**Status: 1,284 tests green (2 skipped; 62 new), build clean, both privacy audits clean, responsive at
320-1920. Nothing published, nothing deployed, no snapshot or Commissioner
prose touched.** Target architecture and the manual gates:
`docs/COMMISSIONER_PORTAL_ARCHITECTURE.md`. Ranked tranches: ROADMAP.

Measured before the work: a weekly cycle touched 13 distinct Desk pages and
asked for 14 approval clicks on a Disco week (8 sections + 6 previews), with
the editor at 175KB in one column.

What shipped:

- **Canonical preview.** `site_build.preview_snapshot()` builds an
  unpublished issue in snapshot shape; the Desk renders it through
  `public/issue_page.html` (`desk/canonical_preview.html` fills the new
  `private_toolbar` block). `templates/desk/full_preview.html` is deleted and
  `tests/test_preview_parity.py` stops it coming back. Assets come from
  `/commissioner/preview-assets/`, whose CSS is byte-identical to
  `dist/assets/<league>.css`.
- **Issue Room** at `/commissioner/{league}/{season}/issue/{key}/room`:
  sticky header, section rail with state tokens, one section in the centre,
  Preview/Research/QA beside it, publish drawer posting to the existing
  `publish-start`. Shares `desk/_section_card.html`, `static/desk-editor.js`
  and `_add_publication_state` with the long-form editor, which stays live.
  The Desk's next-action links now open the room.
- **CTP single approval.** `issue_builder.ctp_signature()` /
  `ctp_approved()`, `issue_modules.approved_sha`. Previews are written or
  not; the section is approved once and goes stale automatically.
- **WritingPacket** (`leaguepage/writing_packet.py`): one structured brief
  per section, four delivery modes, path redaction. Wired into
  `/edit/claude-prompt?to=claude|chatgpt` through `handoff()`, which picks
  an envelope rather than a set of facts: paths for Claude Code, the packet
  inline for ChatGPT. Both section cards carry both buttons. No paid API.
- **One cockpit per league** on the Desk home, replacing the mission card
  plus a second card that repeated it. Answers what week, when synced, what
  is live, what needs him, what would block publishing, and what to do
  next, with the standing screens as a quiet link row.

Known and deliberate: Surfeit Week 1's composed CTP now differs from its
published snapshot by exactly the two inline provenance lines added in the
previous tranche. That is a correction to ship when he chooses, not a
regression here; Disco Week 1 composes byte-identical.

## Provenance tranche (2026-09-05)

**Status: 1,229 tests green (2 skipped), build and both privacy audits clean, responsive QC at
320/375/430/768/1024/1440/1920 with no horizontal overflow. Nothing pushed,
nothing published; no Commissioner prose or snapshot touched.**

The canonical model (also in DECISIONS):

    AI-generated                              origin ai, exact baseline
    AI-generated · Commish edited             origin ai, hash differs
    Automatically generated                   origin deterministic, exact
    Automatically generated · Commish edited  origin deterministic, edited
    Commish-written                           origin commissioner
    Commish-written · AI-assisted             origin commissioner, AI help recorded

Origin is structural. Editing does not erase origin. Exact reset restores
the exact state. The edit percentage is descriptive, Desk-only, never an
authorship inference. Matchup previews are Commissioner-written by product
rule. AI research/writing help is tracked on its own axis.

Where it lives: `leaguepage/provenance.py` (classify, record,
mark_commissioner, note_assistance, changed_from_baseline, desk_line,
inline_html, section_state, public_shape), four new columns on
`prose_provenance` (origin, assistance, baseline_text, event; the baseline
is private and never enters a snapshot), `templates/public/_provenance.html`
(replaces `_ai_provenance.html`; classes `.prov`, `.prov-mark`,
`.prov-label`, `.prov-detail`), and the Desk (`desk_editor.py`): origin is
settled on save (ROUGH DRAFT marker present before the first edit = AI
origin; empty section = his), proposal accept = AI origin, discard = AI
assistance, reset to a marked rough draft = AI origin, "Replace with my
copy" (`/edit/replace-origin`) = the one deliberate origin change, ranking
notes = Commissioner-written Peer and Near-Peer. The CTP parent badge and
`refresh_ctp` are gone: each preview carries its own line inline under its
heading, the optional intro its own. The matchup authoring contract in
`matchup_packet.py` now sends Claude's draft to `proposals/matchup--<slug>.md`.

Standing tabs: Force Flow, the Model Board and the team briefings say
"Automatically generated" under their headings. Retroactive: the backfill
(`scripts/backfill_provenance.py --apply`, run once) recorded AI origin for
the eight sections whose earliest saved revision carries the marker
(Surfeit draft custom/draft-capsules/hardware, four Surfeit week-01 matchup
keys of which two are current, Disco draft custom). Every other section,
Disco Week 1 included, has no known author and no label; published
snapshots carry no provenance and stay unlabelled and untouched.

Deliberately unlabelled: text pasted from outside the system, research done
in another window, an unresolved proposal nobody acted on. What the system
cannot see it does not claim.

## Publish pipeline fix (2026-09-05 morning)

The Disco Week 1 publish of 2026-09-04 evening deployed (dpl_Fe6g8iSMeUPShzuuEtkAea9QqcJc,
live and answering 200 on /, /disco/ and /disco/2026/week-01/) but its verify
stage failed one second later without logging why. The morning republish was
refused at the snapshot stage because the Fades and one matchup draft had
changed since; the Desk had no correction path. Now: failures are logged,
verification retries (6 x 5s) and records HTTP codes, the deploy-state record
distinguishes deployed / deployed-unverified / deploy-failed / never-deployed
and keeps the prior record when a job dies before the deploy stage, and the
publish page shows "Text since publication: changed" with a required
correction note that freezes `week-01.r2.json` beside the untouched original.
The wrong "deploy failed 10:35" record in the local DB was corrected by hand
to the verified truth. The first correction (r2, "League title fixed") then failed the build's
privacy audit on "the commish" in his own prose: the author's own aliases are
now a byline (exempt), QA and the build audit share one case-insensitive
matcher, and the real build passes with r2. **Nothing was published or deployed by Claude; the
correction note and the click are Jonathan's.** `published/disco/2026/week-01.json`
is still untracked in git and is the record of what shipped; commit it.

Later the same morning: the publish page now says what is live rather than
how the last job ended. Deploy records carry the revision they shipped, a
deploy marks every issue whose latest revision it carried (one Vercel deploy
is the whole site), unchanged text never fails (a leftover note is ignored
with a line saying so), and "DISCO CHAT updated 9 hours ago" sits at the top
of the publish page and on the Desk home cards (`publish_jobs.last_public_change`,
`Storage.list_meta`). The Force Flow morning loop is explored in ROADMAP,
not built. As of this note production carries Disco week-01 rev 1 and the
old masthead; rev 2 and the masthead ship with the next Disco deploy.

## Overnight editorial pass (2026-09-04)

**Status: 1,175 tests green (2 skipped; 43 new), public build 102 pages and privacy-clean, repo audit
clean. Nothing pushed, nothing deployed, nothing published.** Disco Week 1
stays published and its snapshot is byte-identical (sha256 485bee4e…, mtime
2026-09-04 21:39); Surfeit Week 1 stays `generated`. No Commissioner prose
was touched; the only new file in an issue directory that is his to act on
is `editorial/2026/disco/week-01/CORRECTION_CANDIDATE.md`.

Both Week 1 issues were read as a subscriber first. The defects were between
sections, not inside them, so the work went into checks and a brief rather
than new sections:

- **Editorial Command Brief** (`leaguepage/command_brief.py`): one private,
  deterministic page per issue (TOP STORIES, MATCHUPS TO WATCH, MARKET /
  ROSTER MOVEMENT, SOURCE DISAGREEMENT, CONTINUITY, EDITORIAL COLLISIONS,
  DATA WATCH, plus a statuses-only SCORECARD). Written to
  `COMMAND_BRIEF.md` in the issue directory (gitignored) by every research
  refresh and by its Desk page,
  `/commissioner/{league}/{season}/issue/{key}/brief`, linked from the
  workspace. Its top stories open `lowdown/PREP.md`.
- **Cross-section coherence** (`leaguepage/coherence.py`, wired into pubqa
  as the `coherence` category, warnings only): wrong-format advice (1QB copy
  in a Superflex paper and the reverse), raw Sleeper team names in copy,
  player attributed to the wrong roster (structured: callsign or team name
  after the player, inside the same sentence), out-designated players
  written up as available, one player carrying three or more sections, and
  paragraphs shared word-for-word with the other league's issue (research
  lanes only; the Lowdown and custom sections are his, written once for
  both papers).
- **Matchup writer brief** (`matchup_research.py`, `ghost_briefs.py`): byes
  and out-type players first in availability; weakest slot and same-position
  lineup calls from reference rank (never a projection); how each side was
  built (goes quiet from week 4); open takes and receipts touching either
  side.
- **NFL schedule** (`leaguepage/nfl_schedule.py`, `refdata/nfl/
  schedule_2026.json`): byes per week from the nflverse 2026 schedule,
  exported once from Fantasy Bot's cache. Absent schedule reads as unknown.
  No runtime dependency on Fantasy Bot.

Week 1 before and after, per league (pubqa on the assembled issue):

- Disco Week 1 (published): the HEAD checks reported nothing. The new
  checks report 5 warnings, all real: Hardware calls a team "Stafford&Son"
  (and "George & Friends", a name no roster carries, which only a team-name
  history could catch structurally); the CTP preview writes Josh Jacobs
  (Sleeper status NA, benched) as leading a room; two Fades sentences give
  1QB advice; Amon-Ra St. Brown carries three sections. All in the
  correction candidate. Nothing applied.
- Surfeit Week 1 (unpublished): 4 warnings: two Tracks sentences give
  Superflex advice in a 1QB league; Amon-Ra St. Brown and Bucky Irving each
  carry three sections. The pre-existing two proposals are still pending.
  No new proposals were written; the brief and the checks are the
  proposals.

Both briefs on real data: construction stories are capped at two and skill
positions only, Questionable tags are limited to top-two rooms and four
lines, special-teams rooms never make a story or a mismatch, and moves the
Commissioner selected on the Story Board appear in MARKET whether or not a
flag fired.

Deferred (ROADMAP, Tier 1 follow-ups): a second reference source for
disagreement; team-name history on sync; per-league angles to stop
Tracks/Fades reusing national-source paragraphs across both papers.

## Product evolution run (2026-09-03)

**Status: real build clean, repo audit clean, 100 pages, 872 tests green,
deployed and verified in production.**

Ten read-only recon agents audited the Commissioner workflow, the reader
product, editing, entertainment, fantasy analytics, the archive corpus,
mobile, accessibility, security and product strategy. Everything below was
verified against the code or the real database before it was acted on.

### BLOCKED — REMOTE AUTHORING

One item on the path was fixable without a secret and is now fixed: **CSRF
had no UI surface**, so `LEAGUEPAGE_AUTH_MODE=required` returned 403 on every
button in the Desk. The token now ships in a `<meta>` tag and
`static/desk.js` attaches it to every form submit and every same-origin
mutating fetch, centrally, so a new form or fetch cannot forget.
`tests/test_csrf_wiring.py` pins both halves. `/openapi.json` was also still
publishing the full private route map with the docs viewers off; it is off.

What still blocks remote authoring, in order, none of it doable from here:

1. **BLOCKED — REMOTE AUTHORING: seed `app_commissioners` in Supabase.**
   Run `.venv/Scripts/python.exe scripts/make_commissioner_seed.py` and apply
   the emitted SQL in the Supabase SQL Editor (or set `DATABASE_URL` in
   `.env` first and it applies itself). Verified 2026-08-31 as a hard
   boundary: `select` on that table with the publishable key returns 401, so
   no automation on this machine can do it.
2. **BLOCKED — REMOTE AUTHORING: create the private Vercel project** for the
   Desk and set its environment variables.
3. Code work that needs no secret and did not fit this tranche: prose
   repository cutover (a sections table replacing `editorial/**/*.md`),
   durable jobs (a `jobs` table replacing the `_JOB`/`_JOBS` process
   globals), and the 47 filesystem write sites a read-only serverless
   runtime rejects.

### Numbers the site published that its own models contradicted

- **The valuation stage switch was published as roster movement.** Player
  values change method at three played weeks; nothing compared stages, so
  seven of ten teams "moved" three or more places in a room on rosters
  nobody touched. Positional deltas now require both snapshots to have been
  measured the same way.
- **Playoff odds were printed as 0% and 100%** from a 2000-draw simulation,
  and rounded to a tenth of a point on a figure whose Monte Carlo error alone
  is a couple of points. `format_odds` says `<1%` and `>99%`.
- **The odds delta printed a percentage on the same page that refuses to show
  one** in the bands stage, because the snapshot never recorded the outlook's
  stage. It does now.
- **"The result moves a playoff berth"** fired on standings position and
  rendered beside a leverage model reporting a zero swing for two teams
  already in. Split into `Playoff Leverage` (a cutline) and `Seeding at
  Stake`.
- **One room was printed as both a team's strength and its concern.** `min`
  and `max` both return the first extreme element, so a team whose skill
  rooms rank alike got the same room twice. The board now says no room
  separates the roster, which is the honest version of the same fact.
- **"REACH, 244 picks early" in a 228-pick draft.** A reference rank past the
  end of the draft is `off_board` and carries no magnitude. The league's
  boldest picks and the consensus-style label are skill positions only, which
  flips one real team's label.
- **`weeks_played` is a count, not a week number.** One unsynced week put an
  already-played week inside "remaining" and re-simulated it against random
  opponents.
- "a loss ends it" for a team alive by arithmetic; "matters" for a swing of
  exactly zero; a rank measured after the fact described as "before the
  move"; a kicker add with no drop called routine churn by checking the adds
  against themselves; `recent_form` labelling every team with the league's
  window including one that played fewer weeks of it.
- Benchwarmer Memorial and Galaxy Brain nominated kickers, twenty lines from
  the bench-swap code that refuses to. Four awards were "strong" whenever
  they had any nominee at all.
- The Change Inbox read FAAB from `waiver_budget` only, so a 45%-of-budget
  claim was filtered out as a routine add/drop.

### Privacy

- **The publish gate and the build audit disagreed, with an irreversible step
  between them.** `pubqa` scanned handles and display names; the build audit
  scanned aliases too, and runs after the snapshot is frozen. A private first
  name in issue prose passed QA, became immutable, and only then failed the
  build. Both now scan the same set.
- Matching is case-insensitive and boundary-anchored, and reads page prose
  rather than stylesheets. That immediately caught **a real 2019 archive
  quote naming a manager by an alias, live on the Disco matchups page**;
  `history.py` now drops such a candidate and takes the next one instead of
  poisoning the build two stages later.
- The published-name subtraction tested containment against every team name
  joined together, so an alias sitting inside some *other* team's name was
  dropped from the scan everywhere. Measured at eleven candidates on live
  data, six of them first-name shaped.
- **`leaguepage/privacy.py` is one list for both audits.** They disagreed: a
  Supabase project URL or a Postgres connection string was blocked from
  `dist/` but committable to
  `main`, and an AWS key was the other way round. The repo audit now reads
  aliases and display names, subtracts published nicknames from the local DB,
  and covers `data/`, `backups/`, `dist/`, `PREP.md`,
  `commissioner_notes.md`, `.pem`, `.key` and the rest it was missing.
- The build copies only assets a page references, in shapes a public site can
  serve. That drops 176KB nothing asked for and closes the hole where a
  `.csv`, `.pdf` or `.db` dropped into `static/` shipped unexamined, since
  the audit skips file types it cannot read.

### New public surfaces

- **Seasons Past** — six seasons of Disco champions and last place, 2019 to
  2024, read out of the mastheads that recorded them. Sleeper reaches back
  one season; 2024 has no archived issue at all and survives only because the
  2025 mastheads carried it forward. Names link to team pages through
  CONFIRMED aliases only. Big Daddy AF stays out of both leagues, and The
  Surfeit correctly has no ledger.
- **Week N in numbers** — the five superlatives from the last completed week,
  with evidence. `weekly_awards.py` is 387 lines that reached no reader,
  because publishing an award means picking a winner and that is the
  Commissioner's job. These are facts, not verdicts; a test asserts no row
  ever declares a winner of anything, and the private nomination slate is
  untouched.
- **Reality Check** — the gap between a team's record and the record its
  scoring earned, in games, with the denominator named. Careful about the
  arithmetic trap: an unbeaten team cannot sit below its own all-play, so
  those rows get their own sentence rather than being called lucky.
- **My Team** — a reader picks a team once, in their own browser.
  localStorage only, no account, no network, clearable from the page that set
  it.

### Editing and reading

- 22 team pages each reprinted 95 words of methodology. The explanation now
  lives once on the page that owns the measurement, and the team page links
  to it: roughly 1,200 words removed with the provenance intact.
- The archive listed "2023 Disco Week 1" under a 2023 heading that was really
  2022, on 14 of 42 Disco issues. The masthead volume line agrees with the
  frontmatter, not the title, and the archive is source data nobody should be
  silently rewriting, so listings are labelled by the indexed season and week
  with the filed title beside them when it disagrees.
- Eleven matchup cards carried a "Scout view, computed, not the Commissioner"
  heading for one fact the page already states once above them.
- A team page told a reader who they play next and gave them no way to go and
  look at them. The opponent's name is now the link.
- The Commissioner's own capsule prose reaches the Peer and Near-Peer page.
  It was parsed, discarded, and the page rendered `None` into a slot that had
  been waiting for it, so a page whose entire subject is his judgment carried
  zero words he wrote.

### Mobile and accessibility

- `tabindex` appeared **zero times in the whole build**, so the columns past
  the fold of a 229-row draft board were unreachable without a pointer. Every
  scroll container is now focusable, labelled, and a real region.
- A rule written for editorial prose tables was also catching the site's own,
  making them `display:block` and voiding `scope` and `<caption>` on twenty
  of twenty-four while the wrapper meant to scroll sat inert.
- The team brief skipped h2 to h4 on 21 pages. Around 130 links stood between
  15 and 20 pixels tall. The team-strip border was 1.30:1 on a background
  1.09:1 from the page. Sorting reordered up to 229 rows and announced
  nothing.
- **The My Team shortcut rendered for everyone**, because every `display`
  rule on the page outranks the browser's own `[hidden]`.
- The Desk had no focus styles at all, no responsive rule on seventeen of
  twenty-one templates, a writing textarea at 14.7px that makes iOS Safari
  zoom on every focus and never zoom back, character-sized inputs pushing the
  ranking screen to 2.20x the width of a phone, and `<a><button>` nesting on
  Preview and Publish. The ranking screen and the editor are both 1.0x now.

### Commissioner's Desk

**Mission Control.** The Desk home answered nothing: a SYNC button and two
status words per league. It now computes the answer — how stale the data is,
how much is undecided and how much of that is above the noise floor, sections
approved out of included, what would refuse to publish, and one next action
naming the earliest step that is actually blocked. Suggesting "publish" while
four sections are empty is a button, not guidance. It reads and never
decides; a test enforces that.

### A class of bug nothing was looking for

A patch script written as a shell heredoc silently turned a regex word-boundary
escape into a literal backspace (0x08), three times in one session. The pattern
compiled, ran, matched nothing, and produced pages that looked plausible.
`tests/test_source_hygiene.py` now scans the tree for control characters — and
immediately found a **fourth**, in `pubqa.py`, from an earlier tranche: the
placeholder gate could not match a bare XXX marker and had not been able to for
some time. A regex that quietly matches nothing is the worst failure mode
available to a codebase whose entire discipline is refusing to publish claims
the data does not support.

### Closing the tranche (2026-09-04)

- **One stylesheet instead of ninety-eight copies of it.** The CSS was
  inlined into every document: 728KB of the build's 1.9MB of HTML, 74% of
  the bytes on the smallest pages, re-sent on every click through a
  fifty-five issue archive. It is one cached file per theme now
  (`templates/public/_site_css.html`, emitted as `assets/{slug}.css`).
  Total HTML fell from 1,916KB to 1,276KB; the Surfeit archive index went
  from 9,939 bytes to 2,951. The failure mode is silent and total, so
  `tests/test_stylesheet.py` checks the link resolves from every depth and
  a sweep of the real build confirmed all 97 league pages resolve theirs.
  The root league-select page keeps its own 25 lines: a third stylesheet
  for one page nothing else shares costs a request to save a kilobyte.

- **The prose-table rule was scoped to `.prose`.** It had been
  `section.module > div table`, which caught every table the site builds
  itself. Two invisible consequences: `display:block` stops a table being a
  table for assistive technology, so `scope="col"` and `<caption>` quietly
  stopped counting; and the table took the scrolling from the `.tablewrap`
  wrapper, which sat inert while carrying the focusable region. Verified in
  a browser: all 13 wrappers on the draft page scroll, all 13 tables are
  real tables, and the two editorial prose tables still get the treatment
  the rule was written for.

- **Static assets are copied only if a built page references them**, and
  only in shapes a public site serves. That kept `static/desk.js` out of the
  public build — it had been copied to `dist/assets/` on every deploy — and
  a 176KB logo nothing points at. The build warns about each skip rather
  than dropping it silently.

- **The My Team nav shortcut worked on one page.** It validated the stored
  slug by looking for a card, and the cards only exist on the home page, so
  it resolved there and was hidden on the other 96. Every page now ships its
  own league's slug list on the shortcut. Verified in production at three
  depths, in both leagues, with a stale slug and a live one.

- **Off-board picks carry no magnitude.** `off_board` was set in
  `enrich_picks` but `summarize_team`'s field whitelist dropped it and the
  `_dv.html` macro had no branch for it, so the label still quoted the
  number. Live now: Disco's biggest printed reach fell from 244 picks to
  141 in a 228-pick draft, Surfeit's from 131 to 48 in a 150-pick draft, and
  Surfeit's five "boldest picks" went from four kickers and defenses to five
  genuine skill-position reaches.

- **Tracks and Fades needed a real divergence.** `win_pct - ap_pct >= 0.2`
  is a property of the extremes: an undefeated team has a win percentage of
  1.000, so any all-play under .800 cleared it and a 70% all-play — elite —
  was nominated as a Fade for being elite. The same arithmetic made every
  winless team a Track. The all-play now has to sit on the wrong side of
  average, and the two numbers have to cover the same games; `record` is
  season-to-date while all-play runs through the previous week.

- **A rank with no score behind it.** `max(0, 250 - rank)` clips every
  player past the end of the reference board to exactly 0.0 — the same as no
  player at all. A room of those ties every other zero room and the stable
  sort orders them by roster_id. `positional_profile` now reports which
  rooms it actually measured (`rated`, read through `is_rated`), and the
  briefing, the scout view and the model board decline to name a room they
  cannot tell apart. Inert on real data; it fires where the board genuinely
  stops.

- **Lineup efficiency was inflated by ghosts.** A rostered player missing
  from the cached players dict has no position, so no slot takes him and he
  is left out of the optimal lineup. The `actual > optimal` guard caught it
  only when he was started; if he sat, a 25-point ghost turned a real 84%
  into a reported 100%. Both optimal-lineup docstrings also claimed an
  optimum that greedy flex filling does not guarantee — safe for both live
  leagues' slot orders, but that is a property of what Sleeper returns.

- **Test fixtures gained positions and a reference board.** `populate_league`
  left rosters empty and no synthetic player had a position, so most of the
  analytics ran their "nothing to say" branch under test while production ran
  the other one. `season.stock_rosters` and `season.synthetic_adp` fix that;
  `save_players` never overwrites a player a test set up itself.

- **The Desk rankings screen compared week 5 against August.** "Prev" was
  hardcoded to the preseason board. It is the previous board now, a new week
  seeds its ranks and tiers from it (marked unsaved until submitted, notes
  never carried forward), and "Approve all ready" calls the same per-section
  approve once per section rather than adding a second path to approval.

### 2021, reconstructed (2026-09-04)

`leaguepage/archive_results.py`. The archive states almost no results as
results — every Matchup Roundup block is a PREVIEW, written before kickoff,
and there are exactly two sentences of head-to-head prose in fifty-five
issues. But a preview prints each team's record and so does the next
week's, so the week between them is recoverable from the difference. That
gives **52 Disco games across weeks 1 to 13 of 2021**, a season Sleeper
cannot reach: the API goes back one prior season.

All 52 were re-derived by a separately written parser reading the raw
markdown. 52 agree, 0 disagree.

The design bet is that the failure mode is a **miss, never a wrong result**.
A game appears only when exactly one side gained a win and the other gained
a loss, and a week whose own headers contradict themselves is not used at
all — including the weeks either side, since they resolve through it. Each
known corpus defect is caught by a check that does not depend on noticing
that particular defect:

| defect (all live in the corpus) | what catches it |
|---|---|
| week 8 puts EMCO in two matchups | no team may appear twice in a week |
| week 13 types a record `(63-9)` | every record in week N covers N-1 games |
| week 8 writes odds `52-48` not `52/48` | records only come from inside parens |
| `PITCH` vs `Pitch` | case-folded canonical names |
| a proxy drafter appears as a team | week 1's `The Dude/Glory` header teaches the alias; the parser learns it from the corpus rather than being told who somebody is |

Weeks 7 and 8 are therefore absent, and the page names them and says why.
Standings rank on percentage because a dropped week leaves teams on
different game counts. **Winners only** — the previews carry records, never
scores, so the margin is not recoverable and is not invented.

`title_tension` compares the two independent readings of the same archive:
McLovin led the recovered weeks at 9-2 and the masthead's Seasons Past
ledger records Babe as the 2021 champion, so the page says that rather than
leaving a reader to notice two tables disagreeing.

Scoped like every other archive surface via `ARCHIVE_SCOPE`: Surfeit has no
corpus and its page carries nothing rather than borrowing Disco's. A season
is dropped **whole** if any one of its names is not already published inside
a current team name, because publishing half a season misstates every record
in it — verified to have teeth by forcing a name private and watching the
season vanish. Team names link to current team pages only through CONFIRMED
aliases; a name that does not resolve still prints, it just is not a link.

`MIN_WEEKS = 6` keeps a thin season out: three scattered weeks is a
curiosity, not a record. 2019, 2020, 2022, 2023 and 2025 do not reach it.

## Overnight product run (2026-09-03)

**Status: 10 commits, 675 tests, real build clean, deployed and verified
byte-identical to `dist/` across all 98 pages.**

Six read-only recon agents audited the workflow, the analytics, the public
product, the UX, data integrity and the privacy boundary. Everything below
was verified in the code or the real database before it was acted on.

### Numbers that were wrong

- **The playoff model read `records[rid]["points_for"]`; `team_record`
  returns `fpts`.** Every simulated season started every team at zero
  points, so the tiebreak deciding the last playoff spot discarded all the
  scoring that had happened. The same bug made week-0 snapshot standings
  degenerate to roster_id order, so preseason now stores no standings
  baseline and week 1 cannot announce movement nobody made.
- **FAAB was read from `waiver_budget` at four of five call sites.** That
  list carries budget moving between teams in a trade and is empty on a
  claim, so every waiver claim looked free. `matchup_analysis.faab_cost` is
  now the single reader.
- `recent_form` collapsed its window to one pseudo-week before computing
  all-play, cross-producting weeks and inflating the game count.
- `late_season_leverage` had a weight and a tag and no component that
  emitted it, so `Playoff Leverage` could never fire.
- Three K/DST leaks: roster contrast lines, the bench-swap award, and
  `team_outlook`, which was publishing "K room ranks 2/10" as *defining
  this team right now* in production.
- A kicker premium could headline the front page as a live receipt:
  `candidate_takes` guarded that at capture time, the archive-derived path
  in `receipts.py` did not.
- **A tie was a loss for both teams** (`pts > opp` is False at 100-100), and
  the take engine recommended BUSTED on a game nobody lost.
- An empty roster ranked near the top of every room and published "with
  real depth behind the starters".
- A week Sleeper returned unpaired counted in the standings while the CTP
  rendered it empty.

### The frozen record

`publish_assembled_issue` overwrote `published/<key>.json` in place with no
revision and no "Updated" line, and the ordinary route to that was a deploy
that failed after the snapshot stage and got retried. An identical re-entry
is now a no-op; a changed one is refused and pointed at `revise_issue`.

Receipts are scoped to their own season, so the first sync of 2027 will not
resolve every 2026 claim at once.

### The real schedule, and what it unlocked

Sleeper publishes the whole regular season's pairings up front and fills the
points in as they are scored, so a future week returns real `matchup_id`s
and zero points. `ingest` fetches them once (idempotent: a future week with
pairings already stored is skipped), `team_analytics.remaining_schedule`
reads them, and the playoff model simulates the schedule that will actually
be played.

That made `leaguepage/leverage.py` possible. Both numbers come out of one
simulation run by conditioning inside it:

    leverage(team)   = P(playoffs | they win) - P(playoffs | they lose)
    rooting(team, g) = P(playoffs | A wins g) - P(playoffs | B wins g)

Nothing shows below a five-point swing, and a five-point swing off a
two-percent base is a formality rather than a stake, except elimination.
Matchup cards carry what the game is worth to each side; team pages carry
their own stake plus the other results to root for.

### The public product

- **Sharing.** All 98 pages had exactly two meta tags. They now carry a
  page-specific description, canonical, OpenGraph and Twitter tags.
  `config.SITE_URL` (env `LEAGUEPAGE_SITE_URL`) is the base.
- **The link graph.** 82 of 98 pages were dead or near-dead ends. Team names
  are links everywhere via `templates/public/_links.html`; issue, team and
  archive pages carry a footer of exits; the 55 archive issues link to their
  chronological neighbours. Zero dead ends now, one near-dead (the Surfeit
  archive, which holds one issue).
- **Peer and Near-Peer** reads the ranking he published as prose
  (`leaguepage/published_ranking.py`) and prints the three widest
  disagreements with the model. The parser refuses anything that is not a
  complete, unique, one-based ranking covering three quarters of the league.
  A `power_rankings` row still wins when one exists.
- **Preseason honesty.** Standings and the teams grid published `#11` off a
  roster_id tiebreak on twelve 0-0 teams. Preseason now says there is no
  order to publish and points at the model board.
- **Lineup efficiency** shipped: cumulative actual over optimal, plus points
  left on the bench. When actual exceeds the best legal lineup the
  reconstruction is wrong (a player missing from the cached players dict),
  so it reports nothing rather than 214%.
- **Ledgers.** Transactions carry *how it aged* (the dropped player followed
  wherever he went, and whether the room moved); the draft carries *what
  happened to the picks*. Neither re-scores the call made at the time.
- **Black Box** carries closest-to-the-mark, margins, per-row anchors and a
  door into the archive.

### Mobile, accessibility, print

Verified at 375px against the built site: every page has a document
scrollWidth of exactly 375. Editorial tables (raw HTML from published prose)
were the only whole-page horizontal scroll and now scroll inside themselves.
`role="button"` on a `th` was overriding its columnheader role on 194
headers; the control is now a real button inside the cell. Section headings
are larger than body text; an injected editorial heading no longer outsizes
its own section. The root index had two h1s, no `main` and no skip link.
There is a print stylesheet.

### The build audit

`audit_output` knew 17 literal strings and looked only at `.html`: fourteen
of sixteen classes of private data would have shipped. It now matches eleven
private *shapes*, scans every text file in the build, and names the class
and offset rather than quoting the value. Aliases are scanned too, minus any
that appear inside a public team name -- managers put their own nicknames in
their team names, and scanning aliases without that subtraction flagged 103
violations on a clean build. `build_site` returns `public_names` so the
deploy script can pass them in.

### Commissioner workflow

- **Inbox triage now reaches the issue.** "Add to Issue" on a `change:*` id
  reached nothing: the builders iterate the story candidate list and a diff
  item was never in it. `change_inbox.as_candidates` merges them in, and a
  story routed to the Lowdown produces a brief instead of mapping to `None`.
- **The ranker has a working scale.** Every non-matchup candidate arrived at
  a flat 0.4 and scored exactly 16, so half the inbox sorted alphabetically.
  A nine-seed upset scored 38 (Minor) against a free bench-piece trade at 40.
  The repetition lane is now kind *plus subject*, so one standings story no
  longer penalises all twelve teams.
- Save for Later re-surfaces while the item is still true; every item says
  why it matters, not just why it scored; triage takes a note and can be
  reopened.
- The Lowdown brief listed draft reaches under STRONGEST NUMBERS in week 9;
  it now leads with the season once games have been played. The stale-prose
  chip fired on every section every sync; it now compares the brief's own
  content.

### The publication gate

Five blockers with no override fired on ordinary prose: `man-vs-machine`,
a code span containing `**`, "coming soon" mid-sentence, Roman numerals
(`XXX`), and a markdown footnote. All fixed, with the real defect still
caught in each case. Two misses closed: a lowercase `roster 4` and a
relative image `src`.

### Known and deliberately not done

- **Git history still contains one manager key** in commit b2ffa1b (a
  slugified team name that appears in every public URL anyway). HEAD is
  clean and the repo is private; history was not rewritten.
- Odd team counts / BYE weeks: a bye team gets no matchup card. Both real
  leagues have even rosters, so this is hypothetical.
- The Commissioner-vs-model comparison reads the published prose. If he
  starts entering rankings on the Desk, that path takes over automatically.

## Takes and Receipts shipped (2026-09-03)

**Status: built, 532 tests, exercised end to end against a copy of the live
database. Zero real takes exist — nothing is public, which is correct.**

The receipts engine's limit in the previous tranche was that claims had to be
guessed out of prose. Now the Commissioner marks them.

- `leaguepage/takes.py` — inference, lifecycle, six deterministic evidence
  hooks, retroactive candidate scan, public rendering.
- Schema **reuses the existing `takes` table**; new columns via the
  established `_migrate()` path plus `migrations/0003_takes_lifecycle.sql`
  so the Postgres cutover surface does not drift. `subject_roster_id` is the
  stable subject link — team slugs derive from the public name and move on a
  rename.
- **Two columns, two boundaries.** `status` is his verdict,
  `recommended_status` is the engine's; a disagreement stays visible. `public`
  defaults to 0, so an unreviewed take cannot leak.
- **Lifecycle:** open / too_early / leaning_right / leaning_wrong /
  resolved_right / resolved_wrong / void. The two leaning rungs exist so a
  take that loses one week is not called wrong. Legacy vocabulary
  (validated/contradicted/retired) maps to the canonical set.
- **Evaluation gates before hooks:** the take's own review horizon, then a
  per-topic sample floor (`MIN_WEEKS`: playoff 6, power 4, roster/draft/trade
  3, matchup 1). Both answer TOO EARLY.
- **Draft claims never re-classify REACH/STEAL** — that stays immutable
  market analysis. They read roster status, starts and points. Special-teams
  players are reported but never carry a verdict: kickers start every week,
  so "did he start" says nothing.
- **Editor:** select a sentence, press *Track this take*, an inline panel
  opens. `verbatim` is decided by comparing the quote with the section source,
  not a checkbox; a paraphrase renders as "wrote, in substance" and never
  inside quotation marks. Subject falls back to heading context.
- **Receipts reach the Change Inbox as a story type**, not a competing queue,
  and only once the engine has leaned somewhere.
- **Public path has three gates**: he marked it public, the engine moved it,
  and provenance survives. `pubqa.check_receipts` runs in the build and
  blocks missing provenance, a paraphrase dressed as a quote, private fields
  travelling with a receipt, a handle inside a quote, and roster placeholders.
- Evaluation runs during Sync (`takes_eval:{league}` timing) and the public
  build only reads the stored result.

Retroactive candidates on the real 2026 issues: **3 Disco, 8 Surfeit.** The
scan drops signposting, pleasantries, league-wide summaries misattributed to
the last capsule, and any claim only about kicker/defense "premiums" — the
calibration decision enforced at capture time.

## Tier 2 shipped: the consumer half (2026-09-02)

**Status: built, tested (469 tests), privacy audit clean, deployed.** The
product question moved from "can it calculate useful things" to "does a
league member understand what matters, enjoy reading it, and click again".

### 1. Publication quality gate — `leaguepage/pubqa.py`

Six categories plus privacy: identity, placeholder, formatting, copy,
freshness, analytical consistency. **Blockers stop publication; warnings
never do** — a warning IS the override. **Privacy blockers have no override
path anywhere**, deliberately.

- The design constraint that shaped every detector: *voice is not a defect*.
  Fragments, slang, deliberate capitalization and Air Force jargon are the
  product. Every copy check is mechanical and unambiguous. Thirteen samples
  of Jonathan's real published prose are pinned as must-not-flag tests. If a
  future change makes the gate nag about style, those tests fail.
- Team-heading identity resolution works on LEVEL then SHAPE: "Second
  Opinions" sitting at the same `###` level as twelve numbered team entries
  is not mistaken for a team. A heading fails only when it carries a token
  belonging to NO current public name, so "The Dude" for "The Dude Abides
  (The Dude)" passes and "Babe (confedfatties)" does not.
- The K/DST analytical check guards the 2026-08-30 calibration decision: a
  section that ranks teams and leans on two or more raw special-teams
  consensus deltas without the disclosure gets warned.
- Surfaces: Publication Check panel on the editor and publish pages (Accept /
  Edit / Ignore per suggestion), `publish_assembled_issue` and `revise_issue`
  both re-run the gate, `scripts/qa_issues.py` audits from the terminal.
- Ignores live in meta `qa_ignored:{league}:{season}:{issue}` and are honored
  for warnings only.

### 2. Corrections — additive, never destructive

`publish.revise_issue()` writes `<key>.r2.json` beside the original. The
original stays on disk and in git as the record of what shipped that day;
the site renders the newest revision and prints "Updated <date> · <note>".
`_load_snapshots` collapses a family to its newest revision.
`scripts/apply_qa_fixes.py` applies ONLY mechanical COPY findings (those
carrying an exact `fix_from`/`fix_to` pair) and updates the editorial source
so the typo cannot return. **Disco's 2026 Draft Issue is at revision 2**
(comma splice, doubled period, "way to many").

### 3. Front page — `leaguepage/front_page.py`

`season_state()` reads games PLAYED, never the calendar. Item builders
propose weighted stories; strongest leads, next few are secondary, capped at
five, floored at two — a thin week ships three rather than five padded ones.
Preseason drops the 0-0 standings table for skill-position room leaders; the
playoff-race state leads with the cutline. The author rule extends here: his
team cannot be Team to Watch.

### 4. Dead-end elimination — `leaguepage/model_views.py`

Scout View (matchups) and Model Board (Peer and Near-Peer) are labelled
scaffolding that never imitates the Commissioner — no jokes, no verdicts, no
predicted winners. Scout View returns None when a matchup has nothing to say.
Model Board weights results at `min(0.7, 0.12 * weeks_played)` and stays on
as a comparison column once his ranking publishes.
`test_no_primary_route_is_a_dead_end` walks every nav tab in both leagues.

### 5. Team briefings — `leaguepage/team_briefing.py`

"Your Team This Week" answers the five questions above the tables.
`editorial_strengths()` separates analytical rank from editorial importance:
the positional table still ranks K and DEF, but a special-teams room reaches
the headline only when it is league-best or league-worst.
`section_order()` ages the Draft Recap down the page by season stage without
ever dropping it. **Team Draft Recaps now use `headline_deviations`** — they
were headlining kickers (Fairbairn, Cam Little) as Biggest Reach.

### 6. Live history — `leaguepage/history.py`, `leaguepage/receipts.py`

Archive callbacks go back to the issue BODY and take the whole sentence
containing the match, not the FTS snippet (a fixed-width window that starts
and ends mid-word). `reads_as_prose()` rejects draft-result lists, injury
tables, matchup headers and anything a quarter numeric. Receipts quote
claims verbatim, test them against current rosters and room ranks, and
describe evidence rather than passing verdicts; position claims need three
played weeks. **Repetition: facts may repeat, callbacks may not** — a
recently-surfaced archive quote is dropped outright, while "Team 1 leads
2–1" is the current state of the rivalry and belongs on the page weekly.
Surfacings are recorded per week in meta (`history_shown:` /
`receipts_shown:`), which keeps rebuilding a week idempotent.

**Open, needing Jonathan's judgment (the gate found them; it will not
guess):** Surfeit's published Lowdown still says "Jesse (team name pending)"
— a hard blocker that prevents any future correction to that issue until the
line changes; its power rankings head roster 4 as "Jesse", which matches no
current public name; Disco's rankings head teams as "Tua Girls One Kupp
(Ethen)" and "Babe (confedfatties)"; and the Surfeit rankings order teams by
summed raw K/DST deltas without the calibration disclosure.

## Tier 1 shipped: the weekly triage loop (2026-09-01)

**Status: built, tested, exercised against a copy of the live database. Not
deployed anywhere public (it is Desk-only, and the Desk is localhost).**

Sync now records a snapshot, the Change Inbox diffs it, and one shared
significance model ranks everything with its reasoning attached.

- `leaguepage/significance.py` — the shared interpretable scorer. Named
  components each carrying points and evidence, clamped 0..100, same idiom as
  `matchup_interest`. Two NEGATIVE components (repetition, triviality) do the
  real work: without them a long tail of true-but-boring facts outranks a
  genuine upset by accumulating small positives.
- `leaguepage/change_inbox.py` — `capture_state` / `record` per sync, then
  `diff_snapshots` + `transaction_items` + `receipt_items` merged with the
  existing `weekly_story_candidates` and ranked. Every item carries BEFORE and
  AFTER, not just a headline.
- `sync_snapshots` table (migration `0002_change_inbox.sql`). One row per
  MATERIAL sync: an identical payload is not stored, so pressing Sync twice
  does not blank the inbox. `snapshot_id`, not `taken_at`, is the ordering key
  because two syncs in the same second are ordinary.
- **No new decision store.** Add to Issue / Ignore This Week / Save for Later
  are `story_decisions`' existing include/ignore/save plus `route`, so an inbox
  decision is the same row the issue builder and authoring briefs already read.
- `/commissioner/inbox` plus a WHAT CHANGED? button on Desk home. Mobile-first
  (thumb-sized actions, no horizontal tables, its own media query).
- **Postgame auto-refresh**: `matchup_packet.phase_of` flips a brief from
  preview to result once real points exist, and the result block forbids
  claiming causation the data does not support. `refresh_issue_research`
  already ran on every sync and already preserved prose; it now also gets
  timed. There is no separate recap workflow, by design.
- Sync and inbox timings are recorded on the sync job (`_timing`) and shown
  under the inbox, so "do not make Sync feel slow" is measured.

Real defects the acceptance run caught, all fixed:

1. Two syncs in the same second silently overwrote each other (timestamp PK).
2. Ordinals rendered "2th" and "3th" in Desk-facing copy.
3. Diffing week 1 against a PRESEASON baseline reported all twelve teams as
   standings movers, because preseason order is an arbitrary tiebreak among
   0-0 teams. Standings items now require games on both sides of the
   comparison. Item count on the real acceptance scenario: 25 -> 14 -> 10.
4. The existing Story Board was being flattened to a constant magnitude, which
   sank every matchup below every change item. Matchup candidates now carry
   their real Competitive Importance and Story Value into the ranking.
5. `/commissioner/inbox` raised NameError on a missing local import; the route
   tests now render every inbox surface.

Not yet done inside Tier 1: streak and all-play divergence live in the
snapshot payload but are not yet their own change items (they reach the inbox
through the existing analytics candidates). See ROADMAP.md.

## The All-City Team sidebar feature (2026-08-31)

**Status: built, validated, previewed. Nothing published.** The 2026 edition
is drafted into disco week-01 and still carries the ROUGH DRAFT marker, so it
is double-blocked from publishing (unapproved plus blocked marker) until
Jonathan edits it. The module is opt-in and is NOT included on any issue in
the real DB; include it on the Desk when you want it.

- `leaguepage/all_city.py` validates an edition and renders the table, the
  rule footnote and the near-miss list. `editorial/features/all-city/` holds
  the editions plus a README with the rule and the rerun procedure.
- New issue module `all-city` ("The All-City Team"), kind `all-city`, in
  `OPT_IN_MODULES`. Prose lives at `sections/all-city.md` like any other
  section, so the Desk editor needed zero changes.
- Editions bind to one `(season, issue_key)`; a rerun is a new file. There is
  deliberately no "latest wins" fallback.
- 2026 lineup: Josh Allen, Bijan Robinson, Jonathan Taylor, Ja'Marr Chase,
  Justin Jefferson, Colston Loveland, Brandon Aubrey. Five of the seven
  replaced the candidates in the original brief on consensus rank. Ja'Marr
  Chase's left knee (hyperextended 2026-08-25) is the one thing to re-check
  before this publishes.
- The rule is municipal class, never population (docs/DECISIONS.md). It costs
  the roster the consensus RB1, TE1 and TE2, which is the joke.
- **Second variant, same machinery:** module `all-city-marquee` ("The
  All-Marquee Team"), editions in `editorial/features/all-city-marquee/`, is
  the same exercise with `rules.minimum_population: 100000`. Both are drafted
  into disco week-01 and both are unpublished. 2026 marquee lineup: Josh Allen,
  Omarion Hampton, Bucky Irving, Drake London, Parker Washington, Tyler Warren,
  Tyler Loop. Two printed rulings there: the Washington, D.C. exception (the
  sources genuinely conflict) and reading the allied-cities clause as "no
  QUALIFYING U.S. city", which is what puts Drake London on Greater London.
- The 100k floor is expensive and that is the point: it costs the consensus
  RB1, RB2, WR1, TE3 and K1, and leaves two qualifying kickers in the whole
  league, both named Tyler.
- `tests/test_all_city.py` (55 tests) guards both shipped datasets, the
  exact-match rule, roster completeness, the population floor, the column
  allowlist, and the public/private field split.

## Remote authoring — Phase 2: Supabase auth (2026-08-31)

**Status: sign-in works end to end against the real Supabase project.**
Migration 0001 is applied; `scripts/verify_supabase_schema.py` reports
16/16 tables present and locked against the anon key. A real OTP was
requested and delivered, and the identity record now exists (confirmed by a
`should_create_user=False` probe returning 200).

`.env` exists at the repo root, gitignored (`git check-ignore` verified),
holding `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`,
`LEAGUEPAGE_COMMISSIONER_EMAILS`, `LEAGUEPAGE_AUTH_MODE=off` and a
generated `LEAGUEPAGE_SECRET_KEY`. Auth mode stays `off` locally so the
localhost Desk keeps working without ceremony; the hosted deployment sets
`required`.

Trap that cost a debugging cycle and is now covered by a test: `auth.py`
originally read `os.environ` directly, and nothing called
`settings.load_env()`. A `.env`-configured allowlist was silently ignored,
so the Desk looked configured while sitting in open fallback mode with an
empty allowlist. **All auth config must go through `settings.get()`.**

Design decisions worth not re-litigating:
- **Email OTP, not magic link, for Supabase.** OTP needs no Redirect URL
  registered in the dashboard, so sign-in works locally today and the
  hosted URL can be added later without code changes. Magic links can be
  layered on afterwards.
- **The OTP exchange is server-side.** The browser never receives any
  Supabase key, not even the browser-safe publishable one. Tested.
- **Two independent gates.** Supabase answers "who is this"; the
  `LEAGUEPAGE_COMMISSIONER_EMAILS` allowlist answers "may they use this".
  A valid Supabase user who is not listed is refused, and the address
  authorized is the one Supabase returned, never the posted form field.
- **One auth system.** Supabase plugs into the Phase 1 central route guard;
  there is no second session mechanism.
- **No email in URLs.** A signed short-lived HttpOnly cookie carries the
  pending sign-in, so addresses stay out of history and access logs and the
  allowed/rejected responses are byte-identical.

Schema: `migrations/0001_commissioner_state.sql`, applied. RLS is enabled
*and forced* on every table with a policy that consults `app_commissioners`
(not "any authenticated user"); `anon` is granted nothing on any table or
sequence.

**The one bootstrap step that cannot be automated:** `app_commissioners` is
empty, and because RLS is forced on that table and its own policy requires
membership, nobody can insert the first row. The anon key is granted
nothing, so the application cannot do it either — deliberately, since an
app that could write its own allowlist would not have an allowlist. Run
`.venv\Scripts\python.exe scripts\make_commissioner_seed.py`. With
`DATABASE_URL` set in `.env` it applies and verifies the seed directly;
without it, it writes the idempotent `insert` to
`backups/seed_commissioner.sql` (gitignored) and the clipboard when
available, for the Supabase SQL Editor. Needed once, and again whenever a
Commissioner is added.

Verified 2026-08-31 that this is a hard boundary, not an inconvenience:
`select` on `app_commissioners` with the publishable key returns **401**, so
the seed genuinely cannot be automated with the credentials on this machine.

Remaining before remote authoring is live:
1. Seed `app_commissioners` (above). Until then, Postgres-backed reads and
   writes return nothing even for a correctly signed-in Commissioner, which
   blocks every step below that needs to be *proven* rather than written.
2. Prose repository cutover (sections table replaces `editorial/**/*.md`) —
   the last structural blocker; do a fresh export first.
3. Durable jobs cutover (`jobs` table replaces `_JOB`/`_JOBS` globals —
   `publish_jobs.py:41` and `sync_jobs.py:30`).
4. The hosted Desk also needs the Sleeper cache (12,225 players, rosters,
   matchups) in Postgres, plus resolution of **47** filesystem write sites
   (recounted 2026-08-31) across `desk.py`, `desk_editor.py`, `dossier.py`,
   `issue_builder.py`, `mailer.py`, `matchup_packet.py`, `packet.py`,
   `publish.py`, `publish_jobs.py`, `review_packet.py`, `site_build.py`,
   `storage.py`, which a read-only serverless runtime will reject.
5. Private Vercel project + env vars; add its URL to Supabase Auth only if
   magic links are added later (OTP does not need it).

## Remote authoring — Phase 1 foundation (2026-08-31)

**Status: remote access is NOT live yet.** Local Desk is unchanged and
remains the only working authoring path. What landed is the security and
recoverability foundation plus the architecture decision (docs/DECISIONS.md).

Recon numbers that drive everything: authoritative Commissioner state is
**247 rows + 14 meta + 38 prose files (57 KB)** = 1.9% of the DB; the
other 12,749 rows are rebuildable Sleeper/archive cache. Heaviest read
0.05s. **Prose is filesystem-authoritative** and **job state is process
memory** — those two are the only structural blockers to cloud hosting.

Landed and proven:
- `scripts/export_commissioner_state.py` / `import_commissioner_state.py`
  — full backup of authoritative state; round-trip verified byte-identical
  by checksum into a scratch restore. `backups/` is gitignored (it holds
  prose and manager context). **Run the export before any migration.**
- `leaguepage/auth.py` — magic-link sign-in, server-side allowlist, single-
  use login tokens, signed expiring session cookies, CSRF, rate limiting,
  no open redirect, kind-separated tokens (a login token cannot act as a
  session), allowlist re-checked on every request so removing an address
  kills live sessions.
- Central `RequireCommissioner` middleware in `desk.py`: every route is
  private by default; the ONLY public paths are `/health`, `/login`,
  `/auth/request`, `/auth/callback`, `/static/sortable.js`.
  `tests/test_auth.py` enumerates the live app and proves 30+ routes
  reject anonymous callers — a new route cannot be born public.
- `leaguepage/mailer.py` — one seam, `log` backend locally (writes
  `logs/login-links.log`) and `resend` backend for hosting.
- Env gates: `LEAGUEPAGE_AUTH_MODE` (off|required),
  `LEAGUEPAGE_COMMISSIONER_EMAILS`, `LEAGUEPAGE_SECRET_KEY`,
  `LEAGUEPAGE_MAIL_PROVIDER`, `LEAGUEPAGE_MAIL_FROM`, `RESEND_API_KEY`.
  Default `off` keeps the localhost Desk working exactly as before.

Remaining, in order (each is contained; see DECISIONS.md for rationale):
1. **Prose repository** — put `editorial/**/*.md` behind a repository so a
   Postgres backend is a drop-in. Content model is only 4 path shapes:
   `lowdown/lowdown.md`, `sections/<module>.md`,
   `matchups/<slug>/draft.md`, `proposals/<section>.md`.
2. **Durable jobs table** — replace the daemon-thread `_JOB/_JOBS` globals
   in `sync_jobs.py` / `publish_jobs.py` with DB rows the browser polls.
3. **Email proposals** — signed opaque section tokens, inbound webhook with
   signature verification + sender allowlist + replay protection, proposals
   stored separately and never auto-applied to Commissioner Content.
4. **Deploy** — second private Vercel project, Supabase Postgres, env vars.
5. Remote publishing stays optional and last; local Publish & Deploy works.

**Blocked on Jonathan (Claude cannot create accounts):** a Supabase project
(Postgres + connection string) and a Resend account + inbound domain. Until
one of those exists, no remote path can be finished.

## Tuesday prep routine (cloud, 2026-08-30)

- Routine **"League-Page Tuesday prep"**, id `trig_01BfY734Z6uagVJQbXkSJL2J`,
  cron `0 16 * * 2` (12:00 America/New_York while EDT; **after DST ends
  2026-11-01 it fires at 11:00 local** — update to `0 17 * * 2` then).
  Manage at https://claude.ai/code/routines (deletion is only possible
  there; this session's tooling cannot delete routines).
- **It runs in Anthropic's cloud, not on this machine.** It therefore
  cannot sync the local DB, touch the Desk, or refresh the local editorial
  workspace. Attaching the private repo was REFUSED by the platform
  ("You don't have access to a repository this routine uses"), so the
  routine has no repo and works purely from the public Sleeper API plus
  web news — no private material leaves the machine, by construction.
- What it delivers each Tuesday: the Wednesday-evening deadline reminder,
  a post-mortem of the completed week, previews of the upcoming week,
  a per-team news sweep with sources, and factual award candidates. It is
  explicitly barred from writing prose in Jonathan's voice, publishing,
  and printing handles/real names.
- The local half of the workflow is unchanged and is what the reminder
  points at: launcher → SYNC SLEEPER → EDIT WEEK N. The Desk's ghost
  briefs remain authoritative; the cloud pack is extra ammunition.
- **Delivery: a mobile push.** The first test run sent one unprompted, so
  `allowed_tools` is evidently not a hard block; the prompt now requires
  exactly one push (the reminder plus a one-line summary) as its last
  step, and a hard rule forbids every other outbound channel: no email,
  no calendar writes, no Drive, no messaging anyone else, even though
  Gmail/Calendar/Drive connectors are attached by account default.
- Verified test run 2026-08-30 (`cse_017eMhgWf2XTJ2k3qCo9dswQ`): success
  in 240s / 36 turns. It correctly refused to invent a post-mortem or
  awards because the season opens 2026-09-09, produced both leagues'
  Week 1 pairings using team names with "Roster N" fallbacks, swept ~25
  players for dated, sourced injury news, and pushed the reminder.

## Author-feature rule + dark Surfeit theme (2026-08-30)

- **The author does not headline his own newsletter.** `League` gains
  `author_roster_id` (1 in both leagues — a publication fact; Sleeper's
  `is_owner` also flags co-commissioners, so it cannot be derived).
  `matchup_interest.author_matchup_stakes` allows FEATURE only with real
  playoff consequences: 4+ weeks played, within 3 weeks of
  `playoff_week_start`, and a team on the cutline (seed spots±1) or both
  holding berths. Otherwise `feature_blocked` is set and
  `recommend_prominence` hands FEATURE to the next matchup; his stays
  MAJOR. Matchup Lab shows the reason; commissioner override still wins.
  Playoff shape is read from league settings, never hardcoded.
- **Surfeit is now dark.** Palette taken from the HAF A5 Skunk Works
  Futures coin/badge Jonathan supplied: night navy `#071a2f`, coin gold
  `#facd00`, sky `#58b6f0`, steel `#1d3d63`, silver-blue `#9fb6cc`.
  Contrast measured on production-equivalent build: body 8.4:1, gold
  headings 11.5:1, links 14.7:1, REACH 8.7:1, STEAL 10.2:1. Masthead now
  uses the transparent roundel; `_theme.html` (legacy renderer) kept in
  step. Disco unchanged and still distinct (slate + amber vs navy + gold).

## Browser-only weekly workflow (2026-08-30, final tranche of the day)

- **SYNC SLEEPER button** on Desk home: `leaguepage/sync_jobs.py`, same
  async-job pattern as publish (POST returns instantly, polling UI,
  duplicate clicks join). One job = both leagues' Sleeper sync + snapshots
  + transaction contexts + automatic `refresh_issue_research` for every
  existing current-week workspace — the Build step is folded in, so
  briefs are fresh right after sync. Runs in-process (no subprocess, no
  shell). Home shows Synced timestamp, per-league summary (week, teams,
  new transactions, renames), Show Sync Details, and failure keeps the
  successful league. Terminal sync is fallback only (README updated).
- **Prose protection**: the refresh path is the Build button's own logic —
  commissioner_notes.md never overwritten, content files only created
  when absent; guarded by test_refresh_preserves_commissioner_prose.
- **display_name everywhere humans read**: matchup analysis teams now
  carry `display_name` (override > Sleeper name > "Roster N"); Matchup
  Lab titles, matchup detail headers, story-candidate headlines, and
  angle premises use it. Slugs (`roster-N-vs-...`) remain the stable
  internal identity for paths/URLs by design and never churn on renames.
- 206 tests. Measured workflow: launcher → Sync (1 click, ~3s) →
  Edit Week N (1 click) → click a textarea (1 click) → typing.

## Calibration tranche (2026-08-30, after the feature tranche below)

- K/DST verdict: overall FantasyPros ECR ranks special teams below the
  draftable range (best K #202, best DST #186 on the 1QB board), so their
  huge "reaches" are reference artifacts. Headline Biggest Reaches/Steals
  are skill-position only; K/DST get a Special Teams Outliers box with
  within-position context and a disclosure. Per-pick rows unchanged.
  Disco's superflex board (no K/DST, QB #1 overall) confirmed correct.
- Draft reference snapshots are hash-pinned in tests/test_calibration.py:
  re-importing rankings mid-season FAILS tests by design. A new season's
  board belongs under a NEW source key.
- Transaction engine: surplus = usable depth (startable-quality players
  beyond lineup demand); questionable needs a materially bad drop side +
  one more wrong signal; medium confidence says "One plausible rationale";
  low collapses to "Rationale unclear"; move lines are type-aware
  ("Claimed X for N FAAB"); dropped players now get reference-derived
  values (a real bug: they read 0, disabling drop-side checks); curated
  Force Flow is ordered by editorial priority (trade > FAAB > weakness
  fix > shift > churn).
- Sortable tables remember per-page sort in sessionStorage (Back keeps a
  comparison). Ghost lowdown briefs flag repetition when the boldest
  pick/best value already appears in 2+ published issues.
- Browser-pane note: the screenshot compositor reliably fails on scrolled
  positions of these pages; the workaround is a tall emulated viewport
  (resize_window height ~2400) and screenshots from scroll position 0.

## Draft value + transaction rationale + sortable tables (2026-08-30)

- **Draft value**: `leaguepage/draft_value.py` classifies every pick against
  the stored FantasyPros ECR snapshot (delta = pick_no − ref; negative =
  early). One full league round (total_teams, read dynamically: 12 Disco /
  10 Surfeit) = REACH/STEAL; ±2 picks = on board; between = EARLY/VALUE
  (shown as signed numbers, not labels). Visual intensity =
  |delta|/league_size capped at 3 rounds (`--dvi` CSS var + color-mix);
  words always carry the meaning. Surfaces: Draft page (Market Deviations
  top-5s, per-team tables, full board), Team page Draft Recap (biggest
  reach/steal + per-pick), ghost briefs (draft-capsules get reach/steal
  counts + consensus-following/defying tags). Methodology note on both
  pages says market value, not a draft grade.
- **Transaction rationale**: `leaguepage/transaction_analysis.py` infers
  plausible roster logic (weakness / depth / injury-drop / surplus /
  rebalance / streaming), labels no-story moves "Rationale unclear", and
  "questionable" only on ≥2 wrong-direction signals with no positive
  rationale. Wording is always "Likely/Possible rationale" — never manager
  intent; confidence is internal-only. Before/after positional ranks are
  persisted at sync (`txn_ctx:{league}:{txn_id}` meta,
  `record_transaction_contexts` called from scripts/sync.py; render omits
  the delta when no trustworthy context exists). Post-move outcome (starts/
  points since) is separate and never rewrites the original reading.
  Surfaces: Force Flow "Reading the Moves" + full log, Team page Key
  Moves, matchup + forceflow ghost briefs, story candidates
  (weekly_signals). FAAB now reads settings.waiver_bid (the old
  waiver_budget-only sum missed all waiver claims).
- **Sortable tables**: `static/sortable.js` (vanilla, progressive; served
  to the Desk at /static/sortable.js) — opt in with `<table data-sortable>`,
  th `data-sort-type`/`data-sort-dir`/`data-nosort`, td `data-sort-value`.
  Click cycle asc→desc→canonical; missing values sink; stable ties;
  keyboard + aria-sort. Sortable: teams matrix, standings (+under-hood,
  playoff via defaults), draft tables, team Draft Recap, Force Flow log,
  Desk team-names panel. Deliberately fixed: issue prose, curated
  editorial sections, the Desk power-ranking form (authorial order).
- 188 tests passing. Real-data checks: Jahdae Walker (Disco) = REACH ·
  244 picks early; Jordan James (Surfeit) = REACH · 131 early; Surfeit
  QB sort puts Los Bandidos (#1) first.

## GitHub + Vercel Git integration (2026-08-30)

- Source is hosted at **https://github.com/Biomusician/league-page-v2**
  (PRIVATE). Legacy public fork `Biomusician/league-page` (2022 Svelte
  project) is unrelated; never touch it. Local remote `origin` points at
  league-page-v2.
- Vercel project `league-page` is connected to that repo, **production
  branch `site`**. `site` carries only the audited `dist/` output;
  `scripts/push_site_branch.py` builds, audits, commits, pushes it, and a
  push auto-deploys production (proven: dpl_AzUYd7Hybjg71o4uuWV3cRSdPxYv).
  `vercel.json` on both branches disables `main` deployments so the source
  tree can never be built or served by Vercel.
- Vercel cannot rebuild the site (the build reads the private local DB);
  the audited artifact IS the deployment unit. Do not "fix" this by
  committing private inputs.
- The Desk's Publish & Deploy still uses the direct CLI path (Option A);
  the Git path is a proven alternative, not yet wired into the Desk.
- **`main` is pushed and tracks origin.** Before the push (Jonathan's
  call, 2026-08-30) the local history was purged with git-filter-repo:
  `commissioner_notes.md` and `PREP.md` stripped from all commits and two
  handle strings replaced in old blobs; commissioner notes are now
  local-only files like managers.json. Full pre-rewrite history lives in
  `League-Page-pre-github-history-2026-08-30.bundle` (repo root,
  gitignored, never push it). `scripts/audit_repo_privacy.py --history`
  must be clean before any future main push; it audits source history
  only (`site` is audited at build time, and handles in `archive/` are
  verbatim-public).
- Vercel credentials: real login done by Jonathan 2026-08-30 (`npx.cmd
  vercel login`). Claude sessions see a phantom overlay copy of
  auth.json; only Jonathan's own terminal counts (see DEPLOY.md).

## THE SITE IS LIVE

**Production: https://league-page-ten-sandy.vercel.app**

- Vercel project `league-page`, account biomusician (scope "biomusician's
  projects"), CLI authenticated on this machine. Deploy unit is `dist/`
  only; redeploy commands are in docs/DEPLOY.md.
- Deployed build: 98 pages + 3 logo assets, privacy audit clean, all 1,319
  internal links verified, 118 offline tests passing.
- Verified in production: root selector, both league homes, drafts,
  standings, teams + team pages, Common Tactical Picture, Disco archive
  (all 55 historical issues), both 2026 Draft Issue permalinks, both logo
  assets, mobile at 375px. Private-path probes (/.claude/, /editorial/,
  /CLAUDE.md, /docs/, /data/, /published/ sources, .vercel metadata) all
  return 404.
- Model authorization: Fable is authorized for MVP and maintenance work
  unless a later task explicitly requests Opus (Jonathan, 2026-08-29).

## What is published (content state)

- Both leagues have a published 2026 **Draft Issue containing the launch
  Lowdown only** (Surfeit: "Every Draft Is a List of Assumptions"; Disco:
  "Vol 7.I: Establishing the Picture" with Oregon Trail + BYEpocalypse
  callbacks). Snapshots frozen under published/, committed.
- The Surfeit hardware/capsules sections remain ROUGH drafts on disk,
  unpublished. Disco capsules not written. See POST_MVP.md.
- **8 rosters use neutral "Roster N" commissioner overrides** (surfeit
  2/4/5/6/10, disco 6/10/11) because their managers set no Sleeper team
  name. Set real names on the Desk team-names panel, then rebuild+deploy.
- Logos (from Jonathan): static/disco-logo-banner.jpg (dark masthead +
  root card), static/disco-logo-light.png (unused, kept for light
  contexts), static/surfeit-badge.png (Skunk Works roundel, transparent
  background for the dark theme; masthead + root card),
  static/surfeit-logo.jpg (superseded white-background version; deleted
  2026-09-26, nothing referenced it).
  build_site copies static/ -> dist/assets/.

## Private/public boundary (non-negotiable)

Only audited `dist/` output is ever deployed. Never deploy or expose the
authoring repo, data/ (SQLite), editorial/, .claude/, published/ sources,
templates/, leaguepage/, scripts/, tests, the Desk, or the private history
bundle (League-Page-PRIVATE-history-backup-2026-08-29.bundle — never push
or reimport). The source repo has no remote and stays private; pushing it
anywhere still requires explicit approval. The build audits its own output
and fails on private material; `test_all_internal_links_resolve` guards
link integrity.

## The authoring experience (rebuilt this tranche)

- **Launch**: double-click `Launch Commissioner Desk.cmd` (repo root) or
  the "League Commissioner Desk" desktop shortcut. It health-checks
  (`/health`), handles port conflicts (already-running Desk -> just opens
  the browser; foreign process on 8026 -> nearby free port, clearly
  stated), logs to `logs/desk-startup.log`, and opens
  http://localhost:8026/commissioner when actually ready. Closing the
  terminal window stops the Desk (no zombie ports). The original defect:
  a stale process on 8026 made `scripts/desk.py` print the URL after a
  buried bind error and exit 0.
- **Issue Editor** (`/commissioner/{league}/{season}/issue/{key}/edit`,
  reached via EDIT ISSUE buttons on the Desk home): whole issue on one
  screen. Blockers panel with jump links / READY TO PUBLISH; per-section
  cards (capsules split per team on `###` headings) with debounced
  autosave + Save All, base-hash conflict detection (two tabs cannot
  silently clobber each other), per-section approve gated on blocked
  markers, Preview section, full private Preview (banner-marked),
  History (last 50 revisions per section in SQLite, Restore), Request
  rewrite -> `REVISION_REQUESTS.md` for Claude Code, side-by-side
  proposal review (`proposals/<section>.md`, Accept/Keep, never silent
  replacement), inline rankings table, team-name manager, Publish… with
  Publish Locally / Publish & Deploy (build + audit + Vercel + URL
  verification; stops at the first failed step).
- Commissioner edits mark a section `commissioner-edited`; authoring
  rebuilds only ever write briefs/AUTHORING files, never prose files.
- **Ghost-brief authoring model (Jonathan, 2026-08-30, canonical)**: empty
  sections start as a private ghost writing brief (leaguepage/
  ghost_briefs.py — strongest facts, angles, 0-2 callbacks, structure;
  ~relevance-filtered, computed live from synced data at page load, richest
  for weekly matchups via compute_week). First keystroke replaces the
  ghost; emptying restores it; the brief stays available under Writing
  brief / Show evidence. Ghost text is never content: it cannot save,
  snapshot, publish, or count as written (tested). Claude prose is
  OPT-IN via Request Claude draft / Request rewrite -> proposals reviewed
  side by side. Provenance migration 2026-08-30: unaccepted Claude-ROUGH
  files (surfeit draft custom/hardware/draft-capsules, surfeit week-01
  TEST matchup drafts) moved to proposals/ (matchup files as
  proposals/matchup--<slug>.md), snapshots kept in revision history;
  commissioner-authored and published prose untouched.

## Weekly issue cycle (the whole thing)

1. Double-click `Launch Commissioner Desk.cmd`.
2. Desk: issue workspace Build (packets + briefs), decisions, angles.
3. Claude Code: work the issue's AUTHORING_INDEX.md / matchup packets with
   the my-writing-style skill; later, "work all pending rewrite requests".
4. EDIT ISSUE: edit inline, approve sections, clear blockers.
5. Publish… -> Publish & Deploy (or Publish Locally + the manual CLI in
   docs/DEPLOY.md). Commit the new published/ snapshot.
6. Stale data? `.venv\Scripts\python.exe scripts\sync.py` first.

## Data state

- Sync current as of 2026-08-29: NFL preseason, fantasy week 1. Disco
  228/228 picks, Surfeit 150/150; Week 1 pairings exist for both.
- Reference ranks: FantasyPros ECR snapshots in refdata/adp/ (half-PPR for
  Surfeit, superflex for Disco). 1 unmatched Disco player (Will Howard),
  delta honestly omitted.
- Confirmed coalition mappings (Jonathan, 2026-08-29): FRA/UK = surfeit
  roster 8, JPN/SWE = surfeit roster 7. "EMCO" alias remains UNVERIFIED.
- matchup_interest fix this tranche: top-table/basement components require
  played games (preseason standings order is arbitrary).

## Compaction harness (settled — do not redesign)

- SessionStart hook, matcher "compact", re-injects .claude/COMPACT.md
  after every compaction. Session-scoped copy lives in Fantasy Bot
  .claude/settings.local.json (absolute path); the committed
  .claude/settings.json here carries the portable $CLAUDE_PROJECT_DIR
  form for sessions started in this repo. PostCompact stdout is NOT
  injected as context on Claude Code 2.1.247; do not "fix" this back.
- autoCompactWindow: 800000 in ~/.claude/settings.json (Fable 5 native 1M
  window; ~80%). Interactive equivalent: /autocompact 800k.

## Publish pipeline (job model, 2026-08-30)

Publishing from the editor is asynchronous: POST publish-start returns in
under a second, a daemon thread runs snapshot -> build/audit -> (deploy ->
verify), and the publish page polls publish-status, showing each stage
live. One job per issue at a time (duplicate clicks join the running job);
every child process runs stdin-closed with explicit timeouts and
tree-kill (`npx --yes vercel@latest ... --yes`); a failed or timed-out
stage stops the pipeline, is shown with Show Publish Details (log tail),
and never reports success. Logs: logs/publish-{league}-{issue}.log
(gitignored, credential-redacting). The deploy outcome lives separately
from the snapshot lifecycle in meta deploy_state:{league}:{season}:{issue}
("published" still means only "snapshot frozen locally"). Root cause of
the old hang: one synchronous POST held the browser through the whole
pipeline (30-90s, indefinitely if npx ever prompted on stdin) while the
publish actually succeeded, inviting double deploys.

## Comments (giscus boundary, not yet activated)

Published native issue pages can carry a giscus (GitHub Discussions)
comments section: config in leaguepage/config.py COMMENTS (all values
public client-side config; empty repo = disabled, the current state).
Per-issue thread identity is data-term "league:season:issue" (stable
across domain moves); imported historical archive pages never get
comments; per-issue opt-out via disabled_issues. Graceful failure: the
issue renders fully if giscus is down. Moderation happens in GitHub
Discussions on the comments repo. ACTIVATION (Jonathan, one-time): create
a PUBLIC comments-only repo (never the private source), enable
Discussions, install the giscus app on it, copy the four values from
giscus.app into COMMENTS, rebuild + deploy. Note: commenters need GitHub
accounts.

## Team analytics layer (2026-08-30)

leaguepage/team_analytics.py: deterministic positional strength (per-league
lineup demand read from the Sleeper payload; greedy optimal-lineup fill,
starters 0.7 / depth 0.3, fragility + surplus; preseason consensus-rank
values transitioning to a labeled in-season blend at 3+ played weeks),
recent form (last-3), meaningful streaks, transparent Monte Carlo playoff
outlook (observed scoring ONLY - no consensus ranks; too_early < 3 weeks,
bands < 8, percentages after; remaining schedule beyond sync simulated as
random pairings, disclosed), weekly analytics snapshots persisted by
scripts/sync.py (meta analytics_snapshot:{league}:{season}:{week}; week 0 =
preseason) so deltas are historical fact, and key-move detection. Public
surfaces: Teams comparison matrix, per-team Positional Strength +
Trend/Outlook/Key Moves, Standings movers/hot/trouble/Playoff Picture, all
with concise methodology notes. Editorial integration: matchup ghost briefs
carry ROSTER CONTRAST + recent shifts, the lowdown brief carries league
shift lines, and weekly_story_candidates gains analytics candidates
(playoff swings, movers, streaks, record/all-play divergence). Nav order:
Home, CTP, Peer and Near-Peer, Force Flow, Draft, Black Box, Standings,
Teams, Archive.

## Team identity (2026-08-30)

resolve_public_names precedence: commissioner override > Sleeper team name >
neutral Roster N; a neutral "Roster N" override yields automatically when a
manager sets a Sleeper name (that is how Los Bandidos surfaced); login
handles never become public names. The editor Team names panel shows the
Sleeper name, PRIVATE manager context (owners, co-managed flag, round-1
slot, top players), rename detection, and per-row "use Sleeper name"
(deletes the override; deliberately no bulk button so real overrides cannot
be mass-destroyed).

## Voice (authoritative)

.claude/skills/my-writing-style/SKILL.md — supplied by Jonathan, installed
verbatim, never regenerate. Weekly/draft authoring workflows are explicit
drafting requests (drafting override). style_check.py is warnings-only;
the skill-level sweep is authoritative.

## Top post-MVP tasks

See POST_MVP.md. Short version: real names for the 8 neutral rosters,
finish the Draft Issues, preseason Peer and Near-Peer, preseason Takes,
custom domain + one-command deploy.

## Week 1 authoring tranche (2026-09-04)

Shipped, tested and deployed. `main` is at cba4054, the `site` branch at
91eefdf, and the live pages are byte-identical to the local build.

**Authoring.** Weekly sections start INCLUDED; only the three opt-in
sidebar features (`OPT_IN_MODULES`) start out. An included section with
nothing in it carries an amber "No meaningful material this week" chip
instead of disappearing. Matchup previews are real children of Common
Tactical Picture — in `module_states`, in readiness, in the approval gate,
in research routing, and in the editor DOM — and the parent summary reads
`3 / 5 approved`. Bold/Italic are buttons and Ctrl/Cmd+B/I on every prose
box, wrapping the selection in asterisks and unwrapping it on a second
press; the source stays Markdown and no editor library is loaded. "Request
Claude draft" is now "Copy prompt for Claude": it calls no API, opens no
rewrite request, and the prompt names the brief, the proposal path and the
writing skill rather than pasting any of them.

**Matchup research** (`leaguepage/matchup_research.py`) answers what a
preview is made of, per team, both sides: who decides it, who might not
play, what each has to get past, what they just did, what they could still
do, what is on the record against them. Byes and projections are declared
unavailable rather than inferred — the synced player payload has no bye
week and Sleeper publishes no projections. Roast ammunition uses the
project's own reach classifier (a full round or more early) on skill
positions only. History appears only when the last meeting was notable.
All of it is private: it is computed live, ships in the packet as
`research.md`, and reaches a reader only where he writes it himself.

**Known limits.** No bye weeks and no projections, for the reason above.
`_matchup_brief` is the only consumer of the research module; the AUTHORING
packet embeds its output rather than calling the functions directly.

**Next.** Week 1 is drafted and approved section by section on the Desk;
publication is the Commissioner's act and was deliberately not performed.

## Weekly model, Force Flow, provenance and identity (2026-09-04)

**The weekly post is Lowdown → Matchups → Custom section(s) → Weekly
Hardware.** Hardware is always last (`WEEKLY_ORDER` / `_order_rank` in
`leaguepage/issue_builder.py`). Every recurring section starts INCLUDED and
NOT APPROVED; `OPT_IN_MODULES` is now empty. A section with nothing in it
advises exclusion and does not exclude itself.

**Custom sections are repeatable and needed no schema change.** Keys are
`custom`, `custom-2`, `custom-3`; the row is the section, so nothing exists
until `+ Add custom section` writes one. Rename in place; exclude rather
than delete. Existing prose did not move.

**Retired as future authoring concepts**: `forceflow`, `all-city`,
`all-city-marquee` (`RETIRED_MODULES`). Never offered on a new issue; an
issue with a saved included row keeps it, publishes it, and shows it under
Administration rather than on the checklist. Historical snapshots are
untouched.

**Force Flow is a standing league page**, at `/{league}/transactions/`,
already in the public nav. `leaguepage/force_flow.py` adds a private
flagging layer over `transaction_analysis`: unusual FAAB (league-relative,
from the league's own bid distribution), free starters, notable drops,
churn, trades, hard-to-read moves, and possible blocks. Every flag carries
evidence; inferred flags say so. Review and optional Commissioner notes at
`/commissioner/{league}/{season}/force-flow`. Nothing publishes on its own.

**AI provenance** (`leaguepage/provenance.py`, table `prose_provenance`) is
structural: generator + input class + hash of what was accepted. Fully
generated and unedited content carries a small caption before it; one
edited character removes it. `method` is a fixed vocabulary, so no path or
prompt can be stored or rendered. Deterministic output says "generated
automatically" rather than naming a model.

**About** edits at `/commissioner/site/about`, saves to
`editorial/site/about.md`, publishes to `/about/`. Not a module: it cannot
enter weekly readiness or block an issue. `config.SUPPORT_URL` is still
empty by design, so no donation link renders.

**Identity**: `leaguepage/identity_audit.py` reconciles owners across the
four stores. Live result: no blockers; two warnings, Disco roster 4 and
Surfeit roster 3 have renamed themselves on Sleeper since their public
names were confirmed. **Seebass** is canonical for The Surfeit.

**Known residue.** The superseded spelling remains in the *published* draft
issue (`editorial/2026/surfeit/draft/sections/custom.md` and the
`published/surfeit/2026/draft.r3.json` snapshot it produced). Correcting a
published issue is the Commissioner's act via
`scripts/identity_correction.py`, which keeps the original and adds a
revision; it was deliberately not done here.

**Next.** Week 1 remains unpublished; publication is his act.

## Commissioner override of generated content (2026-09-04)

**The rule.** Public prose is the Commissioner's and can be changed from the
card it appears on. Computed results are shown beside it and are not editable
as prose. Automation supplies the default; it does not remove editorial
control.

**Approval now follows content.** `editor_save` used to carry a comment saying
approval must be re-asserted and a `pass` under it, so a section could publish
text nobody had signed off under a green "approved" chip. Editing, restoring a
revision, accepting a Claude proposal or taking the generated copy all retire
the approval, mark the card `changed since approval`, and require re-approval.
Editing a matchup preview also unapproves Common Tactical Picture, because CTP
publishes the previews and has no text of its own. The mark is a `meta` row
(`approval-stale:<league>:<season>:<issue>:<section>`), cleared when he rules
either way.

**Weekly Hardware** (`leaguepage/section_defaults.py`). Decided awards and
their computed basis appear read-only under "Computed evidence"; the private
award note is shown on the Desk and never enters composed copy. `Use generated
copy` / `Reset to generated` composes the section deterministically from those
results, snapshotting his current text to History first. Provenance for that
copy is recorded as `provenance.DETERMINISTIC`, which renders as "generated
automatically" with an AUTO mark rather than an AI badge.

**Common Tactical Picture** gained an optional Commissioner intro
(`sections/ctp.md`), publishing above the previews. It never blocks approval or
publication, it does not publish when no preview is approved, and no second
copy of the matchup content exists anywhere. Writing an intro removes CTP's AI
badge even when every preview is untouched.

**Peer and Near-Peer** already read `sections/power.md` into the published
section and had no editor for it at all. It now has the same blurb editor.

**Retired sections an issue still carries** (Disco Week 1 has Force Flow) now
get a full editor under Administration, because prose that still publishes is
still his.

**Audit — can he change the prose from this screen?** Machine-checked across
both leagues, both issue types; `PUBLISHES PROSE WITH NO EDITOR: none`. The
test `test_every_weekly_card_with_public_prose_offers_an_editor` holds it.

| Module | Publishes prose | Edit path |
|---|---|---|
| lowdown | yes | editor, preview, history, approve, rewrite, reset to Claude draft |
| ctp | yes (its previews) | each preview editable, approved or not; optional parent intro |
| matchup:* | yes, inside CTP | editor; editing unapproves it and CTP |
| custom, custom-N | yes | editor |
| tracks, fades, blackbox, false-assumptions, draft-capsules | yes | editor |
| power | yes (blurb + ranking) | blurb editor; ranks, tiers and notes as fields |
| hardware | yes | editor + computed evidence + generated default + reset |
| forceflow, all-city\* (retired, still carried) | yes when included | editor under Administration |
| masthead | **no** — issue metadata; contributes nothing to the published page | none, and the card says so |
| intel, branches | **no** — self-omit until the scenario engine exists | none, and the card says so |

**Deliberately not editable as prose**, being computed evidence: award results
and their basis, matchup scores and margins, standings, power-ranking positions
(set as fields, not text), FAAB and transaction figures, playoff leverage.

**Verified on real data** against copies of `data/league.sqlite3` and
`editorial/` (his Desk on 8026 untouched): editing an approved Disco matchup
unapproved it and CTP; a CTP intro published above the previews; Force Flow's
retired prose edited and saved; History kept the prior text. The generated
Hardware control does **not** appear on today's real data and correctly should
not: Week 1 is unplayed, every matchup scores 0.0, so no award has nominees and
there is nothing to compose. That path is exercised on synthetic data in
`tests/test_commissioner_override.py`.

**Publication state at the end of this work.** Jonathan published **Disco
Week 1** himself from his own Desk at 2026-09-05T01:39Z, while this tranche
was being built; that snapshot is `published/disco/2026/week-01.json` and was
produced by the code as it stood before these changes. **Surfeit Week 1 is
still unpublished** and publishing it is his act. Nothing here published
anything, and his Desk process on 8026 was never restarted.

**His Desk needs a restart to see this.** Jinja reloads templates per request
but Python is loaded once, so a Desk started before these changes renders the
new markup against the old card data. Every new field is guarded, so the page
degrades to its previous behaviour rather than breaking — but the new controls
will not appear until the process is restarted.

## Draft page redesign, Force Flow team-first, archive boundary (2026-09-04)

**Starting state.** HEAD `2db7e89`, one commit ahead of `origin/main` (the
previous tranche's commit had not been pushed). Working tree carried
Jonathan's own Disco Week 1 publication (`published/disco/2026/week-01.json`)
and his typo fix in the `love-sutton-brocks` preview; both were left exactly
as found and are not part of the implementation commit.

**Draft page** (`templates/public/draft.html`, `_site_css.html`,
`base.html`). Wide container (`main.wide`, 84rem) via a `main_attrs` block
the prose pages do not use; facts strip; recap callout; Market Deviations
with reaches/steals side by side from 1024px and special teams spanning
beneath (or beside a lone list); two-column team tables; capped prose. The
build passes `draft_meta` alongside the old `status_line`. Off-board picks
excluded from headline reaches (`draft_value.headline_deviations`).

**Force Flow** (`templates/public/transactions.html`,
`leaguepage/force_flow_history.py` new). Team-first on every surface; trades
show `A ↔ B`; log columns Week · Team · Move · Added · Dropped · FAAB. Moves
That Mattered is assembled from story decisions × transaction rows on
`story_candidate_id` (shared with the Desk via `weekly_signals`), grouped by
week with the issue as provenance; Commissioner notes come from
`force_flow_notes` or the decision note; rationale is labelled as inference;
"How it aged" retained. Prose fallback only when an issue has Force Flow
prose and no structured selection.

**Archive.** `PERSISTENT_TAB_MODULES = {"forceflow"}`; `_issue_ctx` omits it
from every rendered issue and from the home page's "In this issue". Snapshots
untouched (hash-checked in `test_the_snapshot_is_not_rewritten_to_achieve_that`
and against the real Disco Week 1 file).

**Measured in the browser** (Chromium pane, static server on 8090 serving
`dist/`; `.claude/launch.json` added for it). Draft page at 320/375/430/768/
1024/1440/1920: `scrollWidth == clientWidth` at every width; `main` 1344px at
1440 and 1920; deviations 2 columns at ≥1024, 1 below; team grid 2 columns at
≥1024; all 13 tables inside `.tablewrap` and scrolling internally on phones;
jump links 44px; zero interactive targets under 44px. Force Flow at 320/375/
768/1440/1920: no overflow; team links 44px after the hit-area fix. Archived
Disco Week 1 at 1440: seven sections, no Force Flow. Screenshots were taken
and inspected at 1920 (both leagues' drafts, Force Flow), 375 (Disco draft,
Force Flow) and 1440 (archived Disco Week 1).

**Desk staleness.** No launcher-side stale-process fix has landed in this
repo; a Desk started before a Python change keeps the old code until it is
restarted. Public-site changes are only visible after build + deploy.

**Claude usage.** `claude-usage` (run via its own venv under `CC and ChatGPT
Teaming`) reports a healthy collector with no pool ever captured; its
consumer rule is "task fitness first; no budget telemetry, so shape nothing
by budget." Scope was not shaped by budget.

**Surfeit Week 1 remains unpublished.** Nothing here publishes.

**Gate and state at close (2026-09-04).** 1132 passed, 2 skipped (baseline
1099; 33 added). Build 102 pages, built-output privacy audit clean;
publication QA 3 issues, 0 blockers, 4 pre-existing warnings; repo privacy
audit clean at HEAD; the full-history audit's only finding is the
long-public commit `4c24977a` (a fake database URL in a test fixture,
already split at HEAD), which exposes nothing new. Implementation committed
as `561426e` on `main`; site deployed as `site @ 48a2b72`. Jonathan's Disco
Week 1 snapshot and his `love-sutton-brocks` typo fix remain uncommitted in
his working tree, untouched.
