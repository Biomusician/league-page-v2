# Decisions

Rationale matters more than the decision. Newest at the bottom.

## 2026-08-29 — Static publish, no public server

Published issues are immutable by design (spec §31), so the public site is rendered
to static HTML at publish time. Consequences: no hosting cost beyond static pages,
no public auth, and the Commissioner's Desk runs purely on localhost — its "auth"
is that it never leaves this machine. Chosen over a hosted FastAPI app because the
machine/stack budget (no Node, no Docker) and the immutability requirement made a
live server pure overhead.

## 2026-08-29 — Stack: FastAPI + Jinja2 + htmx + SQLite

Python-only, matching the machine (three Pythons, no Node) and Jonathan's
boring-flat-readable preference. htmx is vendored as a single static file and gives
the desk its interactivity (regenerate paragraph, lock paragraph, approve) without
writing JavaScript. One SQLite DB for everything, mirroring Fantasy Bot's proven
raw-JSON-blob + indexed-columns pattern.

## 2026-08-29 — New repo, code copied (not shared) from Fantasy Bot

Fantasy Bot is decision-support for Jonathan's own teams; League Page is a
publication system for two leagues. The Sleeper client/storage/sync layers were
copied and adapted rather than imported so the two products can evolve
independently. Deliberate duplication over coupling.

## 2026-08-29 — Editorial identity in git JSON; mutable editorial state in SQLite

Manager identities, coalitions, recurring/retired bits, and sensitivity flags live
in `editorial/*.json` — git-tracked, diffable, survives any DB rebuild, editable by
hand. Things that accumulate at runtime (bit usage log, takes/receipts, later issue
workflow state) live in SQLite. Split chosen so wiping/rebuilding the DB never
destroys hand-curated lore.

## 2026-08-29 — Archive imported from Google Drive as git-tracked markdown

The historical newsletters (~40 Google Docs, 2019–2025) are exported to
`archive/<league>/*.md` with small frontmatter headers and checked into git; SQLite
only indexes them (FTS5) for search. The corpus is the long-term asset; the index
is disposable.

## 2026-08-29 — Claude generation via Anthropic API, key in .env — SUPERSEDED

Superseded same day by the entry below; kept for the record.

## 2026-08-29 — Claude Code is the editorial AI; no LLM API dependency in V1

Jonathan corrected the architecture: the V1 pipeline is Sleeper/archive/metadata →
deterministic analytics → structured editorial context → **Claude Code**
authoring/editing → git-tracked published issue. The deployed site must not need an
LLM API to function, and creating a weekly issue must not require separate API
billing. Consequences: no `.env`/API-key requirement anywhere, the `anthropic`
dependency was removed, and the core AI integration is
`scripts/build_editorial_packet.py`, which emits a self-contained authoring context
directory for a Claude Code session. Generated prose is never auto-published. A
one-click in-app API authoring feature remains possible but is explicitly post-V1.

## 2026-08-29 — Verification statuses on editorial metadata

Manager aliases and coalition/roster mappings carry an explicit status: confirmed
facts live in `aliases` / mappings marked `confirmed`; inferences live in
`unverified_aliases` / mappings marked `inferred` with their evidence; rejected
inferences are kept (marked `rejected`) so they aren't re-inferred later. Generated
copy and editorial packets use confirmed material only. Chosen after the
manager-alias inference (a Sleeper handle plausibly matched to an archive
nickname) showed how easily a plausible guess could leak into published prose
as fact.

## 2026-08-29 — Plain HTML forms for the Desk, htmx deferred

The Commissioner's Desk V1 uses server-rendered pages with plain POST forms — no
JS at all. htmx (vendored) becomes worth it when Matchup Lab needs per-paragraph
regeneration UX; adding it before then is speculative.

## 2026-08-29 — FantasyPros ECR as the "ADP" reference source

True ADP isn't freely snapshot-able, but Fantasy Bot's cache already scrapes
FantasyPros expert-consensus ranks (ECR) in the right formats (half-PPR for 1QB
Surfeit, superflex for Disco), refreshed 2026-08-29. Imported as documented
snapshots under `data/adp/` with source name, retrieval date, and format recorded;
every delta the app shows names the dataset ("FantasyPros ECR", not "ADP"). The
importer is an abstraction — any CSV/JSON source with the documented shape can
replace or sit beside it. Missing players yield "no reference rank", never a
fabricated value.

## 2026-08-30 - Private GitHub hosting; Vercel deploys the site branch, never the source

Source lives in PRIVATE repo Biomusician/league-page-v2 (the 2022 public fork
Biomusician/league-page is unrelated and preserved). Vercel's Git integration
would serve the repository root as static files, and the public build cannot
run in CI anyway (it reads the private local SQLite DB), so the deployment
unit stays the locally built, privacy-audited dist/: scripts/push_site_branch.py
syncs it to the "site" branch, which is the Vercel production branch. A
vercel.json on both branches sets git.deploymentEnabled.main=false so a main
push can never deploy. Chosen over committing public-safe build inputs for CI
because that refactor would enlarge the privacy surface for zero reader-visible
gain.

Before the first main push, history (23 commits) was purged with
git-filter-repo: commissioner_notes.md and PREP.md removed from all commits,
two handle strings replaced in old blobs. Rationale: the standing rule is that
real Sleeper handles never enter git at all, and "the repo is private" is one
compromised account away from not mattering. Commissioner notes are local-only
files now, like managers.json. Pre-rewrite history: local bundle
League-Page-pre-github-history-2026-08-30.bundle (gitignored) plus the
2026-08-29 private bundle. scripts/audit_repo_privacy.py gates future main
pushes; the site branch is audited by site_build.audit_output at build time
instead (it knows the verbatim-archive and public-team-name exemptions).

## 2026-08-31 - Remote authoring: cloud-native (Option A), not a Cloudflare bridge

Recon settled this rather than taste. Three measurements decided it.

1. The migration payload is tiny. Authoritative Commissioner state is 247
   database rows + 14 meta keys + 38 prose files (57 KB) - 1.9% of the
   database. The other 12,749 rows (players, rosters, matchups, drafts,
   transactions, archive FTS) are Sleeper/archive cache that any sync
   rebuilds from scratch. Migrating "the database" is not the job;
   migrating a few hundred rows and 57 KB of prose is.
2. Compute already fits a serverless request budget. The heaviest read
   path (positional_profile) is 0.05s, a ghost brief 0.04s, a full sync
   2.6s, a full public build ~1.5s. Vercel Hobby allows 10s per request.
   Nothing here needs a long-running process except by current habit.
3. The real obstacle is not compute or data volume - it is that CURRENT
   PROSE IS FILESYSTEM-AUTHORITATIVE (editorial/**/*.md), and job state
   lives in process memory (daemon threads in sync_jobs/publish_jobs).
   Both die on a serverless runtime. Those are the only two structural
   blockers, and both are contained.

Option B (Cloudflare Tunnel + Access over the localhost Desk) was
rejected as the target architecture because it fails the stated primary
goal: it requires the Windows desktop to be powered on and the Desk
running. That is the dependency the tranche exists to remove. It remains
a legitimate emergency stopgap and is documented as such, not built.

Chosen target: private FastAPI app on its own Vercel project + Supabase
Postgres + magic-link auth + Resend inbound email, with the localhost
Desk retained as fallback against the SAME cloud store (never a second
independent store that can diverge).

Sequencing, deliberately: security and recoverability first (done -
verified export/restore, allowlisted magic-link auth, a middleware that
closes every route by default with one explicit public list and a test
that enumerates the live app to prove it). Then the two structural
blockers (prose repository, durable jobs table). Then email proposals.
Remote publishing stays last and stays optional; local Publish & Deploy
is proven and must not be weakened to gain convenience.

Cost expectation: Supabase free tier, Resend free tier, a second Vercel
project on the existing account. A few hundred rows and 57 KB of prose
will not approach any free-tier limit for years.

Hard constraint discovered: every remaining path requires an external
account (Supabase, Resend, or Cloudflare). Claude cannot create accounts,
so those steps are Jonathan's, and the work was scoped to leave exactly
that and nothing else.

## 2026-08-31 - Supabase email OTP over magic link; server-side exchange

Magic links need Redirect URLs registered in the Supabase dashboard, which
means authentication could not be tested until a hosted URL existed, and
they add redirect-handling surface. A six-digit email OTP needs no
dashboard configuration, so sign-in became testable locally the same day
and the eventual private Vercel URL can be added without touching code.

The OTP exchange runs server-side rather than through Supabase browser
SDK. Consequence: no Supabase credential of any class is ever handed to
the browser, not even the publishable key that Supabase designs to be
browser-safe. The browser posts an email and a six-digit code and receives
our own signed session cookie; a regression test asserts no key appears in
rendered HTML.

Authorization is deliberately kept out of Supabase. Supabase answers who
someone is; the Commissioner allowlist answers whether they may use this
application, and it is consulted independently before an OTP is sent and
again after it is verified, against the address Supabase returned rather
than the one the form posted. Row Level Security repeats the same rule at
the database with a forced policy over an app_commissioners table, so the
answer does not depend on the application being correct.

Also changed: the pending email address moved out of redirect URLs into a
signed short-lived HttpOnly cookie. URLs end up in browser history and
server access logs, which is the wrong home for a personal address, and
the move incidentally made the allowed and rejected sign-in responses
byte-identical.

## 2026-08-31 — Hosted persistence talks to Supabase over PostgREST with the Commissioner's own token

The hosted Desk needs Postgres, and there were three ways to reach it: a
service-role key, a direct Postgres connection with `DATABASE_URL`, or
PostgREST carrying the signed-in Commissioner's JWT. Chose the JWT.

Why: it is the only option where the deployment holds no secret capable of
reading Commissioner data on its own. A service-role key bypasses RLS
entirely, so a single leaked environment variable would expose everything and
the forced-RLS work in migration 0001 would be decoration. A direct Postgres
connection has the same problem plus serverless connection-pool pain. With the
user's token, the policy in the database is the enforcement point, the same
allowlist decides access in the app and in Postgres, and revoking a
Commissioner in one place revokes them everywhere.

Consequence to plan around: a background job has no user token. Anything that
must run without a signed-in person (scheduled sync, queued publish) needs its
own answer, and the honest options are a narrowly-scoped server credential
used only by that path, or requiring the job to be started by a signed-in
session that supplies the token. Not resolved here; do not reach for the
service-role key by reflex when it comes up.

`DATABASE_URL` remains SECRET-class and local-only. It is used by migration
and seed tooling run from this machine and is deliberately NOT a runtime
dependency, so it never needs to exist in any hosting environment.

## 2026-08-31 — The allowlist bootstrap is a human step on purpose

`app_commissioners` cannot be seeded by the application, because RLS is forced
on that table and its only policy requires membership. This is not an
oversight to engineer around: an application able to write its own allowlist
does not have an allowlist. The first row is inserted with database owner
rights, either from the Supabase SQL editor or by `DATABASE_URL` tooling.
`scripts/make_commissioner_seed.py` generates it from `.env` so the address is
never committed and never retyped.

## 2026-08-31 — Sidebar features are data editions plus commissioner prose

The All-City Team is the first recurring sidebar feature, and it set the shape
for the ones after it. A feature edition is one git-tracked JSON file under
`editorial/features/<feature>/<edition>.json`, bound explicitly to a single
`(season, issue_key)` and optionally to a league list. `leaguepage/all_city.py`
validates it and renders the structured half (the roster table, the rule
footnote, the near-miss list); the surrounding copy is an ordinary
commissioner-owned `sections/<feature>.md`, so the Desk editor, the revision
history, the approval gate and the ROUGH DRAFT block all work with no new
plumbing. The module registers in `MODULE_DEFS` like any other and sits in
`OPT_IN_MODULES`, so an issue only carries it when the commissioner asks.

Why editions bind to one issue instead of "latest wins": rerunning the lineup
in week 8 must not retroactively change what week 1 published. A new run is a
new file with a new `issue_key`, the old file stays where it is, and the frozen
snapshot in `published/` was already immune anyway. Belt and braces, cheaply.

Why the data carries the rule and the code enforces it: `validate_edition()`
re-derives the exact-match test from the player's own name rather than trusting
the JSON, checks the roster against the declared format (no duplicate slots, no
missing K, no third running back), and refuses any qualification tier that
disagrees with the recorded census population. A malformed edition reports
`needs_review` on the Desk and renders nothing.

Why the public/private split is a field allowlist rather than a denylist:
`PUBLIC_ENTRY_FIELDS` is the only thing the renderer reads, so a private field
added to an edition later cannot leak by being forgotten about. Evidence IDs,
source URLs and research notes stay in the local file for pre-publication
review and never reach `dist/`.

## 2026-08-31 — The All-City rule is municipal class, not population

Every population floor we tried was arbitrary, and each one either threw out
Aubrey, Texas (5,006) or let in Gibbs, Missouri (village, 70). The rule that
survived red-teaming is the legal one: the place must be an incorporated
municipality its own state classifies as a **city**. Towns, villages, boroughs
and unincorporated communities do not qualify at any size.

The consequences are the feature. Chase, Kansas is a city of 396, so the
consensus WR1 starts. Bowers, Delaware is a town of 278, so TE1 sits. McBride,
Michigan is a village of 189, so TE2 sits. Gibbs, Missouri is a village of 70,
so the consensus number one overall player in fantasy football sits. A rule
that costs you the best player in the pool is a rule that is actually doing
something.

Population still appears, purely as the tier label (100,000+ Marquee City,
5,000–99,999 City, under 5,000 Technical Qualifier), and the validator enforces
that the tier matches the recorded number so nobody can promote a small town by
feel. A named Washington, D.C. exception was considered and dropped as
unnecessary: Washington, Pennsylvania is an incorporated city of 13,176, so the
name clears the default rule on its own.

## 2026-08-31 — Rules variants are sibling features, not a flag

The All-Marquee Team is the All-City Team with a 100,000 population floor. It
is implemented as a second module (`all-city-marquee`) of the same kind, whose
editions live in `editorial/features/all-city-marquee/`, rather than as a mode
switch on the first one. The feature key IS the module key, so the whole cost
of a variant is a directory and one line in `MODULE_DEFS`.

The alternative was one edition with a `variant` field and one module that
renders whichever the commissioner picked. Rejected because the two are
genuinely different articles that can run in the same issue, side by side, with
their own prose, their own approval state, and their own place in the running
order. A flag would have forced them to be alternatives to each other.

Two things generalized to make it work, and both are data-driven rather than
special cases: `rules.minimum_population` (validated, and it also forces every
starter to record a population), and `columns`, which picks the table's columns
from a known set. The marquee edition prints population where the parent prints
qualification tier, because in an edition where every row is a Marquee City the
tier column says the same thing seven times.

## 2026-08-31 — Two named rulings in the marquee edition, both printed

The 100,000 floor forced two calls that the parent edition never had to make,
and both are written into the data and rendered rather than buried.

**Washington, D.C. runs on a named exception.** The sources conflict on their
own terms: the Census Bureau's District of Columbia geographic guide records
that the District has one city, Washington, coextensive with it, and the
standard list of U.S. municipal corporations ranks Washington 22nd, while the
Bureau's population-estimates glossary treats the District as a county
equivalent and defines incorporated places without reference to it. Picking the
first reading is worth 93 places of receiver (Parker Washington at overall 65
instead of Denzel Boston at 158), which is exactly why it should not be silent.
It renders as a numbered footnote under the table so a reader can disagree with
it on the facts. The new `exception` field exists for this and nothing else.

**The allied-cities clause reads "no QUALIFYING U.S. city."** The premise
allowed U.S., French, UK and Swedish cities from the start, and in the parent
edition the clause never once decided anything, because London, Ohio (10,279)
covered Drake London on its own. Under the floor, London, Ohio fails and the
escalation hands over Greater London. Reading the clause as "no U.S. city of
any size carries the name" would have kept a WR8 out of the lineup on a
technicality about a village in Madison County, and would have left a rule in
the book that can never fire.

The floor is worth recording in one line: it costs the roster the consensus
RB1, RB2, WR1, TE3 and K1, and leaves exactly two qualifying kickers in the
league, both named Tyler.

## Publication quality gate: warnings are the override (2026-09-02)

A pre-publish checker that can be silently bypassed protects nothing, and one
that blocks on judgment calls gets turned off. So the severity model is two
levels with no third:

- **Blocker** — something no reader should ever see: an internal roster id or
  slug, a raw placeholder, markup that failed to render, a broken link, an
  included section with no copy, a private handle. Publication stops.
- **Warning** — a possible stale statistic, a probable typo, an inconsistent
  team name, a methodology tension. Publication proceeds. The Commissioner
  reading it and publishing anyway IS the override, so there is no override
  UI, no acknowledgement flag, and no way for a warning to become a blocker.

`privacy=True` findings are blockers with no path around them anywhere in the
codebase. The ignore store is consulted only for warnings, so dismissing a
finding can never unblock a publish even if the id is dismissed by hand.

**Voice is not a defect.** This is the constraint that decided every copy
detector. Fragments, slang, deliberate capitalization, invented compounds and
Air Force jargon are the product being sold; a gate with opinions about them
would be worse than no gate. Every copy check is therefore mechanical and has
one unambiguous correct form: a doubled period, a repeated word, a comma
where a full stop belongs, "way to many". Thirteen samples of real published
prose are pinned as must-not-flag tests, so a future detector that starts
homogenizing style fails the suite rather than the newsletter.

**Machine copy never imitates the Commissioner.** Scout View, the Model
Board, the front-page briefing and the team briefings all read like an
intelligent analyst's notes: no jokes, no analogies, no verdicts on people,
no predicted winners. This is not timidity — it is what keeps his voice worth
something. A site where everything sounds like him is a site where nothing
does.

## Corrections are additive; the original snapshot is never rewritten (2026-09-02)

Published issues are immutable, and fixing a typo must not cost that. A
correction is a NEW file (`draft.r2.json`) beside the original carrying
`revision`, `revises`, `revision_note`, `original_published_at` and
`revised_at`. The site renders the newest revision and prints "Updated <date>
· <note>"; the original stays on disk and in git as the record of what
actually went out that day.

Rejected alternatives: editing the snapshot in place (destroys provenance and
makes git history lie about what was published), and keeping a separate
errata page (nobody reads errata; the reader needs the corrected text where
the mistake was).

`scripts/apply_qa_fixes.py` is deliberately narrow — it applies only findings
carrying an exact `fix_from`/`fix_to` pair, and only the COPY category ever
carries one. What a team is called and what a number means are the
Commissioner's calls. A test asserts that no finding outside COPY can offer
an automatic fix, so widening the script's reach requires changing that test
on purpose.

## Analytical rank is not editorial importance (2026-09-02)

The positional profile ranks every room a league starts, K and DEF included,
and that is correct: it is a fact about the roster. But "K is your
second-best strength" is not a headline, and it was one — team pages led with
Ka'imi Fairbairn and Cam Little as Biggest Reach because overall ECR puts
every kicker below the draftable range, making an 80-pick "reach" a fact
about the reference board rather than a roster decision.

The split: analytical surfaces (tables, full boards, per-pick rows) rank
everything; editorial surfaces (headlines, briefings, front-page items, Scout
View, Model Board) lead with QB/RB/WR/TE. A special-teams room reaches a
headline only when it is league-best or league-worst, and never displaces a
skill-position line. `draft_value.SKILL_POSITIONS` is the single definition
both halves read.

## Repetition: facts may repeat, callbacks may not (2026-09-02)

"Team 1 leads 2–1" is the current state of a rivalry and belongs on the
matchup page every week it is true. A quote from a 2019 newsletter read two
weeks running stops being a callback and becomes furniture. So the
suppression is asymmetric: a recently-surfaced archive quote is dropped from
the candidate list outright, while computed facts are merely demoted.

Surfacings are recorded per WEEK, not per build (`history_shown:` and
`receipts_shown:` in meta), which is what makes rebuilding or redeploying the
same week idempotent — the alternative, a counter, would exhaust every
callback in a league by the third redeploy.


## Takes: he marks them, the engine only ever recommends (2026-09-03)

The receipts engine shipped in the previous tranche extracted claims from
published prose with a regex. Across two real issues it produced exactly one
live receipt, and the failure was not the regex — it was the premise. A
receipt is funny because somebody stuck their neck out on purpose, and a
machine cannot tell the difference between a sentence that was a bet and a
sentence that was just a sentence.

So a Take is created by a deliberate act, and two database columns keep the
authority where it belongs. `status` is the Commissioner's verdict.
`recommended_status` is what the engine computed. They are never merged: an
engine that leans one way while he holds the other is a visible disagreement
in the ledger rather than a silent overwrite, and that disagreement is
frequently the interesting part.

`public` defaults to 0 and only a deliberate act sets it. The consequence is
that with no approved takes the front page shows no receipt at all, and that
is the correct output rather than a gap to fill.

**Two gates before any evidence hook runs**, both answering TOO EARLY rather
than guessing: the take's own review horizon, and a per-topic sample floor.
A take that loses one week is not wrong, and a system that says so stops
being funny and starts being stupid. Playoff claims need six played weeks;
positional, draft and transaction claims need three; a matchup prediction
resolves on the actual result immediately, because that is what it was.

**Draft claims never re-classify REACH or STEAL.** That comparison is between
one selection and the reference board on the day, it is immutable market
analysis, and re-scoring it later would be rewriting history to win an
argument. What is testable is whether the player is still on the roster,
whether he starts, and what he scores.

The calibration decision reaches all the way into this feature. Special-teams
players are named in evidence but never carry a verdict — kickers start every
week, so "did he start" says nothing about a claim — and the retroactive
candidate scan refuses to offer a claim that is only about a kicker or
defense "premium", because that measures the reference board's shape rather
than a roster decision. Enforcing it at capture time means the error cannot
re-enter through the take ledger the way it entered the 2026 Surfeit
rankings.

## A paraphrase is never presented as a quotation (2026-09-03)

