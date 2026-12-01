"""Weekly matchup packets — one dossier directory per matchup.

Layout:

    editorial/<season>/<league>/week-<NN>/
        generated/week.json                     queue summary (regenerated)
        matchups/<slug>/
            commissioner_notes.md               Jonathan's, created once, never overwritten
            draft.md                            Jonathan writes (Claude Code proposes
                                                into the issue's proposals/ folder)
            generated/                          regenerated every build
                data.json  analytics.json  history.md  story_memory.md
                angles.md  evidence.json  AUTHORING.md

AUTHORING.md requires reading the authoritative my-writing-style skill before
writing and separates FACT / COMPUTED METRIC / CONFIRMED EDITORIAL LORE /
ARCHIVE CALLBACK / COMMISSIONER NOTE / EDITORIAL INFERENCE / UNVERIFIED.
"""
from __future__ import annotations

import json
from pathlib import Path

from leaguepage.adp import load_adp_for_league
from leaguepage import request_memo
from leaguepage.config import EDITORIAL_DIR, League
from leaguepage.draft_analysis import analyze_league_draft
from leaguepage.editorial import load_coalitions, load_managers
from leaguepage.matchup_analysis import analyze_week
from leaguepage.matchup_angles import generate_angles
from leaguepage.prose import ROUGH_DRAFT_MARKER  # noqa: F401  (re-exported)
from leaguepage.matchup_interest import (
    WORD_TARGETS, author_matchup_stakes, classify, competitive_importance,
    recommend_prominence, story_value,
)
from leaguepage.storage import Storage, utcnow_iso
from leaguepage.story_memory import story_memory_for_matchup

WRITING_SKILL = ".claude/skills/my-writing-style/SKILL.md"
# How Jonathan edits Claude's previews, distilled from his own edits. Read
# after the skill; the skill still controls where the two differ.
CTP_VOICE_DELTA = "editorial/style/CTP_VOICE_DELTA.md"
CTP_MAX_PARAGRAPHS = 3

# The shape every Common Tactical Picture preview takes. One copy, so the
# packet brief and the tests read the same words.
CTP_CONTRACT = f"""## Common Tactical Picture contract (binding)

- **No heading.** The page prints one above every preview from the synced
  standings: `TEAM (GM; RECORD) vs. TEAM (GM; RECORD)`. A heading in the
  prose would print twice.
- **No odds.** The heading has a `|| 45:55` slot for win probability, and
  this product has no head-to-head model to fill it (the playoff odds in
  team analytics answer a different question). Never write a percentage,
  a split or a favorite-by-N; that would be a number invented to look
  like a model.
- **At most {CTP_MAX_PARAGRAPHS} paragraphs.** Stop at two when two carry it.
  No fourth paragraph, no closing verdict or prediction line.
  1. **Exactly one sentence**: what this matchup is about.
  2. Last week, debriefed: the result and why it went that way.
  3. This week's pressure point: the one decision, injury or lineup call
     that decides it.
- **Once the season has started, work in this order:** last week's result,
  lineup decisions, bench production, injuries, waiver and trade reactions,
  older roster decisions, this week's pressure point. The draft is
  background; use it only where a current decision traces straight back
  to it.
- **Managers by callsign, or "they".** Never assume a manager's pronouns.
- **Every week has an editorial point of view.** When the brief names a
  Weekly CTP theme, this preview carries its own riff on it, planned with
  the whole week's package in view. The facts choose the story; the theme
  shapes how it is told. Where the evidence does not support the theme,
  touch it lightly and tell the stronger story. It never adds a paragraph,
  a heading or a closing line, and across the week no two previews share
  a joke, a metaphor, an opening construction or the theme's name.
- Read `{CTP_VOICE_DELTA}` after the skill: it records what Jonathan
  changes when he edits these.
"""


