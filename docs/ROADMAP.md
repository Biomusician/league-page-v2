# Roadmap

Ranked product roadmap. **Future work only** — what exists today is in
`docs/HANDOFF.md`, and why it was built that way is in `docs/DECISIONS.md`.
Keep those three separate: HANDOFF gets stale if it doubles as a wish list.

Reviewed 2026-09-26 (after the product tranche; the first section below is the current ranking).

## After the product tranche (2026-09-26) — the next ten, ranked

The tranche's inventory, scoring and red team are in the session record;
the decisions are in docs/DECISIONS.md under 2026-09-26. What is left,
ranked by what it unlocks for the reader against what it costs:

| # | Item | Why it is next | Cost |
| --- | --- | --- | --- |
| 1 | A data-only refresh job: sync, record, build, deploy without an issue | The site changed three times per league in 27 days. Every return-visit idea (since-last-visit, live moves, a Tuesday Force Flow) waits on this. It deploys, so it is Jonathan's to schedule. | small, Jonathan |
| 2 | ~~Disco prior-season chain sync (`previous_league_id`)~~ | **Done 2026-11-30**, and the chain reaches 2019, not one season. See HANDOFF and the follow-ups below. | done |
| 3 | Keep the model's ledger running each week | Once the previous week is final: `scripts/derive_h2h_constants.py`, then `scripts/h2h_forecast.py` before kickoff, and again after the week completes to score it. The header opens only when the ledger beats a coin flip on 84+ games (DECISIONS 2026-09-26). | weekly, trivial |
| 4 | "In the archive" list on Disco team pages | Links only (issue title and week), whole-token callsigns, league-scoped, closed behind a count. Built on the callback fix that shipped. | small |
| 5 | Force Flow: this week above last week's selections, the log closed on phones | 10.6 screens on Disco; the ledger added a screen on The Surfeit. | small |
| 6 | Archive index: 2026 issues above the 2021 reconstruction | Readers open the archive for this season first. | trivial |
| 7 | Superlative rows: best losing score; won the game, lost the median (Disco) | Fixed labels, weekly, from data already on the landing page. | small |
| 8 | Collapse the Desk's workspace, builder, preview, Lowdown page and long-form editor into the Room | Five pages he never walks; `set_theme` must move to the Room first; ten or more test files each. | large |
| 9 | Merge the Change Inbox's redundant producers | 98 of 109 items sit in the collapsed Context group; three producers per transaction. The scorer is untouched. | medium |
| 10 | Pageview counts, if he wants them | Nobody can tell whether anyone reads the paper. A privacy decision before it is a technical one. | Jonathan |

### Follow-ups from the history warehouse (2026-11-30)

| Item | Why | Cost |
| --- | --- | --- |
| Current-season backfill: one ordinary sync once week 2 is published | The database stops at week 2; Sleeper is in week 12. Held so the Desk's week did not move under week 2. | trivial, Jonathan |
| Confirm the aliases hop, sealed, emco, fingers in `editorial/managers.json` | The schedule pins each to one Sleeper account and the 2021 results all agree, but only a confirmed alias may resolve a name to a team page. | trivial, Jonathan |
| A notability rule for history, then let interest and angles read all seasons | With seven seasons nearly every pair has met, so "has history" separates nothing. A playoff meeting, a lopsided series, a recent rematch. | small |
| Public surfaces: all-time record and rivalry line on team and matchup pages | The data and the verified finishes exist; what to show publicly is his call. Names through the existing privacy audit. | medium, Jonathan first |
| Refit the h2h model's variance on seven seasons of scores | The roadmap wanted ~170 more scores; there are now ~1,100 regular-season team-games. Scoring changed slightly in 2020, 2021, 2024. | small |

Decided against in the tranche and not to be re-proposed without new
evidence: public odds in the CTP header (until item 3 says otherwise), a
public archive search box, manager archetypes, a panic index, a shareable
roast card, weather, betting odds, collapsing his published previews.

## After phase 5 — what was left, ranked (still current for items not above)