The Commissioner can edit the text when he tracks a take — trimming a
sentence to its claim is a reasonable thing to want. That makes the stored
quote no longer his published wording, and an archive that presents it inside
quotation marks anyway is putting words in his mouth in his own record.

`verbatim` is therefore decided by the system, not by a checkbox: the quote is
compared with the section source at creation. A paraphrase renders as "he
wrote this, in substance" with no quotation marks, and `pubqa.check_receipts`
makes presenting one as a quotation a publication blocker rather than a style
preference.


## The schedule was always there (2026-09-03)

The playoff model paired the league at random for every remaining week and
said so in a note under the table. The reason given in the code was
"schedule beyond sync unknown", and that had been true for exactly as long
as nobody checked: Sleeper serves the pairings for any week you ask for,
filled with zeros until they are played. One league's week 3 was sitting in
the database, fetched before week 1 kicked off, with complete `matchup_id`s
and no points.

So the constraint was in the sync loop, not in the data. `ingest` asked only
for weeks up to the current one.

This matters beyond the odds themselves. A model that does not know who is
playing whom cannot answer "how much does Sunday move my odds", which is the
question a manager actually has, and it cannot answer "who should I be
rooting for", which is the question that makes a league chat fun. Both fell
out of the same simulation run once the schedule was real.

The lesson worth keeping: a disclaimer that has been in the code for months
is not evidence that the limitation is real. It is evidence that somebody
wrote it down once.

## The engine recommends, the gate stops crying wolf (2026-09-03)

Five publication blockers had no override path and fired on sentences that
were fine: "a classic man-vs-machine week" read as a leaked internal slug,
a code span containing `**` read as bold that failed to render, "playoffs
are coming soon" read as a stub, "weeks XXX through XXI" read as a
placeholder in a newsletter that numbers its volumes in Roman numerals.

A gate that blocks a good sentence gets switched off, and then it protects
nothing. Every one of those was narrowed so the real defect is still caught:
a genuine matchup slug has a multi-segment side, a genuine placeholder sits
alone on a line, a heading indented four spaces still trips the
unrendered-heading check because that is exactly what it looks like.

The same pass added two misses it should always have caught: a lowercase
`roster 4` (the flagship identity blocker was case-sensitive) and a relative
image source, which points at a directory the published page is not served
from.

## An alias is only private until he publishes it himself (2026-09-03)

The build audit read Sleeper handles out of `managers.json` and nothing
else. Aliases are precisely where real first names and nicknames live, so
the strings most likely to identify somebody were the ones the audit could
not see.

Adding them flagged 103 violations on a clean build, because half those
aliases are not private at all: managers put their own nicknames in their
team names. A name he published himself is his to publish.

So the audit subtracts anything appearing inside a current public team name,
compared on a normalised form, because an alias is often the slugified team
name and that slug is in every URL on the site. Aliases are only scanned
when the caller can say what the public names are; without that list the
audit falls back to handles alone rather than failing a build on its own
team names.

## A republish is not a correction (2026-09-03)

`published/` exists so that what shipped that day is still on disk.
`publish_assembled_issue` overwrote the snapshot in place, with no revision
and no "Updated" line, and the ordinary way to reach that was not malice: a
deploy that fails after the snapshot stage gets retried, and the retry
re-entered the same function.

An identical re-entry is now a no-op, so retries still work. A changed one
is refused and pointed at `revise_issue`, which keeps the original and adds
a sibling with a note. The distinction is the whole promise of the
directory: an archive you can quietly rewrite is not an archive.

## Hindsight goes in its own column (2026-09-03)

Two ledgers landed this run, and both had the same temptation: the
transaction rationale recorded at the time, and the REACH/STEAL call made on
draft night. Both would look smarter re-scored with the benefit of results.

Neither is. The rationale is what the roster said when he made the move, and
rewriting it to match the outcome invents a reason he never had. REACH and
STEAL compare one selection against the reference board on the day, which is
immutable market analysis; a reach that worked out was still a reach.

So "how it aged" is a separate column that answers a different question in
the reader's own vocabulary: is the player still here, does he start, what
has he scored, did the room move. Two thirds of that is answerable before a
game is played, which is why the draft version ships in August rather than
waiting for week 3.

## A line break he typed is a line break he gets (2026-09-04)

Markdown folds a single newline into a space. That is right for prose
composed in a text file and wrong for prose composed in a box on a screen,
which is where this newspaper is written. Stanzas, one-line verdicts and
lists of names that are not bullet lists all arrived on the page as a wall.

So `nl2br` is on, in one renderer (`leaguepage/prose.py`) that the Desk
preview, the full-issue preview, publication QA and the site build all
call. A preview that disagrees with the page is worse than no preview.
The generated review packet is the deliberate exception: it is hard-wrapped
for reading in a diff, and honoring its breaks would only make it ragged.

The cost is paid once and it is why `scripts/reflow_prose.py` exists.
Prose already on disk had been hard-wrapped near 78 columns, and those
wraps would have rendered as ragged lines. The migration joins a break only
where the sentence runs straight through it, then infers the rest of a
paragraph from one certain wrap, because a paragraph is wrapped or it is
not. It leaves bullets, headings, tables, code, and any paragraph
containing a short line, and it refuses any file whose rendered page would
move. **Editorial prose is now stored one line per paragraph.** Anything
writing a section file should soft-wrap, not hard-wrap.

## The parent of a section is the section it publishes inside (2026-09-04)

Matchup previews were peers of Common Tactical Picture in the authoring UX
and children of it on the page. They are children. A preview has no
standing alone, it publishes inside CTP, and CTP is finished exactly when
its previews are.

The relationship therefore lives in `module_states`, not in a stylesheet:
`matchup_children()` returns them, readiness reads them, the approval gate
is that they are all approved, and the editor nests the cards inside the
parent's `<details>`. Two bugs fell out of stating it that way. Approving
CTP was impossible, because the gate read `sections/ctp.md` for emptiness —
a file the module has never had; the prose gate now applies only to modules
that own prose. And bulk approve had to run deepest-first, or a parent is
asked before the children its gate depends on.

## An empty section is his call, not the system's (2026-09-04)

Modules used to remove themselves: Intel Prep and Branches & Sequels both
excluded themselves before week 5, on the reasoning that playoff leverage
computed off four games is fake precision. The reasoning is right and the
silence was not, because he never learned the section had been considered.
The module stays in, prints the reason, and dropping it stays a click he
makes. Explicit decisions are preserved in both directions through Sync.

## Weekly Hardware closes the paper (2026-09-04)

The weekly issue runs **Lowdown → matchups → custom section(s) → the
standing sections → Weekly Hardware**, and Hardware last is an invariant
rather than a default. A saved `position` used to win the module sort
outright, so a row written at any time could put any section anywhere,
including in front of the closer. Position now orders custom sections
against each other, which is the one place the Commissioner sets it, and
`_order_rank` gives Hardware a rank nothing else can reach.

The earlier guidance to write the Lowdown last is superseded. The Lowdown
and the matchups are the two highest-priority weekly writing surfaces and
the editor is ordered accordingly.

Placement note worth revisiting: the canonical order puts *Custom* at
position 3, so custom sections sit immediately after the matchups and
before the standing sections. That is the literal reading of the
Commissioner's numbering. Moving them after the standing sections is a
one-line change to `WEEKLY_ORDER`.

## A custom section is a row, not a schema (2026-09-04)

`issue_modules` already had `custom_title` and `position`, so making
special sections repeatable needed no migration at all. The first keeps
the plain `custom` key the single section has always used -- which is why
the prose already on disk did not move -- and the ones after it are
`custom-2`, `custom-3`. `next_custom_key` counts from the keys that
exist rather than from how many there are, so deleting the middle of three
cannot hand the next section a key already taken.

Nothing creates them in advance. A week arrives with no custom section
until he makes one, which is what stops every issue carrying an empty one
to ignore. There is no delete: excluding keeps the prose and takes the
section out of the paper, and a button that can destroy writing is not
worth the two clicks it saves.

## Retired, not deleted (2026-09-04)

Force Flow, The All-City Team and The All-Marquee Team keep their registry
entries and their rendering code. An issue that already published one still
has to assemble and render, and Disco's Week 1 Force Flow was written
before it stopped being a weekly section. So a retired module is never
offered on a new issue, an issue that already carries one keeps it, and
that copy publishes while sitting off the checklist and outside the
approval count.

Force Flow left for a different reason from the other two. It is a standing
league page built from synced transaction data -- it always was, at
`/{league}/transactions/` -- so asking him to rewrite it weekly was asking
for work the data already does. All-City and All-Marquee folded into the
generic custom-section primitive, which does the same job without two
bespoke modules to maintain.

## Provenance is recorded, never detected (2026-09-04)

A reader is entitled to know when nothing on a page passed through a
person, and the honest way to answer is to record it when it happens. A
detector would eventually be wrong about the Commissioner's own prose, and
being wrong in that direction is worse than saying nothing.

So accepting generated text stores the generator, an input class, and a
hash of exactly what was accepted. The section is fully AI-generated for as
long as its current text still hashes to that value: one edited character
retires the claim, and nothing has to notice or clean up after it.
Provenance freezes into the published snapshot beside the text it
describes, because the claim is about a particular text rather than about
a section key.

Two constraints fall out of that. `method` is a key into a fixed table of
input-class descriptions rather than free text, so a path, a prompt or a
private brief cannot be stored in it even by accident. And a generator we
cannot identify is reported as unknown rather than guessed, because a wrong
badge is a false statement about who wrote something. Force Flow's reading
of the week is arithmetic rather than a language model, so it says
"generated automatically" instead of wearing a Claude badge it did not
earn.

## Force Flow flags what is unusual for this league (2026-09-04)

"A big FAAB bid" is not a fixed share of budget. It is a bid this league
would find large, so the spend flags read the distribution of the league's
own completed bids rather than a number somebody typed once. Every flag
carries the evidence that produced it, and a flag that is a reading rather
than an observation says so on its face: the block detector states outright
that it is not proof of a block.

Internally a move can be called questionable. In public the evidence goes
out and the Commissioner's own voice does any roasting. A note is optional
on every flagged move and a missing one is never a blocker.

## Identity is reconciled across stores, not matched by name (2026-09-04)

Four stores describe an owner and none is a foreign key to the others:
Sleeper's users and rosters, the confirmed public name in `team_names`, and
the callsign and roster binding in `editorial/managers.json`. They join on
the Sleeper user id, and nothing checked that the join held.
`leaguepage/identity_audit.py` reconciles them; every finding names two
stores and the stable id they disagree about, and none of it comes from
comparing names for similarity, because deciding that two records are the
same person is a factual claim only the Commissioner may make.

**The Surfeit's canonical callsign is Seebass.** The superseded spelling
lived in exactly one authoritative place, the confirmed public name for
Surfeit roster 7; the Sleeper handle and the manager key were already
correct. Renaming changes the public team slug, so a link already shared to
`/surfeit/team/wild-seekats-seabass-kats/` will 404.

## 2026-09-04 — Automation supplies the default; it never takes the pen away

Every section the newsletter publishes exists on a spectrum between "he typed
it" and "code assembled it", and the Desk had started treating the second end
as finished business. A card said `Rendered automatically; nothing to write`.
Common Tactical Picture read `6 / 6 approved` and looked shut. Peer and
Near-Peer read its optional blurb from `sections/power.md` at publish time and
offered no way to edit that file. Force Flow, retired as a weekly section but
still carried inside an already-written issue, published prose the Desk would
not open.

The rule now is one sentence: **public prose is his; computed results are
not.** Anything that reaches a reader as writing can be changed from the card
it appears on, without a hidden route, a terminal, or a text editor pointed at
the repository. Anything that reaches a reader as a number — a score, a
standing, a rank, an award result, a FAAB figure — is shown beside the writing
as evidence and is not editable there, because changing how a section reads is
a different act from changing what happened.

Weekly Hardware is where the two meet, so it gets both halves explicitly. The
decided awards and their computed basis are shown read-only. A deterministic
composition of exactly those results is available as the section's default, to
take as a starting point or to return to. His override replaces the prose and
never the evidence, and the previous text goes to History first, so "reset to
generated" cannot destroy writing.

Common Tactical Picture keeps no second copy of anything. Its optional opening
remarks are a normal section file that publishes above the previews; the
previews remain the section's substance, and a blurb with no approved previews
under it does not publish at all.

## 2026-09-04 — An approval is about a text, so an edit retires it

`editor_save` had a comment saying approval must be re-asserted and a `pass`
underneath it. Approval survived every edit, which meant a section could
publish text nobody had signed off while the Desk showed a green chip saying
otherwise. Editing now takes the approval back, marks the card as changed
since approval, and requires him to approve what is actually there.

A matchup preview takes Common Tactical Picture's sign-off with it. CTP has no
text of its own — it publishes the previews — so approving it was approving
exactly that writing.

The mark is a stored flag rather than a comparison, because by the time the
page renders, the text that was approved is gone and nothing on disk can still
answer the question. It clears when he makes an approval decision either way.

## 2026-09-04 — Composed copy is machine-written, and says so

Provenance already distinguished "a model wrote this" from "nobody edited it".
Weekly Hardware's generated copy needed a third answer: our own code composed
it from results, so badging it "by Claude Code" would name a writer that was
not involved. `provenance.DETERMINISTIC` is stored like any other generator and
renders through `describe_machine`, which claims only that a machine produced
it and from what.

Restoring a generated version re-validates its badge only through hash
equality, never through resemblance. That is why resetting the Lowdown to its
Claude rough draft creates no claim: nothing recorded that the draft was
Claude's, and inventing the fact from the workflow's usual shape is the
detector we deliberately do not have.

A Commissioner intro inside Common Tactical Picture removes CTP's badge
outright, even when every preview under it is untouched. The badge describes
the section a reader sees, and that section now contains his sentence. No badge
is never a false statement; that one would be.

## 2026-09-04 — The Draft page is a data page and takes a data measure

The site's 52rem reading measure is right for prose and was wrong for the
one page that is mostly tables and side-by-side lists: on a wide monitor the
Draft rendered as a 700px article with two-thirds of the screen empty, and
Biggest Reaches and Biggest Steals sat in cards so narrow that every entry
wrapped onto four lines.

The container width is a per-page choice, not a global one. `base.html`
exposes a `main_attrs` block; the Draft page asks for `class="wide"` and
gets 84rem (about 70% of a 1920px display; not full-bleed). Every other page
keeps 52rem, and prose inside the wide page — the recap callout, the method
note — is capped back to a 60rem line by `.measure`, because a data page is
not licence for 1300px sentences.

Inside it, the hierarchy is the one a reader of draft analysis wants: a
strip of labelled facts (status, picks, teams, rounds, format) instead of a
status sentence; the Commissioner's recap as a quiet labelled callout rather
than an underlined line floating between sections; Market Deviations as the
lead analytical feature with reaches and steals side by side from 1024px up,
each entry three scannable lines (player / team · pick · reference /
verdict); special-teams outliers spanning beneath, not squeezed in as a third
column — and sitting beside the one headline list when only one exists, so
no draft ever leaves an empty column; team tables two abreast; the full board
at full width. Grid minimums use `min(30rem, 100%)` so a 320px phone never
scrolls sideways, which measurement confirmed at 320/375/430/768/1024/1440/
1920.

Off-board picks no longer appear under Biggest Reaches. They carry no
magnitude by design, and listing one as a headline reach with the verdict
"outside the reference board's range" contradicted the page's own footnote.

## 2026-09-04 — Force Flow leads with who did it

A reader's first question about any move is which team made it, and the tab
answered it last, or not prominently. Every surface now leads with the team:
the Commissioner's selections, the machine reading, and the log, whose
columns run Week · Team · Move · Added · Dropped · FAAB — the week is what a
reader scans by, and inside a week the team is what they scan for. Sort
semantics are unchanged.

Team identity is structural. A move carries its roster ids, resolved to
canonical public names and linked through the page's own team map; a trade
names both sides with ↔. Nothing recognises a team from a sentence, which is
why "Moves That Mattered" changed its source: it used to render the raw prose
of an issue's Force Flow section, which is opaque. It now reads the story
decisions behind each published issue — the Commissioner's `include` rulings,
keyed by the move's own candidate id — and joins them to the synced log on
that exact id. The candidate id has one definition
(`transaction_analysis.story_candidate_id`) shared by the Desk that offers a
move and the site that reads the ruling back, so the join is an equality
test, never a resemblance. A selected move the log no longer contains is
omitted rather than reconstructed. An issue whose Force Flow prose has no
structured selection behind it shows that prose as published, labelled with
its issue, and that is the whole extent of the fallback.

## 2026-09-04 — Force Flow is a standing tab, not an archive section

Force Flow stopped being a weekly section but issues written before that
still carry one, and published snapshots are immutable. Reprinting a standing
feature inside every back issue is not how a newspaper works, and showing the
same prose once in the archive and again on the live tab is worse.

So this is a presentation rule, not a data change. `PERSISTENT_TAB_MODULES`
names the module; `_issue_ctx` skips it when rendering any published issue,
the home page's "In this issue" list follows, and the snapshot file is not
touched — the Disco Week 1 file's hash and mtime are identical before and
after a build, and it still contains the section. The tab may consume that
history as evidence; it is simply not itself archived as a weekly section.
The archive index never had a Force Flow entry, and now has a test saying so.

## 2026-09-04 — The Editorial Command Brief, and coherence as a check rather than a section

The Desk answered "what is the state of the issue" in a review packet and
"what candidates exist" on a board, and nothing answered "what are this
week's stories". The brief does that in one page, deterministically, from
evidence the app already computes: flagged and Story-Board-selected moves
(joined on the candidate id, never the headline), out-designated starters on
rooms that matter, lopsided construction (skill positions only, at most two
such stories, because five lopsided rosters are one story), matchup rank
gaps and archive callbacks, takes with engine readings, live receipts, pubqa
collisions, reference age, and byes. Every line names its evidence. The
scorecard is statuses, never a number, because a number would be invented.
It is private, regenerated on every research refresh and on every open of
its Desk page, gitignored like PREP.md, and its top stories open the Lowdown
prep so the two lists cannot disagree about what the week is about.

The Week 1 reader audit found the failures were between sections, not inside
them: a preview naming a player Tracks calls unavailable; 1QB advice in a
Superflex paper; Hardware using a team name the rest of the issue does not;
the same paragraph in both leagues. pubqa gained a "coherence" category of
warnings-only checks that work on structured ids (roster ids, callsigns,
synced injury status, the lineup format read from roster_positions), never
on prose resemblance. A paragraph carrying injury words is exempt from the
unavailable-player check; owner attribution stops at the sentence boundary;
the Lowdown and any custom section are exempt from the cross-league
duplicate check because Jonathan writes those once for both papers on
purpose. Nothing here blocks publication; it is all review material.

Byes come from the 2026 nflverse schedule, exported once from Fantasy Bot's
cache into refdata/nfl and read by a small loader. An absent schedule is
reported as unknown, not as "no byes". No runtime dependency on Fantasy Bot
and no scraper; the file is a source snapshot like the ADP files.

Preseason evidence stays evidence. Week 1 has nothing else, and the brief
says so in its data watch instead of discounting it.

Left alone on purpose: source disagreement cannot be measured with one
reference source and the brief says that rather than faking it; nothing
anywhere is a projection; a team-name history on sync would turn the
Disco Week 1 "George & Friends" identification from elimination into a
lookup. Those are in ROADMAP.

## 2026-09-05 — Corrections go through the publish page, and production state means production

Disco Week 1 was published and deployed on the evening of 2026-09-04. The
deploy went out and the alias answered, but the verification stage failed
one second later and the reason never reached the log, because the failure
message lived only in the in-memory job. The next morning the Commissioner
had edited two sections and pressed Publish again; the snapshot stage
refused, correctly, because published snapshots are immutable, and its
message pointed at a correction mechanism the Desk did not expose. The
page then said "Production: deploy failed" about a job that had never
reached the deploy stage, on an issue that was live.

Three rules follow. A failure reason is logged, always; the log is what
survives a restart. The verification stage retries for half a minute
before it calls a deployment unreachable, and records HTTP codes rather
than "unreachable" for everything. And the deploy-state record describes
production, not the job: a deploy that failed verification is
"deployed-unverified" with its deployment id; a job that died before the
deploy stage leaves the previous record standing and notes the attempt
beside it.

The correction path is now on the publish page. When an issue is already
published, the page says whether the Desk text has changed since the latest
frozen revision, and if it has, a correction note is required before a job
starts. With the note, the snapshot stage calls `revise_issue`: the original
file is never rewritten, `<key>.rN.json` is frozen beside it, and the public
page carries the "Updated · note" line. A republish of unchanged text is a
no-op, measured against the latest revision rather than the original, so a
corrected issue can be re-deployed without being told to correct it again.
Nothing here publishes anything by itself; the note and the click are his.

## 2026-09-05 — The Commissioner's own nickname is a byline, and QA matches the way the audit does

The first correction of Disco Week 1 froze cleanly and then failed the
build's privacy audit on "the commish" in two sections the Commissioner had
written himself. The string is an alias in his own manager entry, and the
audit treats every alias not already inside a public team name as private,
because aliases are where other managers' real first names live. His own
are different in kind: he signs the paper, and a nickname he calls himself
in his own approved prose is a byline. The exemption is structural, the
manager entry whose roster is the configured author roster, and it covers
aliases only. His Sleeper handle and display name stay private like
everyone's, because those are account identifiers, not names he writes
under.

The second defect was the reason the text reached a frozen revision at
all: the pre-publish QA matched handles case-sensitively while the build
audit matched case-insensitively, so "the commish" passed QA, became an
immutable file, and only then was refused. QA now uses the audit's own
matcher. What passes the publication check cannot fail the build for the
same reason.

## 2026-09-05 — The publish page says what is live, not how the last job ended

