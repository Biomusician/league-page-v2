"""Glue for the draft-prep pipeline: snapshot -> ProjPlayers, history ->
priors, blend -> value -> tiers. Shared by scripts/draft_prep_worstball.py
and backtest.default_build_board so the board a drafter sees and the board
the backtest grades are built by the same code.

Offline: reads sources.py snapshots, the nflverse history cache and (for
identity only) data/league.sqlite3 read-only.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

from leaguepage.worstball import rules
from leaguepage.worstball.draftprep import blend as bl
from leaguepage.worstball.draftprep import history as hi
from leaguepage.worstball.draftprep import projections as pj
from leaguepage.worstball.draftprep import sources as so
from leaguepage.worstball.draftprep import tiers as tr
from leaguepage.worstball.draftprep import value as va
from leaguepage.worstball.draftprep.model import ProjPlayer
from leaguepage.worstball.draftprep.backtest import PRESEASON_WEEK, LeakageError, Preseason

ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = ROOT / "config" / "worstball"
HISTORY_SEASONS = [2022, 2023, 2024, 2025, 2026]   # the local nflverse cache
# Fewer projected players than this means Sleeper is still serving
# placeholders (gp/ADP only): a board would be history alone, mislabelled.
MIN_PROJECTED = 150
SOURCES = {"week1": PRESEASON_WEEK, "season": None}
WEEK1_GRACE_DAYS = 7


class PlaceholderProjections(LookupError):
    pass


# --- configuration -----------------------------------------------------------------

def load_ruleset(name: str) -> rules.Ruleset:
    """A path, a name under config/worstball ("candidates/clear_v0.6_candidate"),
    or a bare candidate name ("clear_v0.6_candidate")."""
    p = Path(name)
    if p.suffix == ".json" and p.exists():
        return rules.load_ruleset(p)
    for cand in (CONFIG_DIR / f"{name}.json", CONFIG_DIR / "candidates" / f"{name}.json"):
        if cand.exists():
            return rules.load_ruleset(cand)
    raise FileNotFoundError(f"no ruleset {name!r} (tried a path, config/worstball/ and config/worstball/candidates/)")


def load_league(name: str = "official_sample") -> dict:
    p = Path(name)
    if not (p.suffix == ".json" and p.exists()):
        p = CONFIG_DIR / f"{name}.json"
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


# --- projections -------------------------------------------------------------------

def _iso_ms(ms) -> str | None:
    if not ms:
        return None
    return dt.datetime.fromtimestamp(int(ms) / 1000, dt.timezone.utc).isoformat()


def _half_ppr(rows: list[dict], players: list, weekly: bool) -> dict:
    """key -> Sleeper's projected half-PPR points per game (the baseline order only)."""
    key_of = {p.sleeper_id: p.key for p in players if p.per_game}
    out = {}
    for r in rows:
        sid = str(r.get("player_id") or "")
        s = r.get("stats") or {}
        pts = pj._num(s.get("pts_half_ppr"))
        if sid not in key_of or pts is None:
            continue
        if not weekly:
            gp = pj._num(s.get("gp"))
            if not gp:
                continue
            pts /= gp
        out[key_of[sid]] = pts
    return out


def _fill_adp(rows: list[dict], players: list) -> str:
    """Weekly rows carry no adp_half_ppr, only adp_dd_ppr (Sleeper's PPR
    draft order). When no player has a half-PPR ADP, use that order for the
    players with projected stats, so the board and the ADP baseline still
    have a market reference; the returned note names which one it is."""
    if any(p.adp is not None for p in players):
        return "Sleeper adp_half_ppr"
    by_sid = {p.sleeper_id: p for p in players if p.per_game}
    n = 0
    for r in rows:
        p = by_sid.get(str(r.get("player_id") or ""))
        v = pj._num((r.get("stats") or {}).get("adp_dd_ppr"))
        if p is not None and v is not None and v < pj.NO_ADP:
            p.adp = v
            n += 1
    return f"Sleeper adp_dd_ppr (PPR order; no half-PPR ADP in these rows) for {n} players" if n else "none"


