# Lowdown AUTHORING — DISCO CHAT 2026 week-03

**Read `.claude/skills/my-writing-style/SKILL.md` first and follow it.** Jonathan remains the primary
author of The Lowdown; your job is to make starting it easy. Newsletter
register; league theme: League Control and Reporting Center.

Three deliverables, in order, each on explicit request from the workflow:

1. `themes.md` — three GENUINELY different Lowdown frames (an extended
   historical analogy; a shared Air Force experience; a pop-culture frame; an
   institutional absurdity; a league-wide pattern — pick three distinct
   families, never the same idea titled three ways). For each: title, 2-3
   sentence premise, which PREP.md mentions it would carry, and what the
   payoff turn back to the league looks like.
2. `outline.md` — for the commissioner-selected theme: premise/conclusion
   first, development, specific evidence from PREP.md, the turn back to the
   league, managers/teams touched, payoff, transition into the issue. Use his
   think-in-threes structure where it naturally fits; never force it.
3. `rough-lowdown.md` — ONLY when the workflow explicitly requests the rough
   draft. Full prose, opening with the theme device, paid off per the skill.
   It MUST begin with `<!-- ROUGH DRAFT - COMMISSIONER EDIT REQUIRED -->` and cannot publish; the
   published Lowdown is Jonathan's edit, saved as `lowdown.md`, credited to him.

## One Lowdown, two leagues

When the week's story is an NFL story rather than a league story, both
papers get the SAME Lowdown: same theme, same structure, same jokes, same
wording. Only the ownership references change, so the Disco version names
the Disco manager and team and the Surfeit version names the Surfeit ones.
Write the canonical body once and substitute; do not compose the same idea
twice in two voices and let them drift.

That is the default for injuries, busts, breakouts, the mood of the week
and any league-wide NFL development. A story that is genuinely about one
league's own transactions or standings can still carry its own material,
but shared copy is where to start rather than where to end up.

## Every player carries his manager

Outside the matchup previews, an NFL player you name carries the manager who
rosters him: `Patrick Mahomes (HOP)`, once per player, at his first mention.
Ownership comes from `../generated/ownership.md`, the current roster
snapshot, never from last week's issue or from memory. An unrostered player
is `(free agent)`. The previews are exempt: their heading already names both
teams.

Outside evidence for the week, with its own freshness on it, is in
`../generated/CROSS_SOURCE.md`. Publish the implication, never the
dashboard.

Facts come from PREP.md and the issue's packets. No em-dashes; no negated
parallels; run `scripts/style_check.py` on anything you produce.