Phase 5 closed the legacy-identity, cleanup, performance and push-readiness
backlog (docs/DECISIONS.md, 2026-09-24, seven further entries). Of the
phase 4 list below: items 1, 3, 4, 6, 7, 9, 10, 11 and 13 are done or
decided; what remains, scored the same way:

| # | Item | Why it is still open | Cost |
| --- | --- | --- | --- |
| 1 | Drop `matchup_state_legacy` | Its reader and compat code are gone and the 19 rows are exported to `data/matchup_state_legacy-export-2026-09-24.json`; the session's command classifier refused the `DROP TABLE`, so it is one manual statement: `DROP TABLE matchup_state_legacy;` | trivial, Jonathan |
| 2 | Tranche 7d, hosted cutover | Unchanged: gated on docs/CUTOVER.md. Phase 5 added no migration; the manifest is a file under `published/` and the Postgres store needs nothing for it. | gated |
| 3 | The weekly outside evidence | Fantasy Bot and DFS imports are optional and were not on file for week 3; the briefs say UNAVAILABLE and the package drafted on league facts alone. Run the two exports when they are wanted. | weekly, Jonathan |
| 4 | Republish the legacy issues as corrections | No longer needed for identity: the manifest gives all eleven pre-freeze files their names and pairs, and the build warns only for a file off the manifest. A correction is warranted by a real fix and nothing else. | none |
| 5 | Directory fsync on the publish rename | Not available on Windows; on a POSIX host it closes the last power-loss window. | trivial, host-gated |
| 6 | A GET that writes | `desk_editor._editor_context` writes `meta` and `_open_drafts` writes prose on page open; no memoised read depends on either table. A test asserting the rule would make it one. | small |
| 7 | `receipts_for_team` re-reads every snapshot per team on the build | The archive searches are memoised now; this is the next largest repeated read on the build. | small |
| 8 | Two commits in the phase-4 series do not import on their own | `cc06bb0` and `89a2ee6` each depend on the next commit's import moves; `git bisect` across the range needs `--skip`. A squash is a history rewrite and needs Jonathan's explicit approval before any push. | note |
| 9 | `section_prose_state` holds one value | Its vocabulary is `generated` / `commissioner-edited`, but every writer, including the zero-click opener that turns a Claude proposal into a draft on a Room GET, uses the default `commissioner-edited` (54 of 54 rows). Provenance (`origin`, `event`) is what the editor and the review panel actually read. Either the opener writes `generated`, or the column goes; seen when the phase-5 Desk check opened Disco's six week-3 proposals. | small |

Nothing in this list is a new data source.

## After phase 4 — what was left, ranked (superseded by the phase 5 list above)

Phase 4 closed the single-source-of-truth and publication-integrity backlog
(docs/DECISIONS.md, 2026-09-24, seven entries; the authority map is in
docs/COMMISSIONER_PORTAL_ARCHITECTURE.md). What remains, scored the same
way (impact x prerequisite value x risk reduction) / cost:

