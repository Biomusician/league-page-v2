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