def _placeholder_adp(rows: list[dict], players: list, gsis: dict) -> dict:
    """key -> Sleeper adp_dd_ppr for rows that did not become players (no
    projected stats): the market's draft order for players a week-1 set
    leaves out, so the ADP baseline can still rank them when the pool adds them."""
    have = {p.sleeper_id for p in players if p.per_game}
    out = {}
    for r in rows:
        sid = str(r.get("player_id") or "")
        v = pj._num((r.get("stats") or {}).get("adp_dd_ppr"))
        if sid and sid not in have and gsis.get(sid) and v is not None and v < pj.NO_ADP:
            out[gsis[sid]] = v
    return out


def load_preseason(season: int, *, source: str = "week1", as_of=None, sleeper_meta: dict | None = None,
                   root: Path = so.SNAPSHOT_ROOT, ecr_path: Path | None = None,
                   min_projected: int = MIN_PROJECTED, history: list | None = None) -> tuple[Preseason, dict]:
    """The latest snapshot at or before as_of -> (Preseason, snapshot meta).

    Raises LookupError when no snapshot exists and PlaceholderProjections
    when the snapshot holds too few real projections to build a board on.
    FantasyPros ECR is attached only when its snapshot is from the board's
    season, because an ECR from a later year would leak into a past board.

    A snapshot taken after the season's first week-1 kickoff is
    RETROSPECTIVE (every past season's set is). Pass `history` (seasons
    before `season`) and prepare_pool makes it as-of honest: positions from
    the last charted season, and the week-1 pool widened by last season's
    regulars it left out. backtest.guard_preseason refuses a retrospective
    week-1 set that was not widened.
    """
    if source not in SOURCES:
        raise ValueError(f"source must be one of {sorted(SOURCES)}")
    week = SOURCES[source]
    snap = so.load_snapshot(so.KIND_SLEEPER_PROJ, season, week, as_of, root)
    rows = snap["payload"]
    ids = [str(r.get("player_id")) for r in rows if (r.get("player") or {}).get("position") != "DEF"]
    res = pj.resolve_sleeper_ids(ids, season, sleeper_meta=sleeper_meta)
    weekly = week is not None
    players = pj.from_sleeper(rows, weekly=weekly, sleeper_to_gsis=res.gsis, season=season,
                              identity_notes=res.notes)
    n_proj = sum(1 for p in players if p.per_game)
    meta = dict(snap["meta"])
    meta.update({"identity_method": res.method, "n_players": len(players), "n_projected": n_proj})
    if n_proj < min_projected:
        raise PlaceholderProjections(
            f"the {season} {source} snapshot ({meta['retrieved_at']}) holds real projected stats for only "
            f"{n_proj} of {len(players)} players; Sleeper is still serving placeholders (gp/ADP only). "
            f"Fetch again closer to the season.")
    ecr_note = "not applied"
    ecr_path = pj.ECR_PATH if ecr_path is None else ecr_path
    if Path(ecr_path).exists():
        with open(ecr_path, encoding="utf-8") as fh:
            ecr_doc = json.load(fh)
        ecr_season = str(ecr_doc.get("retrieved_at", ""))[:4]
        if ecr_season == str(season):
            missed = pj.apply_ecr(players, pj.ecr_ranks(ecr_path))
            ecr_note = f"FantasyPros ECR {ecr_doc.get('retrieved_at')} ({len(missed)} ranks unmatched)"
        else:
            ecr_note = f"FantasyPros ECR is from {ecr_season or 'an unknown date'}, not {season}: not applied"
    meta["ecr"] = ecr_note
    meta["adp"] = _fill_adp(rows, players)
    # placeholder rows carry no meaningful edit time; date the set by the rows that project something
    lm = max((r.get("last_modified") or 0 for r in rows
              if pj.map_stats(r.get("stats") or {}, (r.get("player") or {}).get("position") or "")), default=0)
    kickoff = week1_kickoff(season)
    # A snapshot of a season whose week 1 is not in the schedule yet (2027
    # today) cannot post-date it.
    retrospective = kickoff is not None and str(meta["retrieved_at"])[:19] >= kickoff[:19]
    pre = Preseason(season=season, week=week, players=players, half_ppr=_half_ppr(rows, players, weekly),
                    last_modified=_iso_ms(lm), cutoff=week1_cutoff(season) if weekly else None,
                    kickoff=kickoff, retrospective=retrospective,
                    extra_adp=_placeholder_adp(rows, players, res.gsis) if weekly else {},
                    source=f"sleeper_proj {season} {source} retrieved {meta['retrieved_at']} "
                           f"sha256 {meta['sha256'][:12]}")
    meta["retrospective"] = retrospective
    if history is not None:
        meta["pool"] = prepare_pool(pre, history)
    return pre, meta


