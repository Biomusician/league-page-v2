# ChatGPT handover: improvement, feature and UI review

The prompt below goes to ChatGPT, which reads the code through its GitHub
connector. Last updated 2026-12-01, against `main` at `4457e44`. Update the
"Where the season is" and "Changed since" sections before each run.

Before you paste it:

- Push `main` first if it is ahead of `origin`; ChatGPT can only see what is
  on GitHub.
- If an earlier run produced findings, paste them where the prompt says
  `PRIOR FINDINGS`, or delete that line.
- ChatGPT returns briefs for you to paste into a Claude Code session.
  League-Page is not one of the projects the ChatGPT bridge covers.

The prompt names files, not people: no handles, no `.env` values.

```text
You are reviewing League Page, a private two-league fantasy football "newspaper", to propose
implementation improvements, new features and UI improvements. Claude Code (CC) implements whatever
the commissioner approves. Your output is a ranked set of findings and feature proposals plus
self-contained CC briefs. You do not write code here.

## Access
- Code: GitHub repo Biomusician/league-page-v2, branch main (private; read it with your GitHub
  connector). The latest commit must be 4457e44 (2026-12-01) or newer, and
  leaguepage/league_history.py must exist. If either is not true, say so and stop: you are reading
  stale code.
- Not on GitHub, by design: data/ (the SQLite database), editorial/managers.json (real identities),
  and the commissioner's uncommitted week-2 files, including published/*/2026/week-02.json. Week 2
  is live on the site, but its snapshot is not in the repo.
- Live public site: https://league-page-ten-sandy.vercel.app (/disco and /surfeit). Redeployed
  2026-12-01 from current code with data through week 12, so it matches the repo. The newest issue
  on it is still week 2: standings, scores and the front page's week-12 material sit beside a
  September issue, which is the state a reader actually sees. If the repo has moved past the
  commit you are reading, check live-site observations against templates/public/ and
  leaguepage/site_build.py before reporting them.
- The Commissioner's Desk (the private authoring app) runs only on localhost. Review it from
  templates/desk/, static/desk.js, static/desk-editor.js and leaguepage/desk*.py; you cannot open it.

## Where the season is (this shapes the feature work)
- Sleeper data in the local database runs through week 12 in both leagues (synced 2026-12-01).
  Both leagues play a 6-team playoff starting week 15, so the regular season ends after week 14.
- Disco Chat: 12 teams, superflex, half-PPR, plays a median game every week. The Surfeit: 10 teams,
  1QB, half-PPR, no median game. Read settings from the synced /league payload; never hardcode them.
- The last published issue in both leagues is week 2 (2026-09-18). Week-3 packages were drafted and
  never published. So the public site has said nothing new for ten weeks. Do not speculate about
  why. Do weigh it: a feature that only pays off when a new issue ships has paid off zero times
  since September. ROADMAP item 1 (a data-only refresh: sync, build and deploy without an issue) is
  about exactly this.
- Disco has Sleeper history for every season back to 2019 (seven finished seasons, ~1,270
  team-games, keyed by manager rather than roster). The Surfeit starts in 2026.

## Read first, in this order
1. CLAUDE.md (repo root): architecture, conventions, hard rules.
2. docs/HANDOFF.md: current state. The newest section is at the top.
3. docs/ROADMAP.md: the ranked next ten, the history-warehouse follow-ups, and the "decided
   against" lists. Do not re-propose anything on those lists without new evidence.
4. docs/SPEC.md: the commissioner's product spec (routes, sections, Desk layout).
5. docs/DECISIONS.md: why things are the way they are. It is chronological; the newest entries are
   at the END. Search it before calling something a bug.

## What the product is
One app, two league identities (Disco Chat at /disco, The Surfeit at /surfeit): same engine,
different themes and terminology. Data: Sleeper API -> local SQLite -> deterministic analytics ->
private editorial packets -> the commissioner writes or edits prose (CC drafts proposals on request)
-> immutable static HTML, one snapshot per week. Stack: Python 3, FastAPI + Jinja2 for the Desk; a
static site build (leaguepage/site_build.py, templates/public/); SQLite; optional Supabase for a
hosted Desk that is not cut over (docs/CUTOVER.md). Windows machine. Python only: no Node, no
Docker, no bundler. The public site ships three small hand-written scripts (static/myteam.js,
static/sortable.js and inline script in templates/public/base.html and issue_page.html). There are
about 2,400 tests, all synthetic, none touching the network. The largest modules are site_build.py
(~2,000 lines), desk_editor.py, storage.py, desk.py, issue_builder.py, pubqa.py and change_inbox.py.

## Changed since the last review prompt (2026-11-30)
- leaguepage/league_history.py: one game log across every stored season, by manager. It provides
  all-time records, season finishes, head-to-head, streaks and a record book (high and low scores,
  worst loss, closest game, unluckiest loss, luckiest win), cross-checked against the newsletter
  archive. It feeds PRIVATE packet files and the Desk brief only. Public pages, interest scores and
  story angles still read the current season (DECISIONS 2026-11-30). CLI: scripts/league_history.py.
- Sync now fetches every week that is not yet final, plus each past season once.
- scripts/audit_repo_privacy.py gained --unpushed (the pre-push check) and --history (passes).
- The front page's "Also this week" now runs only items about the newest finished week; a skipped
  issue had made it run weeks-old results as this week's (DECISIONS 2026-12-01).
- PRIOR FINDINGS: [paste the earlier run's findings here, or delete this line. Do not repeat a
  finding; say whether the code has since changed it.]

## Hard constraints (a proposal that breaks one is rejected)
- The product rule (ROADMAP): Sleeper already shows rosters, standings, scores and transactions.
  League Page earns its place by answering what Sleeper does not: what changed, why it matters,
  what is unusual, what to watch, what history says. A feature that mainly reproduces Sleeper is
  rejected. Private-side test: does it remove research, navigation or repetitive judgment from the
  commissioner's week?
- No new data sources: no nflverse, weather, betting odds or new FantasyPros integration
  (DECISIONS 2026-09-23). Work from what is already stored: Sleeper (current season plus Disco
  2019-2025), drafts, transactions, the newsletter archive (archive/), refdata/.
- Published issues are immutable. Publishing week N never alters weeks before N.
- Every stat shown needs provenance (dataset, pick, issue). No invented numbers; generated prose
  comes only from computed evidence.
- Never auto-publish AI prose. Publication always follows commissioner approval.
- No LLM API keys anywhere, and no workflow may require one. Claude Code is the editorial AI.
- Sleeper login handles never appear on public pages or in the repo. Public names come from team
  names or commissioner-confirmed overrides. Unconfirmed aliases are never used as fact.
- League memory stays in its league: Disco and The Surfeit never cross.
- Only the audited dist/ build deploys. The source repo, the Desk, data/ and editorial/ stay
  private. A deploy is the commissioner's decision.
- Keep the stack: plain functions, no new framework, no JS build step. A new dependency needs a
  reason.
- Prose and UI copy published as the commissioner follow his voice skill
  (.claude/skills/my-writing-style/SKILL.md). Flag copy changes; do not rewrite his voice.

## What I want
A. Features (new in this review). Propose three to five, sized to the calendar: weeks 13-14 decide
   the playoff field, weeks 15-17 are the playoffs, then the off-season. For each, say:
   - the reader or commissioner question it answers that Sleeper does not;
   - the stored data and modules it reads (cite files);
   - what is public and what stays private, and why;
   - whether it works with no new issue published (on the data-only refresh) or needs one;
   - cost, and what would show it failed.
   Territory worth considering, not a list to approve: playoff-race and clinch scenarios; a
   season-end issue (the 2026 record book, how the draft aged, the year's hardware); the history
   data in public (a rivalry line or all-time record on team and matchup pages; ROADMAP says the
   commissioner has not decided what history is public, so propose a specific cut and argue its
   privacy); lowering the commissioner's weekly cost so an issue ships at all. Do not assume a
   keeper or dynasty format; check the league settings.
B. UI, public site: read it as a league member on a phone (390px and 320px) and on desktop.
   Hierarchy, scannability, what earns its space, what a returning reader wants on a Tuesday,
   accessibility (contrast, focus, labels, reduced motion), consistency between the two themes,
   empty states, and the state of a site whose newest issue is ten weeks old. One known timing
   artifact: synced on a Tuesday, before Sleeper rolls its week over, the board and Your Week call
   the finished week 12 "this week"; check whether the code should handle that. Name the page, the
   element and the template that renders it.
C. UI, Desk: from templates and routes, where the commissioner's weekly flow (sync -> build ->
   author -> edit and approve -> publish) has friction, dead ends, duplicate pages or screens he
   never needs. ROADMAP already plans collapsing five pages into the Room (issue_room.html) and
   replacing native alert/confirm/prompt dialogs; build on those, don't duplicate them. Count the
   clicks and page loads in one week's cycle.
D. Implementation: correctness risks, places where two modules compute the same fact differently,
   hot paths (Desk page cost, site build), error handling that hides failures, tests that would let
   a real bug through. Cite file and line. Check ROADMAP's open implementation items first and say
   which are still true.

## Output format
1. Up to twelve items across A-D, ranked by reader or commissioner value against cost. For each:
   area (feature / UI-public / UI-desk / implementation), the evidence (URL plus element, or
   file:line), what is wrong or missing, the proposed change, cost (small / medium / large), and
   risk.
2. For each of your top five (at least one feature and one UI item among them): a self-contained CC
   brief covering the goal, files to touch, approach, what "done" means as checks CC can run, and
   the main risk. Checks CC can run: synthetic tests (no network), a local build
   (scripts/build_public_site.py) served on localhost and screenshotted at 390px, 320px and desktop
   in both themes, and numbers compared against the database. A fresh CC session must be able to
   start from the brief alone.
3. Questions for the commissioner: decisions only he can make, each with your recommendation.
4. What you could not verify, and why (Desk not viewable, data not on GitHub, and so on).

Be specific and skeptical. "Improve the layout" is not a finding. If something looks wrong but
DECISIONS.md explains it, say that instead of proposing a change.
```
