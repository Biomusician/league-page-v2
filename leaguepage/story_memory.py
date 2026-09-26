"""Story Memory retrieval — the allowed editorial-memory set per matchup.

Hard scoping rule (from Jonathan): league memory stays in its league. A Disco
gag never reaches Surfeit copy merely because the same person plays in both,
and vice versa. Cross-league archive material is retrievable ONLY for a
manager whose entry sets `allow_cross_league_callbacks: true` — an explicit
commissioner marking, and even then the source league is labeled.

Callback ranking favors one strong callback over several weak ones:
relevance (FTS rank order), dating confidence, prior-reuse count (from the
editorial_usage log), and league scope. Issues without high dating confidence
are excluded from date-sensitive claims by marking them 'date_unreliable'.
"""
from __future__ import annotations

from leaguepage import evidence
from leaguepage.editorial import confirmed_aliases
from leaguepage.storage import Storage

# league slug -> archive league slugs that count as the SAME league's memory
ARCHIVE_SCOPE = {
    "disco": ["disco"],
    "surfeit": ["surfeit"],
    # "daddy" is Big Daddy AF's archive; it belongs to neither current league
}


# A callsign shorter than this matches English words in a case-blind
# full-text index ("POP", "HOP", "DIP"), so a hit for one is confirmed
# against the issue body as a whole word, case-sensitive, before it counts.
SHORT_TERM = 4


def _search_terms(team: dict, managers: dict[str, dict]) -> list[tuple[str, dict]]:
    """(term, manager_entry) pairs: confirmed aliases, the team's public
    name, and the callsign the public name carries in parentheses.

    Only seven of twenty-two managers have a confirmed alias, and the full
    public name ("Boutte QBs (DIP)") never occurs as a phrase in a
    newsletter that called him DIP for six seasons. Six of twelve Disco
    rosters got no callback at all this way while seventeen to forty-two
    archive issues name each of them. The callsign is self-published, so
    it is a term the archive may be asked for.
    """
    from leaguepage.ownership import split_public_name

    terms: list[tuple[str, dict]] = []
    seen: set[str] = set()

    def add(term: str | None, m: dict) -> None:
        t = (term or "").strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            terms.append((t, m))

    for key in team.get("manager_keys", []):
        m = managers.get(key) or {}
        for alias in confirmed_aliases(m):
            add(alias, m)
    for name in (team.get("display_name"), team.get("team_name")):
        base, callsign = split_public_name(name)
        add(base, {})
        add(callsign, {})
    return [(t, m) for t, m in terms if t and (len(t) >= SHORT_TERM or _is_callsign(t))]


def _is_callsign(term: str) -> bool:
    """A short callsign is all capitals ("POP"); a short team name is not."""
    return len(term) >= 2 and term.isupper()


def names_team(team: dict, managers: dict[str, dict], text: str) -> bool:
    """Whether `text` names the team by any term the archive is searched
    with: a short callsign exactly and in its own case, anything longer as
    a whole word in any case."""
    import re

    for term, _ in _search_terms(team, managers):
        if len(term) < SHORT_TERM:
            if _names_whole_word(term, text):
                return True
        elif re.search(rf"(?<![\w'])" + re.escape(term) + r"(?![\w'])",
                       text or "", re.I):
            return True
    return False


def _names_whole_word(term: str, body: str) -> bool:
    """A short term counts only where the body carries it exactly, as a
    word, in its own case: "hop" in a sentence is not HOP."""
    import re

    return re.search(rf"(?<![\w'])" + re.escape(term) + r"(?![\w'])", body or "") is not None