def _week1_gamedays(season: int, schedule: dict | None) -> list[str] | None:
    if schedule is None:
        from leaguepage.nfl_stats import normalize as nz
        try:
            schedule = nz.load_schedule()
        except (FileNotFoundError, OSError):
            return None
    return sorted(r["gameday"] for r in schedule.values()
                  if str(r.get("season")) == str(season) and r.get("game_type") == "REG"
                  and str(r.get("week")) == str(PRESEASON_WEEK) and r.get("gameday")) or None


def week1_kickoff(season: int, schedule: dict | None = None) -> str | None:
    """ISO date (UTC midnight) of the season's first week-1 game day; None when
    the schedule does not have the season. A snapshot retrieved on or after it
    is retrospective: it may carry week-1 depth charts, inactives or edits."""
    days = _week1_gamedays(season, schedule)
    return None if not days else days[0] + "T00:00:00+00:00"


def week1_cutoff(season: int, schedule: dict | None = None, days: int = WEEK1_GRACE_DAYS) -> str | None:
    """ISO date (UTC) after which a week-1 row's last_modified means it was
    edited well after week 1: the last week-1 game day plus `days`. This only
    catches LATE revisions. Sleeper stamps honest week-1 rows a day or two
    after the Monday game (2023, 2024, 2026), i.e. after kickoff, so no past
    set can prove it was not touched up after the games; the backtest reports
    that (Preseason.kickoff) and grades a weeks-2+ sensitivity run."""
    gd = _week1_gamedays(season, schedule)
    if not gd:
        return None
    last = dt.date.fromisoformat(gd[-1])
    return (last + dt.timedelta(days=days)).isoformat() + "T23:59:59+00:00"


# --- as-of pool ---------------------------------------------------------------------

ABSENT_FLAG = ("not in the week-1 projection set (backup, injured or inactive at week 1, information a "
               "preseason board lacks): valued from history alone")


def prepare_pool(pre: Preseason, history: list) -> dict:
    """Make a retrospective set as-of honest, in place; returns a summary.

    Position. A snapshot's embedded player object is FETCH-TIME metadata (a
    2023 row fetched in Dec 2026 carries 2026 team, injury and position), so
    for a retrospective set the position is the one he was last charted at
    before the season, with a flag when Sleeper differs. A live set keeps
    Sleeper's position (it is current) and only flags a difference.

    Pool. A week-1 projection set holds only the players Sleeper projected
    for week 1, which already knows final cuts, depth charts and week-1
    inactives; backups and players hurt at week 1 (McCaffrey 2024, Mixon
    2025) are missing, and that absence predicts games played. A board made
    before week 1 would list them, so for a retrospective weekly set every
    regular of the season before (history.regulars) who is absent is added
    with no projection: the blend values him from history alone, with his
    shrunk availability (the position base when he has none), never as zero.
    """
    history = [h for h in history if h.season < pre.season]
    charted = hi.charted_positions(history, pre.season)
    moved = []
    for p in pre.players:
        was = charted.get(p.key)
        if p.pos == "DEF" or was is None or was == p.pos:
            continue
        if pre.retrospective:
            p.flags.append(f"Sleeper's current metadata lists {p.pos}; charted {was} before {pre.season}: "
                           f"graded as {was}")
            moved.append((p.name, p.pos, was))
            p.pos = was
        else:
            p.flags.append(f"Sleeper lists {p.pos}; last charted as {was}")
    added: dict = {}
    if pre.retrospective and pre.week is not None:
        have = {p.key for p in pre.players}
        for key, last in sorted(hi.regulars(history, pre.season - 1).items()):
            if key in have:
                continue
            pre.players.append(ProjPlayer(key=key, pos=last.pos, name=last.name, team=last.team, games=0.0,
                                          adp=pre.extra_adp.get(key), flags=[ABSENT_FLAG]))
            pre.added.add(key)
            added[last.pos] = added.get(last.pos, 0) + 1
        pre.widened = True
    return {"positions_from_history": moved, "added_absent": dict(sorted(added.items())),
            "widened": pre.widened}