def week_dir(league: League, season: str, week: int, base_dir: Path | None = None) -> Path:
    return (base_dir or EDITORIAL_DIR) / season / league.slug / f"week-{week:02d}"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _history_md(matchup: dict, all_time: dict | None = None,
                names: dict[int, str | None] | None = None) -> str:
    """These two teams' meetings: this season, then every stored season.

    `all_time` is league_history.matchup_history for the pair; it matches
    the two managers across seasons, so an earlier season's meeting counts
    whatever team names or roster numbers they had then.
    """
    names = names or {}
    a, b = (t["roster_id"] for t in matchup["teams"])

    def nm(rid):
        return names.get(rid) or f"Roster {rid}"

    def score(m):
        pa, pb = m["points"].get(a, 0.0), m["points"].get(b, 0.0)
        won = nm(m["winner"]) if m.get("winner") else "tie"
        return f"{nm(a)} {pa:.2f}, {nm(b)} {pb:.2f} (won by {won})"

    lines = [f"# History — {matchup['matchup_slug']}", "", "## This season", ""]
    h2h = matchup.get("h2h") or {}
    if h2h.get("meetings"):
        rec = h2h["record"]
        lines.append(f"- Record this season: {nm(a)} {rec.get(a, 0)}, {nm(b)} {rec.get(b, 0)}")
        for m in h2h["meetings"]:
            lines.append(f"- Week {m['week']}: {score(m)}")
    else:
        lines.append("- They have not met yet this season.")

    lines += ["", "## Every season on Sleeper", ""]
    meetings = (all_time or {}).get("meetings") or []
    if not meetings:
        lines.append("- No prior meetings in any synced season. Do not invent any.")
    else:
        rec = all_time["record"]
        ties = all_time.get("ties") or 0
        seasons = all_time.get("seasons") or []
        span = f"{seasons[0]}-{seasons[-1]}" if len(seasons) > 1 else seasons[0]
        lines.append(f"- All-time head-to-head ({len(meetings)} meetings, {span}): "
                     f"{nm(a)} {rec.get(a, 0)}, {nm(b)} {rec.get(b, 0)}"
                     + (f", {ties} tied" if ties else ""))
        lines.append("- Matched by Sleeper account, so a meeting counts for these two")
        lines.append("  managers whatever their teams were called that season. The median")
        lines.append("  game is not a meeting and is not in this record.")
        for m in meetings:
            kind = "" if m["kind"] == "regular" else f", {m['kind']}"
            lines.append(f"- {m['season']} week {m['week']}{kind}: {score(m)} (`{m['evidence']}`)")
    lines += ["", "League-wide records, streaks and season finishes: "
              "`../../../generated/league_history.md`.", ""]
    return "\n".join(lines)


def _story_memory_md(sm: dict) -> str:
    lines = ["# Story Memory — the allowed editorial-memory set", "",
             f"Scoping rule: {sm['scoping_rule']}", ""]
    lines.append("## Archive callbacks (ranked; prefer the one strong callback)")
    if sm["callbacks"]:
        for c in sm["callbacks"]:
            flags = []
            if c["cross_league"]:
                flags.append("CROSS-LEAGUE (explicitly approved)")
            if c["date_unreliable"]:
                flags.append("dating not high-confidence: no date-specific claims")
            if c["prior_reuse"]:
                flags.append(f"already used {c['prior_reuse']}x this season")
            lines.append(f"- [{c['strength']}] '{c['matched_term']}' in {c['title']} "
                         f"({c['source_league']} {c['season'] or '????'}"
                         + (f" wk{c['week']}" if c["week"] else "") + f", {c['evidence']})"
                         + (f" [{'; '.join(flags)}]" if flags else ""))
            lines.append(f"  - snippet: {c['snippet']}")
    else:
        lines.append("- None. This matchup gets no archive callbacks; do not fabricate history.")
    lines.append("")
    lines.append("## Tracked takes involving these teams")
    if sm["takes"]:
        for t in sm["takes"]:
            lines.append(f"- take:{t['take_id']} [{t['status']}] \"{t['quote']}\" (subject {t['subject']})")
    else:
        lines.append("- None.")
    lines.append("")
    lines.append("## Award history")
    for a in sm["awards"] or []:
        lines.append(f"- {a['workflow']}: {a['award_key']} -> {a['winner']}")
    if not sm["awards"]:
        lines.append("- None.")
    lines.append("")
    lines.append("## Recurring bits (confirmed manager metadata)")
    for b in sm["recurring_bits"] or []:
        sens = f" [{b['sensitivity']}]" if b["sensitivity"] != "fair_game" else ""
        lines.append(f"- {b['team_slug']}: {b['bit']}{sens} ({b['evidence']})")
    if not sm["recurring_bits"]:
        lines.append("- None recorded.")
    lines.append("")
    return "\n".join(lines)


