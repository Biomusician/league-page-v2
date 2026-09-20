"""Who manages this player, in this league, right now.

Outside the Common Tactical Picture, a named NFL player carries the fantasy
manager who rosters him: `Patrick Mahomes (HOP)`. CTP is exempt because its
header already prints both teams, so a second attribution in the prose
repeats what the reader just read.

Ownership is a fact about the current synced league, so it is resolved the
way every other public identity is: player_id -> roster -> the roster's
confirmed public name, through `team_names.resolve_public_names`. Never from
prior prose, last week's roster, or a name that merely looks familiar. A
player this league does not roster is a free agent, and a roster with no
confirmed public name resolves to None so the caller fails loudly rather
than publishing "Roster 7".

Names are the weak link and are treated as such. The Sleeper players dict
has 12k rows and hundreds of shared full names, so the index is keyed by
player_id and a name lookup that matches two rostered players returns the
ambiguity instead of a winner. Evidence that carries a player_id never goes
through the name path at all.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from leaguepage.config import League
from leaguepage.names import normalize_name
from leaguepage.storage import Storage
from leaguepage.team_names import resolve_public_names

FREE_AGENT = "free agent"

# The private per-issue ownership file the briefs point at.
FILE_NAME = "ownership.md"

# `Wild SeeKats (Seebass/Kats)` -> team, callsign. The same trailing
# parenthetical `issue_builder.ctp_side` splits for the CTP header.
_CALLSIGN_TAIL = re.compile(r"^(.*?)\s*\(([^()]+)\)\s*$")


@dataclass(frozen=True)
class Owned:
    """One player as this league currently rosters him."""

    player_id: str
    name: str
    position: str
    nfl_team: str
    status: str
    roster_id: int


@dataclass(frozen=True)
class Attribution:
    """The answer to "who owns him", and how sure we are.

    `state` is one of: rostered, free_agent, ambiguous, unknown_roster.
    `label` is what the prose prints, or None when the answer is not safe
    to publish. `candidates` carries the roster ids when a name matched
    more than one rostered player.
    """

    state: str
    label: str | None
    roster_id: int | None = None
    player_id: str | None = None
    candidates: tuple[int, ...] = ()

    @property
    def printable(self) -> str | None:
        return self.label


def split_public_name(public_name: str | None) -> tuple[str, str | None]:
    """`Wild SeeKats (Seebass/Kats)` -> ("Wild SeeKats", "Seebass/Kats")."""
    m = _CALLSIGN_TAIL.match(public_name or "")
    if not m:
        return (public_name or "").strip(), None
    return m.group(1).strip(), m.group(2).strip() or None


def gm_label(public_name: str | None) -> str | None:
    """The short form for `Player (GM)`.

    The callsign when the team publishes one, otherwise the one public name
    it has. A team is never given an invented GM, and a roster with no
    public name gets None.
    """
    team, gm = split_public_name(public_name)
    return gm or team or None


def full_label(public_name: str | None) -> str | None:
    """The richer Tracks/Fades form: `GM - Fantasy Team`, or the bare
    public name when the team publishes no separate callsign."""
    team, gm = split_public_name(public_name)
    if gm and team:
        return f"{gm} - {team}"
    return gm or team or None


def labels(storage: Storage, league: League, *, form: str = "short") -> dict[int, str | None]:
    """roster_id -> the attribution label this league prints."""
    pick = gm_label if form == "short" else full_label
    return {rid: pick(v.get("name")) for rid, v in resolve_public_names(storage, league).items()}


def roster_index(storage: Storage, league: League) -> dict:
    """Everything a caller needs to attribute a player in this league.

    Returns `{"by_id", "by_name", "ambiguous", "labels", "full_labels"}`:

      by_id       player_id -> Owned, for every rostered player
      by_name     normalized name -> tuple of player_ids, so a shared name
                  is visible as two entries rather than silently collapsed
      ambiguous   normalized names that more than one ROSTERED player has
      labels      roster_id -> `GM`, for the prose form
      full_labels roster_id -> `GM - Team`, for Tracks and Fades

    Every existing call site rebuilt this loop inline, keyed by name, with
    plain assignment: two players sharing a name took whichever roster was
    iterated last.
    """
    by_id: dict[str, Owned] = {}
    by_name: dict[str, list[str]] = {}
    for roster in storage.get_rosters(league.league_id):
        rid = roster["roster_id"]
        for pid in (roster.get("players") or []):
            blob = storage.get_player(str(pid)) or {}
            name = (blob.get("full_name") or blob.get("last_name")
                    or (str(pid) if not str(pid).isdigit() else ""))
            owned = Owned(player_id=str(pid), name=name,
                          position=blob.get("position") or "",
                          nfl_team=blob.get("team") or "",
                          status=blob.get("injury_status") or blob.get("status") or "",
                          roster_id=rid)
            by_id[owned.player_id] = owned
            key = normalize_name(name)
            if key:
                by_name.setdefault(key, []).append(owned.player_id)
    ambiguous = {k for k, v in by_name.items() if len(v) > 1}
    ambiguous |= _shared_with_another_starter(storage, set(by_name))
    return {
        "by_id": by_id,
        "by_name": {k: tuple(v) for k, v in by_name.items()},
        "ambiguous": ambiguous,
        "labels": labels(storage, league, form="short"),
        "full_labels": labels(storage, league, form="full"),
    }


# A name is only genuinely ambiguous when the other man could plausibly be
# the one the column means: active, and at a position this game scores.
FANTASY_POSITIONS = {"QB", "RB", "WR", "TE", "K", "DEF"}


def _shared_with_another_starter(storage: Storage, rostered: set[str]) -> set[str]:
    """Rostered names that an active fantasy-position player also answers to.

    "Kenneth Walker" is a rostered running back and an active receiver, so a
    name is not an identity. Retired and practice-squad namesakes are not
    counted: nobody writes a column about them, and flagging those would
    bury the two or three names that matter.
    """
    seen: dict[str, int] = {}
    try:
        rows = storage.player_rows()
    except Exception:                       # an older DB without the query
        return set()
    for row in rows:
        key = normalize_name(row.get("full_name") or "")
        if not key or key not in rostered:
            continue
        if (row.get("position") or "").upper() not in FANTASY_POSITIONS:
            continue
        if (row.get("status") or "") not in ("Active", ""):
            continue
        seen[key] = seen.get(key, 0) + 1
    return {k for k, n in seen.items() if n > 1}


def by_player_id(idx: dict, player_id: str | None, *, form: str = "short") -> Attribution:
    """Attribution from a canonical Sleeper player id: the exact path.

    Evidence that carries an id never has to guess, which is why packets
    pass ids wherever they have them.
    """
    pid = str(player_id or "")
    owned = idx["by_id"].get(pid)
    if not owned:
        return Attribution("free_agent", FREE_AGENT, player_id=pid or None)
    label = (idx["labels"] if form == "short" else idx["full_labels"]).get(owned.roster_id)
    if not label:
        return Attribution("unknown_roster", None, roster_id=owned.roster_id, player_id=pid)
    return Attribution("rostered", label, roster_id=owned.roster_id, player_id=pid)


def by_name(idx: dict, name: str, *, form: str = "short") -> Attribution:
    """Attribution from a name alone, which may refuse to answer.

    Two rostered players with one name is the case this exists for: it
    reports both rosters rather than picking one. An unrostered name is a
    free agent as far as THIS league is concerned; the caller decides
    whether the name was a player at all.
    """
    key = normalize_name(name)
    pids = idx["by_name"].get(key, ())
    if key in idx["ambiguous"]:
        rosters = tuple(sorted({idx["by_id"][p].roster_id for p in pids}))
        return Attribution("ambiguous", None, candidates=rosters)
    if not pids:
        return Attribution("free_agent", FREE_AGENT)
    return by_player_id(idx, pids[0], form=form)


def attributed(name: str, attribution: Attribution, *, position: str = "") -> str:
    """`Patrick Mahomes (HOP)`, or the name alone when nothing is safe
    to claim. Ambiguity prints no owner: a wrong GM is worse than none."""
    head = f"{name}, {position}" if position else name
    return f"{head} ({attribution.label})" if attribution.label else head


def ownership_table(storage: Storage, league: League, idx: dict | None = None) -> list[dict]:
    """Every rostered player with the label the prose should print.

    Private packet evidence: the drafting brief points at it so Claude
    attributes from the current league rather than from memory.
    """
    idx = idx or roster_index(storage, league)
    rows = []
    for owned in idx["by_id"].values():
        rows.append({
            "player_id": owned.player_id,
            "name": owned.name,
            "position": owned.position,
            "nfl_team": owned.nfl_team,
            "roster_id": owned.roster_id,
            "gm": idx["labels"].get(owned.roster_id),
            "gm_team": idx["full_labels"].get(owned.roster_id),
            "ambiguous_name": normalize_name(owned.name) in idx["ambiguous"],
        })
    rows.sort(key=lambda r: ((r["gm"] or "~"), r["position"], r["name"]))
    return rows


def ownership_md(league: League, rows: list[dict]) -> str:
    """The private ownership file a weekly packet carries.

    One line per rostered player, grouped by manager, plus the rule and the
    two shapes. Gitignored like the rest of `generated/`: it holds only
    public callsigns and team names, and it is drafting evidence.
    """
    out = [f"# Player ownership: {league.display_name} (current roster snapshot)", "",
           "PRIVATE drafting evidence. Outside the Common Tactical Picture, every",
           "NFL player named in public prose carries the manager who rosters him:",
           "", "    Patrick Mahomes (HOP)", "",
           "Tracks and Fades keep their richer header form:", "",
           "    Patrick Mahomes, QB (HOP - Kingdom Come) - KC at BUF", "",
           "Attribute from this file, never from memory or last week's issue. A",
           f"player who is not listed here is unrostered in this league: `({FREE_AGENT})`.",
           "A name marked AMBIGUOUS is shared by two rostered players, so name the",
           "one you mean by his NFL team and check the id before attributing him.",
           ""]
    by_gm: dict[str, list[dict]] = {}
    for row in rows:
        by_gm.setdefault(row["gm"] or "(no public name set)", []).append(row)
    for gm in sorted(by_gm):
        out.append(f"## {gm}")
        for row in by_gm[gm]:
            flag = "  AMBIGUOUS NAME" if row["ambiguous_name"] else ""
            pos = row["position"] or "?"
            team = row["nfl_team"] or "FA"
            out.append(f"- {row['name']}, {pos} ({team}) [{row['player_id']}]{flag}")
        out.append("")
    return "\n".join(out) + "\n"
