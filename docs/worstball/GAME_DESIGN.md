# Worst Ball — game design

Recommendations for the inaugural league, with the evidence behind each.
Numbers come from recon E/F, critics 2/3/8 and `scripts/calibrate_worstball.py`
(docs/worstball/CALIBRATION.md). Nothing here is approved; the Commissioner
decisions are listed in HANDOFF.md.

## Recommended format

12 teams; 1 QB, 2 RB, 2 WR, 1 TE, 1 FLEX (RB/WR/TE), 1 K, 1 DST; 7 bench;
redraft; FAAB; trades; automatic optimal lineups; weekly head-to-head; no
median game; six-team playoffs (two byes, fixed bracket, ties to the higher
seed). All of it is league config (`config/worstball/league_example.json`),
none of it is in the engine.

Profile CHARTED (drops), ruleset frozen for the season. Week results posted
as PROVISIONAL on Tuesday; FINAL after the settlement window.

## The one rule that makes the game work: eligibility

Under Balanced v0.2 most real starters score below zero (recon E: QB1 58%,
RB1 68%, WR1 77%, TE1 75%, K1 89% of starter-weeks). If an idle player were
a free 0, he would be the best start on the roster: in simulation a roster of
never-plays won 49.7–54% of its games. So:

- Only a player who PLAYED — snaps plus at least one scrimmage or kicking
  opportunity — may start. Inactive, bye, IR/off-roster, active-but-no-snaps,
  a QB who only knelt, a kicker with no attempts, a returner whose only event
  was a muff: all ineligible.
- The optimizer fills every slot it can before it looks at points, so an
  eligible negative scorer always starts over an empty slot.
- A slot nobody eligible can fill takes the vacancy rule.

## Vacancy policy

| Policy | How it works | Empty-roster team win rate (2025 sim) | Explain in one line? |
|---|---|---|---|
| none ("inactive = 0") | free zero | 54% | yes, and it breaks the game |
| A fixed | e.g. −10 per empty slot | 0% | yes |
| B positional | per-position 10th percentile from 2022–24 | 0% | yes |
| C dynamic | the week's worst score by anyone who played at those positions, minus 2 | 0% | mostly |
| D forfeit | C, and the team cannot win | 0% | yes |

**Recommendation: C**, because it is the only rule that is always strictly
worse than any start a manager could have made (critic 2 found a
usage-pool-only floor that a forced Taysom Hill TE start could undercut; the
floor now includes everyone who played). A and B are simpler but can be
better than a disastrous real start in a bad week, which reopens the
inactivity incentive at the margin. D adds nothing over C except a harsher
explanation. The optimizer accounts for each slot's vacancy cost, so when a
slot must stay empty it is the cheapest one (critic 3). Cost: real byes and
injuries hurt more — 10–14% of simulated slots were vacancies with a
one-kicker, one-DST roster template — so bench depth at K/DST matters.

## Roster lock

Lock every roster at the week's first scheduled NFL kickoff (nflverse
schedule, US Eastern, stored in UTC). Moves after that apply next week. This
is stricter than Sleeper (which locks per player), so a Sunday pickup after a
Thursday game does not count for Worst Ball that week; the league needs to
know that. An official league must capture a SNAPSHOT of rosters before the
lock (not built yet); reconstruction from Sleeper's history is for shadow
and recovery only and is labelled RECONSTRUCTED. Locks are immutable except
by an audited correction.

## Sleeper boundary

Sleeper runs the draft, rosters, FAAB waivers, trades and regular-season
pairings. Worst Ball computes every score and result. Things that would still
follow Sleeper's own (conventional) standings and must be neutralized:
Sleeper's playoff bracket and its week-15+ pairings (Worst Ball builds its
own bracket), Sleeper's median win (leave it off), FAAB tiebreaks if Sleeper
uses its standings for them (unverified), and next season's draft order (set
by the commissioner from Worst Ball standings). Read-only API: nothing is
ever written to Sleeper.

## Exploit review