| # | Item | Why it is still open | Cost |
| --- | --- | --- | --- |
| 1 | **Republish the legacy issues as corrections** (disco and surfeit, 2026 Draft Issue and weeks 1 and 2) | They carry no frozen `matchups`/`teams`; the board matches their headings by admissible name on every build, the Draft Issues' rankings and mentions read two rosters per league on the legacy allowance, and the build warning names which. A correction with any real fix freezes identity and retires the allowance (`matchup_identity.LEGACY_NAME_MATCHING`). Jonathan's call: a correction needs a note. | small |
| 2 | Drop `matchup_state_legacy` | Kept as the record of the re-key; nothing reads it. Drop it once he has looked at the Desk once. | trivial |
| 3 | One `Storage()` per Desk request | A Room GET still opens eleven connections; the request memo removed the cost but not the shape. A request-scoped connection would remove the timeout dance too. | medium |
| 4 | Build the assembled issue once per Room request | `_editor_context` and `_add_publication_state` each assemble it. Not memoised on purpose (a GET opens drafts into empty fields first). Share the object instead. | small |
| 5 | Directory fsync on the publish rename | Not available on Windows; on a POSIX host it closes the last power-loss window. | trivial, host-gated |
| 6 | The inline `week-NN` parses | Ten unguarded `int(key.removeprefix("week-"))` one-liners remain where the key is already known to be a week; `config.week_of` is the parser. Mechanical. | trivial |
| 7 | Two decisions surfaced, not merged | A blowout is 35 points in the inbox and 40 in matchup research; a review is stale after 12 hours and a sync after 20. Decide each on purpose or leave each as is; do not merge by accident. | decision |
| 8 | Tranche 7d, hosted cutover | Unchanged: gated on the manual gate in docs/CUTOVER.md. Phase 4 added migrations 0009–0011 (matchup identity, award identity, featured), which the cutover must apply; the Postgres store carries `clear_story_decision` and the keep-the-date rule for team names already. | gated |
| 9 | Re-decide the one award that names no team | Disco's Most Interesting Strategy (2026 Draft Issue) was given to `stafford-son`, a slug from a name since changed; the build warns and the cabinet on no team page carries it. Re-deciding it on the awards page fixes the roster. | trivial, Jonathan |
| 10 | The residual Room cost | Of a Surfeit Room GET's 2,879 statements, 47% are FTS5 shadow-table reads from the archive searches in history and receipts per matchup; `get_matchups` and `playoff_outlook` are memoised now. Memoise the archive search per (query, league) next, then `receipts_for_team`, which re-reads every snapshot per team on the build. | small |
| 11 | `sleeper.OUT_STATUSES` pins `requests` into the analytics imports | Five analytics modules now import the HTTP client to read the injury vocabulary (121 ms cold per script). The vocabulary is Sleeper's, so `sleeper` owns it on purpose; if script start-up ever matters, a light `sleeper_vocab` module keeps one owner without the client. | trivial |
| 12 | A GET that writes | `desk_editor._editor_context` writes `meta` (the brief digest) and `_open_drafts` writes prose on page open; no memoised read depends on either table. A test asserting "no table a GET writes is an input of a memoised read" would make that a rule rather than a fact. | small |
| 13 | The construction detail restates the headline | "Best room and worst room N places apart" under "#1 at QB, #11 of 12 at RB" says the same thing twice; the detail should say what it costs (the Superflex twist does when it applies). Copy, not code. | trivial |
| 14 | Two commits in the phase-4 series do not import on their own | `cc06bb0` and `89a2ee6` each depend on the next commit's import moves; `git bisect` across the range needs `--skip`. Historical; not worth a rewrite. | note |

Nothing in this list is a new data source. No nflverse, no weather, no odds,
no new FantasyPros integration (docs/DECISIONS.md, 2026-09-23).


## The product rule

Sleeper already gives the league rosters, standings, scores, transactions and
player lists. League Page earns its place by answering what Sleeper does not:
what changed, why it matters, what is unusual, what to watch, what history
says, and what the Commissioner should consider writing about. A feature that
mainly reproduces Sleeper gets rethought or dropped.

Private side, the equivalent test: does this remove research, navigation, or
repetitive judgment from the weekly process? If not, it is not Tier 1.

## The Commissioner Portal

Target architecture, transition order and the manual gates live in
`docs/COMMISSIONER_PORTAL_ARCHITECTURE.md`. Ranked tranches, scored
(Impact x Prerequisite value x Risk reduction) / Cost on 2026-09-05:

| # | Tranche | Score | Status |
| --- | --- | --- | --- |
| 1 | Canonical preview (one renderer) | 32 | `shipped` |
| 2 | Issue Room shell | 19 | `shipped` |
| 3 | CTP single approval | 16 | `shipped` |
| 4 | Durable jobs table | 13 | `shipped` 2026-09-05 |
| 5 | AI WritingPacket + proposal queue UX | 10 | `partial` — the packet exists; the queue does not |
| 6 | Prose repository boundary | 10 | `shipped` 2026-09-05 |
| 7a | **Atomic local mutations + content-bound claims** | 9 | `shipped` 2026-09-07 |
| 7b | **Cloud transaction (EditorialStore)** | 9 | `shipped` 2026-09-08 — built and proved live, no route uses it |
| 7c | **Move every authoring route to the store** | 9 | `shipped` 2026-09-07 — all 35, proved structurally and by fault injection |
| 7d | **Import editorial state, then decide** | 9 | `gated` — dry run clean; see docs/CUTOVER.md |
| 8 | Hosted private beta | 5 | blocked on the manual gate |
| 9 | Cloud publication worker (GitHub Actions) | 2.4 | `deferred` until 6 and 7 |
| 10 | Portability / onboarding | 1 | seams only, no SaaS |