def retrieve_callbacks(
    storage: Storage,
    league_slug: str,
    teams: list[dict],
    managers: dict[str, dict],
    *,
    season: str,
    limit: int = 3,
) -> list[dict]:
    in_scope = set(ARCHIVE_SCOPE.get(league_slug, [league_slug]))
    hits: list[dict] = []
    seen: set[int] = set()
    bodies: dict[int, str] = {}
    for team in teams:
        for term, manager in _search_terms(team, managers):
            cross_ok = bool(manager.get("allow_cross_league_callbacks"))
            try:
                # Scoped in the query, not after it: the four slots are
                # this league's unless the manager allows cross-league
                # callbacks, in which case the archive as a whole answers.
                results = storage.search_archive(
                    f'"{term}"', limit=4,
                    league_slugs=None if cross_ok else tuple(sorted(in_scope)))
            except Exception:
                continue
            for h in results:
                if h["issue_id"] in seen:
                    continue
                same_league = h["league_slug"] in in_scope
                if not same_league and not cross_ok:
                    continue  # hard scoping rule
                issue = storage.get_archive_issue(h["issue_id"]) or {}
                if len(term) < SHORT_TERM and not _names_whole_word(term, issue.get("body") or ""):
                    continue  # "hop" is a verb; HOP is a manager
                seen.add(h["issue_id"])
                bodies[h["issue_id"]] = issue.get("body") or ""
                confident = (issue.get("dating_confidence") or "high") == "high"
                reuse = storage.usage_count(league_slug, season, "callback",
                                            evidence.archive_ref(h["issue_id"]))
                hits.append({
                    "issue_id": h["issue_id"],
                    "source_path": issue.get("source_path") or "",
                    "title": h["title"],
                    "source_league": h["league_slug"],
                    "season": h["season"],
                    "week": h["week"],
                    "matched_term": term,
                    "team_slug": team["team_slug"],
                    "snippet": h["snippet"],
                    "cross_league": not same_league,
                    "date_unreliable": not confident,
                    "prior_reuse": reuse,
                    "evidence": evidence.archive_ref(h["issue_id"]),
                })
    # In a matchup the callback worth a lift is one issue that names both
    # sides. Searching callsigns made every roster findable, and a line about
    # one team was scoring as a strong callback for whichever game it landed
    # in: DIP against POP, the pairing the archive actually has, fell down
    # the order behind games with one-sided hits.
    matchup = len(teams) >= 2
    for h in hits:
        h["pair"] = matchup and all(
            names_team(t, managers, bodies.get(h["issue_id"], "")) for t in teams)
    # rank: a pair first in a matchup, then unreused, date-reliable,
    # same-league; FTS order preserved within a tie
    hits.sort(key=lambda h: (matchup and not h["pair"], h["prior_reuse"],
                             h["date_unreliable"], h["cross_league"]))
    ranked = hits[:limit]
    for i, h in enumerate(ranked):
        strong = (i == 0 and not h["date_unreliable"] and h["prior_reuse"] == 0
                  and (h["pair"] or not matchup))
        h["strength"] = "strong" if strong else "supporting"
    return ranked


def retrieve_takes(storage: Storage, league_slug: str, season: str, teams: list[dict]) -> list[dict]:
    slugs = {t["team_slug"] for t in teams}
    keys = {k for t in teams for k in t.get("manager_keys", [])}
    return [
        t for t in storage.all_takes(league_slug, season)
        if t["subject"] in slugs | keys
    ]


def retrieve_awards(storage: Storage, league_slug: str, season: str, teams: list[dict]) -> list[dict]:
    slugs = {t["team_slug"] for t in teams}
    out = []
    for workflow in ("draft",):
        for key, d in storage.get_award_decisions(league_slug, season, workflow).items():
            if d.get("decision") in ("awarded", "manual") and d.get("winner") in slugs:
                out.append({"workflow": workflow, "award_key": key, "winner": d["winner"],
                            "note": d.get("note")})
    return out


def recurring_bits(teams: list[dict], managers: dict[str, dict]) -> list[dict]:
    out = []
    for team in teams:
        for key in team.get("manager_keys", []):
            m = managers.get(key) or {}
            if m.get("sensitivity") == "do_not_use":
                continue
            for bit in m.get("recurring_bits") or []:
                out.append({"team_slug": team["team_slug"], "bit": bit,
                            "sensitivity": m.get("sensitivity", "fair_game"),
                            "evidence": evidence.manager_ref(key)})
    return out


def story_memory_for_matchup(
    storage: Storage,
    league_slug: str,
    season: str,
    matchup: dict,
    managers: dict[str, dict],
) -> dict:
    teams = matchup["teams"]
    return {
        "callbacks": retrieve_callbacks(storage, league_slug, teams, managers, season=season),
        "takes": retrieve_takes(storage, league_slug, season, teams),
        "awards": retrieve_awards(storage, league_slug, season, teams),
        "recurring_bits": recurring_bits(teams, managers),
        "scoping_rule": (
            "League memory only. Cross-league material appears solely for "
            "managers explicitly marked allow_cross_league_callbacks, and is "
            "labeled with its source league."
        ),
    }
