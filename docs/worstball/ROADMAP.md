# Worst Ball — roadmap and feature ideas

Status: **Built** = working on real data; **Prototype** = works, rough;
**Proposal** = not built. Value H/M/L, effort S/M/L. Ideas that need
predictions or invented intent are rejected, not deferred.

## Ranked ideas (32)

| # | Idea | What it shows | Value | Effort | Status |
|---|---|---|---|---|---|
| 1 | Score explainer | every starter's contributions, quantity × coefficient | H | S | Built (team reports) |
| 2 | Corrections ledger | old → new per stat, lineup change, result flip | H | S | Built (corrections.txt, chat section) |
| 3 | Normal Fantasy Mirror | half-PPR beside Worst Ball for the same verified line | H | S | Prototype (`mirror.py`, lab; not yet in chat) |
| 4 | Weekly Disaster Index | league total vs season mean, as one header number | H | S | Proposal |
| 5 | Hall of Shame | record book of single starter-weeks | H | M | Prototype (season-to-date, extended chat) |
| 6 | Waiver Wire of Misfortune | best unrostered Worst Ball scorers this week | H | M | Proposal (engine already scores all NFL) |
| 7 | Category identity | each team's season mix across the five categories | H | S | Proposal (stored per team-week) |
| 8 | Career Liability Records | all-time player totals since 2022 | H | M | Proposal (calibration population has it) |
| 9 | Position streaks | consecutive weeks with an INT / fumble / miss | M | S | Proposal |
| 10 | Historical comparisons | "3rd-highest team score since 2022" | M | S | Proposal |
| 11 | Close-call arithmetic | games where one starter's TD penalty exceeded the margin | M | S | Proposal (label as arithmetic, not blame) |
| 12 | All-play record and luck | all-play W-L vs actual | M | S | Built (standings), Proposal (chat line) |
| 13 | The Anti-Stack | combined score of same-NFL-team starters | M | S | Proposal |
| 14 | Redemption Disaster | biggest week-to-week swing | M | S | Proposal |
| 15 | Most Destructive Lineup | season-best team-week with its category bars | M | S | Proposal |
| 16 | Enabler defenses | NFL defenses that fed the most Worst Ball points | M | S | Proposal |
| 17 | The Unemployment Line | rostered players inactive / no snaps / vacancy cost | M | S | Prototype (bench "ineligible" lines) |
| 18 | Job Security Watch | observed snap-share drop among high scorers — never a prediction | M | M | Proposal |
| 19 | Draft Regrets | season points vs draft slot | M | M | Proposal (facts only) |
| 20 | Head-to-head history | Worst Ball series records | M | S | Proposal |
| 21 | Season awards | weekly award counts and trophies | M | S | Proposal |
| 22 | Perfect Disaster | best legal lineup from all NFL players | M | M | Proposal (needs #6) |
| 23 | Garbage-time share | share of volume at low win probability | M | M | Proposal (state the cutoff) |
| 24 | Trophy case | awards won per team | L | S | Proposal |
| 25 | Flag Football | penalties, only if a ruleset scores them | L | S | Proposal |
| 26 | Fourth-and-Folly | failed 4th downs involving starters | L | M | Proposal (attribution unclear) |
| 27 | Bench of shame | best bench score correctly left out | L | S | Prototype (FLEX explanation) |
| 28 | DST distribution chart | points-allowed spread league-wide | L | S | Proposal |
| 29 | Recent form | last-4-week average (history, not projection) | M | S | Proposal |
| 30 | Matchup history | opponent defense's Worst Ball points allowed so far | M | M | Proposal (history only) |
| 31 | Projected liability | forecast scores | L | L | Rejected: predictions |
| 32 | "Tanking" accusations | infer manager intent | L | M | Rejected: invents intent |

The ten weekly awards (MOST VALUABLE LIABILITY, BUTTERFINGER, BRICK WALL,
INCOMPLETIONIST, WIDE LEFT, OPEN DOOR POLICY, ACCIDENTAL COMPETENCE,
COMPETENCE TAX, FUMBLE DIVIDEND, HALL OF SHAME) are built (`awards.py`).

## Next development tranche (recommended order)

1. Commissioner decisions in HANDOFF.md, then freeze a v0.3 ruleset file.
2. Live lock capture: a pre-kickoff Sleeper roster snapshot command so an
   official league never needs reconstruction (SNAPSHOT locks).
3. `--current-week` for the weekly entrypoint, then install the Task
   Scheduler job (Jonathan's call).
4. Weekly Disaster Index, Waiver Wire of Misfortune, Normal Fantasy Mirror
   line in the chat report.
5. Playoff runner over stored results (bracket logic exists and is tested).
6. A local `/worstball/` preview page from `reports.week_view`.


## Tranche 2 additions (2026-12-01)

Seventeen new ideas from Specialist G (none needs new data). **Built this
tranche** (marked B), the rest are candidates:

| # | Idea | Built |
|---|---|---|
| 1 | Competence Tax Receipt: season tax per team, itemized by starter, TD tax apart (Dave -1,115) | B (`features.py`, plus weekly TD-tax counterfactuals in the scoreboard) |
| 2 | Employment Premium: value only in weeks a player beat a typical bench option; exposure when he is out | B |
| 3 | Unemployment Line v2: reserve/inactive/off-roster/bye/active-no-snaps labels plus ROLE REDUCTION (two straight active games under 0.70x baseline snaps AND opportunity share; 15-19% false positives vs 36-41% for a one-week rule). "Benched" is never asserted | not built: needs per-game snap and team-opportunity share joined to the population records |
| 4 | Liability Wire: unrostered players, value and availability in separate columns (Daniel Jones +126, but CUT in week 12) | B |
| 5 | Record Book v2: keyed by ruleset fingerprint, NFL-wide and shadow books separate, never merged | B (NFL-wide book; the shadow book is the existing Hall of Shame) |
| 6 | Sabotage Stars: half-PPR stars Worst Ball punishes, rank to rank (Gibbs PPR #1 -> WB #52) | B (Mirror categories) |
| 7 | Option Value: share of a player's games above backup level | |
| 8 | Snap-Light Bandits: under 35% of snaps yet above the starter mean | |
| 9 | Thin-Roster Exposure: weeks a slot had no eligible cover | |
| 10 | Mistake Dependency: share of positive points from mistakes | |
| 11 | The One That Got Away: best unrostered season | |
| 12 | Brick Wall Season: season net-volume leaders | |
| 13 | Replacement Ladder: "the median RB scored X this week" context line | |
| 14 | Positive Streak tracker | |
| 15 | History draft sheet: prior-season Employment Premium rank, labelled history | |
| 16 | Ruleset what-if: shadow games that flip under another ruleset | B (`scripts/compare_shadow_worstball.py`) |
| 17 | TD Heartbreak count: losses where one losing starter's TD penalties exceeded the margin | B (the scoreboard's TD-tax counterfactual line) |

**Next tranche, recommended order**

1. Commissioner decisions (HANDOFF.md), then freeze the volume criteria and
   run one live dry run of the lock job across a Thursday (the first real
   acceptance test of snapshot certification).
2. Revision archive (Specialist H): keep every source revision a stored run
   references, `manifest_history.jsonl`, attestation release; store the
   ruleset body, code/derive versions and the identity crosswalk with each
   run. Today a run is reproducible from its evidence bundle, but recomputing
   from the full source after nflverse replaces a file is not possible.
3. Vacancy inputs from COMPLETE lines only, and a fallback no milder than
   the season's policy-C minimum (Specialist E).
4. Playoff timing: 72 h after Monday night lands after Thursday's lock;
   decide whether playoff pairings may be set from DATA_COMPLETE results.
5. Unemployment Line v2.


## Tranche 3 (2026-12-02)

Built this tranche: insert-only prospective forecasts (wb-baseline-1 and
wb-forecast-0.1, six week-13 batches recorded before kickoff); retrospective
player valuation (VALUE per scheduled week); the Liability Draft Board;
Employment Premium v2 and Unemployment Line v2 (ROLE REDUCTION, R3g); the
Liability Wire with ownership and a forecast column; vacancy policy G;
accelerated settlement; the lock-validation runbook; runs that store their
code version, as_of, pairings and ruleset body; four weekly features
(TOUCHDOWN TRAGEDY, TOO GOOD TO START, FAILING UPWARD, THE PERFECT FAILURE);
a dashboard organised around the participant's questions; and a canonical
public projection (prepared, disabled).

**Idea #31 ("Projected liability", rejected: predictions)** is reopened only
as private research: forecasts are recorded, judged under
FORECAST_PROTOCOL.md and shown on the Commissioner's draft board as
"Forecast (experimental)". Whether any forecast ever reaches participants is
a Commissioner decision; the public projection forbids forecast fields.

## Tranche 4 (2026-12-03)

- Clear v0.5 and Clear v0.5 alt candidates (CALIBRATION.md "Tranche 4"),
  recorded before week 13; candidate lab `scripts/candidate_lab_worstball.py`.
- Open, not fixable by coefficients: TE-eligible rushers top the TE pool
  (an eligibility question for the league config); high-volume TEs average
  below cameo TEs; for the 12 finalists measured, weekly start/sit edges at
  RB/WR/TE are small (0.2-0.8 points against half-PPR's 3-5).

## Tranche 5 (2026-12-04)

- Clear v0.6 candidates (graded kicking; drops; volume) recorded before week
  14; ten-lens red team and the drops feasibility study in CALIBRATION.md
  "Tranche 5"; new stats for made field goals by distance and the charted
  split of uncaught targets.
- Engine follow-ups: no_play rows with an attempt (5 INVALID lines),
  Commissioner finalize, cancelled games. League-setting decisions:
  HANDOFF "Decisions waiting" 2a-2b.

## Roadmap to the 2027 inaugural league

Dates are targets, not commitments. Each step names its gate.

**December 2026 (this season, no league yet)**
1. Week 13 lock validation (Thu 2026-12-03 20:15 ET), supervised, per
   LOCK_VALIDATION.md. Gate: both lockcheck certifications reconcile with the
   reconstructed lock, or the failure is understood and fixed.
2. DONE 2026-12-02: the Commissioner approved framework r2 unchanged. Weeks
   13-18 are therefore out of sample.
3. Record forecast batches for weeks 14-18 before each kickoff (one per
   method and ruleset); record outcomes after each week is FINAL. No skill
   claim before 4 weeks of outcomes.
4. Run the shadow league through the playoffs with accelerated settlement
   (weeks 14-16 are the consequential weeks) and confirm every deadline lands
   before the next lock.

**January-February 2027 (decisions)**
5. Judge 2026 weeks 13-18 under the frozen framework; write the result into
   CALIBRATION.md whatever it says.
6. Commissioner decisions: ruleset (Balanced v0.4 or Volume v0.4), vacancy
   policy G, lineup objective points_first, accelerated settlement text, roster
   caps, whether forecasts or VALUE are shown to managers.
7. Freeze the chosen ruleset file and record its approval (fingerprint) in a
   copy of `official_sample.json`.

**March-June 2027 (build what launch needs)**
8. Source revision store (Specialist F's content-addressed design, about
   70-100 MB a season for level (c)); keep every revision set an official run
   uses.
9. Store vacancy-pool lines with each run so a run recomputes from stored
   inputs alone (reproducibility level (b)).
10. Draft simulator with distinct rosters per league, so C2/C3 have honest
    intervals.
11. Pre-draft board for 2027. BUILT 2026-12-04 (DRAFT_PREP.md): Sleeper
    projections + shrunk nflverse history, blended, valued and tiered under
    any candidate ruleset; backtested on 2023-26. Run it 1-3 weeks before
    week 1 once Sleeper's 2027 projections land.

**July-August 2027 (league setup)**
12. Create the Sleeper league (Commissioner), put its id into the official
    config, run `init_worstball_competition.py --check`.
13. Publish the rules page (approved rule text only) and decide whether the
    public `/worstball/` projection is enabled.
14. Draft. Run the preseason lock job dry, then week 1 supervised before
    trusting the scheduler; install the scheduled tasks only on the
    Commissioner's word.

**Season 2027**
15. Weekly: certified snapshot lock, PROVISIONAL Tuesday, FINAL at
    settlement, chat report and scorecards, forecast batch before kickoff.
16. All frozen checks judged on 2027 at season end; that is the first clean
    evaluation of the ruleset.