Durable jobs outranked the prose repository because it paid off locally on
its own, and it did: a publish now survives a Desk restart, and a publish
that does not survive says so instead of vanishing.

**Tranche 7 was rescoped on 2026-09-06 and renamed.** It was "cloud
persistence", which read as "point the app at Postgres". The live
validation tranche established that the hard part is not persistence: it
is that a single Commissioner click writes prose *and* seven pieces of
editorial metadata with no shared transaction. Moving prose alone produces
two databases that disagree about the same click. See
`docs/DECISIONS.md`, 2026-09-06.

**Tranche 7a shipped 2026-09-07.** `Storage.transaction()`, universal
content-bound approval, staleness derived rather than stored, the
proposal-already-accepted recovery, and `REVISION_REQUESTS.md` demoted to
a derived artifact. 34 of 35 authoring routes are now locally
crash-consistent and **none is hosted-safe**, which is the expected and
correct outcome: local transaction semantics do not remove a local
filesystem write.

**Tranche 7b — unified cloud editorial state.** Specified in full in
`docs/COMMISSIONER_PORTAL_ARCHITECTURE.md`. In order:

1. **Make approval content-bound.** `issue_modules.approved` and
   `matchup_state.status` become signatures over the text they cover, the
   way `approved_sha` already works for Common Tactical Picture. This is
   the cutover blocker and it is worth doing on SQLite first, where it is
   observable.
2. **Close the schema gaps.** `section_prose_state` and `prose_provenance`
   have no Postgres table; `issue_modules.approved_sha`, `issues.theme`
   and `matchup_state.revision_requests` have no Postgres column.
   `tests/test_schema_parity.py` declares all of them and will tell you
   when the list is empty.
3. **Route the staleness flags.** `_changed_since_approval` reads `meta`
   with a raw `LIKE` through `s._conn`. `editorial_meta` exists in
   Postgres; nothing addresses it.
4. **One transaction per Commissioner action**, then the supervised
   cutover, which is a data decision at that point rather than an
   architectural one.
5. **The research store** (see below) — needed for hosted authoring, not
   for the cutover.

## Sequencing gate: remote authoring

Remote authenticated authoring is **not live**, and it is blocked on a step
only Jonathan can perform: `app_commissioners` must be seeded with database
owner rights (`scripts/make_commissioner_seed.py`). RLS is *forced* on that
table and its policy requires membership, so the application cannot seed its
own allowlist by design.

Everything else in the Phase 2 list is code, and none of it is blocking Tier 1
because Tier 1 adds **no filesystem state**: its durable state is rows in
`sync_snapshots` plus the existing `story_decisions` table. Both are in
`migrations/`, in the export/import bundle, and in the schema verifier, so the
cutover surface did not grow.

**The manual gate is done** (Jonathan, 2026-09-06): migrations 0001,
0002, 0004 and 0005 applied, allowlist seeded, `DATABASE_URL` configured.
Everything downstream has been run against the real database — see
HANDOFF for the numbers and the architecture doc for the tranche 7 spec.

Structural blockers still open, in order:

1. ~~**Seed `app_commissioners`**~~ — done 2026-09-06. RLS proved from the
   assumed application roles: anon refused outright, an authenticated
   non-Commissioner reads 0 rows and cannot insert, the Commissioner reads
   all 34 and can. One click remains and nothing depends on it: reload
   PostgREST's schema cache so it can see `job_events` and
   `sync_snapshots`.
