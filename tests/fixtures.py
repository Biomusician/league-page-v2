"""Synthetic league/draft builders — no network, deterministic."""
from __future__ import annotations


def save_section(client, edit_base, section, text, **extra):
    """Save prose the way the Desk's own client does.

    Read what is stored, then write against that version. Saves are
    version-guarded, so a test that means to edit an existing section has
    to say which one it is editing, exactly as a browser does.
    """
    state = client.get(f"{edit_base}/section-state",
                       params={"section": section}).json()
    body = {"section": section, "text": text,
            "expected_version": state.get("version"), **extra}
    return client.post(f"{edit_base}/save", json=body)

from leaguepage.adp import ADPSource
from leaguepage.config import League

POSITIONS = ["RB", "WR", "QB", "TE", "WR", "RB"]
NFL_TEAMS = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]

TEST_LEAGUE = League(
    slug="testleague", display_name="TEST LEAGUE", league_id="TEST123",
    theme="disco", subtitle="Synthetic", adp_source="",
)


def player_name(i: int) -> str:
    return f"Player Number{i}"


def league_payload(league: League, teams: int, season: str = "2026", status: str = "in_season",
                   playoff_week_start: int = 15, playoff_teams: int = 6,
                   median_game: bool = False) -> dict:
    # `median_game` is Sleeper's league_average_match. Every fixture league
    # left it off, so derived records and Sleeper's counters agreed by
    # construction and the whole suite was blind to a format Disco plays.
    return {
        "league_id": league.league_id,
        "name": league.display_name.title(),
        "season": season,
        "status": status,
        "total_rosters": teams,
        "roster_positions": ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "BN", "BN", "BN"],
        "scoring_settings": {"rec": 0.5, "pass_td": 4.0},
        "settings": {"playoff_week_start": playoff_week_start,
                     "playoff_teams": playoff_teams,
                     "league_average_match": 1 if median_game else 0},
    }


def populate_league(
    storage,
    league: League = TEST_LEAGUE,
    *,
    teams: int = 10,
    rounds: int = 3,
    picks: str = "complete",     # complete | partial | none
    co_managed_roster: int | None = None,
    season: str = "2026",
    playoff_week_start: int = 15,
    median_game: bool = False,
) -> dict:
    """Create league + users + rosters + one draft (snake). Returns draft dict."""
    storage.save_league(league.league_id,
                        league_payload(league, teams, season,
                                       playoff_week_start=playoff_week_start,
                                       median_game=median_game))
    users = []
    rosters = []
    for i in range(1, teams + 1):
        users.append({
            "user_id": f"u{i}", "display_name": f"Manager{i}",
            "metadata": {"team_name": f"Team {i}"},
        })
        roster = {"roster_id": i, "owner_id": f"u{i}"}
        if co_managed_roster == i:
            users.append({"user_id": f"u{i}co", "display_name": f"CoManager{i}", "metadata": {}})
            roster["co_owners"] = [f"u{i}co"]
        rosters.append(roster)
    storage.save_league_users(league.league_id, users)
    storage.save_rosters(league.league_id, rosters)

    draft = {
        "draft_id": f"D-{league.league_id}",
        "league_id": league.league_id,
        "season": season,
        "status": "complete" if picks == "complete" else ("drafting" if picks == "partial" else "pre_draft"),
        "type": "snake",
        "settings": {"rounds": rounds},
    }
    storage.save_draft(draft)

    if picks != "none":
        total = teams * rounds
        if picks == "partial":
            total = teams * rounds // 2
        rows = []
        for pick_no in range(1, total + 1):
            rnd = (pick_no - 1) // teams + 1
            idx = (pick_no - 1) % teams
            slot = idx + 1 if rnd % 2 == 1 else teams - idx  # snake
            rows.append({
                "pick_no": pick_no,
                "round": rnd,
                "draft_slot": slot,
                "roster_id": slot,
                "player_id": f"p{pick_no}",
                "picked_by": f"u{slot}",
                "metadata": {
                    "first_name": "Player",
                    "last_name": f"Number{pick_no}",
                    "position": POSITIONS[pick_no % len(POSITIONS)],
                    "team": NFL_TEAMS[pick_no % len(NFL_TEAMS)],
                },
            })
        storage.save_draft_picks(draft["draft_id"], rows)
    return draft