| Idea | Verdict | Evidence / mitigation |
|---|---|---|
| Draft inactive players / empty roster | exploit → fixed | eligibility + vacancy C: 0% win rate |
| Low-usage gadget players (one carry, +0.45) | intent problem, not a roster exploit | non-pool players beat the pool median 79–83% per start, but a low-usage bench lost 16.2 vs 7.1 a week because they often get no opportunity; per-opportunity credit is the fix if wanted (calibration) |
| High-volume productive QB | harmless | volume earns, TDs and yards cost; the inefficient QB is the prize (Bryce Young 2023 +6.42 ppg) |
| Elite receiver's bad week | strategy | rare, unpredictable (week-to-week predictability about half of half-PPR's) |
| DST overvalued | harmless offset, balance issue | the only positive slot (mean +4 to +5) but everyone starts one; 14% of VOR vs 9% in half-PPR |
| Kicker monopolization / extra K, QB, DST | strategy | a second QB adds about +6.5 a week, DST +4.3, K +2.7 (critic 2); roster limits if unwanted |
| Turnover randomness dominating | partly | TDs, not turnovers, are the big noise: 44–60% of skill-position variance |
| Players kneeling | fixed | kneels and their yards excluded |
| Position-eligibility tricks | none found | no 2026 player has two fantasy positions |
| Weather games | harmless | small effect |
| QB + same-team WR | stack (+0.45 correlation) | allowed |
| QB + opposing DST | hedge (−0.75) | allowed, no free points |
| Late adds / post-kickoff trades | fixed | first-kickoff lock, post-lock moves reversed |
| Historical identity drift | fixed | id crosswalk with conflicts blocking, no name joins |
| Missing charted drops | fixed | never zero-filled; week stays provisional |
| Stat corrections flipping close games | real risk | 3% of games within 1 point, 6% within 2; freeze W/L at a fixed point (Commissioner decision) |

## Balance (summary; full tables in CALIBRATION.md)

Balanced v0.2 is playable but lopsided: QB and DST carry more value than in
half-PPR (QB 20% of VOR vs 11%; DST 14% vs 9%), RB less (23% vs 29%), FLEX
is almost never an RB, kickers are negative three weeks in four, and most
team-weeks are negative (68% in the shadow season). Rushing volume and the
rushing-yard penalty are the knife edge: ±25% on either swings positional
value and the FLEX mix far more than any touchdown value. The calibration
candidate built from those levers passes more of the pre-registered bands on
the held-out 2025 season; see CALIBRATION.md for the recommendation.

## Presentation

Players' negative scores are the joke; teams' negative scores confuse. The
tranche-2 decision is **no starting stake in official scores** (official
config validation refuses one). Instead every product states "Higher Worst
Ball score wins. Negative scores are normal.", prints every score signed
(+12.20, -7.00, 0.00), and ranks each team within the week (all-play rank)
so a negative score still reads as a place in the table.

## Tranche 2 recommended format

12 teams, redraft; automatic optimal lineups (QB, RB, RB, WR, WR, TE, FLEX,
K, DST) under the **points_first** objective; bench 7; at most 2 QB, 2 K and
2 DST (Specialist C: costs a sensible drafter nothing, removes the only
hoarding edge found; bench 8 reopens QB hoarding); FAAB and trades; no
superflex; no median game; six-team playoffs over weeks 15-17 without
reseeding; ruleset BALANCED v0.4 with the CHARTED profile; vacancy policy C;
certified snapshot locks; 72-hour settlement after the last game actually
ends, then the official result is locked and only an audited Commissioner
ruling can move it. `config/worstball/official_sample.json` encodes exactly
this (and is refused until the league id and ruleset approval are real).


## Tranche 3 (2026-12-02): rule text and format, for Commissioner approval

Nothing below is adopted. Each block is written as league-rule text so the
Commissioner can approve or strike it as written; the evidence is in
CALIBRATION.md ("Tranche 3") and the specialist reports summarized there.

### Lineups and empty slots (vacancy policy G, "group C")

> **Lineups.** Worst Ball sets every lineup automatically: the legal lineup
> with the highest Worst Ball score from players who played. A player who did
> not play (inactive, bye, reserve, active without a snap and an opportunity)
> cannot start.
>
> **Empty slots.** A slot nobody on the roster can fill is charged a vacancy
> value. QB, K and DST each have their own value: 2.00 below the week's
> worst score by anyone at that position who played. RB, WR, TE and FLEX share
> one value: 2.00 below the week's worst score by any RB, WR or TE who played.
> If nobody at a position played that week, the configured fallback applies.