# --- history -> priors -------------------------------------------------------------

@dataclass
class PriorContext:
    as_of: int
    table: hi.PriorTable
    avail: hi.AvailTable
    volumes: dict
    pos_priors: dict
    kneels: dict


# Priors depend on history alone, not on blend weights, so a weight grid
# reuses them. A hit must be the same list holding the same record objects
# in the same order: the cached value keeps a tuple of them (alive, so ids
# cannot be recycled), and an in-place swap of one record is a miss. Records
# themselves are treated as immutable.
_CTX_CACHE: dict = {}
_CTX_CACHE_MAX = 8


def _same_records(a: tuple, b: list) -> bool:
    return len(a) == len(b) and all(x is y for x, y in zip(a, b))


def prior_context(history: list, as_of: int) -> PriorContext:
    key = (id(history), as_of)
    hit = _CTX_CACHE.get(key)
    if hit is not None and hit[0] is history and _same_records(hit[1], history):
        return hit[2]
    table = hi.priors(history, as_of)
    avail = hi.availability(history, as_of)
    volumes = hi.volume_history(history, as_of)
    kneels = hi.kneel_rate(history, as_of)
    pos_priors = {pos: bl.position_prior(pos, table, avail, kneels) for pos in table.pos_mean}
    ctx = PriorContext(as_of, table, avail, volumes, pos_priors, kneels)
    if len(_CTX_CACHE) >= _CTX_CACHE_MAX:
        _CTX_CACHE.pop(next(iter(_CTX_CACHE)))
    _CTX_CACHE[key] = (history, tuple(history), ctx)
    return ctx


# --- the board ---------------------------------------------------------------------

def build_board(players: list, history: list, ruleset, league: dict, weights: dict | None,
                ppg_sd: dict | None = None, *, season: int, min_sep: float = tr.MIN_SEPARATION) -> list:
    """blend -> value -> tiers for the board of `season`, which is required:
    inferring it from the history let planted future records move a board
    silently. Raises LeakageError when history holds `season` or later.
    weights is the weights file or a flat group dict. min_sep: tier-mean
    separation in combined player SDs (tiers.py)."""
    late = sorted({h.season for h in history if h.season >= season})
    if late:
        raise LeakageError(f"history for a {season} board holds seasons {late}; only seasons < {season} are allowed")
    ctx = prior_context(history, season)
    sg = pj.season_games(season)
    pri = {p.key: bl.player_prior(p.key, p.pos, ctx.table, ctx.avail, ctx.volumes) for p in players}
    blended = bl.blend_all(players, pri, ctx.pos_priors, weights, season_games=sg)
    board = va.value_board(blended, ruleset, league, ppg_sd=ppg_sd, weights=weights, season_games=sg)
    return tr.assign(board, min_sep=min_sep)


def history_before(season: int, refresh: bool = False) -> list:
    """Every cached history season strictly before `season`."""
    full = hi.load_history(HISTORY_SEASONS, refresh=refresh)
    return hi.before(full, season)