A frozen revision and a deployed revision are different facts, and the page
conflated them: after a correction was frozen and its deploy failed, a
retry with unchanged text was reported as a failure ("nothing to revise")
when the honest statement was that rev 2 existed and production still
carried rev 1. The deploy record now carries the revision it shipped, so
the page can say one of three things: the text changed (a correction with
a note), the latest revision is frozen but not live (deploy it), or it is
live and nothing has changed (deploying again only matters if the site
around the issue changed). Unchanged text never fails: a note left in the
box is ignored with a line saying so, and the job goes on to deploy.

"Disco updated 10 minutes ago" is the latest deploy that reached
production for the league, any issue. Production changes only through a
deploy, so that is exactly when a reader last saw something new. It sits at
the top of the publish page and on the Desk home cards.

## 2026-09-05 — Provenance is three facts, and origin is not a percentage

The first provenance system answered one question, "is this text exactly
what a machine produced", and went silent the moment the Commissioner
touched a character. That was honest but thin: a section Claude Code wrote
and he then edited read as if nobody could say who wrote it, and a section
he wrote from a research brief read the same as one he wrote alone.

The model now keeps three facts apart. ORIGIN is who supplied the wording:
a language model, our own deterministic code, or the Commissioner. EDITED
is whether a generated text still hashes to its recorded baseline. ASSISTANCE
is whether AI materially helped Commissioner-authored prose. Six public
labels follow, and the template can print no others:

    AI-generated
    AI-generated · Commish edited
    Automatically generated
    Automatically generated · Commish edited
    Commish-written
    Commish-written · AI-assisted

Origin is structural and durable. It is set by a workflow act and by
nothing else: accepting a Claude proposal, resetting to a generated draft,
a draft arriving under the ROUGH DRAFT authoring contract, the
Commissioner writing into an empty section, a ranking note typed on the
Desk. Editing changes the label, never the origin: four hundred rewritten
words of a five-hundred-word draft is still an AI-origin draft he edited,
and the page says so. An exact restore of the baseline returns the exact
state by hash. The one way origin changes is "Replace with my copy", a
deliberate click that sends the generated text to History, clears the
box, and counts the draft he set aside as assistance because he read it.

The edit metric ("changed from generated baseline") is instrumentation for
the Desk, not an authorship detector. It compares prose tokens, so a
Markdown marker, a line ending or a removed scaffolding comment is not an
edit and a comma is a small one; it reports 0 only for equivalent text and
at least 1 for any real change; it never appears on a public page and it
never decides a label. No threshold anywhere turns "very edited" into
"his": that rule would eventually publish a false claim.

Assistance is its own axis, recorded from presence on the Desk: a Claude
proposal beside the box when he saves, a proposal he discards after
reading, the Lowdown's rough draft beside his own Lowdown. Deterministic
packets are not AI. What the system cannot see, it does not claim: prose
pasted from outside, research done in another window.

Matchup previews are Commissioner-written by product rule. The authoring
contract now sends Claude's matchup draft to the issue's proposals folder,
never to the preview itself; he writes the preview beside it and it reads
"Commish-written · AI-assisted", or he accepts the proposal deliberately
and it reads as what it is. Common Tactical Picture carries no badge of
its own: each preview's line sits under its own heading inside the
section, his opening carries its own, and the parent stays silent. The
machinery that badged the whole section from its children is gone.

Force Flow, the Model Board and the team briefings are arithmetic and say
"Automatically generated" under their headings. Peer and Near-Peer's prose
is the notes he types beside his ranking and reads "Commish-written"; the
ranking itself is data and claims nothing.

Retroactively, only the marker proves anything: where the earliest saved
revision of a section carries the ROUGH DRAFT marker and no row exists,
the section is recorded as AI in origin with that text as its baseline
(eight sections, all from the 2026-08-30 migration). Every other existing
section, including all of Disco Week 1, has no known author and no label.
Published snapshots carry no provenance metadata and are immutable, so
the issues already on the site stay unlabelled; nothing rewrites them.

## 2026-09-05 — One renderer, one room, one approval

Three decisions from the first Commissioner Portal tranche. They share a
shape: where two things were doing one job and could disagree, there is
now one thing.

**The preview is the published page.** `templates/desk/full_preview.html`
drew something that looked roughly like an issue while
`public/issue_page.html` drew the real one, and they drifted. A preview
that is confidently wrong about the thing it previews is worse than no
preview. `site_build.preview_snapshot()` now builds an unpublished issue in
the exact shape a frozen snapshot has, and the Desk hands it to the same
`_issue_ctx` and the same public template. The Desk serves the site's own
stylesheet and logos from the same template the build writes into
`dist/assets`, so a styling change is visible before it ships rather than
after. Two additions to the public base template make this possible without
a fork: one `asset_root` variable replacing five inline relative joins, and
an empty `private_toolbar` block, so published output is byte-identical and
editor controls live outside the document.

**A week of work is one room.** The editor was a single column of eleven
collapsed cards, with publication state at the top, matchup previews nested
two levels down, and preview and publish on other screens. The Issue Room
is the same backend seen properly: a sticky header carrying sync freshness,
save state, readiness and the two decisions; a section rail in the paper's
running order with one state token each, written in the Commissioner's
language rather than the schema's; the selected section in the centre;
Preview, Research and QA beside it. Every section is rendered and one is
shown, so moving between them costs no request and cannot lose an unsaved
box, and no framework was needed to achieve that.

It is one implementation, not two. The section card moved to
`desk/_section_card.html` and the editing behaviour to
`static/desk-editor.js`; both surfaces include them, both read one
`_add_publication_state`, and the right-hand preview is an iframe of the
canonical renderer. The long-form editor stays until the room has run a
real week. None of this is thrown away by the cloud cutover: the room
never touches the filesystem, so a prose repository changes what
`_editor_context` calls and nothing the room renders.

**Common Tactical Picture is approved once.** The old model asked for seven
decisions — approve each of six previews, then approve the section that is
exactly those six previews — and individual approval decided membership, so
an unapproved preview vanished from the page silently. Now the published
unit carries the approval and the approval carries a signature over the
text it covered: the ordered hashes of the composing previews plus the
opening remarks. Editing any of them makes it stale on its own; restoring
the exact text makes it true again. That is the same reasoning provenance
uses, and it replaces two mechanisms that could disagree with one that
cannot. `issue_modules.approved_sha` holds it; a row approved before
signatures existed is grandfathered, because un-approving shipped work to
admit we cannot prove what it said would be the worse lie. Verified against
both leagues: the composed section is byte-identical to what is published.

**A writing packet, not a prompt.** Six places built context for a writer,
each knowing a slightly different set of facts, so the brief depended on
which button was pressed and a second assistant meant reconstructing it by
hand. `leaguepage/writing_packet.py` is that context once: a plain
dataclass of facts, stories, continuity, constraints and style rules, with
one redaction function that strips anything path-shaped and a fixed
vocabulary for section purpose. Delivery is a separate field with four
modes, and the first two are the honest ones: a Claude Max or ChatGPT Plus
subscription is a person's account, not an API this app may call, so manual
handoff is first-class rather than a placeholder. Nothing is wired to a
paid API, and the packet's tests pin that a real one leaks no path, no
handle and no private note.

## 2026-09-05 — One cockpit per league, and one brief for both assistants

Two finishing items from the same tranche.

**The Desk home said everything twice.** A mission card per league carried
the week, the sync age, the next action and four counts; a second card
underneath repeated the league name, the season and the week, added the
draft's own state, and offered two shouting all-caps buttons into the old
editor. Two answers to "what needs me?" that could disagree about which
was the primary action. There is now one card per league, answering the
six questions that matter — what week, when synced, what is live, what
needs him, what would refuse to publish, what to do next — with the
standing screens as a quiet link row underneath, because administration
should not be styled like the week's work. The buttons stopped shouting.

**Both assistants read one brief.** The writing packet existed but nothing
consumed it, so the Claude prompt route was still the seventh place that
assembled context. Now `/edit/claude-prompt` builds a `WritingPacket` and
hands it to `writing_packet.handoff()`, which chooses an envelope rather
than a set of facts. Claude Code runs on this machine, so it is given
repo-relative paths and reads the evidence itself: the research stays
private by construction and the clipboard carries instructions only.
ChatGPT is a website, so it gets the packet inline — and therefore only
what the packet already guarantees is safe to paste, with no path, no
handle and no private note among it. Both are told the same authorship
rule, which is the part that decides what comes back, and both are told
the answer returns as a proposal that the Commissioner reviews.

The existing guard on prompt size survived this, and was improved by it:
it had been counting the temp directory the test fixture happened to sit
in, which is long under pytest and short in the repo. It now measures the
instructions with the paths removed, which is what "paths, not payload"
actually means.

## 2026-09-05 — A job is a row, and the lease is permission to write

**The Desk could not answer the only question that mattered after a
crash.** Sync and publish jobs lived in module globals (`_JOB`, `_JOBS`,
`_ACTIVE`) with a daemon thread each. That is enough to drive a spinner
and nothing else. `scripts/launch_desk.py` runs uvicorn with
`reload_dirs=[leaguepage/]`, so editing any file in the package restarted
the Desk, took every running job's state with it, and left the
`npx vercel deploy` it had spawned running against production. What was
left was a live site that may or may not carry the correction and a Desk
with no memory of having tried. The same hole opens on a laptop lid, a
crash, or anything serverless, where the process that answers the POST is
not the process that would have finished the work.

**So the job is a row.** `leaguepage/jobs.py` holds the control plane:
what was requested, which immutable thing it applies to, who is executing
it now, what has already happened, and how it ended. Three ideas carry it.

*Leases.* A worker does not own a job, it holds a time-boxed lease and
renews it on its own thread every 30 seconds, so a six-minute deploy keeps
a ninety-second lease alive while a dead process stops renewing within
ninety seconds. `claim` is a single guarded UPDATE, so two workers racing
cannot both win whatever the isolation level underneath. Every other write
checks `lease_owner`, which is the part that matters: a worker that hung,
was declared dead, and then woke up cannot overwrite its replacement's
record. A job whose lease expires becomes **lost**, deliberately not
**failed** — failed says the work did not happen, and nobody can say that
about a worker that stopped reporting mid-deploy.

*An append-only event log.* Stages are `job_events` rows, not a JSON blob
rewritten in place. The stage list the browser renders is a fold over
them; the history the fold discards is exactly what a recovery reads.

*Idempotency keys held only while a job is live.* A second Sync click
joins the running sync because the key says one is live, and the key is
released when the job ends, so tomorrow's sync is never blocked by
today's. Publishing is keyed per issue. A partial unique index enforces
it, rather than the application being trusted to check.

**A publish binds to one revision.** `target_revision` is set by the
snapshot stage and refuses to be rebound to a different number. Every
later stage ships that number instead of re-reading the directory, so a
job that froze r2 cannot deploy r3 because a save landed while npx was
warming up.

**Production state is recorded when production changes.** The deploy stage
writes `deployed-unverified` the moment the deployment goes out, and
verification upgrades it. Previously the only write happened when the job
ended, so a crash during verification lost the fact of a deploy entirely.

**Recovery reports; it never re-runs.** `leaguepage/job_recovery.py` reads
four sources in descending order of proof — the event log, the
checkpoints written either side of each irreversible stage, the publish
log file (which outlives the process), and production itself — and
returns one of four verdicts with the facts behind it. When the deploy
command started and never reported an exit code, the verdict is
`deploy-uncertain` and the Desk says so, because "go and look" is the
honest answer and re-running the stage that may already have changed
production is the failure this module exists to prevent.

**What this cost the UI: nothing.** `as_dict` returns the same keys the
in-memory job exposed. One key was added, `active`, because a job can now
exist before a worker has claimed it, and "should the button stay
disabled" is that question rather than `state == "running"`. The two job
types had also disagreed about stage vocabulary (`fail` here, `failed`
there), so whichever one the icon table missed rendered as a bullet;
there is one vocabulary now.

**Deliberate limits.** Nothing auto-resumes. `run_job` skips stages the
event log says already succeeded, so resumption is safe, but no caller
resumes on its own: recovering a lost publish means a person reading the
finding and pressing the button, and the snapshot stage's existing
unchanged-text branch already makes that retry a no-op rather than a
second revision. The database was not switched to WAL — that is a
persistent change to a populated file, and per-connection `busy_timeout`
plus `BEGIN IMMEDIATE` on writes closes the read-then-write window that
actually bites here.

`migrations/0004_durable_jobs.sql` brings the Postgres placeholder from
`0001` to the same shape so `PostgresJobRepository` can implement the same
contract. Timestamps stay UTC, second-resolution, fixed width, because
SQLite compares them as text and Postgres as timestamps, and that is only
safe while every one of them looks the same; a test pins it.

## 2026-09-05 — Prose has an identity, a version, and exactly one home

**Six places built the path to a Markdown file, and two of them
disagreed.** The Lowdown lived at
`editorial/{season}/{league}/{issue}/lowdown/lowdown.md`, and every module
that wanted it spelled that out again. A matchup draft had two spellings,
one keyed by week and one by issue, which coincided only because weekly
issues are named `week-NN`. Exactly one of the six checked that the result
stayed inside the editorial tree. That is workable while the only machine
editing prose is this one, and it was the last thing between here and a
Desk he can open from a phone.

**So prose is addressed logically.** `ProseKey(league, season, issue,
kind, name)` names one editable object, and `ProseRepository` is the only
way to read or write it. Four kinds and no more: `section` (the Lowdown
and every module's copy), `matchup` (the previews he writes by product
rule), `proposal` (what Claude Code and ChatGPT hand back). Research is
deliberately outside it — briefs, prep, command briefs, generated packets
and caches are evidence, not publication state, and absorbing them would
have turned "stop writing prose to disk" into "put every generated file in
a database".

The key is not a new vocabulary. `section_id` is the same string
`prose_revisions`, `section_prose_state`, `prose_provenance` and
`issue_modules` have always used, matchups included (`matchup:<slug>`).
The words move; their history and provenance keep their existing
addresses. This is not a metadata migration.

**Version and content hash are different facts, and the split is
load-bearing.** The version is a storage token: it changes when the stored
bytes change, and it is what an edit must be based on. The content hash is
editorial identity, normalised the way provenance has always normalised it
(comments stripped, line endings unified, outer whitespace dropped), and
it is what approval, provenance and "changed since published" ask. A
trailing newline is a new version and the same content. A test pins both
halves of that.

**The filesystem backend derives its version from the bytes rather than
counting mutations,** which is a deliberate divergence from the integer
`version` the Postgres `sections` table carries. `editorial/` is a git
working tree that Jonathan edits in a text editor and Claude Code writes
proposals into. A counter kept beside a file cannot notice an edit that did
not come through the Desk, so a stale save would silently destroy one. A
token derived from the content notices every change whoever made it.
Postgres has no such back door, so it counts, which is cheaper. Callers
never interpret either: they read a version and hand it back.

**Optimistic concurrency is now real rather than advisory.** The old check
was `if base_sha and base_sha != current`, so a client that sent no
`base_sha` — or sent an empty one — overwrote whatever was there. Autosave
is the automatic path and may never write blind: a save that names no
version is claiming the section does not exist yet, and is refused if it
does. The deliberate, confirmed actions (restore, reset-to-generated,
replace-with-my-copy, accept-proposal) are guarded whenever the page says
what it was looking at, which the Desk's own client always does.

A refusal returns 409 with both sides: the version he was editing, the
version stored now, and the stored text. Nothing is merged. The room shows
him the two and he picks; "reload the page" was the old advice and it threw
away what he had just typed.

**Exactly one backend is authoritative at runtime.** `LEAGUEPAGE_PROSE_BACKEND`
selects it, the default is `filesystem`, and there is no dual-write and no
fallback. If Postgres is selected and unreachable the Desk raises rather
than quietly writing to disk, because a silent fallback is precisely how
two half-populated sources of truth are made. `/health` says which store is
live, and says it without a path, a host or a DSN.

**Nothing cut over.** `scripts/prose_tool.py` imports (dry run by default),
exports back to a repository-shaped Markdown tree, and verifies the two
backends key by key using hashes and versions — never the prose itself.
The four CLI correction scripts that edit Markdown directly now refuse to
run when the filesystem is not authoritative, so a stale tool cannot create
the split brain by itself.

Parity was measured rather than asserted: every issue assembles to
byte-identical module content against the pre-refactor commit in a git
worktree, and all 35 real prose objects round-trip through export. The
first comparison showed one difference, which turned out to be the harness:
`managers.json` is gitignored, so the worktree scored the league without
it. Pointing both trees at the one real editorial directory made the
difference disappear, which is worth writing down because the same trap is
waiting for the next person who diffs two checkouts of this repository.

## 2026-09-06 — The filesystem stays authoritative: prose does not cut over yet

The Supabase live-validation tranche was scoped to decide, on evidence,
whether Postgres prose could become authoritative that day. The answer is
no, and the reason is not connectivity.

Moving prose to Postgres does not move a Commissioner action to Postgres.
Every editor operation but *request rewrite* writes prose **and** editorial
metadata that is in a different database, with no shared transaction: a
save writes provenance, prose state, an approval flag and a staleness key;
accepting a proposal additionally resolves the rewrite queue and rewrites a
file on disk. The full map is in the architecture doc.

Two of those were deterministic breaks rather than race windows.

1. **History and Restore read `prose_revisions` out of SQLite directly.**
   Under the filesystem backend that is the same store the repository
   writes to, so nothing was visibly wrong. Under Postgres the History
   panel empties and Restore has nothing to restore. **Fixed in this
   tranche** — all four reads go through `ProseRepository`, which already
   had `history()` and `revision()` that nothing called.
2. **An ordinary approval is a flag, not a signature.**
   `issue_modules.approved` is a boolean cleared by the save route *after*
   the prose write. Every path through the Desk clears it, so the Desk is
   right; the storage layer is not. A prose write that lands beside a
   metadata write that does not leaves a green approval chip standing over
   text nobody approved — which is the one failure the whole editor exists
   to prevent. This is unfixed, and it is the blocker.

Common Tactical Picture already solves it properly: its approval carries
`approved_sha`, a hash of the text it covers, so it retires itself with
nothing having to notice. That column **does not exist in the Postgres
schema** — the one correct mechanism is the one that could not migrate.
Two whole tables in the boundary (`section_prose_state`,
`prose_provenance`) have no Postgres table at all.

**Why not cut over anyway and fix it after.** Because the failure is
silent and it is about publication. A split-brain approval does not throw;
it publishes. Nothing in the Desk would report it, and the artifact it
produces is the product.

**Why not dual-write.** Two authoritative stores is the failure this
avoids, not a mitigation for it.

The alternative considered and rejected was a narrower cutover: prose in
Postgres, metadata in SQLite, accepting the window. That is exactly the
split brain, and it trades a bounded delay for an unbounded and undetectable
class of error.

Consequence: `LEAGUEPAGE_PROSE_BACKEND` stays `filesystem`. The Postgres
backend remains implemented, contract-tested and unused. The next tranche
is **unified cloud editorial state** — move the seven boundary tables and
make approval content-bound — and only then does the cutover become a
decision about data rather than about architecture.

A successful outcome here was always allowed to be "validated, populated,
not authoritative." It is preferable to a successful-looking split brain.

## 2026-09-06 — A hosted Desk refuses to mint a local magic link

The local magic link is single-use only within the process that minted it:
the jti set is a module-level dict. On localhost, where the link is written
to this machine's own console, that is proportionate. Hosted, a captured
link would be honoured again by a second instance, or by the same one after
a restart.

It was already unreachable hosted — the route mints a link only when
Supabase is *not* configured, and hosted means configured — so the
correct fix was to enforce the invariant rather than rely on it. With
`auth_required()` and no OTP provider, the Desk refuses, logs why, and
returns the identical reply a stranger gets.

Chosen over putting the jti set in Postgres, which would have added a round
trip on every redemption to protect a path that hosted never takes. The
login rate limiter stays per-process for the same reason: it throttles
requests against an allowlist of one address, in front of Supabase's own
OTP rate limit.

## 2026-09-06 — Outcome B survives contact with the live database

The cutover decision was made by reading the code, before the database
could be reached. The live validation was the chance for it to be wrong.
It was not, and the evidence sharpened rather than softened it.

Prose itself passed everything: 15 previously-skipped contract tests now
execute and pass, the import is idempotent, `verify` reports 34 identical
and nothing one-sided, assembly of every issue on the Postgres backend
matches the filesystem hash for hash, and a preview renders byte for byte
the same. That last pair is proved against a negative control — the same
Postgres run repeated over an editorial tree with every prose file
emptied, which the filesystem backend notices and the Postgres backend
does not.

What the live database added:

- **28 sections are `commissioner-edited` in SQLite and `generated` in
  Postgres.** `sections.state` exists and nothing writes it: the Desk
  calls `set_prose_state()` against SQLite while the repository writes
  content and version. A cutover today tells him every section he wrote is
  a generated draft. This was recorded as "no `section_prose_state` table"
  and that was imprecise — the column is there, the caller is not.
- **Every other boundary table is empty in Postgres**: 0 of 650 prose
  revisions, 0 of 50 approvals, 0 of 13 matchup states.
- **No approval in the system is content-bound today.** `approved_sha` is
  null on both live CTP rows: they predate the signature and are
  grandfathered. The mechanism exists, the Postgres column to carry it
  does not, and nothing live exercises it.

So the decision stands unchanged, and the reason is now measurable rather
than argued. Postgres holds a complete, verified copy of the prose and is
not authoritative.

## 2026-09-06 — Reaching a live database from the tests is opt-in, by a second name

`conftest.isolate_config` strips `DATABASE_URL` from every test so the
suite behaves identically on a machine with real credentials and one
without. That is right, and it also made the Postgres contract tests
impossible rather than merely skipped — they had never run.

`LEAGUEPAGE_TEST_DATABASE_URL` is the deliberate opt-in. The default stays
safe: `pytest tests/` on this machine still skips them.