Why group C rather than per-slot C (tranche 2's recommendation): under
per-slot C the score-maximizing lineup can move a TE or WR into FLEX, leave
the TE or WR slot empty at its milder value and bench a third RB who played
(about 1% of team-weeks, 12% of all vacancies with streaming; real case:
shadow week 9, Gary, Tucker Kraft in FLEX and the TE slot empty). With one
value per connected group of slots, the best lineup never leaves a fillable
slot empty, the score-first and fill-first objectives choose the same
lineup, and adding a player can never lower a score (proof: Specialist B,
P2; exhaustive fixtures and `tests/worstball/test_wb_monotonic.py`).
Replaying the Surfeit shadow under Balanced v0.4 with G left no fillable
slot empty, changed 6 team scores and no result.

Costs, stated plainly: TE and WR vacancies get harsher (TE median about -14
per-slot, about -28 grouped), and one extreme game now sets four slot values
instead of two. A player's collapse also lowers his opponent's vacancy value
in that group, so a manager can gain from his own benched player's bad game;
this cross-team effect exists under every dynamic rule and is not measured.

### Settlement of consequential weeks (accelerated settlement)

Text proposed by Specialist F, implemented behind
`settlement.accelerated` in the league config:

> **Settlement of consequential weeks.** A week's result becomes official 72
> hours after the final play of its last game. Three weeks carry the bracket
> forward (the last regular-season week, which sets the seeds, and the first
> two playoff rounds, which set the next pairings); for those weeks the result
> becomes official at the earlier of that 72-hour mark or one hour before the
> next week's roster lock, provided every game is final, every required
> statistic (including drop charting) has been published, the roster lock is
> certified, and the data was refreshed within the previous 90 minutes.
>
> If any condition is unmet at that time, the result waits, and nothing is
> finalized on partial data. The next week's rosters still lock at its first
> kickoff for every team, so any team still alive should manage its roster as
> though it advanced. The round is decided once the data is complete and the
> ordinary 72-hour window has passed, and the next round is scored from the
> rosters locked at its kickoff.
>
> Once a round is decided, it stands. A later stat correction is published as
> a correction notice and leaves the bracket as decided; a tie goes to the
> higher seed. A game that is never charted is resolved by Commissioner
> ruling, with the reason posted.

Why: in every 2026 week the ordinary 72-hour window closed 2.9-3.5 hours
after the next Thursday lock (27 hours after, when week 12 locked on a
Wednesday), so no seeding week or playoff round could become official before
the next round locked. The accelerated deadline is never earlier than 36
hours after the last game ends. Unverified: whether Sleeper blocks
transactions for teams its own bracket eliminated; the official league must
leave every team free to transact.

### Roster format and draft

Unchanged from tranche 2, now with draft-strategy evidence (Specialist C,
400 simulated leagues with no-hindsight waivers, 2023-2026):

- **Bench 7, at most 2 QB, 2 K, 2 DST.** Uncapped, value-aware drafters hold
  a third QB (+0.02-0.03 all-play) and naive ones hoard DSTs and lose; the
  caps keep the wire stocked (free-agent DSTs who played per week 8.7 capped
  vs 6.0 uncapped).
- **What wins a draft is roster context, not projection.** Last season's
  Worst Ball points per game do not predict a player's realised marginal
  value (Spearman -0.05; kickers -0.46: last year's worst kicker loses his
  job). A roster-aware best-ball value predicts it at 0.65. The two
  strategies that beat the field are roster-aware value (all-play .552) and
  buying availability (.537, above .500 in 4 of 4 seasons). Highest projected
  points, VOR and scarcity lose.
- **Waivers matter more than the draft**: they halve vacancies and narrow the
  gaps between strategies. Draft slot barely matters (slots 1-4 vs 9-12:
  about a quarter of a win a season).
- **Correlations are real but do not win games**: QB with his own WR1 +0.40,
  QB with the opposing DST -0.69, kicker with his own team's points -0.40.
  Stacking widens weekly spread without changing results. Tell managers "a bad
  offense is a Worst Ball buffet"; do not sell stacking as strategy.

The Liability Draft Board (`scripts/draft_board_worstball.py`) shows
observed history and experimental forecasts in separate column groups and
never calls anything an ADP.

### Scoring rulesets

No v0.5. Balanced v0.4 and Volume v0.4 are the same game at two volume
weights (rankings agree at Spearman 0.99+, 1 of 60 shadow results differs);
the real weakness, that weekly WR/TE value is hard to predict, comes from the
inversion itself and no coefficient change fixes it without paying for
efficient volume. The choice between them is the Commissioner's, judged out
of sample under the frozen framework.

## Tranche 4 (2026-12-03): Clear v0.5 scoring candidates

Two candidate rulesets for clarity, box-score finality and excitement:
`config/worstball/candidates/clear_v0.5_candidate.json` (recommended) and
`clear_alt_v0.5_candidate.json`. The rule card a manager reads is
`RULE_CARD_v0.5.md`; the evidence is CALIBRATION.md, "Tranche 4". In short:
28 rules instead of 41, round numbers, no rule that restates another, no
charted stat (a score is final when the box score is), the same win-
probability drama as half-PPR, and a QB with 5 or fewer plays beats the
median full-game starter in about half the weeks at worst (16-51%), down
from 82-93% under v0.4. Not adopted: a Commissioner decision.

## Tranche 5 (2026-12-04): Clear v0.6 scoring candidates

Three candidates, each Clear v0.5 plus graded kicking (a short miss pays
most, a long make costs most, a made extra point -0.5): Clear v0.6, v0.6
with drops (FTN's charting is the ruling, scores wait about two days), and
v0.6 volume (catch +0.75, so busy receivers beat cameos). Rule card
`RULE_CARD_v0.6.md`; evidence and the red team in CALIBRATION.md "Tranche
5". Not adopted: a Commissioner decision. Drops cannot be adjudicated
accurately from open data (FTN and PFR agree at kappa 0.62; play-by-play
text names a drop on 4 of 79,319 targets).