def _angles_md(angles: list[dict], state: dict | None) -> str:
    selected = (state or {}).get("selected_angle_id")
    custom = (state or {}).get("custom_angle")
    lines = ["# Story angles (rule-generated premises; commissioner decides)", ""]
    if custom:
        lines += ["## COMMISSIONER CUSTOM ANGLE (controls)", f"> {custom}", ""]
    for a in angles:
        mark = " ← SELECTED" if a["angle_id"] == selected else ""
        lines.append(f"## [{a['strength']}] {a['title']}{mark}")
        lines.append(f"- angle_id: `{a['angle_id']}` · family: {a['family']}")
        lines.append(f"- premise: {a['premise']}")
        lines.append(f"- why it fits: {a['why']}")
        if a.get("callback"):
            lines.append(f"- optional callback: {a['callback']['title']} ({a['callback']['evidence']})")
        for w in a["collision_warnings"]:
            lines.append(f"- RECENTLY USED: {w}")
        lines.append(f"- evidence: {', '.join('`' + e + '`' for e in a['evidence'])}")
        lines.append("")
    return "\n".join(lines)


def phase_of(matchup: dict) -> str:
    """"preview" before the games, "result" once real points exist. The issue
    is one artefact that evolves; there is no separate recap workflow, so the
    brief has to change what it asks for as evidence arrives."""
    pts = [t.get("points") for t in matchup.get("teams", [])]
    return "result" if any(p for p in pts if p) else "preview"


def _result_block(matchup: dict) -> str:
    """The result, plus the honest limit on what it licenses. Postgame briefs
    that let a writer assert causation are worse than no brief."""
    a, b = matchup["teams"]

    def nm(t):
        return t.get("display_name") or t.get("team_name") or t["team_slug"]

    winner, loser = (a, b) if (a.get("points") or 0) >= (b.get("points") or 0) else (b, a)
    margin = abs((a.get("points") or 0) - (b.get("points") or 0))
    return "\n".join([
        "## RESULT (this matchup has been played)",
        "",
        f"- Final: {nm(winner)} {winner.get('points'):g}, {nm(loser)} {loser.get('points'):g}"
        f" (margin {margin:g}).",
        "- Write the RESULT, not the preview. The angles below were built before",
        "  the games; use one only where the result actually bears it out, and say",
        "  so plainly when the result went against the premise.",
        "- **Do not claim causation.** 'The matchup was decided by X' needs X in",
        "  the data. 'Team A lost despite its receivers scoring 54.2' is supportable;",
        "  'Team A lost BECAUSE of its running backs' usually is not.",
        "",
    ])