2. ~~**Prose repository**~~ — done 2026-09-05. `ProseKey` and
   `ProseRepository` (`leaguepage/prose_store.py`); the filesystem backend is
   authoritative and a Postgres one implementing the same contract exists,
   unused, behind `LEAGUEPAGE_PROSE_BACKEND`. Optimistic concurrency is real:
   an autosave that names no version is refused rather than overwriting.
   ~~**What remains is the supervised cutover.**~~ Rescoped 2026-09-06:
   what remains is tranche 7 above, and *then* the cutover. Nothing in the
   code will perform it on its own.
3. ~~**Durable jobs table**~~ — done 2026-09-05. `_JOB`, `_JOBS` and
   `_ACTIVE` are gone; job state is leased rows in `jobs` + `job_events`
   (`leaguepage/jobs.py`), and `migrations/0004_durable_jobs.sql` is written
   and **still waiting on the Supabase gate** (verified not applied,
   2026-09-06). ~~The auth dictionaries.~~ **Closed 2026-09-06.** They were
   three separate questions, not one: `_EPHEMERAL` already fails closed
   when auth is required; `_LOGIN_ATTEMPTS` throttles an allowlist of one
   address in front of Supabase's own OTP limit and is not worth a shared
   store; and `_USED_LOGIN_JTI` guards a link a hosted Desk never mints —
   now enforced rather than assumed, since a hosted Desk with no OTP
   provider refuses to mint one.
4. **Filesystem write sites** — the prose ones are gone: nine production
   write sites became repository calls, and the four CLI correction scripts
   that still edit Markdown refuse to run unless the filesystem is
   authoritative. What is left is research and build output, classified in
   the architecture doc: almost all of it recomputable, and exactly two
   shapes that are not. Traced fully on 2026-09-06, with two findings that
   change their priority: `rough-lowdown.md`'s *existence* decides both the
   Lowdown's workflow status and whether a provenance record claims AI
   assistance, so a published authorship claim depends on a file a hosted
   Desk cannot see; and `commissioner_notes.md` is an authoring input that
   reaches the next draft through the AUTHORING brief, not a note to self.
   The proposal is one seven-column `research_artifacts` table — not a
   research database, not a second prose repository, no undo.
   One filesystem write is still inside a Commissioner action:
   `REVISION_REQUESTS.md` is rewritten whenever a rewrite request is made
   or a proposal is resolved, which a read-only serverless filesystem would
   fail.
5. **Private Vercel project + env vars.**

## Product / UX backlog (from the 2026-09-08 overnight tranche)

Three independent reviews plus a rebuttal round. What shipped is in
`docs/HANDOFF.md`; what follows is what was deliberately left, ranked by
(value delivered) / (risk of breaking something).

| # | Item | Size | Risk | Note |
| --- | --- | --- | --- | --- |
| 1 | `/about/` content, and a home for the AI-disclosure paragraph | S | none | Blocked on Jonathan: it is prose, and the front-page excerpt change moved that disclosure into the issue. |
| 2 | Public reading measure as opt-in `main.reading { max-width:42rem }` | S | med | Changes bytes readers see; ~25% more scroll; a literal no-op below a 698px viewport, so it buys nothing on a phone. Do it alone with a `dist/` diff. |
| 3 | Desk token layer + one status vocabulary replacing seven | M | med | Blocked on a JS rename: `desk-editor.js` uses the literal class `approved` as application state in three places (chip patch after approve, bulk-approve filter, Collapse Approved). CSS and JS in one commit. |
| 4 | Replace the 15 native `alert`/`confirm`/`prompt` with inline states | M | low | The rewrite request is the worst of them: a single-line `window.prompt`, no section context, no history of prior requests. A `.state` pattern is specified in the review. |
| 5 | Archive: current season first; the 2021 reconstruction behind a fold | S | low | Today this year's two links sit ~55 lines down, under 52 reconstructed games. |
| 6 | Give the issue's matchup section what `/matchups/` already has | M | med | `/matchups/` is a strict superset: same prose plus tier tags, team links and archive callbacks. The newspaper carries the inferior copy of its own flagship. Card metadata is live, so an archived issue must not bake it in. |
| 7 | Pin the Change Inbox baseline | S | low | `reviewed_at` is NULL on every snapshot row and Disco has exactly one, so its inbox diff is effectively off. Either auto-pin on the next sync or move the button somewhere it gets pressed. |
| 8 | Team-name normalisation at publish | M | med | Two teams named in the live Week 1 issue no longer exist. Fixing the published copy is a republish and a Commissioner act; stopping the next one is a build check. |
| 9 | Room: 3.8s / ~200KB per load; 6 `location.reload()` sites | M | med | Accepting a QA fix or requesting a rewrite costs a full reload. Approve already patches in place, which is the model. |
| 10 | Desk re-entry memory | S | low | Nothing anywhere remembers where he was; the Room's hash survives a tab, not a browser restart. |