def add_players(storage, players: dict[str, tuple[str, str, int]]) -> None:
    """players: pid -> (full name, position, search_rank)."""
    storage.save_players({
        pid: {"full_name": name, "first_name": name.split()[0],
              "last_name": name.split()[-1], "position": pos,
              "team": "AAA", "status": "Active", "search_rank": rank}
        for pid, (name, pos, rank) in players.items()
    })


def default_pairs(teams: int) -> list[tuple[int, int]]:
    return [(i, i + 1) for i in range(1, teams + 1, 2)]


def populate_matchups(
    storage,
    league: League = TEST_LEAGUE,
    *,
    week: int,
    teams: int = 10,
    pairs: list[tuple[int, int]] | None = None,
    scores: dict[int, float] | None = None,
    players_points: dict[int, dict[str, float]] | None = None,
    starters: dict[int, list[str]] | None = None,
) -> None:
    """Write one week of matchup rows. scores omitted/0 = unplayed week."""
    rows = []
    for mid, (a, b) in enumerate(pairs or default_pairs(teams), start=1):
        for rid in (a, b):
            rows.append({
                "roster_id": rid,
                "matchup_id": mid,
                "points": (scores or {}).get(rid, 0.0),
                "starters": (starters or {}).get(rid, []),
                "players_points": (players_points or {}).get(rid, {}),
            })
    storage.save_matchups(league.league_id, week, rows)


def set_records(storage, league: League = TEST_LEAGUE, records: dict[int, tuple] | None = None) -> None:
    """records: roster_id -> (wins, losses, fpts). Rewrites roster settings."""
    rosters = storage.get_rosters(league.league_id)
    for r in rosters:
        if r["roster_id"] in (records or {}):
            w, l, fpts = records[r["roster_id"]]
            r["settings"] = {"wins": w, "losses": l, "ties": 0,
                             "fpts": int(fpts), "fpts_decimal": int(round((fpts % 1) * 100))}
    storage.save_rosters(league.league_id, rosters)


def make_adp(entries: dict[int, float], teams: int = 10, rounds: int = 3) -> ADPSource:
    """Reference ranks for synthetic players. entries maps pick_no -> rank;
    unlisted players get rank == their pick_no (delta 0); a pick_no mapped to
    None is deliberately absent from the source (unmatched)."""
    players = []
    for pick_no in range(1, teams * rounds + 1):
        rank = entries.get(pick_no, float(pick_no))
        if rank is None:
            continue
        players.append({
            "name": player_name(pick_no),
            "position": POSITIONS[pick_no % len(POSITIONS)],
            "team": NFL_TEAMS[pick_no % len(NFL_TEAMS)],
            "rank": rank,
        })
    return ADPSource(
        source_key="test_ref", source_name="Test Reference Ranks", kind="test",
        scoring_format="half_ppr", retrieved_at="2026-08-29T00:00:00", note="",
        players=players,
    )


def approve(storage, *, league_slug: str, season: str, issue_key: str,
            module_key: str, base_dir=None, **extra):
    """Approve a module the way the Desk does: with a signature.

    A bare `approved=1` is the record of a click and says nothing about
    the current text, so on its own it no longer counts as approval.
    Fixtures that want an approved module want this.
    """
    from leaguepage.config import get_league
    from leaguepage.issue_builder import module_signature, module_states

    league = get_league(league_slug)
    week = (int(issue_key.removeprefix("week-"))
            if issue_key.startswith("week-") else None)
    kinds = {m["module_key"]: m["kind"]
             for m in module_states(storage, league, season, issue_key,
                                    week=week, base_dir=base_dir)}
    storage.set_issue_module(
        league_slug=league_slug, season=season, issue_key=issue_key,
        module_key=module_key, approved=1,
        approved_sha=module_signature(storage, league, season, issue_key,
                                      module_key, kinds.get(module_key, "section"),
                                      week, base_dir=base_dir),
        **extra)


def real_pages(dist) -> list:
    """Every built page a reader can land on and read.

    The archive's old /archive/a<id>/ addresses are kept as redirect stubs,
    because those links are in a group chat and the ids moved. A stub is a
    forwarding address, not a page: it has no nav, no h1 and no description,
    and the "every page must..." contracts are about pages."""
    return [p for p in sorted(dist.rglob("*.html"))
            if 'http-equiv="refresh"' not in p.read_text(encoding="utf-8")]