def _authoring_md(league: League, matchup: dict, scored: dict, state: dict | None,
                  angles: list[dict], notes_text: str, theme_block: str = "") -> str:
    prominence = (state or {}).get("prominence_override") or scored["recommended_prominence"]
    words = WORD_TARGETS[prominence]
    selected_id = (state or {}).get("selected_angle_id")
    custom = (state or {}).get("custom_angle")
    selected = next((a for a in angles if a["angle_id"] == selected_id), None)
    if custom:
        angle_txt = f"COMMISSIONER CUSTOM ANGLE (controls):\n> {custom}"
    elif selected:
        angle_txt = (f"SELECTED: {selected['title']} ({selected['angle_id']})\n"
                     f"> {selected['premise']}")
    else:
        angle_txt = ("No angle selected yet. Either wait for the commissioner, or draft "
                     "from the strongest non-colliding angle in angles.md and say which "
                     "you used at the top of the draft.")
    revisions = (state or {}).get("revision_requests")
    if isinstance(revisions, str):
        try:
            revisions = json.loads(revisions)
        except Exception:
            revisions = [revisions]
    rev_txt = "\n".join(f"- {r}" for r in (revisions or [])) or "- none"
    tags = ", ".join(scored["tags"]) or "none"
    phase = phase_of(matchup)
    deliverable = ("the result write-up at its target length"
                   if phase == "result" else "the preview at its target length")
    ask = ("write the full result write-up (not an outline)" if phase == "result"
           else "write the full preview (not an outline)")
    result_block = _result_block(matchup) if phase == "result" else ""
    return f"""# AUTHORING — {matchup['matchup_slug']} ({league.display_name} {matchup['season']} week {matchup['week']})

<!-- phase: {phase} -->

**Before writing a word: read `{WRITING_SKILL}` (the authoritative
`my-writing-style` skill) and follow it.** This workflow is Jonathan's
explicit drafting request, so {ask}, aiming
for 80% finished. Newsletter register. League theme: {league.subtitle}.

{theme_block}
{result_block}{CTP_CONTRACT}
## Assignment

- Prominence: **{prominence}** — target {words} words, in at most {CTP_MAX_PARAGRAPHS} paragraphs.
- Editorial tags: {tags}
- {angle_txt}
- Revision requests from the commissioner (address all):
{rev_txt}

## Commissioner notes (verbatim)

{notes_text.strip() or '(none)'}

## Where to look

`research.md` is the reporting: who decides it, who might not play, what
each side has to get past, what they just did and could still do, and what
is on the record against them. It is PRIVATE — it is his research, and none
of it reaches a reader except where the prose says it in his own words.
Byes and this product's own projections are not in it; never infer either.

`cross_source.md` beside it is the outside evidence for these two rosters:
Fantasy Bot's season-long read of this league, the DFS market's view of
this week in DraftKings scoring, and the places they disagree with each
other or with the box score. It states its own freshness, and says so
plainly when a source is stale or missing. Publish the implication, never
the dashboard.

## Provenance classes in this packet — what each may support

- **FACT** (`data.json`, `history.md`, and the week's
  `../../../generated/league_history.md`: every Sleeper season this league
  has, with all-time records, streaks and record book): state freely,
  phrased with its source.
- **COMPUTED METRIC** (`analytics.json` components): state with its basis; the
  interest scores themselves are editorial heuristics, never "objective".
- **CONFIRMED EDITORIAL LORE** (`story_memory.md` recurring bits, coalition
  facts): usable as fact.
- **ARCHIVE CALLBACK** (`story_memory.md` callbacks): quote/attribute to the
  source issue; respect date-reliability and cross-league flags.
- **COMMISSIONER NOTE**: his voice; may be stated as his position.
- **EDITORIAL INFERENCE** (angles, premises): suggestions, never facts.
- **UNVERIFIED / DO NOT ASSERT**: anything not in this packet, plus everything
  the manager-context BANNED lists name. If it is not here, it does not exist.

## Rules

- Facts come from this packet; you supply the angle, structure, and prose.
- `unavailable` in data.json lists what the data cannot support (projections,
  preseason records). Absence is stated or worked around, never papered over.
- No fabricated smack talk, no invented motivation, no faux broadcaster copy.
- A prediction only if this issue's workflow calls for one.
- Sweep per the skill for em-dashes and the entire negated-parallel family,
  then run: `.venv/Scripts/python.exe scripts/style_check.py <draft>`.

## Deliverable

A matchup preview is Commissioner-written. What you write is a suggestion he
reads beside his own box on the Desk, never the preview itself, so it goes
to the issue's proposals folder and not to `draft.md`:

Write `../../../proposals/matchup--{matchup["matchup_slug"]}.md`, starting with:

    <!-- {ROUGH_DRAFT_MARKER} -->

then {deliverable}. Log the angle/frame/callback you used
at the end of the file as an HTML comment for the usage tracker, e.g.:

    <!-- usage: angle={selected_id or 'chosen-angle-id'} frame=<family> callback=<evidence-ref-or-none> joke_family=<lane-or-none> -->
"""


def _package_row(storage: Storage, league: League, scored: dict,
                 state: dict | None) -> dict:
    """One matchup as the package brief lists it: the heading the page will
    print, and what the packet already decided about it."""
    from leaguepage.issue_builder import ctp_header
    from leaguepage.team_names import resolve_public_names

    matchup = scored["matchup"]
    names = {rid: v["name"] or f"Roster {rid}"
             for rid, v in resolve_public_names(storage, league).items()}
    a, b = matchup["teams"]
    selected = next((x for x in scored["angles"]
                     if x["angle_id"] == (state or {}).get("selected_angle_id")), None)
    angle = ((state or {}).get("custom_angle")
             or (selected["title"] if selected else None))
    return {
        "slug": matchup["matchup_slug"],
        "heading": ctp_header((names.get(a["roster_id"], a.get("display_name", "")), a.get("record")),
                              (names.get(b["roster_id"], b.get("display_name", "")), b.get("record"))),
        "prominence": (state or {}).get("prominence_override")
                      or scored["recommended_prominence"],
        "tags": scored["tags"],
        "angle": angle,
    }