Explicitly rejected rather than deferred:

- **Deleting the Story Board** and **stripping Approve from the Matchup
  Lab** — both collide with "do not remove functionality", and the second
  would have silently killed the repetition log (see `docs/DECISIONS.md`).
- **Cutting public nav from nine destinations to five by deleting
  Standings and Black Box** — measured at Week 1, which is the emptiest
  moment of the season for exactly those two pages. A nav slot is a
  season-long decision.
- **Quieter chips that draw the unapproved state as absence** — inside a
  collapsed `<details>` an unwritten matchup child becomes pixel-identical
  to a written one.


## Ranked next ten (re-scored 2026-09-23, after the phase-3 red team)

Scored the same way as the tranche table above: what it costs the
Commissioner or a reader every week, divided by size, with a penalty for
anything that needs his prose or his approval to finish. Items 1-4 came out
of the five-critic attack on the phase-3 consolidation and are new; 5-10
survive from the 2026-09-08 list, re-ranked against them.

| # | Item | Size | Risk | Why it is here |
| --- | --- | --- | --- | --- |
| 1 | **Fold `front_page.py`'s scorer into `significance`** | M | med | It carries its own hand weights (94, 86, 80 … 64) and `items.sort(key=-weight)`, reads nothing from `significance`, and decides the public lead story — the single most-read editorial judgement the product makes. "One ranking" is true of the Desk and false of the front page. |
| 2 | **Teach the shared stream the author-feature rule, and unify "roster built lopsided"** | S | low | `matchup_interest` and `front_page._team_to_watch` both exclude his own roster from promotional slots; `story_signals` does not know the rule, so Disco's #1 story in PREP.md is his own team. Worse, the same signal is implemented twice with different thresholds and the two disagree about which roster it is. |
| 3 | **Retire or repair `matchup_state`** | M | med | Demoted from the public board in `c4e904f` without either of its defects being fixed: publication never advances it, and it is keyed on a display slug that strands rows when a team is renamed. Live it reads Surfeit week 1 = 7 rows for 5 games, Surfeit week 2 = 0 rows, Disco week 2 = `packet_ready` on an issue published 2026-09-18. Eight statuses the Commissioner has to know the site ignores. |
| 4 | **Guard the name-matching fallback with `confirmed_at` vs `published_at`** | S | low | The two published week-2 issues predate frozen `matchups`, so their cards resolve by matching a heading against today's names. A public name confirmed AFTER an issue published cannot be the name in that issue's headings, and refusing it is a no-op on every current row. The alternative — an r2 revision of both issues carrying a frozen list — is a Commissioner act, not a build change. |
| 5 | **Atomic publish write** | S | low | `publish_assembled_issue` uses a plain `write_text`, so a crash or a full disk leaves a truncated snapshot. `published_weeks` now tolerates one; `site_build._load_snapshots` still raises on it. Write to a temp file and `os.replace`. |
| 6 | **Team-name normalisation at publish** | M | med | Two teams named in the live Week 1 issue no longer exist. Fixing the published copy is a republish and a Commissioner act; stopping the next one is a build check. |
| 7 | **Give the issue's matchup section what `/matchups/` already has** | M | med | `/matchups/` is a strict superset: same prose plus tier tags, team links and archive callbacks. The newspaper carries the inferior copy of its own flagship. Card metadata is live, so an archived issue must not bake it in. |
| 8 | **`/about/`, and a home for the AI disclosure** | S | blocked | Sharper now than it was: the home-page cards carry an AI mark and there is nowhere on the site that explains what it means. Blocked on Jonathan — it is prose. |
| 9 | **Room: 3.8s / ~200KB per load; 6 `location.reload()` sites** | M | med | Accepting a QA fix or requesting a rewrite costs a full reload. Approve already patches in place, which is the model. |
| 10 | **One definition per fact** | S | low | `OUT_STATUSES` is defined in four modules and `SPECIAL_TEAMS` in two. `SYNC_STALE_HOURS`, `REFERENCE_STALE_DAYS`, `PLAYERS_STALE_HOURS` and `WORTH_A_LOOK` were consolidated this tranche after each of them had drifted or been left behind by a scale change; these are the same shape and have not bitten yet. |