Chosen over letting `DATABASE_URL` through when present, which would mean
the ordinary suite silently starts writing to Supabase the day someone
configures one. The live tests also moved to a scratch namespace
(`__contract__/1900/week-99`) purged either side of each test, because
their old namespace, `disco/2026/week-02`, is a key a real issue could
one day occupy.

The first live run immediately paid for itself: `ProseConflict` is a
sibling of `ProseError`, not a subclass, and the Postgres backend
re-raised only `ProseError` — so every optimistic-concurrency refusal was
reported as "the backend is unreachable". A stale save would have looked
like an outage and the conflict screen would never have opened. Nothing
static could have found it.

## 2026-09-07 — The cutover gate is a test, not a paragraph

The hosted-safety analysis had been an inventory: nine editor routes,
read carefully, written up. The Desk registers forty-four mutating
routes. An inventory that covers a fifth of the surface reads like
evidence and is not, and the gap was invisible precisely because the nine
were the interesting ones.

So the gate moved into the suite. `tests/test_hosted_mutation_audit.py`
declares, for every mutating route, what it writes to which store and
whether it may run hosted, and drives each one with sqlite3's trace
callback installed to check the declaration against reality. A route that
is registered and undeclared fails the suite, so the inventory cannot go
stale again. Today: 44 routes, 4 safe, and every one of the 35 authoring
routes unsafe.

Two things fell out of doing it properly rather than by reading.

**Nothing is atomic, even within SQLite.** `Storage._cursor()` commits
after every mutating method, so a save is not one transaction that spans
two databases badly — it is five transactions that happen to share a
file. That reframes the next tranche: giving `Storage` an explicit
transaction scope is step 0, it is independent of Postgres, and it can be
proved on this machine.

**A happy-path test cannot see a seam.** So each coupled route now has a
fault injected at one Storage method, after which the app is discarded
and rebuilt against the same database — a faithful restart, since the
Desk keeps no state between requests but its job rows. On the restarted
Desk: a save leaves the new text with the old approval still standing;
accepting a proposal leaves the accepted text and re-offers the proposal;
replace-with-my-copy empties a section that still claims a machine wrote
it. Provenance, alone, claims nothing — because it stores a hash of the
text it describes.

That last row is the whole design of the fix. The answer is not a
distributed transaction across two databases; it is that every claim
about prose should carry a signature over the prose, so a half-completed
click is silent rather than wrong. Common Tactical Picture already does
it. Approval does not.

## 2026-09-07 — A claim about prose carries the identity of the prose

The fault injection had proved that a process dying between the prose
write and the metadata write left an approval standing over text nobody
approved. The obvious fix is a transaction spanning both. It is also
impossible: prose is a file and SQLite cannot commit a file.

So the fix is not a transaction, it is a rule. Every assertion about
prose stores a hash of the prose it asserts about, and an assertion whose
subject moved simply does not apply. Approval signs the text it approves.
Provenance already hashed the text it attributed, which is why provenance
was the one thing the crash tests could not break — it was the model, and
this generalises it.

What that buys, in order of importance:

- A dead process cannot produce a false claim. It can produce a MISSING
  claim, which reads as unknown and is honest.
- Nothing has to notice an edit. `_invalidate_approval`, `_mark_changed`,
  `_stale_key` and `_stale_sections` are all deleted, and "changed since
  approval" becomes a comparison rather than a `meta` row that every
  mutating path had to remember to set.
- Restoring the exact text he approved makes the approval valid again,
  with no second click, because a signature is a comparison and not a
  latch.

Rejected: keeping the boolean and adding a compensating repair pass. That
is a second mechanism that can also fail, and it can only run after the
Desk has already shown the wrong answer once.

Rejected: making every metadata field a hash. Only claims whose truth
depends on exact content need content identity. `matchup_state.status` is
a workflow stage and stays an enum; what governs publication is CTP's
signature.

The transaction scope is still worth having and is the other half:
`Storage.transaction()` makes all the metadata describing one prose write
land together, so the failure modes are "described" or "not described"
rather than "half described".

## 2026-09-07 — An approval with no signature is not evidence about the current text

The two live Common Tactical Picture approvals carry a null
`approved_sha`: they predate signatures. The old code grandfathered them
as approved, reasoning that un-approving shipped work would be a worse
lie.

That reasoning holds for what shipped and not for what is editable. A
published snapshot is an immutable file that never consults this, so
history is safe either way. For an issue still being edited, "he clicked
approve at some point, and we have no idea what it said" is not evidence
that the words on the screen are approved — and the whole point of the
tranche is that a claim we cannot check is a claim we do not make.

So: legacy approvals read as not-currently-approved, and he re-approves.
The cost is one click on two issues that are already published. The
alternative was a permanent class of approval that means nothing and
cannot be distinguished from one that does.

## 2026-09-07 — Accepting a proposal is recoverable rather than atomic

Accepting is two prose objects: put the target, delete the proposal. Both
are files. No SQLite transaction joins them and no signature closes the
gap, so a crash between them leaves the accepted text in place with the
proposal still sitting beside it.

Three options. Delete the proposal first and risk losing a rewrite he
never saw. Wrap it in something that pretends to be atomic and is not.
Or recognise the state.

The Desk recognises it: a proposal whose text is already the section's
text is not a proposal, and the card says *already accepted* with a
button that only clears the file. Retirement is idempotent, no evidence
is destroyed to hide the ambiguity, and the route is honestly marked as
the one authoring route that is not crash-consistent.

Tranche 5B makes this one Postgres transaction and the special case goes
away. Until then the behaviour is truthful, which is the standard this
tranche set.

## 2026-09-07 — REVISION_REQUESTS.md is derived, and SQLite is the queue

The crash tests found the database holding two rewrite requests and the
Markdown file holding one, with nothing to say which was right.

`issue_revision_requests` is authoritative. The file exists so a local
Claude Code session can read the queue without the Desk running, and it
is regenerated from the rows on every change and again whenever the Issue
Room loads. A crash therefore leaves the file stale and the database
correct, and the next page load repairs it.

Chosen over making the file authoritative (a hosted Desk has no disk) and
over dropping it (the local authoring workflow reads it). It is the first
filesystem artifact to move from AUTHORITATIVE to DERIVED, which is the
shape the rest of the research tree will follow in a later tranche.

## 2026-09-08 — The application drops to `authenticated` for every Commissioner action

The live validation established that `DATABASE_URL` connects as `postgres`,
which carries BYPASSRLS. So the RLS model migration 0001 describes has been
protecting the browser and not the application's own data path — the half
that actually writes. That was inherited rather than chosen, and Tranche 5B
had to choose.

Four options, against the requirement that dominates everything else: one
Commissioner action spans six tables and must commit or not commit.

**PostgREST with the signed-in user's JWT** is the shape 0001 imagined, and
it cannot do this. Each PostgREST request is its own transaction. The only
way to get multi-table atomicity through it is to move the whole
EditorialStore into PL/pgSQL — signatures, provenance rules, optimistic
version checks — in a language this repository has no tests for, deployed by
migration. Rejected on maintainability, not on principle.

**A restricted login role** reduces the blast radius of a leaked connection
string, which is real, but on its own it does not make RLS apply: a direct
connection carries no JWT, so `app_is_commissioner()` is false and the
policy denies everything. It needs the identity assertion below regardless,
which makes it an optimisation rather than a mechanism.

**Keeping the owner connection as-is** was the status quo and is a dead end
for a second Commissioner, because nothing in the data path ever knows who
is acting.

**Chosen: the application asserts the signed-in Commissioner's identity into
every transaction.**

    set local role authenticated;
    set local request.jwt.claims = '{"email": "..."}';

RLS is bypassed on the basis of the CURRENT role rather than the login role,
so this binds even on the owner connection. Verified live 2026-09-08: an
owner connection that assumes `authenticated` with a non-allowlisted email
reads zero rows from `sections`, and one with the allowlisted email reads
all of them. It costs two statements per transaction and it makes the
policy do real work on the path that writes.

What this is and is not. It is defence in depth against the realistic
threat — an application bug acting for the wrong Commissioner, or a route
that forgets to check. It is not a boundary against a compromised process,
because a role that can `SET ROLE` can `RESET ROLE`. Saying otherwise would
be the kind of security claim that reads well and protects nothing.

0006 also creates `leaguepage_app` NOLOGIN, so the credential blast radius
can be reduced later with a password set out of band and no code change: a
leaked connection string would then reach the editorial tables and not
`auth.users`. It is deliberately created without a password so that
committing the migration grants nobody anything.

`DATABASE_URL` remains server-side only and never reaches browser code.

## 2026-09-08 — NO CUTOVER: the transaction exists, the routes do not use it

Tranche 5B was allowed to change the source of truth if every
hosted-exposed authoring gate passed. It does not, and the blocker is a
number rather than a judgement: **27 of 35 authoring routes still write
authoritative SQLite with no cloud path at all.**

What was actually built and proved: `EditorialStore` owns a whole
Commissioner action, and on Postgres that action is one transaction --
prose, its revision, its state, its provenance and the metadata around it
commit together or not at all. Thirty-nine contract tests run against the
live database with no skips, including fault injection at every seam. The
difference the tranche existed to create is visible in those tests: on
Postgres a failure anywhere leaves NEITHER half, where the filesystem
leaves prose with no description. Accepting a proposal -- the one route
5A could not make atomic -- now leaves neither half.

What that does not do is move a single route. The eight prose-heavy
routes could be wired to the store today; the other twenty-seven write
`takes`, `story_decisions`, `award_decisions`, `power_rankings`,
`team_names`, `matchup_state`, `issues`, `force_flow_notes` and
`sync_snapshots`, and those tables have a Postgres home with no caller.
A hosted Desk that cannot record an award decision is not a hosted Desk.

Rejected: cutting over the prose and leaving the rest, on the grounds
that prose is the interesting part. That is the split brain every tranche
since 4 has refused, and it would be worse now than it was then, because
the metadata is what the content-bound claims are made of.

Rejected: narrowing hosted scope to the eight prose routes to make the
gate pass. The route table would read green and the product would be
unusable. Massaging classification to pass a gate is the failure mode the
route audit was built to prevent.

So: filesystem remains authoritative, `LEAGUEPAGE_PROSE_BACKEND` stays
unset, and the cutover gate stays closed with its blockers counted in a
test rather than described in a paragraph.

## 2026-09-08 — Verify columns, not just tables

Tranche 4 reported migration 0003 as applied. It was not, and it still is
not: `takes` is missing all twenty columns 0003 adds. The probe could not
have known -- 0003 only ADDS columns, `takes` has existed since 0001, and
a table-presence check saw the table and concluded the migration had run.

The static parity test could not have caught it either. It compares
SQLite against the migration FILES, so it proves the migrations are
sufficient and says nothing about which have been applied. Both checks
were sound and both were answering a different question from the one that
mattered.

`scripts/verify_supabase_schema.py` now reads the live column list and
compares it against what the migrations define. Table presence answers
"did something run"; columns answer "did all of it run". It also reads
`drop column`, because 0004 removes `jobs.stages` and a verifier that
demanded it back would be inventing a gap.

## 2026-09-07 — Every authoring route gave up its transaction; none became hosted

Tranche 5C moved all 35 authoring routes onto `EditorialStore`. That is
the whole of what 5B said blocked a cutover, and it changes the SHAPE
without changing the ANSWER: the writes still land on this machine,
because the backend setting has not moved and the data has not been
imported.

Those two facts are now recorded separately and cross-checked against
each other, because conflating them is the failure mode this whole
sequence has been avoiding. `owner="store"` is a structural claim,
proved by reading each route's source and refusing it if it still writes
anything itself. `safe=True` is a claim about where the write lands and
remains false for all 35.

Rejected: marking routes hosted-safe on the strength of having moved.
The route table would read green and the product would still be writing
to a laptop.

## 2026-09-07 — The port carries intents, not a second Storage

`EditorialState` grew from 12 operations to 30. The rule held: each one
is something a route asks for, expressed the way the route asks for it.
Nothing was added because a table existed.

Two consequences worth writing down.

`save_rankings` is on the action rather than in a route module, because
three screens save rankings and all three must write the table and the
claim about who wrote the notes together. A helper in one route file
cannot do that for the other two, and three copies would drift.

Port methods that share a keyword-only Storage name now share its
calling convention. The AST guard in `tests/test_matchup_approval.py`
cannot tell `EditorialState.set_force_flow_note` from
`Storage.set_force_flow_note` -- it sees an attribute name -- so a
positional call on the port made the guard fire on correct code. The
tempting fix was to teach the guard an exception. The right one was to
notice that the reason Storage made those keyword-only (runs of
interchangeable strings) applies to the port too.

## 2026-09-07 — What actually blocked the approval routes

An earlier commit in this tranche said `module_signature` reads prose
from SQLite and the filesystem, so approving through the store would
sign what this machine says about text the cloud holds. That was wrong:
`_prose_of` already goes through `prose_store.repository()`, so prose
signatures were portable all along.

Two things were genuinely true and neither was that one. The `power`
module signs `storage.get_power_rankings(...)`, which lived only in
SQLite -- fixed by putting rankings on the port. And every signature was
computed on a connection other than the one recording it, so a save
landing in between would be approved without ever having been read --
fixed by reading it through the action.

Recorded because the wrong reason was in the tree for a commit and the
right one is more specific and more useful.

## 2026-09-07 — Rollback is a setting, and that is a property to prove

The import writes to the cloud and to nothing else, so the local store
after an import is byte-identical to the local store before it and
unsetting `LEAGUEPAGE_PROSE_BACKEND` returns to exactly the place that
was left.

That is only worth saying because it is checked:
`tests/test_import_leaves_this_machine_alone.py` traces every SQLite
statement and every write under the editorial tree while the import
runs and requires zero. Not "no important writes". Zero. The trace is
armed AFTER the Storage is opened, so the constructor's own
`CREATE TABLE IF NOT EXISTS` bootstrap is not counted -- and DDL stays
in the forbidden set, so an import that tried to ALTER anything would
still fail it.

## 2026-09-07 — `about_save` is an open gap, not reduced scope

The About page's copy is the last authoritative prose outside the store,
and it stays there for now. The blocker is specific: a `ProseKey` is
(league, season, issue, section) and a site-wide page has none of those,
so moving it needs either a new key shape or a table of its own.

Deciding that inside a migration tranche is how a schema acquires a
third way of storing words permanently. So it is recorded as a hosted
gap with the blocker named -- on a hosted Desk the About editor would
not work -- rather than reclassified as out of scope to keep a table
green.

## 2026-09-08 — Shared Desk CSS is a partial, included after base, not before

`_section_card.html` and `_matchup_card.html` are rendered by five surfaces
and their stylesheet lived inside `editor.html`, so only `/edit` was styled.
The rules moved to `templates/desk/_components.html`, included from
`desk/base.html` **after** its own `<style>` block. The order is the whole
decision: `.chip` and base's `.warn` are both single-class selectors, they
tie on specificity, and source order decides them. Loading the partial first
would have turned every chip into a padded yellow block, and it would also
have broken `.chip.edited`, which deliberately shares `#fff3cd` with `.warn`.

The tie itself is now stated rather than won by accident: there is an
explicit `.chip.warn` rule, because the "approved before signatures" chip
has never actually been yellow.

## 2026-09-08 — `main.wide` is opt-in; the Desk does not go full-bleed globally

The Issue Room's writing column was 405px at 1440px and still 405px at
1920px, because `main { max-width:70rem }` bound the page while the rail and
context panes are fixed. The obvious fix — lifting the cap above 1200px —
would have applied to all 26 Desk templates, and two of them
(`lowdown.html`, `matchup_detail.html`) are `width:100%` textareas that
would have become 1856px wide. That is worse than 405. So the Room opts in
through a `main_class` block, the same way the public site's `.wide` already
works.

## 2026-09-08 — The Room's writing column is capped, and the surplus is margin

42rem (672px, about 70 characters of Consolas) rather than letting the
column absorb everything. Uncapped it reaches 128 characters on a wide
display, which is worse than 40.

The surplus deliberately does **not** go to the context pane. Widening the
preview iframe past 640px would make it render the public site's desktop
layout — and at 368px it renders the phone layout, which is what almost
every reader actually gets. The narrow preview was an accident that turned
out to be correct, so it stays and the leftover width becomes margin. If the
desktop render ever needs proofing, that wants an explicit width toggle
defaulting to phone, not a permanently wider pane.

## 2026-09-08 — Blockers are computed for a published issue too

`mission_control.league_status` skipped `_blockers()` when the issue status
was `published`, on the reading that "what would block publishing" is moot
once it is out. But the Issue Room asks the same assembler and answers it,
so the two screens disagreed in public: home said "0 would block publish"
while the room said "BLOCKED · 8" about the same issue. A published issue
can still be republished as a correction, and the same warnings would refuse
it, so the count is the honest answer and the label changes instead.

## 2026-09-08 — Sync staleness outranks the work that reads the data, and nothing else

`_next_action` tested `sync_stale` first, and `SYNC_STALE_HOURS` is 20 — so
on a weekly product "Sync Sleeper" is the answer on any day that is not the
day he synced. Live, it was the answer for both leagues for two days while
eight sections sat unapproved on an issue that had already been published.

The original reason for putting it first is real and is kept: triaging an
inbox built from three-day-old rosters is work done twice. So staleness
still outranks inbox triage and writing empty sections, and no longer
outranks reviewing prose that is already written or an issue that has
already shipped. Fetching yesterday's waivers again does not improve either.

## 2026-09-08 — The approval gate lives in `issue_builder`, not in a route

Three screens can approve a module and only one was asking whether it could
be: `/builder/module?action=approve` set `approved=1` **and** computed a
signature with no check at all. That is worse than approving without a
signature, because the record it produced is indistinguishable from one the
gated path made — an empty or ROUGH-DRAFT-marked section could be signed
into the publication record and read as audited afterwards.

`issue_builder.approval_refusal(kind, text=, children=)` is now the gate and
both screens call it, inside the editorial action so the text being judged
is the text a signature would cover. A refusal writes nothing rather than
rolling back. The signature was never the gate; this is.

## 2026-09-08 — Rendering the review packet is separate from writing it

`GET /issue/{k}/review` called `build_review_packet`, which does
`path.write_text` into the issue directory, so opening the screen modified a
git-tracked file — and `_next_action` pointed at that GET, so the tool
recommended its own side effect. `review_packet_text` renders,
`build_review_packet` writes, and writing is a POST behind a button, because
a Claude Code authoring session genuinely reads that file and the ability to
produce it had to stay.

## 2026-09-08 — The Matchup Lab's Approve is relabelled, never removed

It reads as the publication approval and is not one — Common Tactical
Picture is what publishes, signed off once over every preview, so six
matchups could sit "approved" while CTP was still in the blocker list.

Removing the button, which two reviewers proposed, would have been a silent
data loss: `matchup_status_change` on `action == "approve"` is the **only**
writer of the repetition log, parsing the draft's `<!-- usage: -->` comment
into the angle, frame, callback and joke family that preview spent. Take it
away and Story Memory keeps answering "this bit is fresh" forever, because
the corpus that would contradict it stops being written. It says what it
does now: "Mark preview done".

## 2026-09-08 — The rail: `not_written` still outranks `empty`