def _last_week_lines(storage: Storage, league: League, week: int,
                     analysis: dict) -> list[str]:
    """The last COMPLETED week's headline numbers, as evidence lines.

    Week N's issue is written before week N is played, and a partly played
    week reads as played to the analysis layer, so the evidence for
    suggesting a theme comes from week N-1 only.
    """
    if week < 2:
        return []
    try:
        from leaguepage.team_names import resolve_public_names
        from leaguepage.week_leaders import week_leaders

        names = {rid: v["name"] or f"Roster {rid}"
                 for rid, v in resolve_public_names(storage, league).items()}
        slugs = {rid: t.get("team_slug") for rid, t in analysis["teams"].items()}
        rows = week_leaders(storage, league, week - 1, names, slugs)
    except Exception:                                   # noqa: BLE001
        # Advisory evidence; a brief without it is still a brief.
        return []
    return [f"{r['label']}: {r['team']}, {r['value']}"
            + (f" ({r['detail']})" if r.get("detail") else "") for r in rows]


def _research_md(storage: Storage, league: League, season: str, week: int,
                 slug: str) -> str:
    """The Desk's writing brief for this matchup, as a file in the packet."""
    from leaguepage.ghost_briefs import brief_for_section

    brief = brief_for_section(storage, league, season, f"week-{week:02d}",
                              f"matchup:{slug}", week)
    return (f"# Research — {slug}\n\n"
            "PRIVATE. Reporting for the Commissioner, not copy. Nothing here\n"
            "publishes except where he writes it into his own prose.\n\n"
            "```\n" + (brief.get("text") or "(none)") + "\n```\n")


@request_memo.cached(lambda storage, league, week:
                     (request_memo.db_of(storage), league.slug, int(week)))
def compute_week(storage: Storage, league: League, week: int) -> dict | None:
    """Everything the Desk and the packet writer need, computed in memory:
    {analysis, scored: [{matchup, story_memory, competitive_importance,
    story_value, tags, angles, state, recommended_prominence}]}."""
    managers = load_managers()
    coalitions = load_coalitions()
    analysis = analyze_week(storage, league, week, managers=managers)
    if analysis is None:
        return None
    season = analysis["season"]

    # draft-derived construction context (optional, used for contrast angles)
    draft_context: dict = {}
    draft_analysis = analyze_league_draft(storage, league, managers=managers,
                                          adp=load_adp_for_league(league))
    if draft_analysis:
        draft_context = {t["team_slug"]: {"early_rounds_positions": t["early_rounds_positions"]}
                         for t in draft_analysis["teams"]}

    from leaguepage import matchup_identity

    states = storage.list_matchup_states(league.slug, season, week)
    scored_matchups = []
    for matchup in analysis["matchups"]:
        key = matchup_identity.key_of_matchup(week, matchup)
        matchup["key"] = key
        state = states.get(key) if key else None
        # The row owns the slug. `analyze_week` recomputes one from today's
        # Sleeper team names, and a manager renaming his team moved it out
        # from under a 50-revision published draft. Once a game has a row,
        # its research directory and prose key are the row's, however the
        # team is called this week. Nothing is written here: rows are
        # minted only when something is written about the game.
        if state and state.get("slug"):
            matchup["matchup_slug"] = state["slug"]
        sm = story_memory_for_matchup(storage, league.slug, season, matchup, managers)
        ci = competitive_importance(matchup, analysis)
        sv = story_value(matchup, coalitions=coalitions, story_memory=sm,
                         draft_context=draft_context,
                         commissioner_flagged=bool((state or {}).get("angle_note")))
        tags = classify(matchup, ci, sv, analysis)
        angles = generate_angles(storage, matchup, sm, coalitions=coalitions,
                                 draft_context=draft_context)
        entry = {
            "matchup": matchup, "story_memory": sm, "competitive_importance": ci,
            "story_value": sv, "tags": tags, "angles": angles, "state": state,
        }
        # The author does not headline his own newsletter without stakes.
        if league.author_roster_id and any(
                t["roster_id"] == league.author_roster_id for t in matchup["teams"]):
            has_stakes, why = author_matchup_stakes(matchup, analysis)
            if not has_stakes:
                entry["feature_blocked"] = (
                    "the author's own matchup, held out of FEATURE: " + why)
            else:
                entry["author_stakes"] = why
        scored_matchups.append(entry)
    recommend_prominence(scored_matchups)
    return {"analysis": analysis, "scored": scored_matchups}