Dropped from the previous top ten, with the reason: **"Pin the Change Inbox
baseline"** (shipped — publication pins it, bounded by the published week);
**"Desk re-entry memory"** and **"Archive: current season first"** (still
wanted, but they cost a reader nothing per week and now sit below these).

## Status key

`shipped` · `partial` (usable, not finished) · `planned` · `deferred`

---

## Tier 1 — the weekly triage loop

The target experience: **Sync → What changed? → Top stories ranked → Issue
research refreshed → Write.**

| # | Feature | Status | Depends on | Rationale |
| --- | --- | --- | --- | --- |
| 1 | **Commissioner Change Inbox** | `shipped` | sync snapshots | Replaces opening five pages and diffing by eye after every sync. |
| 2 | **Postgame issue auto-refresh** | `shipped` | matchup packets | One issue that evolves, rather than a preview workflow and a disconnected recap workflow. |
| 3 | **Story Significance engine** | `shipped` | 1, matchup interest | Separates an interesting fact from a newsletter story, and says why. |

Shipped in this tranche as one coherent workflow. See HANDOFF for what each
piece actually does and where.

**Known follow-ups, not blockers:**

- Streak and all-play divergence are captured in the snapshot payload but are
  not yet emitted as their own change items; they currently reach the inbox
  through the existing analytics candidates.
- The inbox merges change items with the weekly Story Board. The older
  `/stories` Story Board page is now redundant for weekly issues and should be
  folded into the inbox once the inbox has survived a few real weeks.
- Draft-receipt change items (a Reach suddenly performing) are Tier 4 #14.

**Morning Force Flow loop (explored 2026-09-05, `planned`):** both leagues
run FAAB with daily waivers on (the synced settings say `daily_waivers=1`,
Disco clearing at hour 5 and Surfeit at hour 2), so "after waivers run" is
every morning. What already exists: the public Force Flow tab renders every
completed move with a deterministic reading and the Commissioner's per-move
note, the Desk Force Flow page has a note box on every row, and the Command
Brief's MARKET section ranks the new moves. What is missing, in order:

1. An unattended morning sync (Windows Task Scheduler running
   `scripts/sync.py`), which is a machine-level change and his to approve.
2. "New since the last deploy" on the Desk Force Flow page: the moves that
   arrived after `last_public_change`, note boxes first, so the morning is
   three notes and a click rather than a scroll.
3. A tab-only deploy: build, deploy, verify, with no snapshot stage, so the
   standing tab can go out without an issue publish. Today the unchanged-text
   path of an issue publish does this by accident.
4. Draft notes, never auto-published: a Claude Code morning pass reads the
   brief's MARKET section and writes note proposals into the Desk for him to
   accept or discard. The deterministic reading publishes on its own; prose
   waits for him, per the standing rule.

**Deferred from the overnight editorial pass (2026-09-04):**

- Source disagreement: import a second reference (rest-of-season ECR or a
  projection set) so the Command Brief's SOURCE DISAGREEMENT section can
  measure a gap instead of saying it cannot. `planned`.