Both can be true, and then the card does read two things at once ("not
written · suggestions ready" and "No meaningful material this week —
consider excluding"). Flipping the order looked like the fix and is wrong
for the one section that matters most: the Lowdown is the Commissioner's own
column and gets written whether or not the week produced material, so
"nothing this week" would be the wrong instruction there.

What did change is the states that were genuinely collapsed: "edited since
approval" and "never approved" were one label, and an approval recorded
before signatures existed showed as plain green "approved" — the one state
that stops him looking — while the card underneath said otherwise.

## 2026-09-08 — The front-page excerpt is a character budget, not a paragraph count

The hero took `paras[:2]` and the second paragraph of the published Disco
Week 1 Lowdown is the colophon about ChatGPT, Claude Code and Vercel, so
build tooling occupied the most valuable prose slot on the site and pushed
"This week in 30 seconds" to y=904 against a 900px fold.

`paras[:1]` was the obvious fix and was measured to be the wrong lever: the
draft issue's first paragraph alone is 766 characters and would not have
cleared the fold either, while a short opening paragraph should still be
allowed to bring the next one. A ~450-character budget over whole paragraphs
does both. Whole paragraphs, because truncating one mid-sentence would be
editing his writing rather than choosing how much of it to show.

Consequence worth naming: the paragraph this drops from the front page is
the AI-disclosure statement. It is still inside the issue and nothing was
rewritten, but if that disclosure belongs on the front page it needs a home
— and `/about/` is still a stub.

## 2026-09-08 — `og:description` keeps the week and the league appended

Falling back to the Commissioner's own first sentence is right; using it
bare is not. Both leagues' Week 1 Lowdowns open with the identical sentence
("Your teams are like newborn babies at this point…"), so a bare hook would
have made two different group chats preview the same card with no week
number and no league name — worse than the stub it replaced.

## 2026-09-08 — Phone cell-wrapping is per-page, because measurement said so

`td, th { white-space:nowrap }` makes every table a sideways scroll on a
364px content box, and the blanket fix — letting cells wrap below 640px —
was measured on the real build before shipping. On standings and teams (5
columns) it removes the scroll entirely for about a fifth more height. On
the draft board it keeps **all 13 tables scrolling** and makes the page 83%
taller, because nine columns do not fit wrapped or not.

So `main.wrapcells` is opt-in, and the wide data pages keep `nowrap` and
scroll inside `.tablewrap`, which is the correct pattern for them. The
general lesson: this one is not a CSS preference, it is a per-table fact.

## 2026-09-08 — The AI disclosure is a standing page, not a paragraph in one week's lede

Trimming the front-page excerpt to clear the fold moved the AI/process
paragraph out of the Lowdown excerpt, and that exposed the real problem
rather than creating one: **the site's only standing statement about AI
assistance lived inside a single week's editorial prose.** It would have
left the front page anyway the moment a new issue was published.

Jonathan's decision was to keep the improved above-the-fold hierarchy and
give the disclosure somewhere permanent. So: a real About page, and one
quiet "How this is made" link in the colophon of every league page.

Three constraints shaped what the page says.

It is written as the **site's own methodology note, not in his voice**, and
nothing in it is attributed to him. A disclosure about how the paper is
made is not editorial writing, and inventing prose for his byline would be
the exact thing the provenance system exists to prevent.

It **states only what a reader can already see** — the six labels the issue
pages carry, that the numbers come from Sleeper, that published issues are
frozen. It names none of the machinery, and a test asserts that the copy
contains no occurrence of `prompt`, `writing brief`, `baseline`, `packet`,
`rough draft`, `Commissioner's Desk`, `localhost`, `sqlite`, `supabase`,
`vercel`, `github`, `claude`, `chatgpt`, `openai` or `anthropic`. The
disclosure is about editorial authority, not about the build.

It lives in **`DEFAULT_ABOUT`, the shipped default**, rather than in
`editorial/site/about.md`. The file is the Commissioner's copy; writing it
for him would take the page away from him. The default is what the site
says until he says something else, and the Desk's Site → About editor
overrides it permanently the first time he saves there.

Per-issue provenance is untouched. The About page explains the labels; it
does not replace, summarise or soften any of them.

## 2026-09-08 — The masthead is branding; each page owns its H1

The overnight tranche gave the issue page an `<h1>` and left it with two,
because `base.html`'s masthead was already one. Fixing only that page would
have missed the actual defect: the masthead carries the league's name
**identically on all 101 built pages**, so as an `<h1>` every page claimed
the league as its title and left its own subject at `<h2>`. A heading list
read "DISCO CHAT / Standings" on the standings page and "DISCO CHAT / Week
01" on both the front page and the issue page — three different pages
announcing the same title. Eleven pages had it.

The masthead becomes `<div class="brand">`, and each page's own leading
title heading is promoted in place. Promoted rather than added, which is
why this is a semantic change and not a visual one: the styling hangs off
`.section-label` and `.headline`, the CSS now matches `h1` and `h2` alike,
and ten of the eleven pages did not move a pixel. The `<h1>`'s default
`font-weight:bold` is stated explicitly on `.brand`, since a `div` does not
carry it.

`teams.html` is the exception and got a heading it did not have. It opened
on "Positional Strength — League Comparison", a section of itself, so the
only heading claiming to be its title was the league's. Every other page
opens with its own name; this one now does too.

Two pre-existing skips were fixed in the same pass because they are the
same defect rather than a different one: `matchups` went `h1 → h3`, and
`transactions` went `h2 → h4` under the one section that has no week
grouping between the heading and the movers.

The test that holds this runs against the **built site, not the
templates**, because the failure is compositional — a template whose own
levels are correct can still skip one once it is inside `base.html`, which
is exactly how `matchups` and `transactions` stayed broken while every
template looked fine on its own.

## 2026-09-09 — About lives in its own table, not in a table that nearly fits

Site → About was the last authoring surface persisting authoritative state to
this machine's filesystem: `editorial/site/about.md`, written by the Desk and
read again by `site_build` when it renders `about/index.html`. On a hosted Desk
that file does not survive a restart, so the one page describing how the paper
is made — and disclosing the AI assistance — is the one thing Hosted Beta would
have silently discarded.

Three tables already existed that could have taken it, and each would have been
a lie of a different size.

`sections` / `prose_revisions` are addressed by a ProseKey: league, season,
issue, kind, name. About has none of those. Storing it there means inventing
values for all three, in the primary key of the table every readiness count,
every parity diff and the whole editorial model is addressed by. The cost is
not the row; it is that from then on nobody can trust a count of what is in an
issue. `research_artifacts` is issue-scoped research arriving from outside the
Desk, which About is not, twice over. `editorial_meta` is recomputable settings
— the editorial-state diff deliberately does not compare it, which makes it
precisely the wrong home for authored prose, because it would be authored prose
nothing is guarding.

So: migration 0007, `site_documents (slug, body, updated_at, updated_by)`. One
row per site-wide authored document; today exactly one, `about`. RLS enabled and
forced, the same `commissioner_all` policy as every other table, anon granted
nothing — and the migration raises rather than returns if any of that is untrue
after it runs.

What it deliberately is not: a CMS. No revisions, no drafts, no publish
workflow, no ordering, no per-league copy. A second document is a row. A second
*feature* is a decision, and it should not be reachable by accident because the
table was built wide enough to allow it.

The named loss: on the filesystem About has git history, and here it has
`updated_at` and `updated_by` and no revision log. That is a real reduction and
it is chosen. The Desk has never had an About history UI, and a revision table
built to preserve a history nothing reads is the speculative half of the
migration. If that history is ever wanted, it is a new decision with a new
table, not a column somebody adds quietly.

## 2026-09-09 — One Supabase project, and a guard that says so at startup

`DATABASE_URL` and `SUPABASE_URL` pointed at two different Supabase projects, and
had for weeks. The database project held every migration, all 842 imported
editorial rows, `app_commissioners` and every RLS policy. The other project held
the accounts people signed in with, plus migration 0001's empty tables and
nothing since.

The obvious reading of that is wrong and worth writing down, because the wrong
version makes it sound like a breach. `app_is_commissioner()` reads
`auth.jwt() ->> 'email'`, and the value there is the one **this application**
asserts with `set_config('request.jwt.claims', ...)` from its own session. The
database never verifies a Supabase-issued token. Nobody was ever let past RLS by
the mismatch, and no editorial row was at risk.

What was actually wrong is that authentication and authorization lived in two
places with nothing linking them, so every operational question had two answers:
which dashboard shows the sign-ins, whose rate limits apply, where to disable a
compromised account. And it made a diagnostic lie for weeks —
`verify_supabase_schema.py` asks PostgREST over one and Postgres over the other,
reported six tables as invisible, and blamed a stale schema cache. They were in
the other project, which had never had them. That explanation had been written
into `docs/CUTOVER.md` and `docs/HANDOFF.md` as fact.

**The database project is canonical.** It holds the data and the policies;
moving those to follow the accounts would be a migration, and moving the
accounts to follow the data is a URL and a key. No user needs migrating:
`auth.users` in the canonical project is empty, and `send_email_otp` already
posts `should_create_user: True` for exactly this bootstrap.

**The guard raises rather than warns, but only where both halves are live.**
`leaguepage/project_check.py` compares the refs — the DSN's username for a
pooled connection, the hostname for a direct one, the subdomain for the API URL
— and refuses to start a Postgres-backed Desk, or one with sign-in on, when they
disagree. It only warns for the local filesystem Desk, which signs nobody in and
reads its own disk. That asymmetry is deliberate: a config error an operator
cannot act on without stopping work is one that gets worked around, and a guard
that gets worked around protects nothing.

Refs are printed; DSNs are not. A project ref is public — it is the subdomain of
the project's own URL — and an operator who cannot see *which* projects disagree
cannot fix it. `/health` reports the verdict word alone, because it is the one
route a launcher reads without signing in.

## 2026-09-09 — The route audit resolves calls, not names

`scripts/audit_route_writes.py` followed every function in the package sharing a
callee's bare name. `leaguepage` has three `render`s, so `about_preview` — four
lines, returns JSON, writes nothing — was reported as writing files, because
`site_build` has a nested helper of that name that writes pages.

The hosted-safety table is derived from this pass, which is what made it worth
fixing rather than annotating. A wide net may over-report what a route reaches;
it may not invent a sink in a module the route never calls into, because that is
a false positive in the direction that looks responsible.

Resolution is now: a module alias read from the calling module's own imports; a
bare name resolved to the module's own definition, then a `from ... import`,
then — only if unique in the package — a global match; and for a method call on
an object whose type the AST cannot know, every *method* of that name, which is
the wide net working as designed. Nested functions are excluded from the index
that resolution searches and kept in a separate one used only to *find* a route
handler, since every handler is nested inside `register_*`.

Whatever cannot be resolved is printed on an `unresolved:` line rather than
dropped. Under-reporting is the failure that matters here, so the pass says when
it stopped following rather than going quiet. Nine route rows changed, all
reductions, and each was corroborated against the behavioural audit or the code
before it was accepted.

## 2026-09-09 — An exemption from the credential patterns has to be policed

`scripts/audit_repo_privacy.py` refuses to let a Supabase URL or a Postgres DSN
into a tracked file, and it caught the tests written for
`leaguepage/project_check.py` — which exist to prove those exact shapes are
parsed correctly and cannot be written without something shaped like one.

Three ways out, and only one of them is honest. Rewording the fixtures until the
regex stops matching is evasion: it defeats the guard and leaves no marker for
the next reader. Deleting the tests trades a real check for a clean audit. So
the two files are exempt by path, the same way `.env.example` already is — and
because an exemption is where a real credential eventually hides,
`tests/test_repo_privacy_exemptions.py` polices it: every exempt file is checked
against the **live** configuration for the real project refs and the real
database password, so nothing real is committed to make that assertion either.
The list is capped and each entry has to name the module it exists to test.

Two files did get reworded, and that was not evasion because neither was
carrying a secret in the first place. `project_check.py`'s docstring illustrated
where a project ref sits by pasting two connection strings; it now says which
FIELD holds it in each case, which is more precise anyway. `test_about_store.py`
asserted the About editor leaks nothing by listing literal scheme strings; it now
asserts against `PRIVATE_PATTERNS`, the project's own definition of a secret,
which is a better test than the one it replaced.


## 2026-09-10 — A middleware that reads the body owes it back

The CSRF check looked for a token in a header, did not find one, and read the
form. `await request.form()` consumes the request body, so the route behind it
received an empty form, saved the empty string, and returned 303. Every
ordinary form POST in the Desk, in exactly the configuration a hosted Desk
requires.

The fix is three lines: cache the bytes, hand back a `receive` that replays
them. Worth a decision entry anyway, because the interesting part is not the
fix.

Nothing caught it for as long as it existed, and not for want of tests. The
route tests run with sign-in off, where the middleware returns before the block.
The script-driven tests post JSON with `x-csrf-token`, where the middleware
never reads the form. `static/desk.js` injects a hidden field for real form
submits, so a browser took the broken path and nothing else did. Three
reasonable choices, each fine alone, and between them a path nothing exercised.

So the rule that comes out of it is not about CSRF. **A test that runs in a
different configuration from production is testing a different program.** The
new tests turn sign-in ON and post a form the way a browser posts one, and that
is why the file exists separately rather than as three more cases in an
existing one.

## 2026-09-10 — Hosted-safe is asked twice, because it has two answers

`docs/HOSTED_SAFETY.md` gives every mutating route two hosted-safe columns: one
for the filesystem backend and one for Postgres. The first is `no` for every
authoring route and that is not a defect, it is the selected backend. The second
is what a cutover would make true.

Collapsing them into one column is exactly the mistake that lets "ready in data"
read as "ready", and this project has already spent a tranche separating
"store-owned" from "hosted-safe" for the same reason.

The table is generated rather than maintained, and refuses to emit when its
three sources disagree. That mattered immediately: the first version derived
"would a cutover fix this" from the `local` column and marked 33 of 36 authoring
routes as blockers. `local` means "this is a SQLite table and it is
authoritative TODAY", which is not the same as "this has nowhere to go" -- the
842-row import had already proved otherwise. The local-to-cloud mapping is now
written down and checked against the live schema, so a table with a home is not
a blocker and one without is.

Conflict is four answers rather than two for the same reason. Torn state and
lost updates are different risks: nothing can tear, because every authoring
route is one transaction, and 26 routes carry no version because a complete form
replacing a complete collection is meant to be last-write-wins. Saying "unsafe"
about those would be inventing a problem; saying "safe" would be hiding one.

## 2026-09-10 — A rollback is three commands, and the site build is what proves it

The plan of record was "unset LEAGUEPAGE_PROSE_BACKEND". That is true exactly
until something is written in the cloud, and after the first hosted save it is
not a rollback, it is losing that save. So the importer now has an inverse.

Writing it was straightforward. What it could not tell us on its own is whether
the restored state WORKS, and that is where the two useful findings came from.
Building the whole public site from the restored files showed 77 archive pages
missing and then 22 team pages missing -- both derived data the cloud
deliberately does not carry, both rebuilt by a command that a rollback procedure
had never mentioned.

So the decision: **a rollback procedure is verified by rebuilding the product,
not by counting rows.** Row counts said the export was perfect while the paper
was missing 99 pages.

Two shapes differ between the stores and are the two a row count never notices:
`site_documents/about` is a row there and a file here, and `sections.state` is a
column there and a table here. Both are handled explicitly, and the second
records `generated` as the ABSENCE of a row, which is how the local side reads
it and what the importer already refuses to invent in the other direction.

## 2026-09-10 — Archive permalinks are assignment-order, and that is now written down rather than fixed

`archive_issues.issue_id` is an autoincrementing integer and the public URL is
built from it, so `/disco/archive/a1/` is an insertion-order address.
Re-indexing `archive/**/*.md` produces the same 55 newsletters with the same
bodies and hands them different numbers, because the live database's order is
the order they were added over months and a fresh scan's is the directory's.

Nothing is lost and it is not a cutover defect -- rebuilding the local database
from `archive/` does this today. But a rollback rebuilds that index, so a
rollback renumbers the archive, and those URLs are public.

Not fixed here, deliberately. Making the id stable changes public URLs, which is
a product decision and Jonathan's. A test pins the CURRENT behaviour instead, so
that changing it is deliberate and this cannot be rediscovered as a surprise.

## 2026-09-10 — The proposal handoff goes through the store once Postgres is selected

`proposal_action` reads the proposal from the selected prose repository. On the
filesystem that is `proposals/<section>.md`, which a Claude Code session writes
directly; on Postgres it is a row, and a file dropped into the tree is
invisible.

That is not a special case to fix. It is the same rule every other piece of
prose already follows, and a backend that read prose from the cloud and
proposals from the disk would be the split brain the whole port exists to
prevent.

What it is, is a workflow change with no warning attached: after a cutover,
Accept on a proposal that only exists as a file does nothing and says "no
proposal". Recorded here and in `docs/CUTOVER.md` so that the answer exists
before the question does.

Related: "generated in origin" now needs a `prose_provenance` row rather than a
ROUGH DRAFT marker in the text, because there is no file left to infer it from.
That one is an improvement rather than a cost. Text can be typed; a record
cannot.

## 2026-09-17 — Review replaces per-section approval

Jonathan's call after week 2: the eighteen "not approved" blockers were
evidence of the workflow, not of unread copy. Per-section Approve/Unapprove,
"Approve all ready", the re-approve-after-edit rule and the ROUGH DRAFT
marker as a publication gate are gone.

What approval guarded against is real (a Claude draft reaching the page
unread), so the question survives as evidence in `leaguepage/review.py`:
the marker still in the text, Claude's text byte-identical to what Claude
wrote (provenance hash), an open rewrite request, a waiting proposal that
differs, and a Peer intro that is itself a ranking. The publish page and
the Issue Room's drawer list it once, with Return to issue and Publish
anyway. No per-section modal.

True blockers stay blockers: privacy (pubqa, no override), test content
(TEST DRAFT / provisional label), a malformed structured section, an
unresolved public name, an empty issue, and a failed build or audit.

Old approval rows stay in the database as audit history and gate nothing.
An included section that is empty is dropped from the snapshot and named on
the publish page; it no longer refuses the issue.

Claude drafts open into empty fields with no clicks (`_open_drafts`), with
the marker stripped and the AI origin recorded in the same action. Never
over his words: a field counts as empty only when it is empty, holds the
old-style opened proposal verbatim, or its provenance proves it is Claude's
text untouched. Origin is settled once, so his edits make it "AI-generated ·
Commish edited" and publishing never makes it his.

## 2026-09-17 — No head-to-head odds model; the CTP header stops at records

The CTP header is `TEAM (GM; RECORD) vs. TEAM (GM; RECORD) || 45:55`.
There is no documented head-to-head win-probability model in this product
(team_analytics' odds are playoff odds, a different question) and the
historical odds were typed by hand. Per Jonathan's instruction, nothing is
invented: `ctp_header` takes odds only from a caller, validates that they
are two shares of 100, and today nothing passes them. Published issues
keep the heading they shipped with.

## 2026-09-18 — Every week has an editorial point of view: the Weekly CTP theme

Jonathan's call after week 2: the matchup package read like a weekly
template (last week happened, roster consequence, this week's matchup).
The facts and the three-paragraph shape can repeat; the framing should not.
Each league/week can now carry an optional Weekly CTP theme plus guidance,
and every matchup preview riffs on it differently.

**Stored as a research artifact, not a column.** Theme and guidance live in
`week-NN/ctp/theme.md`, written through the EditorialState research port
(`act.state.set_research`). On the filesystem backend that is the file; on
Postgres it is a `research_artifacts` row that already exists since 0006.
No migration, no schema-parity change. It is deliberately NOT
`issues.theme`: that column is the issue-wide gimmick that already steers the
Lowdown and section briefs and holds Lowdown frames, so reusing it would
have merged two concepts and polluted the theme history.

**Private by construction.** Research artifacts are never assembled, so the
theme never reaches a snapshot or the public site. `editorial/**/ctp/` is
gitignored on the commissioner_notes terms, because guidance is free text.
It reaches Claude only through gitignored `generated/` briefs, never the
tracked AUTHORING_INDEX.md, never the clipboard prompt (which carries a
path, not the theme) and never the ChatGPT envelope.

**Drafted as a package.** `build_weekly_packet` writes
`week-NN/generated/CTP_PACKAGE.md`: the theme, the previous four same-league
themes (per league, so one league's running gag never lands in the other),
the week's matchups with their headings, week N-1's headline numbers, and
the method: read every packet, name each matchup's strongest story, plan a
distinct riff per matchup into `ctp/plan.md`, draft the set, read it
together, remove repeats. Each matchup's AUTHORING.md carries a delimited
theme block with its planned riff, and saving the theme rewrites exactly
those blocks, so the next brief carries it without a packet rebuild.

**Suggestions follow the Lowdown pattern.** With no theme set, the package
brief asks Claude Code for three to five short candidates in `ctp/themes.md`
(theme, one sentence, two or three real-matchup riffs), avoiding the recent
four. The Desk shows them on the CTP card and chooses nothing; he picks,
edits or writes his own. Drafting without a theme is allowed and flagged
(`NO WEEKLY CTP THEME SET`), never blocked.

**Evidence first.** The facts choose the story; the theme shapes how it is
told. The CTP contract gained one bullet saying so, and the package brief
spells out the failure modes (invented motive, manufactured panic, jokes
over injuries).

**QA flags, never blocks.** `coherence.ctp_package_repetition` warns when
three previews open with the same three words; when two open with one of
the formula shapes the package brief names ("For X, this week is
about..."), whose first words differ every time; when the theme's name,
matched as words with any leading article dropped, is in most previews;
and when a distinctive phrase recurs (four words carrying three content
words in two previews, or a three-word image in three). A match grows to
the longest run the previews share, so one copied sentence is one finding.
Stock phrasing, the league's own vocabulary (positions, scores, NFL teams,
waivers, byes) and the players, teams and callsigns the context knows are
stop words; records are a slot in the opener key ("Two 2-0 teams" and "Two
0-2 teams" are one construction); curly and straight apostrophes are the
same. It stays quiet on every published issue and on the week 2 drafts,
apart from one true positive:
three Surfeit week 2 previews open paragraph 3 with "The pressure point
is". Whether two previews tell the same story is a judgement, so it stays
in the package brief rather than in a brittle parser.

**Read where it was written.** The theme is written through the research
port, so it is read the same way: `ctp_theme.artifact` reads the
`research_artifacts` row on Postgres and the file on the filesystem backend,
the way `site_documents.read` does for the About page. Reading only the disk
would have lost every Postgres save. With Postgres selected and no
DATABASE_URL it refuses rather than falling back to the disk. Claude's
own files, `themes.md` and `plan.md`, are the opposite case: Claude Code
writes them as local files and nothing copies them into the port, so they
are read from disk on every backend.

**A plan belongs to one theme.** `ctp/plan.md` must open with a `Theme:`
line. A plan written for a theme he has since replaced, or with no Theme
line, is set aside and the briefs say so, so a new theme never ships with the
old theme's riffs. Themes compare with case and punctuation ignored and
everything else kept, so two emoji or accented themes never pass for one.
Any Markdown heading ends a matchup's section and only a level-2 heading
starts one. With no theme set, no riff is used at all.

**Hardened on the way in.** The route accepts only a canonical `week-NN`
key (ASCII digits, week 1 or later) and a four-digit ASCII season, and the
SQLite research port now rejects any
segment that is empty, starts with a dot or carries a separator, then checks
the resolved path stays inside the editorial tree. A season of `..` would
otherwise have written a private file outside the gitignored tree.

**A dedicated route.** `set_ctp_theme` is registered like `about_save`: cloud
`research_artifacts`, nothing local left behind, filesystem dependency
named. Overloading `set_theme` would have mixed the two concepts, and its
form would have cleared the issue theme.

## 2026-09-20 — Ownership in the prose, and two outside tools as read-only evidence

Three changes to what a week is drafted from, all of them inputs rather than
output: the prose says who rosters a player, and two tools Jonathan already
runs become evidence instead of a second place to look.

**Ownership is a fact, resolved per league, per week.** Outside the Common
Tactical Picture, every named NFL player carries his manager:
`Patrick Mahomes (HOP)`, once, at his first mention. `leaguepage/ownership.py`
resolves player id -> roster -> the roster's confirmed public name through
`team_names.resolve_public_names`, the same authority the CTP header uses.
The previews are exempt because their heading already prints both teams, and
Tracks and Fades keep their richer `PLAYER, POS (GM - TEAM)` form. Never from
prior prose, last week's roster or a name that looks familiar: five call
sites were rebuilding this map inline, keyed on the player's name with plain
assignment, so two players sharing a name silently took whichever roster was
iterated last.

**A name that two men answer to is reported, not resolved.** The index is
keyed by player id; a name is ambiguous when two rostered players share it,
or when an active fantasy-position player elsewhere in the dict does. Today
that is two names in Disco and one in Surfeit ("Kenneth Walker",
"Antonio Williams"). Retired and practice-squad namesakes are not counted,
because flagging those would bury the names that matter. An ambiguous name
produces no label at all: a wrong GM is worse than none.

**Three new QA warnings, none of them blockers.** A player named outside CTP
with no manager anywhere in that section; a rostered player called a free
agent, which the wrong-roster check could never see because "free agent"
resolves to no callsign; and the ambiguous name, carrying its candidate
rosters. A later mention of an already-attributed player is not flagged,
because tagging every mention is the clutter the rule warns against.

**Fantasy Bot and the DFS tool are read, never re-implemented.** Neither had
a machine-readable interface: Fantasy Bot's analysis reached only a Markdown
report scoped to one team, and the DFS tool's joined per-player matrix
existed only post-event or in memory. Rather than scraping either, each grew
one small export command in its own repo (`scripts/export_league_evidence.py`
there, `dfs-lab export-week` there), and League Page imports those files with
`scripts/import_fantasy_bot.py` and `scripts/import_dfs.py` into
`refdata/analytics/` and `refdata/dfs/`, exactly as the reference ranks and
the NFL schedule already work. The coupling is one documented JSON file each.
The public build still reads `published/` and the local DB and nothing else.

**Freshness is a word the brief prints.** `research_sources.py` gives every
imported source one of CURRENT, STALE or UNAVAILABLE. A file dated for
another week or season is stale however recently it was taken, a slate being
a statement about one Sunday; so is one with no retrieval time, one past its
window, and one taken before a roster move that has since completed. A
missing source degrades to UNAVAILABLE with the command to run, and the week
is drafted without it.

**The join is by id or not at all.** The DFS side keys players by DraftKings
id and Sleeper publishes no MyFantasyLeague id, so the bridge is the
crosswalk Fantasy Bot already maintains, carried in its export. A row that
does not resolve is listed as unresolved and stays out of the joined set.
No name matching: both of those repos refuse to guess an identity, and this
one is not going to guess on their behalf.

**Synthesis is a short list of named patterns.** `cross_source.py` compares
the three sources and reports only where they point different ways: a
season-long positional hole this week's matchup happens to cover, a bench
player the market and the analytics both prefer who also outscored the
starter, and a good player in a bad week. Every observation carries its
evidence ids, and no comparison is made at all unless both sources are
CURRENT. The brief states the hierarchy every time: real results and current
ownership outrank analytics, which explain what a decision meant and never
overrule what it was.

**The numbers stay private.** Outside evidence lands in gitignored
`generated/` files (`CROSS_SOURCE.md` for the week, one per matchup) that the
tracked briefs point at by path. `dfs_lab:` and `fantasy_bot:` evidence ids
and `CROSS_SOURCE` join the forbidden literals the dist audit already blocks,
so an analytics id on a public page fails the build the way `computed:` does.
Published prose carries the implication: "everything except last week's box
score still likes him", never "value 63.2, DK median 17.41".

**What was deliberately not imported.** Fantasy Bot's recommendations (trade
offers, waiver targets, the decision ledger and watchlist) are advice to a
manager, not evidence for a newspaper, and the ledger carries counterparty
names. Its fantasy team names are dropped too: League Page has its own
confirmed public names, and a manager who set a Sleeper team name to their
own handle would otherwise walk one in. From the DFS side: ownership,
leverage, contest EV and Vegas lines, because that project does not have
them; every number it does have is DraftKings scoring on one Sunday slate,
labelled as such on every row.

## 2026-09-23 — A week is over when everybody has played

`matchup_analysis` had no idea what a half-played week was. It counted a
week as played the moment any roster had points above zero, and every
season-to-date number in the product reads that one function, so a Thursday
night read as a finished week everywhere at once. What that published: a
front page saying "Final: 0 - 59.82" for a game where one side had not
kicked off, a standings caption claiming a table "after week 2" off six
teams on exactly 0.00, and a leaders table crowning whoever happened to
play first.

So `UNPLAYED / IN_PROGRESS / COMPLETE` is now an explicit thing a week can
be, decided by whether every paired roster has scored, with one rule on top:
a week that still looks in progress while a LATER week has scores is over,
because the only way week 3 exists is that week 2 finished. That rescues the
rare real 0.00 -- a roster that started nobody -- from freezing the season a
week behind forever.

Sleeper's own counters have the same disease from the other side. Its wins
and losses advance on its schedule while `settings.fpts` does not, so five
Disco rosters carried 2-0 against week-1 points and the front page printed
"The Dude Abides 2-0 - 169.2" under a caption reading "after week 1". One
table, two weeks. `derived_records` reads the record off the same finished
games the points come from. The alternative -- fixing it only on the front
page -- was rejected because the power page, the standings page and 22 team
pages were making the same claim, and three surfaces disagreeing quietly is
worse than one surface being wrong loudly.

The rule this encodes: a page may say a number is provisional, and it may
decline to print it, and it may not print it as final.

## 2026-09-23 — Archive permalinks are keyed on the file, reversing 2026-09-10

The 2026-09-10 entry recorded this as Jonathan's decision and left it. It is
still his; this implements it as a proposal he can revert in one commit, on
the strength of a measurement that entry did not have. Re-indexing against
the live database moves 45 of the 55 issues. `data/` is gitignored and
CLAUDE.md says a resync is cheap, so any rebuild silently repoints most of
the archive, and a link pasted in the group chat opens a different
newsletter with nothing to indicate it.

The URL is built from the repo-relative source path, which the importer
already keys on and which is in git. All 55 old addresses are written as
redirect stubs from the database whose numbers actually went out, so the
change costs nothing that was already shared.

Two things fell out of it that were worth having anyway. The privacy audit
exempts imported newsletters from the handle scan by path, and the test was
the substring "/archive/a" -- which any future slug beginning with "a" would
have matched by accident; it now names a real segment. And a redirect is a
forwarding address rather than a page, which the "every page has an h1 / a
description / somewhere to go" contracts now say explicitly instead of
accidentally.

## 2026-09-23 — The front page carries every game, and his prose is not edited down

Three landing-page designs were drawn and then attacked. The attack killed
all three organizing ideas and the reason is worth keeping: on a quiet week
`front_page.build()` returns zero items and the module disappears, so a
layout whose spine is a lead story has a hole in it exactly when there is
least to show. The board does not, because a week always has games.

`site_build` had always computed all six matchups -- names, records, tags,
anchors, prominence -- and `front_page` used `cards[0]` and discarded five.
The board is those cards, with one invariant enforced in the template rather
than in prose: a score renders only where the week is COMPLETE.

The plan also called for a `hero_sentence()` that would pick the first
sentence of the Lowdown naming a league team. Measured against both
published issues, no sentence in either excerpt names one, so the rule only
ever truncated his opening paragraph to its first clause. Dropped. His prose
is the thing this product publishes and a module that edits it into a pull
quote is the wrong tool. What was actually wrong is that "Week 02" -- a
filing label -- was set at 2.1rem and was the largest text on the page.
It stays the h1, because a page has exactly one, and it stops shouting.

Deleted rather than redesigned: "Go deeper" and "Every team", 474px of link
list restating the nav forty pixels above them, and the archive list reduced
to one line. The nav gained the one destination it did not have, which was
the issue.

## 2026-09-23 — What two fresh critics found, and what changed because of it

Both reviewers were given the diff and rewarded for finding reasons not to
ship. Both earned it, and the pattern in what they found is the useful part:
every one of the four worst findings was a case where this codebase already
contained the right answer and the new code did not use it.

**The board overflowed a 375px phone.** `minmax(22rem, 1fr)` keeps its 22rem
minimum when no number of repetitions fits, which is 352px inside a 349px
content box. The stylesheet already carries the fix twice, with a comment
above `.deviations` naming this exact failure: `min(22rem, 100%)`. The new
module was the only large `minmax()` on the site without the clamp. Measured
at 390px, which cleared it by twelve pixels, which is why it was not seen.

**The page was widened and the prose went with it.** `main.wide` ships a
companion, `.measure`, and `draft.html` -- the only other wide page -- caps
every prose block it holds with it. The front page capped nothing, so the
Lowdown excerpt, the paragraph this redesign exists to promote, ran the full
1309px box at about 136 characters a line. A test named index.html as a page
that must keep the reading measure and was red saying so. Prose is now 832px
and the board is still 1309px, which is the whole point of the wide
treatment: room for data, none for a paragraph.

**The standings table still mixed two weeks after the commit that fixed it.**
Points against were left on the old any-roster-scored predicate while records
and points for moved to `derived_records`, so The Dude Abides shipped as 1-0
with 169.2 for and 150.9 against, in a week whose opponent scored 126.2. The
fix is that points against now come from the same function as everything else
in the row, which is what the earlier commit claimed and did not do.

**The team pages were quoting the wrong team.** The guard that stops a
matchup heading scoping a claim to one of its two sides existed and was never
applied to `league_mentions`, which renders on all 22 team pages -- so Secret
Asian Man's page quoted two of The Dude's players as what the issue said
about Secret Asian Man. The guard also matched on a single shared word, so
"Tier 1 - With Evidence from Week 1" counted as naming Goff'n **with** the
Boys. It now requires most of a name and never a stop word alone.

Two decisions were taken rather than reverted.

**The briefing sits below My Team, and two tests that forbade that were
rewritten rather than satisfied.** The principle they encoded -- editorial
judgment above derived modules -- is right and is not what they were
measuring. The briefing is the one module in this product that is explicitly
not his voice; its own docstring says it never imitates the Commissioner.
What must never be displaced is the issue, and the issue is the hero, which
is first. The assertion is now `hero < board < myteam < brief`, with the
argument written where the old one was.

**The team picker opens on demand.** Twelve names at full size was 526px of a
phone screen spent on a control a reader uses once, sitting above the
standings forever for anyone who never picks one. A `<details>` costs 169px,
needs no JavaScript, and the names inside are still real links to the team
pages, so the no-JS enrolment path the strip was built for survives.

Also from the reviews: one link per game rather than two to the same place (a
screen reader got twelve entries for six games, and on a phone the hidden
second link was the only tappable thing below the names); focus moves to the
revealed card after picking a team instead of falling to `<body>`; a modified
click navigates instead of silently setting a preference; `.pair` with one
child no longer leaves 511px of dead space, which is the state week 1 is in;
the board's card border went from 1.5:1 against the page to the 3:1 this
stylesheet holds itself to fourteen lines above; Peer and Near-Peer got a
door back in the page body after "Go deeper" was deleted; the preseason
explanation for why there is no table is rendered rather than computed into a
void with a green test guarding it; and a finished game shows its score
instead of the score beside the records the teams carried into it.

## 2026-09-23 — Disco plays a median game, and the phase-1 records fix was half a fix

The previous tranche replaced Sleeper's `settings.wins/losses` with a record
derived from the matchup rows, on the evidence that the counter runs ahead of
the scores. That evidence was real and the conclusion was wrong for one of
the two leagues.

Disco carries `league_average_match = 1`. Every week each team plays its
head-to-head opponent **and** the league median, so one completed week
produces two results. Sleeper computes the median internally and folds it
into the roster counter; it appears nowhere in the matchup payload, so a
function that pairs matchup rows and counts them sees half of each week.
"2-0 after one week" was not a stale counter. It was a stale counter
carrying a result the product did not know existed, and counting only the
pairs replaced a number that was early with a number that was wrong -- on
all twelve rows of the public Disco standings, with two teams in the wrong
order.

The arithmetic is checkable and was checked: the median of week 1's twelve
Disco scores is 136.49, and head-to-head plus median reproduces Sleeper's
record for all twelve rosters. The Surfeit is the control that makes the
claim falsifiable rather than merely consistent -- it has the setting off,
and two of its rosters have median results that contradict their record.
Both leagues now match Sleeper's own standings roster for roster.

Three things follow from this and are recorded because the reasoning matters
more than the change.

**The rule is "one record function, correct for this league's format, used
everywhere."** Deriving from the games is the means; the league's own format
is the thing being derived to. The format is read from the
synced `/league` payload at runtime, which is what this repo already says to
do and what nobody had done for this setting. `derived_records` is now that
function and every season-to-date reader calls it: the standings, the team
pages, the snapshots, the change inbox, the takes evidence, the reality
check and both playoff simulations. `team_record` survives as the raw
accessor for the one thing it is actually for -- what Sleeper is displaying
right now -- and has no callers left in the analysis path.

**A simulation has to play the game the league plays.** Both playoff models
seeded from the real record and then added one win per remaining week. On
Disco that starts a team on a history of two results a week and projects a
future of one: a fourteen-week season simulated fifteen results where the
league plays twenty-eight, and the half it dropped is the half decided
purely on scoring. Neither model was live yet -- the outlook opens at three
played weeks -- so this was caught before it published anything.

**The suite was green and could not have caught any of it.** Every fixture
league had the setting off, so the derived record and Sleeper's counter
agreed by construction, and one test stated the false premise in its own
docstring. The fixtures now build median leagues, and the decisive new test
pins the derived record against Sleeper's own counter, which is the only
external oracle available: if the derivation is right the two agree exactly,
and if the setting is ever read wrongly again they stop agreeing.

Separately, and independent of the median: `derived_records` returned an
empty dict when no week had finished, and both callers read
`prior.get(rid) or team_record(r)`. The `or` fired for every roster on a
week-1 preview and fell through to the live counter, so the preview
announced the result of the game it was previewing -- on both leagues, and
into the authoring packet, where a wrong number arrives dressed as evidence.
It now returns every roster at 0-0 and there is nothing for `or` to catch.

## 2026-09-23 — A rivalry belongs to the league it was confirmed in

`matchup_interest` built its coalition-to-roster map with no league filter,
while the membership loop eight lines above it did check league. A roster id
is just a number without one. The only confirmed relationship in
`editorial/` is between two Surfeit rosters, 8 and 7; Disco pairs its own
rosters 7 and 8 in weeks 2 and 13, so the Disco week-2 Command Brief told
the author that Goff'n with the Boys and Boutte QBs were in a confirmed
rivalry and scored the game MAJOR on the strength of it. It reached the
brief and the authoring packet and did not reach published prose.

In a league of squadron mates an invented feud between two real people is
the worst thing this paper can print, and the guard that prevents it already
existed in the same function.

## 2026-09-23 — The archive keeps the line breaks he typed

Imported issues are not rendered as Markdown. The build splits a body on
blank lines and the template emits one paragraph per block, so every single
newline inside a block was dropped: 2,114 of them across the 55 issues, with
32 blocks over 2,000 characters. The worst, the 2021 Disco week 1 preview,
shipped as one 15,886-character paragraph with 72 breaks inside it.

Those breaks were not decoration. The 73 source lines in that block are
section headers and team names -- "The Draft in Review", "QB Nursing Home
(Juanton)", "Team Heroes: Davante Adams and DeAndre Hopkins" -- all run
together mid-sentence. The fix is the rule the stylesheet already applies to
a ranking note, on the corpus this repo calls its editorial memory.

## 2026-09-23 — Data sources: implement none, and write down why

Recon covered FantasyPros, nflverse, Sleeper's undocumented endpoints,
weather, odds, and news/injury feeds. One cleared the bar on the facts and
none cleared it on need, so nothing was added. The measurements are here so
the next session spends an hour rather than three days.

**nflverse is the one that works, and it has no consumer yet.** CC-BY-4.0
(attribution only), 401 stars, not archived. `roster_weekly_2026.csv` lives
under the `weekly_rosters` release tag -- not `rosters`, which is where the
recon looked and got a 404. It is 2.5 MB, fetched in 0.41s, carries weeks 1
through 3 already, and 1,915 of its rows carry a `sleeper_id`. Joined
against this product's own rosters: **232 of 232 rostered skill players
matched on `sleeper_id` alone**, every one of them carrying both `gsis_id`
and `pfr_id`. No name matching, no fuzzy resolver, stdlib `csv`, no new
dependency. The join problem everyone expects to be the hard part is not a
problem at all.

What stops it is that nothing in the product reads it today. The features
that would -- red-zone usage, a bench autopsy that says why the benched man
went off -- are not built, and importing a source for a consumer that does
not exist is the speculative generality this repo forbids. The one present
need it would serve is real but small: `refdata/nfl/schedule_2026.json`
currently arrives by hand-carry from another application's cache on this one
machine, which is a provenance weakness in a git-tracked source-data file.
What that earns on its own is a note: the importer, whenever it is built,
should absorb the schedule.

**FantasyPros needs a spending decision, so it is Jonathan's.** The official
v2 API is real and self-serve, key-gated (a probe returned 403), and serves
both of this product's formats directly -- half-PPR and superflex, weekly and
rest-of-season. The free tier is explicitly non-production and a published
weekly newsletter is production, so the honest tier is the $8.99/mo annual
HOF subscription. Two licence clauses bind a publisher: no product that
competes with FantasyPros, and FantasyPros must be credited when publishing
work based on the data. There is also a free official MCP server, which
returns sentences rather than snapshots and therefore cannot satisfy this
product's provenance rule on its own.

The finding that matters more than the API: the public site is already
publishing FantasyPros-credited weekly numbers that exist in no file under
`refdata/`,
where the only two snapshots are preseason draft boards now well past this
repo's own 21-day stale threshold. Those claims are unreproducible today,
which is a provenance problem the product has whether or not a key is ever
bought.

**Declined outright.** Weather clears a strict relevance bar about a quarter
of one game per week, and nine seasons of archive use weather only as
metaphor -- a module nobody would read is a decision, not a deferred
feature. Odds have now been declined three times; the licence permits the
use and the audience is the barrier, so the question is closed rather than
left open a fourth time. Sleeper's undocumented stats endpoint is a real
alternative to nflverse for snap share and loses on licence clarity and join
quality.

## 2026-09-23 — The published issue is the authority, not the Desk's workflow state

Eleven cards on the two front pages offered readers a machine-written Scout
View. All eleven previews were already published -- 8,356 characters of
Common Tactical Picture on Disco and 6,281 on The Surfeit, public inside the
issue page, linked from the same navigation. The board was not looking
there.

It was asking `matchup_state.status`, which is Desk workflow state and wrong
for the job twice over. Publishing never advances it: Disco's week-2 rows
still read `packet_ready`, stamped nine seconds before that issue
published. And it is keyed on a display slug built before public names
resolve, so naming a team strands the row -- The Surfeit's week 1 holds seven
rows for five games, two of them orphaned when rosters 6 and 10 got names.

**The rule is now: before publication the board shows Scout View; after
publication it shows what he wrote.** The published snapshot is immutable,
it is the record of what was approved, and it is the only artifact in the
system that means "this went out".

**A matchup is the two roster ids that played it.** `matchup_identity.matchup_key`
is `week:lo:hi`. The packet slug and the public anchor are display strings
that were doing a key's job, and both of them move. Publication freezes
which game each heading is about, resolved at the one moment the names in
the heading and the names in the league are certainly the same. The two
issues already published predate that and are immutable, so they fall back
to matching headings against today's names -- which resolves 22 of 22 games
across all four published issues, including a curly apostrophe, an emoji,
and the week he appended records to every name and switched from "vs" to
"vs.". A heading that cannot be placed becomes a build warning and that card
falls back to Scout View. It is never attached to a game on a guess:
attaching his writing about one game to another is worse than showing
nothing.

**The card carries his own opening sentence, selected and never rewritten.**
Whole sentences taken verbatim, no summarising at build time and nothing
generated; the test that matters asserts the card text is a literal
substring of what he published. The clamp is a display bound, so a reader
who opens the game gets the same words continuing.

## 2026-09-23 — One story ranking, and a sense of what week it is

Two hidden models of what matters, and the quieter one was steering the
paper.

The Change Inbox scored with `significance`. The Command Brief carried five
hand-rolled integer formulas over signals the Inbox had never heard of.
Measured on the live data the two disagreed materially: the Brief's top
story sat at Inbox rank 3 on Disco and rank 12 on The Surfeit. That is the
ranking that wins, because `top_story_lines` writes it into the Lowdown's
PREP.md, which is what a Claude Code authoring session reads as "the week's
stories".

The Brief's two exclusive families moved to `story_signals` and joined the
one stream; its five formulas are deleted. What the Brief keeps is
editorial -- the per-kind cap, the grouping, his own selections, and the
supporting material. After the change the shared items carry identical
scores on both surfaces, and what still differs is the cap, which is
curation rather than a second opinion.

**Neither surface knew what week it was.** The Surfeit's week-2 queue led
with a week-1 upset at the ceiling of 100: a game played a fortnight
earlier, written about, and shipped.

So items carry the week they are about, and **a week closes when the issue
about it publishes, not when the games end** -- an unpublished week is still
live editorial material however old the games are. This is deliberately not
an age decay. A prior-week event with something live attached keeps its
whole score and has to say what: a waiver claim whose player is in this
week's starting lineup is computed from the synced lineup, so it is a fact
rather than an inference. The penalty is a share of what the item was worth
rather than a flat number, because a flat penalty large enough to move a
100-point upset erases a middling item completely. That upset went from 100
to 40 and from rank 1 to rank 5 -- demoted, still there if he wants the
callback.

`fresh` also stopped being awarded to a fortnight-old result. It means "new
since the last reviewed sync", which is a fact about his attention rather
than about the event.

## 2026-09-23 — The Story Board is deleted

It wrote the same three values to the same `story_decisions` table through
the same transaction as the Change Inbox, offered the same nine routes, and
showed a strict subset of the same items. Measured on the live data its only
exclusive rows were the four the Inbox deliberately drops because the
snapshot diff covers them better, carrying before/after and a real
magnitude.

Its tests moved to the surviving surface rather than being deleted with it,
which is the check that the function really did have another home. Three
pinned route counts in the hosted-safety audit moved by exactly one.

The Change Inbox is now grouped -- needs attention, this week, context,
handled -- because fifty-four rows of equal weight is a wall rather than a
queue. Nothing is hidden: the last two groups are collapsed, never dropped,
since an item he cannot see is one he cannot choose.

## 2026-09-23 — Publication remembers what it was written from

The matchup table is deleted and re-inserted on every sync, rosters and
players keep one row each, and the Disco week-2 board was overwritten four
and a half hours after that issue shipped. Every week that published without
a record of its inputs lost them permanently.

Publication now freezes timestamps, source verdicts, content hashes and the
sync snapshot's hash -- under 4KB against a 21,000-character issue. Never the
datasets: the question a later reader asks is "what information was
available when this was written", and that is answered by naming the inputs
and their state. The two caveats that are always true are stated rather than
left implied -- there is no projection source, and records include the median
game where the league plays one.

Publication also pins the inbox baseline. `mark_sync_reviewed` had existed
since the inbox shipped, wired to a button nobody pressed: `reviewed_at` was
NULL on every row, so the week-2 queue was diffing against week 1. Shipping
the issue IS the statement that the week was handled. It happens after the
snapshot is safely on disk -- telling the inbox a week was handled when
nothing shipped is worse than not pinning at all.

## 2026-09-23 — One source table

Every freshness threshold already existed, in three modules -- 96 hours in
`research_sources`, 20 in `mission_control`, 21 days in `command_brief` --
and nothing showed them together. Which is how this repo was found running a
Sleeper sync 5.8 days old, a players dictionary 6.2 days old against a
24-hour window, and a reference board 25.3 days past its own, with a week
being written off all three.

`source_health` is a reader rather than a new model: the same verdicts, one
row per source, what it covers, how old it is, and the one thing to do about
it. It opens on the Desk home when something needs doing and stays shut when
nothing does, with the Sync button next to the problem. A source that went
stale and one that was never imported are different jobs, and an optional
source nobody has used is not an action item.

## 2026-09-23 — A team page that says what happened

Twenty-two team pages and one of them named a game result: the page answered
"how am I doing" three times and "what happened" never. It now leads with
the result, the opponent, the margin, where the score sat against the week's
median -- which on Disco is half the result rather than colour -- and the one
line Sleeper does not show, what the bench would have done.

The per-team draft pick table is gone: 35.2% of all team-page content,
reproducing a sortable table that already exists per team on the draft page,
and the page's only horizontal scroll at 375px. What stays is the reach, the
steal, what is still on the roster and who was called out on draft night.
Team pages went from 262,991 bytes to 184,251.

## 2026-09-23 — Publication closes a week; nothing else does

`horizon_of` asked "is this week older than the current one" before it asked
"has the issue about it shipped", so in practice a week closed when Sleeper
rolled the NFL week over and a sync recorded a new `current_week`. That is an
age decay, which is precisely what the module's own docstring says the
temporal model is not, and it failed in exactly the case the product lives
in: both leagues had published their week-2 issue while `current_week` was
still 2, so both triage boards still led with week-2 results under an open
heading.

Publication is now asked first, before any comparison with the current week.
Three consequences worth writing down. A lagging or missing `current_week` no
longer switches the model off — `build_inbox` falls back to 1 when no sync
has run, and under the old order that made every week of the season current
however many issues were on disk, silently, with a symptom that looked like
the model working. A `live_consequence` still beats publication, because the
waiver claim whose player is starting today is this week's story even though
last week's issue mentioned the claim. And a week with no issue is still
current regardless of age, which is the rule that makes this a temporal model
rather than a clock.

## 2026-09-23 — An item carries a week when something HAPPENED in that week

`weekly_signals._cand` had no `week` parameter, so every candidate it built
reached the ranker week-less. `horizon_of` reads a missing week as "the state
of the league right now", documented as covering standings, odds and roster
construction — a premise that was false for the largest producer on the
board. Twenty-two of forty-seven live items were about a week whose issue had
already published, and one of their ids read `txn:Week 1:`.

The rule, now stated once: an item carries a week when it is about an event
in that week — a game, a trade, a waiver claim, a bye — and carries no week
when it describes the league as it stands. That put roster construction on
the other side of the line from where it was: a roster built lopsided is not
an event of week 2 and is still built lopsided the morning after the week-2
issue ships, so stamping the observation week on it had the paper's own
publication retire a hole that is still there. Recurrence is handled where it
belongs, by the repetition penalty on the lane.

## 2026-09-23 — A candidate is dropped only when its replacement exists

The Change Inbox dropped result candidates (`story:blowout:`,
`story:high-score:`, and four more) on the grounds that the snapshot diff
covered them better, which is true when the diff produces the covering item.
It frequently does not. A Disco week where every margin sat between the
narrow floor of 5 and the blowout floor of 35 produced no diff result at all,
and the scoring-extremes branch short-circuits whenever either side of the
comparison is None — which is every first-of-season baseline, taken before a
game was played. The Commissioner opened his only triage surface and the
week's games were not on it.

The drop now takes the set of ids the diff actually emitted and checks for the
covering one, per week. This was survivable while the Story Board still
rendered the undropped list; deleting that page in `bc108c1` made an
assumption load-bearing, which is the general shape of the lesson: removing a
surface promotes every silent assumption behind it.

## 2026-09-23 — A failed read is never an editorial verdict

`_stories_from_stream` swallowed any exception from `build_inbox` and returned
an empty list. Consolidating onto one stream had made that a single point of
failure, and downstream both the Command Brief and the Lowdown's PREP.md
render an empty list as "nothing above the noise floor this week" — which
instructs a Claude Code authoring session to write that the week was quiet.
A crash and a quiet week were indistinguishable, and the crash actively
produced false copy.

The exception is caught where there is somewhere to put it. Both documents
now say the stream failed to build and name the exception, and the scorecard
reads BROKEN. This is the repo's provenance rule applied to failure: generated
prose is backed by computed evidence, and "no evidence" and "no story" are
different facts.

## 2026-09-23 — The covered-week demotion is taken off the visible score

`COVERED_SHARE` was applied to the sum of positive components before the clamp
to 0..100, while the docstring promised "a covered week is worth a fraction of
what it was" and the commit message said it demotes everything by the same
proportion. Neither was true: an item whose raw total ran past 100 kept the
overshoot, so two items both displaying 100 landed 22 points apart once
covered, and the one that landed higher was the one with the bigger hidden
total. The demotion is now taken against the raw total so the component lands
the score exactly on 40% of what it would have shown.

The side effect is the one that matters editorially: a covered item's ceiling
drops from 62 to 40, out of the "Strong" band — which is the band the Command
Brief's top-stories cut does not filter on, and therefore the band that let a
fortnight-old game be written into PREP.md as one of the week's stories.

## 2026-09-24 — A game is the two rosters that played it

`matchup_state` was keyed on `matchup_slug`, a display string built from the
Sleeper team name, so a manager renaming his team on Sleeper moved the key
out from under the row. The Surfeit's week 1 held seven rows for five games;
the published `roster-2-vs-roster-5` preview, fifty revisions deep, had no
row at all under today's names. The table is keyed on
`(league, season, week, roster_lo, roster_hi)` now, with `roster_lo <
roster_hi` enforced, and the row OWNS its slug: the name the research
directory and the `matchup:<slug>` prose key were minted under, never
recomputed. `scripts/rekey_matchup_state.py` carried the 19 live rows across
as 17, merging two duplicates (the slug with a draft on disk wins the name)
and re-homing a chosen angle under the slug the row owns. The legacy table
is kept.

`status` is gone. Publication never advanced it, the public board stopped
reading it, two of its eight values were never written. What the Desk needs
is derived: `matchup_stage` from the draft, and `covered_sha`, which records
what a preview said when Common Tactical Picture was approved over it. A
preview is "approved" when that matches its text now, and nothing else. The
per-preview approve endpoint answers 400 and says so. The
`<!-- usage: -->` parse that fed the repetition log moved from the deleted
"mark done" button to CTP approval, in the same transaction, because that is
the approval that actually happens (2026-09-07 kept the log to one writer;
this keeps that).

## 2026-09-24 — A publish is a complete publication or it is not one

The snapshot was written with `write_text` and the database half in two
statements, one of which swallowed its own failure. A truncated file took
the site build down for both leagues; a failed baseline pin let the publish
report success while the inbox diffed against the week before. Now: temp
file beside the target, fsync, re-parse and compare, rename into place,
never onto an existing snapshot; then one transaction for the issue row and
the inbox baseline.

**File first, then the row.** The file is the publication (git-tracked,
what the site renders, what the inbox trusts); the row is derived from it.
A crash between the two leaves the artefact and loses only cache, and
publishing again adopts the file byte for byte and writes both halves. The
other order creates a row claiming publication over nothing, which four
screens believed. Those four now ask `publish.is_published`, which reads
the directory. A correction is written the same way and finished the same
way; the job runner's "unchanged" branch reconciles a row that fell behind.
`tests/test_publish_atomic.py` injects a fault at each boundary.

Not done: a directory fsync on Windows. A power loss can keep the temp
file and lose the rename; that is the "nothing" outcome and the next
attempt proceeds.

## 2026-09-24 — A heading is read with the names in force when it shipped

Four issues shipped before snapshots carried structural identity, and the
board matched their Common Tactical Picture headings against today's names
on every build. A rename after publication could put his preview of one
game on another's card. Publication now freezes every roster's public
identity into the snapshot (`teams`: id, public name, source, `confirmed_at`,
slug), from the public names only; a revision freezes its own, because its
headings are regenerated. A legacy issue is matched only against names that
could have been in it: a commissioner override confirmed at or before the
freeze. A Sleeper name is never evidence about the past, because the users
table carries no date. Ambiguity is reported, never guessed, and the build
warns when it had to match by name at all. Receipts, mentions and the
published ranking read a historical issue with that issue's own names.

Awards followed the same rule: the winner box is free text, and the team
page matched it against today's slug or name. The roster the text names is
fixed at decision time (`winner_roster_id`); a player or a shared name fixes
nothing and the text stands. Rows decided before still match by text, as a
stated fallback rather than an accident.

## 2026-09-24 — One importance model; the front page curates

`front_page.py` ran seven scorers of its own beside the Change Inbox's
ranking: an integer weight per builder, a regex receipt fallback, and a
roster-construction search that duplicated `story_signals` with a different
threshold. Measured on the live data (2026-09-18 sync, both leagues in the
opening weeks): Disco's old lead was a draft reach at weight 76; The
Surfeit's old lead was a "receipt" found by regex in the archive, with
**zero** public takes in the ledger, which 2026-09-11 decided is not a
receipt at all. Under the one ranking Disco leads with the same reach
(`signal:draft:reach:63`, Strong 60) and The Surfeit with its own biggest
reach (Strong 60); the regex receipt is gone; the Wild SeeKats construction
item that both pages showed sits at exactly Worth a line (40) and lost the
tiebreak to a week-1 upset.

The front page CURATES now (`public_stream` whitelists families and fields;
`front_page.curate` orders and selects). Two floors, in the ranking's own
units: a lead is at least Worth a line (40), a secondary at least 20. A
covered week never leads. The author's own roster never leads and never
takes a promotional slot (Team to Watch, Running Hot), which is the same
rule as FEATURE prominence. One item per family; three at most; none
below two. Draft material shows in preseason and the opening weeks only,
the cutline in the race only. None of this re-scores anything.

The three families the page used to score for itself are producers now
(`story_signals.form_items`, `cutline_item`, `draft_items`), so the inbox
ranks them too. Roster construction has one definition,
`story_signals.lopsided_rooms`: the best rated room beside the worst,
which changes which rooms an item names when a roster has two of either.

**Featured.** The one explicit front-page intent: a box on the inbox's
Add to Issue, stored as `story_decisions.featured`, cleared by any other
decision, refused for a matchup story (the game is on the board). It
chooses among items the ranking already allows to lead. It cannot lift a
stale or minor item, and nothing about the text, its length, its edits or
its file times is read as intent.

## 2026-09-24 — One view of the week's games

Roles, stated once: the published issue's Common Tactical Picture is the
editorial record; `/matchups/` is the working board for the current week;
the front page's board and a team page's "next" row are the same cards,
compressed or seen from one side. All of them read
`matchup_view.build_matchup_views`, joined on `week:lo:hi`. The team page
used to find a reader's opponent by splitting "A vs B" and matching the
other half against every public name, so two teams with one name sent the
reader to the wrong page. The issue for the week on the board carries the
board, marked live, so the two roles are visible on the one page a reader
opens. The week's snapshot is read once, from the list the build already
holds. No new persisted model.

## 2026-09-24 — One request, one computation

Measured before: the Issue Room ran 17,939 SQL statements per request on
The Surfeit and 42,208 on Disco, computed the same week 18 and 24 times,
loaded the reference board 73 and 88 times and read 8,179 and 14,406 player
rows, because every helper opens its own `Storage()` and computes what it
needs. `request_memo` is a context-variable scope the Desk opens for GET
requests only; inside it `compute_week`, `analyze_transactions`,
`positional_profile`, `analyze_league_draft`, `load_adp_source` and
`Storage.get_player` compute once per distinct argument. After: 2,879 and
5,492 statements, 0.64 s and 0.74 s against 1.67 s and 5.33 s. Writes get no
scope, because a POST that changes intent and reads it back must see its
own write. Outside a scope nothing is cached: scripts, the site build and
the tests compute fresh. Not done: the eleven `Storage()` connections a
Room request still opens, and the assembled issue being built twice
(`_editor_context`, `_add_publication_state`); both are ordinary
refactors, neither is the cost.

## 2026-09-24 — One definition per fact

Each of these had two to four copies, drifting in type and once in
content: the week-key parser (four, one stricter than the rest; the strict
one is `config.week_of` now), Sleeper's injury vocabulary (four;
`sleeper.OUT_STATUSES`), special-teams positions (three;
`draft_value.SPECIAL_TEAMS`), the ROUGH DRAFT and blocked markers and the
HTML-comment rule (three; `prose`), the prominence ladder (two;
`matchup_interest.PROMINENCE_LEVELS`), the team-page slug (two;
`team_names.public_slugs`), the "shown on a public page" log (two
implementations, two keys; one in `history`, the receipts keep their own
key). `tests/test_one_definition.py` walks the package for a second
definition. Not a constants module: each fact lives with the code that
owns it.

Surfaced, not merged, because they are two decisions and not one drifted
one: a blowout is 35 points in the inbox (`change_inbox.FLOORS`) and 40 in
matchup research; a review is stale after 12 hours and a sync after 20;
`matchup_identity._fold` folds accents for name matching while the privacy
audit does not. Each is a judgment to make on purpose.

## 2026-09-24 — A publication pins the sync it froze, and only a first one pins

The inbox baseline used to be pinned by a button nobody pressed, then by
every publish, then by time. Now the snapshot's own `inputs.sync_snapshot`
(hash and stamp, frozen at publication since the provenance work) names
the sync the issue was written from, `storage.sync_snapshot_id` turns the
pair into a row, and the pin marks the newest sync of that week up to that
row. By identity rather than by stamp because two syncs can share a
second, and the test that pinned one taken in the same second as the
publish was the second-resolution bug in miniature. Three bounds: by week
(`through_week`, a late week-2 issue does not review weeks 3 and 4), by
identity (a sync after the issue shipped is news he has not read), by
kind (a correction pins nothing, the Draft Issue pins nothing). Adopting
or reconciling a publication later repeats the original's pin and no
other; an original that does not say what it saw pins nothing, because
guessing which sync he had read is worse than leaving the inbox alone.

The same round settled what "the same text" means for an identical
republish: the prose of each section, with the CTP reduced to its
preamble and per-game bodies (`matchup_identity.ctp_prose`), because the
assembler regenerates heading formats the moment the file exists. The
temp file is unique per writer, placement refuses an existing target on
every platform, the four Desk readers of the issue row ask
`publish.is_published` instead, and two dist builds cannot interleave.

## 2026-09-24 — A result is covered by the issue after its week

"Publication closes a week" (2026-09-23) was right for previews and wrong
for results: the week-N issue previews week N's games and recaps week
N-1's, so shipping the week-2 issue was retiring week 2's results before
the issue that would recap them existed. A result item now says what
covers it (`covered_week`, its week plus one) and `significance.horizon_of`
reads that; an item that says nothing keeps the old rule. The public link
for a result goes to the recap issue for the same reason.

Two guards on what a result is. `capture_state` stores results only for
weeks `matchup_analysis.week_states` calls complete, and `diff_snapshots`
refuses a pair with a side at 0.00 whatever the stored snapshot says: a
snapshot stored before the first guard existed was the baseline on the
live machine, and The Surfeit's front page ran "Blowout: L'entente
Discordiale by 59.82" over a game the other roster had not played. And an
upset needs seeds that mean something: at 0-0 the standings are roster-id
order, so "was 8th going in" was a fact about Sleeper's numbering.

Ties on the rounded score break on the raw magnitude before category and
id, so two items an integer apart are ordered by the fact and not the
alphabet.

## 2026-09-24 — The legacy allowance is explicit, warned, and one flag

Three readers of historical prose (the published ranking, team-page
mentions, receipts) fell back to today's names silently whenever the
admissible set was empty. Measured on the live data, the strict rule
would have dropped both Draft Power Rankings from the site: two rosters
per league had their names "confirmed" after the Draft Issue's last
correction, and the cause was not a rename but the upsert overwriting
`confirmed_at` on every save of the same name. Two decisions follow.

The date is when the current name came into force: a re-save of the same
name keeps it (SQLite and Postgres). And for an issue that froze no
`teams`, a roster with no admissible name is read with today's name on
the same `LEGACY_NAME_MATCHING` allowance the previews use, through one
function (`matchup_identity.reading_names`), never for a name that
collides with an admissible one, and the build names the rosters it did
that for and says how to retire it: republish the issue as a correction,
which freezes identity. Previews stay strict (a heading that cannot be
placed falls back to Scout View); a ranking row or a mention attaches to
a team page, which is the lesser harm and the visible one. When the four
legacy issues have been republished the flag can go, and the readers are
strict.

Awards: a pre-roster row whose winner is slug-shaped text that matches no
team's current name or slug is named in a build warning rather than
dropped in silence; a player or free text is a legitimate winner and
names no team on purpose. A winner box resolves exact forms only, never
"starts with a team's name". A per-team heading that overlaps two names
equally names neither. A take is found by the roster it was fixed to
before its slug is tried.

## 2026-09-24 — The public page states only what the ranking holds

The Desk offers the front-page feature box only on an item that may lead
(the same floor and horizon `front_page.curate` applies), so the box never
promises what curation then refuses; Reopen clears the decision row
instead of posting an empty decision the store refused and the form
parser rejected first. The public detail is one finished sentence from
the item's own line; a receipt's detail is his ruling as the takes ledger
states it for readers, never the engine's direction, which is for him;
the "saved in week N" note lives on the Desk row and no longer rides into
`what_changed`. No tags beside a label that already says the same thing,
no em-dashes in machine copy, and his own draft picks are neither the
boldest call nor the best value on his own front page. The machine lines
for construction, availability, form and draft value now state the fact
(rooms N places apart, who is counted while out, the average over the
window, the distance from the consensus board) and nothing in his voice.

## 2026-09-24 — The site build is one request

The build paid what the Desk had stopped paying: the inbox behind the
front page recomputed the week and the profiles the pages had already
computed. One `request_memo` scope now wraps the build (measured: 25,465
SQL statements to 3,927 on live data, every page byte-identical, and the
suite pins both). `Storage.get_matchups` (259 reads per Room page from
the week loops) and `team_analytics.playoff_outlook` (deterministic,
130-200 ms a call from week 3) are memoised on the same key. The memo's
contract, that a cached object is never written to, is now a test rather
than a sentence: the draft review renamed teams on the memoised analysis
in place, and copies now.

## 2026-09-24 — A historical issue is read with the names that were true when it shipped, recorded once

The eleven issues published before snapshots froze `teams` and `matchups`
now carry that identity in `published/legacy_identity.json`: one entry
per file, bound to the file's SHA-256, holding each roster's name at
publication and the matchup pairs, with the evidence for every roster (a
public override confirmed at or before the freeze, the packet's Sleeper
name on one roster only, the draft capsule's picks, the revision chain,
the week's schedule). The build applies it in memory
(`legacy_identity.apply`) and never writes the file; a hash mismatch
leaves the entry unapplied and warns; a snapshot's own identity always
wins. The allowance that read today's names for a roster with no
admissible name is gone with its flag (`LEGACY_NAME_MATCHING`), its
readers (`admissible_names`, `reading_names`) and its route: every reader
takes the snapshot's teams only (`matchup_identity.snapshot_names`), and
a file that carries none warns with the command that backfills it
(`scripts/backfill_legacy_identity.py --write`). The public HTML of every
historical page is byte-identical before and after; the five live pages
that changed are the ones where a draft capsule now names the roster that
drafted the player. Why: a correction exists to change what a reader
sees, and identity metadata changed nothing a reader sees, so a
correction would have lied about why the file changed. Never guess: a
roster without evidence dated at or before publication is left off the
manifest, and the page says so.

## 2026-09-24 — Metadata is repaired only where three records agree

Disco's Most Interesting Strategy (2026 Draft Issue) named `stafford-son`,
a slug from a name since changed. The packet directory built 2026-08-30
17:56 shows roster 4 under that name, the schedule pairs roster 4 with
roster 8 that week, and the public override for roster 4 was confirmed at
16:50:51, two minutes before the award was decided at 16:53:03.
`award_decisions.winner_roster_id` is 4 now; the published issue is
untouched; the cabinet appears on that team's page. Why: three
independent records agree. Had they disagreed, the award would have
stayed as written and kept warning.

## 2026-09-24 — The re-key record is an export, not a table

`matchup_state_legacy` (19 rows) was proved fully represented by the
pair-keyed `matchup_state` (every slug row maps to a pair row carrying
the same angle, prominence and notes), exported to
`data/matchup_state_legacy-export-2026-09-24.json`, and its reader, its
compatibility code and its tests were removed; `Storage._migrate` now
refuses a slug-keyed `matchup_state` outright, naming commit `1be934b`.
The table itself is still in the live database: the drop was refused by
this session's command classifier, and it is one manual statement for
Jonathan (`DROP TABLE matchup_state_legacy;`). Why: a table nothing reads
is a liability with a schema; the export keeps the history without it.

## 2026-09-24 — Measured before optimised: one Storage per request is not worth its shape

Profiled on a copy of the live database before anything changed: a Disco
Issue Room GET opened seven `Storage` instances and ten connections at
3.35 ms each, three to five percent of a 750 ms page; the Change Inbox
took 109 ms and the Desk home 148 ms. Not material, so there is no
request-scoped Storage and no global singleton. What was material: the
Room assembled the issue three times with identical inputs (the blockers
list, the publish-state check, the QA report) and ran 90 archive
full-text searches of which 18 were distinct. Both are memoised on the
request scope now, `assemble_issue` keyed on every input it takes and
`search_archive` / `get_archive_issue` keyed on their text, and tests pin
one assembly per Room GET and no repeated search on one page. Why: the
brief's own rule, optimise only what is measured material.

## 2026-09-24 — One parser, one label, and two thresholds that are two decisions

`config.week_of` is the only parser of a `week-NN` key and
`config.issue_label` the only label, spelled exactly as every frozen
snapshot spells it so no page changed; `tests/test_week_keys.py` pins
what is and is not a key. The blowout margins stay two:
`matchup_research.BLOWOUT_LABEL_MARGIN` (40) labels a past meeting,
`change_inbox.FLOORS["margin_blowout"]` (35) is the story floor, and the
awards' Mercy Rule floor (20) is a third. The staleness windows stay two:
`review.PUBLISH_DATA_STALE_HOURS` (12) asks whether the data an issue is
about to publish against deserves another look,
`source_health.SYNC_STALE_HOURS` (20) whether the dataset is due a sync.
Why: merging either pair would change a decision by accident; naming
them makes each one a decision on purpose. There is no universal
`STALE_HOURS`.

## 2026-09-24 — Compatibility paths go with their proof

Removed, each with the proof that its input no longer exists: the
pre-lifecycle take vocabulary (`validated`, `contradicted`, `retired`;
every live take is `open` and no row carries an old word), the
`resolve_take` storage entry point (tests only; the Desk route of that
name is unrelated and stays), the streak shim for callers passing
booleans (none), the slug-keyed `matchup_state` reader, the re-key
script (replaced by `scripts/claim_matchup_drafts.py`, which only claims
drafts on disk), and a flag named `legacy_heading` that is
`published_heading`. Kept, each because its input still exists:
`approval_legacy` (19 of 26 approved rows carry no signature),
`prose_store.for_section`, `archive.legacy_redirects`, the auth, mailer
and port fallbacks, and `import_editorial_state`'s semantics. Why: a
compatibility path is a promise to old data, and the promise ends when
the data does, and not before.

## 2026-09-24 — The injury vocabulary without the HTTP stack

`sleeper` still owns `OUT_STATUSES`. It imports `requests` where it
builds a session rather than at module import, so the five analytics
modules that read the vocabulary and never make a request stay light. A
test runs a subprocess and asserts `requests` is absent from
`sys.modules` after importing them. Why: the owner stays the owner; the
cost was the import, never the ownership.

## 2026-09-26 — The head-to-head model exists, privately, and the header stays empty

`leaguepage/h2h_model.py` is a documented win-probability model
(`h2h-normal-shrink-0.1`): each team's score is normal, its mean is a
shrinkage blend of the de-weeked observed mean and a preseason
lineup-value prior adjusted for who is out, and the weight on observed
scoring is the random-effects posterior weight n·τ²/(n·τ²+σ²). β is fitted
per league on skill-position starter-weeks; σ² and τ² are pooled across
both leagues by degrees of freedom (Disco 283 and Surfeit 530 alone, 394
pooled on 20 df), and `refdata/h2h/constants_2026.json` records the fit,
the intervals and those three choices. It passes every calibration
property the brief set (identical teams 50:50, swap exactly
complementary, variance pulls toward even, an Out starter costs on both
layers, observed weeks earn weight) and still does not clear for print:
the one backtest available scored a Brier of 0.261 against a coin flip's
0.250, τ² on 20 degrees of freedom has a 95% interval of roughly 63 to
730 (the spread's chi-square interval less the noise term, with σ²
treated as known, so if anything too narrow), and the flagship week-3
game moves from 73:27 to 88:12 across it (one Surfeit game from 63:37 to
91:9).
So the stage is `private-uncalibrated`. Nothing public imports it, the
authoring packets do not carry it (a number in the packet would leak into
previews the CTP contract keeps free of splits), and `ctp_header` still
receives no odds. Its only surface is `scripts/h2h_forecast.py`, which
writes each week's pre-kickoff forecasts once to a gitignored ledger and
scores them when the week completes. Why: DECISIONS 2026-09-17 forbade
invented odds, not a model; the honest next step is to let an
out-of-sample record accumulate. The header opens when that ledger beats
a coin flip on at least 84 games with an 80+ band that wins at 70% or
better, ideally after a Disco prior-season refit; The Surfeit has no
prior season and stays closed until Jonathan accepts Disco's record as a
proxy. On Disco the number is head-to-head only; the median game is not
in it. Two rules came out of the final review. A lineup mostly off the
reference board (under half its starters rated) drops the prior on BOTH
sides, so the league level still cancels, and the game runs on scoring
alone only when each side has three observed weeks; otherwise it
abstains. And a forecast for week N waits for week N−1 to be final and
for constants fitted through it: week 4's eleven forecasts had been
recorded while week 3 was still being played, and were removed from the
ledger.

## 2026-09-26 — The home card is about this week, and it says where the paper named you

The Your Week card lost its storyline slot (one template sentence, "<POS>
is still the problem, and it has not been solved from the wire yet", on
18 of 22 cards in both leagues), the playoff placeholder (22 of 22 until
week 3), and the Strength and Concern rows (August's reference ranks).
It carries Last week (result, the median half on Disco, outscored N of
M), This week (opponent and, once published, his own opening sentence),
Named in (the sections of the newest issue that name the team, three
links and a count), and one of Changed or Watch. The same index puts a
hidden "is named in" line under an issue's contents, revealed for the
reader's chosen team, and every preview heading now carries
`id="game-lo-hi"` from the frozen roster pair, added at render time so
no published file changes. The index links only what the page carries: a
heading the renderer changed past matching (emphasis, a dash) sends the
reader to the section instead of a dead anchor. His own game comes
first, labelled as the game preview, then the sections naming the fewest
teams; a section naming every team says nothing about any one and is
left out. Why: readers arrive from the group chat on
the issue page and want the sentence about them; it sat at screen 3.6 of
19.9 with no way to jump. "Named in" indexes and never quotes, and a
bare team name that is also a rostered player's first name does not
count inside that player's name, in any word position ("Kats" in a
player's surname is the player).

## 2026-09-26 — Since-last-visit is not built

The design exists (a per-league manifest of public stream ids and
thresholded team state, diffed in localStorage) and was cut after the
red team. The site redeployed three times per league in 27 days, all at
publication, so on the two days anyone visits it would say what the hero
already says or nothing; its fetch would also break the no-network
promise `test_myteam` pins. Why: a return-visit feature without a
refresh cadence is a manifest maintained forever to say "nothing
changed". It comes back with a data-only redeploy job, which is an
outward-facing action and Jonathan's to schedule.

## 2026-09-26 — The wire ledger names prices, never losing bidders

Force Flow gains "The Wire Ledger": spent of budget per team, the
league's median winning bid above zero, contested claims from the
winner's side ("claimed Drew Lock at $25, $6 clear of the next bid"),
round trips (a drop the same roster reversed), and untouched rosters
with their record. Claims are paired by player and settlement moment,
never by week, because Sleeper's leg rolls over on different days in the
two leagues; a winning bid a rival matched is "Won on priority", and
the line says how many matched and how many bid less; rivals are counted
by roster, never the winner's own; a winner below a losing bid is a
record this reading does not understand and is left out; a claim bounced
for a full roster never competed. Why: Sleeper shows a manager his own
claims and nobody else's losing bids, so naming the runner-up is a
disclosure and a social decision, which is Jonathan's and not a build
step's. The fixed vocabulary is the one the voice review approved.

## 2026-09-26 — "How it aged" says something or says nothing

The line reads COMPLETE weeks only, counts the claim week (thirteen of
The Surfeit's thirty-eight adds started the week they arrived and were
invisible), names a later drop and its replacement, and drops the
filler: "has not started since" and "the room is still #N" ran eleven
times down Disco's page as the only thing those moves had to report. A
room comparison holds only inside one methodology stage. Why: a
pre-fetched future week carries a September starters list and zero
points, which one refactor away would have printed "started 13 of 13
weeks since"; and eleven identical sentences train a reader to skip the
line on the week it finally says something. The dropped side excludes
the dropping team's own drop-week game and counts started points only:
Sleeper files a waiver run in the week just played, and the live page
had credited one player's last game for the team that cut him to the
team that claimed him (21.8 printed against 9.02 true). A drop filed
earlier in the same waiver run than the add is the old stint, not
"dropped again".

## 2026-09-26 — Three regressions in what had shipped

The public power page showed the Draft Issue's ranking after week 2's
had been published, because it looked up the current week's label and a
"preseason" label nothing writes; it now walks back to the newest
published board and measures movement against the previous published
one (never against the Draft Issue, which is in draft-value units).
Story memory never searched the archive for a team's callsign and
scoped the search by league after four slots had filled, so six of
twelve Disco rosters got no callback; the callsign is a term now (short
ones confirmed as a whole word in their own case, so "dip" is not DIP),
and `search_archive` takes `league_slugs` into the query and the memo
key. In a matchup only an archive issue naming both sides earns the
"strong" callback and the interest lift, and a matchup's History quote
must name both teams: callsign search had made every roster findable,
and one-sided lines were outranking the pairings the archive actually
has. `scripts/sync.py` recorded half of what the Desk's sync job does;
both call `sync_jobs.record_league_context`. A team's Key Moves were its
three OLDEST significant moves (the list is newest first and the code
took the tail), so a team page read its August claims all season; they
are the newest three now, and the card's Changed row takes only a move
from the latest finished week that still holds. Why: each was a feature
that existed and was silently not working.

## 2026-09-26 — What changed since he wrote it is a QA finding, not a panel

Publication QA gains `moved_since_saved`: a player named in a section
who was added, dropped or traded after the section was last saved is a
warning that names the move and the dates and rewrites nothing. The
Room's chip ("data changed after this was written", no longer "research
moved on") reads that finding. It used to compare a stored brief digest
and store the new one on the same GET, so it showed for one page load
and cleared itself; a save may not write the digest either, because the
mutation audit pins what a save writes. Previews are checked one by
one against their own `matchup:<slug>` save, and the finding carries
that key so the chip lands on the preview; the first version read the
assembled section against a "ctp" save time that almost never exists
and checked no preview at all. Prose written straight to the store and
never saved through the Desk has no save time and is not checked.
Nothing prefills a rewrite request or a correction note from it. Why: the window between writing
and publishing is hours in one sitting, and the surface he reads is QA.

## 2026-09-26 — Smaller Desk corrections

The Desk home counts only true blockers (`BLOCKING_KINDS`), matching the
Room; its Next step skips triage when no story decision exists on this
issue or the last one (none since 2026-09-04); and "Preview and publish"
links to the publish page, not the POST-only route that answered 405.
The direct `POST /issue/{key}/publish` route is deleted: it was the one
publish outside the job table. Why: each was the Desk telling him
something untrue about his own week.

## 2026-09-26 — Machine lines drop their verdict words

"In Trouble" became "Running Cold" on the front page and standings; the
two em-dashes in the team briefing are gone; the bench line on Disco
also says when one legal swap would have beaten the median, with the
median recomputed with the swap applied and IR players excluded from the
bench; a decimal point no longer ends a sentence in the card excerpt,
which had cut "lost to DIP by 23.76" to "by 23." at the cap. Public CSS
floors every label at 12px, shrinks the masthead on phones (222px to
139px on Disco, 272px to 167px on The Surfeit), hints that the phone nav
scrolls, and makes sort headers full-cell targets. Why: each machine
line sits next to his prose, and the voice review found these were the
ones that sounded like a grade or broke a number.

## 2026-11-30 — The Sleeper warehouse is this repo's database, not a second repo

The request was a small separate repo that pulls both leagues into SQLite
weekly. This repo already did that for the current season
(`scripts/sync.py` into `data/league.sqlite3`), and prep packets, rankings
and callbacks already read the database rather than Sleeper. What was
missing was every season before this one and the views across them.
A second repo would have meant a second Sleeper client, a second schema,
a second database and a second copy of the manager-identity binding, all
drifting from the ones the product reads. So past seasons go into the same
tables (each season is its own Sleeper league id, so nothing collides),
plus one new local-only table, `brackets`, and the views live in
`leaguepage/league_history.py`. Why: one copy of the data, read by the
code that already uses it.

## 2026-11-30 — Disco's Sleeper history reaches back to 2019

Three places in this repo said the Sleeper API reaches back one previous
season, and two features were built on that belief: the Seasons Past
ledger read out of mastheads, and the 2021 season reconstructed from
consecutive previews. Following `previous_league_id` from 2026 reaches
2025, 2024 and on to 2019, seven finished seasons. The Surfeit started on
Sleeper in 2026 and has none. Both archive readings were then checked
against Sleeper (`scripts/league_history.py --league disco crosscheck`):

- Seasons Past: all six champions agree. The masthead's "Loser" is the
  toilet-bowl loser, not regular-season last: three seasons confirm it by
  confirmed alias, and the other three (HOP twice, Sealed) agree by name
  but their aliases are not confirmed in `editorial/managers.json`.
- 2021 reconstruction: 52 of 52 recovered results match Sleeper. Six names
  matched by confirmed alias; emco, fingers, hop and sealed were pinned
  by schedule alone (who each played, week by week), which is reported as
  inference and used nowhere as fact.

Both archive features stay as they are: they are what the newsletter said
at the time, and now they are verified. The public Seasons Past note said
"Sleeper's records do not reach back this far"; that clause was removed
rather than left false. Why: the premise was wrong, and the two readings
that rested on it turned out right, which is worth knowing either way.

## 2026-11-30 — History is people, points and each season's own rules

`league_history` builds one game log (one row per team per game) across
every stored season and derives everything from it. The rules:

- A manager is a Sleeper `owner_id`. Two Disco roster ids changed hands
  in 2021; a roster-keyed history credits one person's games to another.
- Results come from points. Sleeper's brackets say which game was the
  final, but its losers bracket marks the team that LOST the toilet-bowl
  game as `w` (losing is how a team advances there). Every past season
  shows it: winners-bracket `w` is the higher scorer 7 of 7 times, losers-
  bracket `w` the lower scorer every time. Where `w` and points ever
  disagree, the finish row says so instead of picking one.
- Kinds: regular; playoff (winners bracket, title path); consolation
  (third and fifth place, toilet bowl). The median game is its own record
  and never enters head-to-head.
- Each season's teams, median setting and playoff start come from that
  season's payload. Disco went 10 to 12 teams in 2022, added the median
  in 2024, and moved its playoffs from week 14 to 15 in 2021. Scoring
  changed in small ways in 2020, 2021 and 2024; the history file says so
  beside the all-time score records.
- The current season counts completed weeks only.
- Ownership is the end-of-season owner Sleeper reports. A mid-season
  takeover is credited to the final owner; the API keeps no handover.

"Worst loss of the year" is defined as the largest margin of defeat. The
record book also carries highest and lowest score, closest game,
unluckiest loss (most points in a loss) and luckiest win (fewest points
in a win), each with its definition printed beside it. Why: every one of
these is a question with more than one reasonable answer, so the answer
this product gives is written down.

## 2026-11-30 — Sync fetches every week that is not yet final

`sync_league` fetched `--weeks-back` weeks (default 1) and nothing else,
so any week nobody synced stayed a hole: on 2026-11-30 the database held
weeks 1-2 while Sleeper was in week 12, and nothing said so. Each league
now records `weeks_final_through:<league_id>` in `meta`, and every sync
fetches from the first week after it. A week becomes final once it was
fetched after the week AFTER it had begun, so the week just before the
current one is always fetched again (stat corrections). A week that fails
to fetch holds the marker below it. A database without the marker fetches
the whole season once. `--weeks-back` remains as a floor. Brackets are
saved once the current week reaches the playoffs. Why: the Tuesday
`--weeks-back 2` habit was a workaround for this, and a missed week
should repair itself.

## 2026-11-30 — All-time head-to-head is private for now

The matchup packet's `history.md`, the week's new
`generated/league_history.md` and the brief's "these two, last time" read
every season. The public matchup-page callbacks (`history.py`), the
interest score and the angle generator still read this season's
`matchup["h2h"]`, unchanged. Two reasons. Public surfaces were deferred
until Jonathan has seen the numbers. And with seven seasons nearly every
pair has met, so "they have history" stops separating one matchup from
another: the interest score's `h2h_history` component and the "grudge
ledger" angle would fire on every game. Those need a notability rule
(a playoff meeting, a lopsided series, a recent rematch) before they read
all seasons. Why: widening what the public pages say is his call, and a
signal that fires everywhere carries no information.

## 2026-11-30 — Two bugs found on the way

The brief's "these two, last time" (`matchup_research.notable_callback`)
read meeting points only as a string or a list, but every real meeting
keys points by roster id, so it had never fired on real data. It reads
the dict now and names the season. Separately, `self_inflicted` compared
the lineup-efficiency dict to 0.9 and raised TypeError, taking the whole
matchup brief down for any week with points; it reads `efficiency` inside
the dict, as `weekly_awards` always did. Both have regression tests. Why:
each was a feature that existed and silently did nothing, or worse.

A third, in the suite rather than the product: `test_prose_repository`'s
`_tool` runs `scripts/prose_tool.py` in a subprocess, which reads the
repo's real `.env`. On this machine that holds a `DATABASE_URL`, so the
suite tried to reach the live database (a network call the suite must
never make) and failed whenever the host was unreachable. The subprocess
now gets `DATABASE_URL` set empty, which wins over the file, unless the
opt-in `LEAGUEPAGE_TEST_DATABASE_URL` is given.

## 2026-12-01 — The repo audit can pass on history, and checks what a push sends

`scripts/audit_repo_privacy.py --history` could never pass: 88 findings
across five old file versions, all already on GitHub. Each was checked
against every value in this machine's `.env` and none carries one. They
are fake tokens in `tests/test_build_audit.py` (the site audit's own test
fixtures), a "proj" Supabase URL and `u:pw@host` in an early
`tests/test_supabase_auth.py`, and the bare postgres scheme in a leak list
and in HANDOFF. The current versions of those files already avoid the
patterns.

They are exempt by git blob id (`KNOWN_INVENTED_BLOBS`), not by path or by
string. A path exemption would hide whatever is later written into the
file; a blob id is those exact bytes, so any edit is scanned normally. The
exemption covers the credential patterns only, and
`tests/test_repo_privacy_exemptions.py` checks every listed version
against the live configuration.

Two more changes. `--unpushed` audits exactly the commits between the
branch's upstream and HEAD, which is what a push publishes; DEPLOY.md now
names it as the pre-push check. And each distinct file version is scanned
once however many commits carry it, so `--history` takes about 90 seconds
instead of over forty minutes.

The exemption tests had compared against the live configuration in name
only. conftest points the settings loader at a missing file, so every one
of them skipped. They now read `.env` themselves, assert only absences,
and print nothing from it. Why: a check that can never pass gets skipped,
and a pre-push check that takes forty minutes does not get run.

## 2026-12-01 — "Also this week" means the newest finished week

The front page's briefing curates the Change Inbox, and the inbox diffs
against the Desk's baseline: everything since the last published issue.
With an issue every week those are the same thing. With ten weeks
unpublished they are not. The redeploy build ran a week-2 upset ("was 12th
going in", September's seed), a leader change since September and a
week-10 blowout under "Also this week".

Two rules now. An upset claims a seed "going in" only when the baseline is
from the week before the game; otherwise the diff makes no upset, and the
blowout or photo finish, which needs no seed, still stands. This fixes the
Desk's copy too. And the public briefing runs a baseline-measured family
(upset, leader, cellar, standings, playoff, room, record) only while the
baseline is a week old, and never an item about an older week the paper did
not cover. A covered week still rides along under a lead, as before.

The Desk keeps the whole backlog. An unpublished week is still editorial
material however old it is (2026-09-23); only the public "this week"
label had to be true. Why: a skipped issue should make the front page
quieter, not wrong.

## 2026-12-01 — nflverse authorized for Worst Ball only

Jonathan's Worst Ball brief (2026-12-01) supersedes the 2026-09-23 "implement
none" data-source decision for one capability: the separate Worst Ball game
mode may download and use nflverse player, team, play-by-play, roster,
schedule, snap-count and FTN charting files. The earlier decision still holds
for everything else: Disco and Surfeit analytics, packets and public pages do
not read these sources, and nothing outside `leaguepage/worstball/` and
`leaguepage/nfl_stats/` imports them.

Why the scope matters: Worst Ball needs statistics Sleeper does not publish
(incompletions, kneel-downs, drops, missed kicks by distance, DST points
allowed by definition), so it has a consumer the 2026-09-23 recon lacked.
The conventional product does not, and adding a dependency it never reads
would be the speculative generality that decision rejected.

Licences: nflverse data is CC-BY 4.0 (attribute nflverse). FTN charting is
CC-BY-SA 4.0 and must be attributed "FTN Data via nflverse"; any published
derivative of charted drops inherits share-alike. PFR advanced stats are not
used (scraped, no data licence, disagree with FTN on most drop games).
Evidence and the per-stat feasibility matrix: docs/worstball/DATA_SOURCES.md
and config/worstball/stat_feasibility.json.