# Where a preview stands, read off the facts rather than a stored word.
# `matchup_state.status` carried eight values, publication never advanced
# it, two of the eight were never written, and the public board stopped
# reading it. What the Desk needs to say is answerable from the draft and
# the Commissioner's intent: nothing written yet; an angle chosen and
# nothing written (Claude Code's queue); a rough draft; his words.
UNWRITTEN = "unwritten"
READY_TO_DRAFT = "ready_to_draft"
ROUGH = "rough"
WRITTEN = "written"
STAGES = (UNWRITTEN, READY_TO_DRAFT, ROUGH, WRITTEN)


def matchup_stage(state: dict | None, draft: str | None) -> str:
    """One of STAGES for a preview, from its intent row and its draft."""
    if draft and draft.strip():
        return ROUGH if ROUGH_DRAFT_MARKER in draft else WRITTEN
    if (state or {}).get("selected_angle_id") or (state or {}).get("custom_angle"):
        return READY_TO_DRAFT
    return UNWRITTEN


def build_weekly_packet(
    storage: Storage,
    league: League,
    week: int,
    *,
    base_dir: Path | None = None,
) -> Path | None:
    computed = compute_week(storage, league, week)
    if computed is None:
        return None
    analysis = computed["analysis"]
    scored_matchups = computed["scored"]
    season = analysis["season"]
    root = week_dir(league, season, week, base_dir)

    # The week's CTP theme, read once for every brief. Private research:
    # it lands only in gitignored generated/ files.
    from leaguepage import ctp_theme

    issue_key = f"week-{week:02d}"
    theme_rec = ctp_theme.read(league, season, issue_key, base_dir)
    recent_themes = ctp_theme.recent(league, season, issue_key, base_dir)
    # Riffs only for the theme they were planned for, and only for this
    # week's real matchups: a heading naming anything else is not a plan.
    planned = ctp_theme.plan_state(
        league, season, issue_key, theme_rec["theme"], base_dir,
        {s["matchup"]["matchup_slug"] for s in scored_matchups})
    from leaguepage import league_history, prose_store
    from leaguepage.team_names import resolve_public_names

    # Every stored season, read once for the week. history.md and the
    # week's league_history.md are private packet files; the public pages
    # and the interest scores still read this season only (`matchup["h2h"]`).
    games = league_history.game_log(storage, league.league_id)
    public_names = {rid: v["name"] for rid, v in resolve_public_names(storage, league).items()}
    _write(root / "generated" / league_history.FILE_NAME,
           league_history.history_md(storage, league.league_id,
                                     display_name=league.display_name,
                                     current_names=public_names, games=games))

    queue = []
    package_rows = []
    for s in scored_matchups:
        matchup, state = s["matchup"], s["state"]
        slug = matchup["matchup_slug"]
        mdir = root / "matchups" / slug
        gen = mdir / "generated"
        # The directory is about to exist under this name, so the name is
        # pinned now, before a rename on Sleeper can compute a different one.
        if state is None and matchup.get("key"):
            storage.set_matchup_state(league_slug=league.slug, season=season, week=week,
                                      roster_ids=[t["roster_id"] for t in matchup["teams"]],
                                      slug=slug)
            state = s["state"] = storage.get_matchup_state(
                league_slug=league.slug, season=season, week=week,
                roster_ids=[t["roster_id"] for t in matchup["teams"]])

        notes_path = mdir / "commissioner_notes.md"
        if not notes_path.exists():
            _write(notes_path, f"# Commissioner notes — {slug}\n\n(none yet)\n")
        notes_text = notes_path.read_text(encoding="utf-8")

        _write(gen / "data.json", json.dumps(s["matchup"], indent=1, ensure_ascii=False))
        _write(gen / "analytics.json", json.dumps({
            "competitive_importance": s["competitive_importance"],
            "story_value": s["story_value"],
            "tags": s["tags"],
            "recommended_prominence": s["recommended_prominence"],
            "prominence_override": (state or {}).get("prominence_override"),
            "score_disclaimer": "Interest scores are editorial heuristics with visible "
                                "components; they are not objective measurements.",
        }, indent=1, ensure_ascii=False))
        rid_a, rid_b = (t["roster_id"] for t in matchup["teams"])
        all_time = league_history.matchup_history(storage, league.league_id, rid_a, rid_b,
                                                  week - 1, games)
        _write(gen / "history.md", _history_md(matchup, all_time, public_names))
        # The same research the Desk card shows him, so a Claude Code
        # session drafting from the packet is working from what he read.
        _write(gen / "research.md", _research_md(storage, league, season, week, slug))
        _write(gen / "story_memory.md", _story_memory_md(s["story_memory"]))
        _write(gen / "angles.md", _angles_md(s["angles"], state))
        all_refs = sorted({
            e for e in matchup["evidence"]
        } | {e for a in s["angles"] for e in a["evidence"]}
          | {c["evidence"] for c in s["story_memory"]["callbacks"]}
          | {f"take:{t['take_id']}" for t in s["story_memory"]["takes"]})
        _write(gen / "evidence.json", json.dumps({"references": all_refs}, indent=1))
        _write(gen / "AUTHORING.md",
               _authoring_md(league, matchup, s, state, s["angles"], notes_text,
                             ctp_theme.matchup_block(theme_rec, recent_themes,
                                                     planned["riffs"].get(slug),
                                                     planned["stale_for"])))

        repo = prose_store.repository(base_dir=root.parent.parent.parent)
        draft_key = prose_store.ProseKey.matchup(league.slug, season,
                                                 f"week-{week:02d}", slug)
        has_draft = repo.exists(draft_key)
        package_rows.append({**_package_row(storage, league, s, state),
                             "written": has_draft})
        stage = matchup_stage(state, repo.get(draft_key).text if has_draft else None)
        queue.append({
            "matchup_slug": slug,
            "key": matchup.get("key"),
            "teams": [t["team_slug"] for t in matchup["teams"]],
            "recommended_prominence": s["recommended_prominence"],
            "prominence_override": (state or {}).get("prominence_override"),
            "competitive_importance": s["competitive_importance"]["score"],
            "story_value": s["story_value"]["score"],
            "tags": s["tags"],
            "selected_angle_id": (state or {}).get("selected_angle_id"),
            "custom_angle": bool((state or {}).get("custom_angle")),
            "stage": stage,
            "has_draft": has_draft,
        })

    # Who rosters whom, for the sections outside CTP whose prose must say so.
    from leaguepage import cross_source, dfs_lab, fantasy_bot, ownership

    _write(root / "generated" / ownership.FILE_NAME,
           ownership.ownership_md(league, ownership.ownership_table(storage, league)))

    # The outside sources, read once for the week. Both may be absent: the
    # brief then says UNAVAILABLE and the week is drafted without them.
    fb_state = fantasy_bot.load(league, season, week, storage=storage)
    dfs_state = dfs_lab.load(season, week)
    seen = cross_source.observations(storage, league, season, week,
                                     fb=fb_state, dfs=dfs_state)
    _write(root / "generated" / cross_source.FILE_NAME,
           cross_source.brief_block(fb_state, dfs_state, seen,
                                    caveats=fantasy_bot.caveats(fb_state)))
    for s in scored_matchups:
        sides = [t["roster_id"] for t in s["matchup"]["teams"]]
        mine = [o for o in seen if o.roster_id in set(sides)]
        _write(root / "matchups" / s["matchup"]["matchup_slug"] / "generated" / "cross_source.md",
               cross_source.evidence_block(storage, league, season, week,
                                           fb=fb_state, dfs=dfs_state,
                                           roster_ids=sides, found=mine,
                                           caveats=fantasy_bot.caveats(fb_state)))
    _write(root / "generated" / ctp_theme.PACKAGE_NAME,
           ctp_theme.package_md(league, season, week, theme_rec, recent_themes,
                                package_rows, _last_week_lines(storage, league,
                                                               week, analysis),
                                planned["stale_for"]))
    _write(root / "generated" / "week.json", json.dumps({
        "generated_at": utcnow_iso(),
        "league": league.slug, "season": season, "week": week,
        "weeks_played": analysis["weeks_played"],
        "queue": queue,
    }, indent=1, ensure_ascii=False))
    return root