- Team-name history on sync: keep every Sleeper team name a roster has
  carried, so a former name in old copy (Disco Week 1 Hardware's "George &
  Friends") is matched structurally rather than by elimination. `planned`.
- Cross-league lane reuse: Tracks and Fades draw the same national-source
  paragraphs into both papers. The coherence check reports it; the section
  authoring workflow should prevent it with a per-league angle. `planned`.

---

## Tier 2 — the consumer half

Do not start until Tier 1 has been used in a real weekly cycle.

| # | Feature | Status | Depends on | Rationale |
| --- | --- | --- | --- | --- |
| 4 | **Personalized "Your Team"** | `shipped` | none | `team_briefing.py`: the briefing, editorial weighting, season-stage section order, storyline, quality-ranked mentions. |
| 5 | **Playoff scenario explorer** | `partial` | 4 | `team_analytics.playoff_outlook` already produces bands and percentages with an honest too-early stage. Missing: per-game leverage and rooting interest. |
| 6 | **Transaction decision ledger** | `partial` | none | `transaction_analysis` already snapshots rationale and tracks outcome and rank shift. The at-the-time reading is now public on Force Flow, team briefings and Scout View. Missing: the how-it-aged column, which needs played weeks. |
| 7 | **Matchup forecast + upset path** | `partial` | 5 | Structural edge, vulnerability, form and receipts all exist. Missing: the upset-path narrative. |

Recommended order within Tier 2: **6 → 4 → 7 → 5.** The ledger is closest to
done and produces newsletter material immediately; the scenario explorer is
the most work and the least useful before week 6.

---

## Tier 3 — depth

| # | Feature | Status | Depends on | Rationale |
| --- | --- | --- | --- | --- |
| 8 | **Receipts / takes tracker** | `shipped` | 1 | `takes.py`: Track This Take, seven-status lifecycle, six evidence hooks with horizon and sample-floor gating, retroactive candidate scan, Change Inbox integration, gated public receipts. The engine recommends; the Commissioner rules. |
| 9 | **Smart archive recall** | `shipped` | none | `history.py` adds prose-quality filtering, whole-sentence quotes from the issue body, and asymmetric repetition suppression on top of `story_memory`. Live on Disco matchup pages. |
| 10 | **Consumer email digest** | `planned` | remote auth, Resend | Separate data model from Commissioner mail. Never send whole issues; the site stays canonical. |
| 11 | **Trend visualizations** | `planned` | 4 | Sparklines with a textual reading attached. Score history already reaches team pages; the Performance table is now the midseason lead section and is the obvious place for one. |

---

## Tier 4 — later

| # | Feature | Status | Depends on | Rationale |
| --- | --- | --- | --- | --- |
| 12 | **Mobile quick capture** | `planned` | remote auth | Under 15 seconds from phone to a Commissioner Note attached to a team/matchup. Browser speech-to-text only; no custom voice service. |
| 13 | **Polls / reactions** | `planned` | none | Giscus needs GitHub accounts. Needs an abuse-resistant model with no custom account system. |
| 14 | **Draft "how it aged"** | `planned` | 6 | REACH/STEAL stays immutable market analysis; the ageing is a separate, additive layer. |
| 15 | **Universal search / command palette** | `deferred` | none | Useful as the Desk grows. Must not become a frontend framework. |

---

## Merges and drops recommended

- **#3 into #1.** Significance is not a separate surface. It shipped as a
  module (`significance.py`) that the inbox consumes, and it is reusable by
  anything else that needs to rank candidates.
- **The weekly `/stories` Story Board into the Change Inbox.** Two pages now
  rank the same candidate stream with different models. Keep the Story Board
  for the draft issue, where there is no sync-to-sync diff.
- **#8's "auto status" stays advisory.** A take is never marked wrong by the
  engine; it proposes and the commissioner decides. Small samples lie.
- **#5 must not ship before week 6.** `playoff_outlook` already refuses to
  print percentages early, and that restraint is the feature.

## Standing constraints

- Nothing reaches `dist/` without commissioner approval and publication.
- Significance diagnostics, ignored items, notes, briefs, evidence and internal
  confidence are private. `audit_output()` enforces it; keep the tests.
- Every Tier 1 Commissioner surface has to work on a phone.
- Sync must not feel slow. Timings are recorded per step on the sync job.
- Ranking tests use synthetic scenarios; no test depends on live results.
