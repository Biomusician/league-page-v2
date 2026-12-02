"""Employment Premium v2 and the Unemployment Line (tranche-3 Specialist E).

Two products built on one per player-week table:

  employment_premium_v2   OBSERVED evidence (games played over the games his
                          team played while he was on its roster, absences by
                          kind, snap and opportunity share, verified QB starts,
                          value per game above a typical bench option) kept
                          apart from a FORWARD estimate:
                              EPV_fwd = p_fwd x (E x epg + 6 x pos_mean_epg) / (E + 6)
                          p_fwd is the share of the next 4 scheduled weeks
                          played by players in the same state at the origin
                          (state, run length, availability bucket), fitted ONLY
                          on seasons before the season it is applied to.
                          Observed availability is miscalibrated as a forecast
                          (Specialist E: A >= 0.95 -> 87.8% of next weeks
                          played), so the two are never merged.
  unemployment_label      one label per player-week: BYE, RESERVE LIST,
                          INACTIVE (shown as N weeks, never as unemployment),
                          OFF ROSTER, ACTIVE NO SNAPS, ROLE REDUCTION, UNKNOWN.
                          ROLE REDUCTION is rule R3g: two consecutive
                          non-neutral active games with snap share AND
                          opportunity share below 0.70 x his baseline (2022-25:
                          120 episodes, 14% recovered), or a QB who lost the
                          verified start for two straight games while active.

Evidence: PFR snap counts (PFR id -> GSIS through players.csv; an ambiguous
id or a duplicated player-week reads as UNKNOWN, never as zero snaps),
nflverse weekly roster status and status_description_abbr, the schedule
(margin, listed starting QB) and play-by-play (dropbacks, carries, targets,
kick attempts, the team's first dropback). Explanations state what the data
shows; they never say benched, demoted or injured, because the data cannot
tell those apart.
"""
from __future__ import annotations

import csv
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from leaguepage.nfl_stats import derive, fetch
from leaguepage.nfl_stats import sources as src
from leaguepage.worstball import calibration as cb

# Participation state of one player-week (a superset of eligibility.py's, for analysis only).
PLAYED = "PLAYED"
ACTIVE_NO_OPP = "ACTIVE_NO_OPP"      # took snaps, no scoring opportunity
ACTIVE_DNP = "ACTIVE_DNP"            # status ACT, snap counts published, no snap row
INACTIVE = "INACTIVE"
RESERVE = "RESERVE"
OFF_ROSTER = "OFF_ROSTER"
BYE = "BYE"
PENDING = "PENDING"
UNKNOWN = "UNKNOWN"
ACTIVE_STATES = (PLAYED, ACTIVE_NO_OPP, ACTIVE_DNP)
OFF_STATUSES = ("DEV", "CUT", "RET", "EXE", "TRD")
ROSTERED_STATUSES = ("ACT", "INA", "RES")

POSITIONS = ("QB", "RB", "WR", "TE", "K")
SKILL = ("QB", "RB", "WR", "TE")
GROUP = {"QB": "QB", "RB": "RB", "WR": "REC", "TE": "REC", "K": "K"}
GROUP_OPP = {"QB": "dropbacks", "RB": "carries", "REC": "targets", "K": "kicks"}
SHARE_WORD = {"QB": "dropback share", "RB": "carry share", "WR": "target share", "TE": "target share",
              "K": "kick share"}
OPP_WORD = {"QB": "dropbacks", "RB": "carries", "WR": "targets", "TE": "targets", "K": "kick attempts"}

# Unemployment Line, rule R3g
DROP_RATIO = 0.70
CONSECUTIVE = 2
BASELINE_GAMES = 6
MIN_BASELINE_GAMES = 3
MATERIAL_SNAP = 0.50
MIN_POOL_GAMES = 3
BLOWOUT_MARGIN = 21
QB_MIN_STARTS = 3

# Labels
LBL_BYE = "BYE"
LBL_RESERVE = "RESERVE LIST"
LBL_INACTIVE = "INACTIVE"
LBL_OFF = "OFF ROSTER"
LBL_NO_SNAPS = "ACTIVE NO SNAPS"
LBL_ROLE = "ROLE REDUCTION"
LBL_UNKNOWN = "UNKNOWN"

# Employment Premium v2
HORIZON = 4
FIRST_ORIGIN = 3
MIN_CELL = 40          # scheduled team-weeks a table cell needs before it is used
SHRINK_K = 6           # pseudo-games of the position mean in the per-game rate
DEFAULT_P = 0.8        # only when no prior season is available at all
FIT_FIRST_SEASON = 2022

PBP_COLUMNS = ("game_id", "season_type", "week", "posteam", "play_type", "qb_dropback", "passer_player_id",
               "rusher_player_id", "receiver_player_id", "rush_attempt", "pass_attempt", "sack", "qb_kneel",
               "two_point_attempt", "field_goal_attempt", "extra_point_attempt", "kicker_player_id")
SCHEDULE_COLUMNS = ("game_id", "season", "game_type", "week", "away_team", "home_team", "away_score",
                    "home_score", "away_qb_id", "home_qb_id")


# --- the per player-week table ---------------------------------------------------------

@dataclass
class PlayerWeek:
    season: int
    week: int
    pid: str                      # GSIS id
    name: str
    pos: str
    team: str | None
    state: str
    status: str | None = "ACT"    # weekly-roster status; None = no roster row
    status_abbr: str | None = None
    status_inferred: bool = False  # carried forward from an earlier off-roster row
    team_game: bool = True        # his team had a FINAL game this week
    margin: int | None = None     # his team's points minus the opponent's
    snap_pct: float | None = None  # offense_pct; None = no usable snap row (unknown, not zero)
    off_snaps: int | None = None
    opp: int = 0                  # QB dropbacks / RB carries / WR-TE targets / K kick attempts
    team_opp: int = 0
    in_pool: bool = False         # in the week's usage pool (calibration.pools)
    score: float | None = None    # Worst Ball score, PLAYED weeks only
    backup: float | None = None   # median usage-pool score at his position that week
    verified_start: bool | None = None   # QB: True both sources say him, False both say another QB
    kick_att: int = 0
    team_kick_att: int = 0
    teammates_share: dict = field(default_factory=dict)   # same-group teammate name -> share

    @property
    def rostered(self) -> bool:
        return self.status in ROSTERED_STATUSES or self.state in (PLAYED, ACTIVE_NO_OPP)

    @property
    def share(self) -> float | None:
        return self.opp / self.team_opp if self.team_opp else None


@dataclass
class SeasonSources:
    season: int
    games: dict          # (week, team) -> {"game_id", "final", "margin", "qb_id"}
    snaps: dict          # (week, gsis) -> (offense_pct, offense_snaps, st_snaps), or None when ambiguous
    snap_teams: set      # (week, team) with snap counts published
    snap_linked: set     # gsis ids with an unambiguous PFR id (snap rows can be found for them)
    roster: dict         # (week, gsis) -> (status, team, status_description_abbr)
    pbp: dict            # (week, team) -> {"first_dropback", "dropbacks", "carries", "targets", "kicks"}
    names: dict          # gsis -> display name
    positions: dict      # gsis -> position
    last_final_week: int
    revisions: dict = field(default_factory=dict)


def _id(v: str | None) -> str | None:
    v = (v or "").strip()
    return None if v in ("", "NA") else v


def _count(v: str | None) -> int | None:
    return None if v in (None, "", "NA") else int(float(v))


def available_seasons(first: int, before: int, cache_dir: Path = src.CACHE_DIR) -> list[int]:
    """Seasons in [first, before) whose cached files are all present."""
    keys = ("stats_player", "stats_team", "pbp", "snap_counts", "weekly_rosters")
    return [s for s in range(first, before)
            if all(src.local_path(src.SOURCES[k], s, cache_dir).exists() for k in keys)]


def load_sources(season: int, cache_dir: Path = src.CACHE_DIR, through_week: int | None = None) -> SeasonSources:
    """Read one season's cached files (provenance-checked against the manifest)."""
    manifest = fetch.load_manifest(cache_dir / "manifest.json")
    revisions = {k: fetch.revision(src.SOURCES[k], s, cache_dir, manifest)
                 for k, s in (("players", None), ("schedules", None), ("snap_counts", season),
                              ("weekly_rosters", season), ("pbp", season))}
    games: dict = {}
    for r in derive.iter_rows(src.local_path(src.SOURCES["schedules"], None, cache_dir), SCHEDULE_COLUMNS):
        if r["season"] != str(season) or r["game_type"] != "REG":
            continue
        w = int(r["week"])
        final = r["home_score"] not in ("", "NA") and r["away_score"] not in ("", "NA")
        m = _count(r["home_score"]) - _count(r["away_score"]) if final else None
        for side, sign in (("home", 1), ("away", -1)):
            games[(w, r[f"{side}_team"])] = {"game_id": r["game_id"], "final": final,
                                             "margin": None if m is None else sign * m,
                                             "qb_id": _id(r[f"{side}_qb_id"])}
    last_final = max((w for (w, _t), g in games.items() if g["final"]), default=0)
    if through_week is not None:
        last_final = min(last_final, through_week)

    pfr_to_gsis: dict = {}
    conflicts: set = set()
    names: dict = {}
    positions: dict = {}
    for r in derive.iter_rows(src.local_path(src.SOURCES["players"], None, cache_dir),
                              ("gsis_id", "pfr_id", "display_name", "position")):
        gsis, pfr = _id(r["gsis_id"]), _id(r["pfr_id"])
        if gsis:
            names[gsis] = r["display_name"]
            positions[gsis] = r["position"]
        if gsis and pfr:
            if pfr in pfr_to_gsis and pfr_to_gsis[pfr] != gsis:
                conflicts.add(pfr)
            pfr_to_gsis[pfr] = gsis
    for pfr in conflicts:
        del pfr_to_gsis[pfr]       # an ambiguous PFR id gives no evidence at all

    snaps: dict = {}
    dup: set = set()
    snap_teams: set = set()
    for r in derive.iter_rows(src.local_path(src.SOURCES["snap_counts"], season, cache_dir),
                              src.SOURCES["snap_counts"].required_columns + ("offense_pct",)):
        if r["game_type"] != "REG":
            continue
        w = int(r["week"])
        snap_teams.add((w, r["team"]))
        gsis = pfr_to_gsis.get(r["pfr_player_id"])
        if not gsis:
            continue
        if (w, gsis) in snaps:
            dup.add((w, gsis))
        pct = r["offense_pct"]
        snaps[(w, gsis)] = (None if pct in ("", "NA") else float(pct), _count(r["offense_snaps"]),
                            _count(r["st_snaps"]))
    for k in dup:
        snaps[k] = None            # two rows for one player-week: unknown, not zero

    roster: dict = {}
    for r in derive.iter_rows(src.local_path(src.SOURCES["weekly_rosters"], season, cache_dir),
                              src.SOURCES["weekly_rosters"].required_columns + ("status_description_abbr",)):
        gsis = _id(r["gsis_id"])
        if r["game_type"] == "REG" and gsis:
            roster[(int(r["week"]), gsis)] = (r["status"], r["team"], _id(r["status_description_abbr"]))

    pbp = _read_pbp(src.local_path(src.SOURCES["pbp"], season, cache_dir), last_final)
    return SeasonSources(season, games, snaps, snap_teams, set(pfr_to_gsis.values()), roster, pbp, names,
                         positions, last_final, revisions)


def _read_pbp(path: Path, through_week: int) -> dict:
    """Per team-game opportunity counts and the first dropback. csv.reader, not
    DictReader: the file has ~370 columns and only 17 are needed."""
    out: dict = {}
    with derive.open_csv(path) as fh:
        rd = csv.reader(fh)
        hdr = next(rd)
        missing = [c for c in PBP_COLUMNS if c not in hdr]
        if missing:
            raise KeyError(f"{path.name}: missing columns {missing}")
        ix = {c: hdr.index(c) for c in PBP_COLUMNS}
        for row in rd:
            if row[ix["season_type"]] != "REG" or row[ix["play_type"]] == "no_play" \
                    or row[ix["two_point_attempt"]] == "1":
                continue
            w, team = int(float(row[ix["week"]])), _id(row[ix["posteam"]])
            if team is None or w > through_week:
                continue
            tw = out.get((w, team))
            if tw is None:
                tw = out[(w, team)] = {"first_dropback": None, "dropbacks": Counter(), "carries": Counter(),
                                       "targets": Counter(), "kicks": Counter()}
            if row[ix["qb_dropback"]] == "1":
                who = _id(row[ix["passer_player_id"]]) or _id(row[ix["rusher_player_id"]])
                if who:
                    tw["first_dropback"] = tw["first_dropback"] or who   # file is in play order
                    tw["dropbacks"][who] += 1
            rusher = _id(row[ix["rusher_player_id"]])
            if row[ix["rush_attempt"]] == "1" and row[ix["qb_kneel"]] != "1" and rusher:
                tw["carries"][rusher] += 1
            receiver = _id(row[ix["receiver_player_id"]])
            if row[ix["pass_attempt"]] == "1" and row[ix["sack"]] != "1" and receiver:
                tw["targets"][receiver] += 1
            kicker = _id(row[ix["kicker_player_id"]])
            if kicker and (row[ix["field_goal_attempt"]] == "1" or row[ix["extra_point_attempt"]] == "1"):
                tw["kicks"][kicker] += 1
    return out


def build_table(sources: SeasonSources, recs, score, through_week: int | None = None) -> list[PlayerWeek]:
    """One row per (player, week 1..through_week) for every QB/RB/WR/TE/K with a
    stat line this season. recs: calibration.Rec population; score: Rec -> float."""
    season = sources.season
    through = sources.last_final_week if through_week is None else min(through_week, sources.last_final_week)
    srecs = [r for r in recs if r.season == season and r.week <= through]
    pools = cb.pools(srecs)
    backup = {(w, p): statistics.median(score(r) for r in rows)
              for (_s, w), pm in pools.items() for p, rows in pm.items() if rows}
    pool_ids = {(w, r.pid) for (_s, w), pm in pools.items() for rows in pm.values() for r in rows}
    by: dict = defaultdict(dict)
    for r in srecs:
        if r.pos in POSITIONS:
            by[r.pid][r.week] = r
    pos_of = {g: cb.POS_MAP.get(p, p) for g, p in sources.positions.items()}
    names = dict(sources.names)
    for pid, wk in by.items():
        pos_of[pid] = Counter(r.pos for r in wk.values()).most_common(1)[0][0]
        names[pid] = next(iter(wk.values())).name

    shares_cache: dict = {}

    def group_shares(w, team, grp) -> dict:
        key = (w, team, grp)
        if key not in shares_cache:
            tw = sources.pbp.get((w, team))
            counts = tw[GROUP_OPP[grp]] if tw else {}
            total = sum(counts.values())
            shares_cache[key] = {o: n / total for o, n in counts.items()
                                 if total and GROUP.get(pos_of.get(o)) == grp}
        return shares_cache[key]

    out = []
    for pid in sorted(by):
        wk = by[pid]
        pos = pos_of[pid]
        grp = GROUP[pos]
        last_team = None
        prev_status = None
        for w in range(1, through + 1):
            r = wk.get(w)
            status, st_team, abbr = sources.roster.get((w, pid), (None, None, None))
            inferred = False
            if status is None and prev_status in OFF_STATUSES:
                # weekly rosters list rostered players only: no row after an off-roster row is still off
                status, inferred = prev_status, True
            team = r.team if r is not None else (st_team or last_team)
            last_team = team or last_team
            g = sources.games.get((w, team)) if team else None
            sn = sources.snaps.get((w, pid))
            ambiguous = (w, pid) in sources.snaps and sn is None
            # "no snap row" means no snaps only when his PFR id links and the row is not ambiguous
            snap_known = pid in sources.snap_linked and not ambiguous
            published = team is not None and (w, team) in sources.snap_teams
            if g is None:
                state = BYE if team else UNKNOWN
            elif not g["final"]:
                state = PENDING
            elif r is not None and r.played:
                state = PLAYED
            elif r is not None or (sn and ((sn[1] or 0) > 0 or (sn[2] or 0) > 0)):
                state = ACTIVE_NO_OPP
            elif status == "INA":
                state = INACTIVE
            elif status == "RES":
                state = RESERVE
            elif status in OFF_STATUSES:
                state = OFF_ROSTER
            elif status == "ACT" and published and snap_known:
                state = ACTIVE_DNP     # snap counts are out, he is linked, and no row: no snaps
            else:
                state = UNKNOWN
            tw = sources.pbp.get((w, team)) if team else None
            counts = tw[GROUP_OPP[grp]] if tw else {}
            verified = None
            if pos == "QB" and g is not None and g["final"] and tw:
                fd, sq = tw["first_dropback"], g["qb_id"]
                if fd and sq and fd == sq:
                    verified = fd == pid
            team_shares = group_shares(w, team, grp) if team else {}
            out.append(PlayerWeek(
                season=season, week=w, pid=pid, name=names.get(pid, pid), pos=pos, team=team, state=state,
                status=status, status_abbr=None if inferred else abbr, status_inferred=inferred,
                team_game=g is not None and g["final"], margin=g["margin"] if g else None,
                snap_pct=sn[0] if sn else None, off_snaps=sn[1] if sn else None,
                opp=counts.get(pid, 0), team_opp=sum(counts.values()),
                in_pool=(w, pid) in pool_ids,
                score=score(r) if r is not None and r.played else None, backup=backup.get((w, pos)),
                verified_start=verified,
                kick_att=tw["kicks"].get(pid, 0) if tw else 0,
                team_kick_att=sum(tw["kicks"].values()) if tw else 0,
                teammates_share={names.get(o, o): s for o, s in team_shares.items() if o != pid}))
            prev_status = status if status is not None else prev_status
    return out


def season_table(season: int, recs, score, through_week: int | None = None,
                 cache_dir: Path = src.CACHE_DIR) -> list[PlayerWeek]:
    return build_table(load_sources(season, cache_dir, through_week), recs, score, through_week)


def series(rows: list[PlayerWeek]) -> dict:
    """(season, pid) -> that player's weeks, in order."""
    by: dict = defaultdict(list)
    for x in rows:
        by[(x.season, x.pid)].append(x)
    for v in by.values():
        v.sort(key=lambda x: x.week)
    return dict(by)


# --- Employment Premium v2 ---------------------------------------------------------------

@dataclass
class ForwardTable:
    fitted_on: tuple          # the seasons the table was fitted on (all before the applied season)
    horizon: int
    by_pos: dict              # pos -> [weeks played, weeks scheduled] in the next `horizon` weeks
    by_state: dict            # state -> [...]
    full: dict                # (state, run bucket, availability bucket) -> [...]
    pos_mean_epg: dict        # pos -> mean value per game above backup over the training examples
    examples: int
    min_cell: int = MIN_CELL


def _state_cat(x: PlayerWeek) -> str:
    return "NOT_USED" if x.state in (ACTIVE_DNP, ACTIVE_NO_OPP) else x.state


def last_state(history: list[PlayerWeek], t: int) -> tuple[str, int]:
    """State of the latest team-game week <= t and how many straight team-game weeks it has lasted."""
    seq = [x for x in history if x.week <= t and x.team_game]
    if not seq:
        return "NONE", 0
    s0, n = _state_cat(seq[-1]), 0
    for x in reversed(seq):
        if _state_cat(x) != s0:
            break
        n += 1
    return s0, n


def run_bucket(n: int) -> str:
    return "1" if n <= 1 else ("2-3" if n <= 3 else "4+")


def avail_bucket(a: float) -> str:
    return "<.5" if a < .5 else ("<.8" if a < .8 else ("<.95" if a < .95 else ">=.95"))


def _epg(played: list[PlayerWeek]) -> float:
    return statistics.fmean(max(0.0, x.score - (x.backup or 0.0)) for x in played) if played else 0.0


def _scheduled(hist: list[PlayerWeek]) -> int:
    return sum(1 for x in hist if x.team_game and x.rostered)


def fit_forward_table(rows: list[PlayerWeek], before_season: int, horizon: int = HORIZON,
                      min_cell: int = MIN_CELL) -> ForwardTable:
    """Fit p(played | state at origin) on rows from seasons BEFORE `before_season`
    only; rows from that season or later are ignored, so the table cannot see
    the weeks it is applied to."""
    by_pos: dict = defaultdict(lambda: [0, 0])
    by_state: dict = defaultdict(lambda: [0, 0])
    full: dict = defaultdict(lambda: [0, 0])
    epgs: dict = defaultdict(list)
    seasons: set = set()
    n = 0
    for (season, _pid), ws in series([x for x in rows if x.season < before_season]).items():
        pos = ws[0].pos
        weeks = {x.week: x for x in ws}
        last = max(x.week for x in ws)
        for t in range(FIRST_ORIGIN, last - horizon + 1):
            hist = [x for x in ws if x.week <= t]
            played = [x for x in hist if x.state == PLAYED]
            if len(played) < 2 or (pos != "K" and not any(x.in_pool for x in hist)):
                continue
            win = [weeks[w] for w in range(t + 1, t + horizon + 1) if w in weeks and weeks[w].team_game]
            if not win:
                continue
            got = sum(1 for x in win if x.state == PLAYED)
            st, run = last_state(ws, t)
            a = len(played) / (_scheduled(hist) or 1)
            for tab, key in ((by_pos, pos), (by_state, st), (full, (st, run_bucket(run), avail_bucket(a)))):
                tab[key][0] += got
                tab[key][1] += len(win)
            epgs[pos].append(_epg(played))
            seasons.add(season)
            n += 1
    return ForwardTable(tuple(sorted(seasons)), horizon, dict(by_pos), dict(by_state), dict(full),
                        {p: statistics.fmean(v) for p, v in epgs.items()}, n, min_cell)


def p_forward(table: ForwardTable, pos: str, state: str, run: int, availability: float) -> tuple[float, str]:
    """(probability, which cell it came from). Thin cells fall back to coarser ones."""
    def cell(tab, key):
        num, den = tab.get(key, (0, 0))
        return num / den if den >= table.min_cell else None
    p, level = DEFAULT_P, "default (no prior seasons)"
    for tab, key, name in ((table.by_pos, pos, "position"), (table.by_state, state, "state"),
                           (table.full, (state, run_bucket(run), avail_bucket(availability)),
                            "state x run x availability")):
        v = cell(tab, key)
        if v is not None:
            p, level = v, name
    return p, level


def employment_premium_v2(rows: list[PlayerWeek], table: ForwardTable, through_week: int,
                          min_pool_games: int = MIN_POOL_GAMES, min_games: int = 3) -> list[dict]:
    """rows: one season's table. Each item has an `observed` dict (what happened)
    and a `forward` dict (the estimate); the two are never combined into one number
    without the label FORWARD."""
    out = []
    for (season, pid), ws in series(rows).items():
        if table.fitted_on and max(table.fitted_on) >= season:
            raise ValueError(f"forward table fitted on {table.fitted_on} cannot be applied to {season}")
        hist = [x for x in ws if x.week <= through_week]
        if not hist:
            continue
        pos = hist[0].pos
        played = [x for x in hist if x.state == PLAYED]
        if len(played) < min_games or (pos != "K" and sum(x.in_pool for x in hist) < min_pool_games):
            continue
        e, s = len(played), _scheduled(hist)
        cnt = Counter(x.state for x in hist if x.team_game)
        snaps = [x.snap_pct for x in played if x.snap_pct is not None]
        shares = [x.share for x in played if x.share is not None]      # missing play-by-play is not 0%
        epg = _epg(played)
        st, run = last_state(hist, through_week)
        avail = e / s if s else 0.0
        p, level = p_forward(table, pos, st, run, avail)
        pm = table.pos_mean_epg.get(pos)
        rate = (e * epg + SHRINK_K * pm) / (e + SHRINK_K) if pm is not None else epg
        observed = {
            "games": e, "scheduled": s, "availability": avail if s else None,
            "inactive": cnt[INACTIVE], "reserve": cnt[RESERVE], "not_used": cnt[ACTIVE_DNP] + cnt[ACTIVE_NO_OPP],
            "off_roster": cnt[OFF_ROSTER], "unknown": cnt[UNKNOWN],
            "bye": sum(1 for x in hist if x.state == BYE),
            "snap_share": statistics.fmean(snaps) if snaps else None, "snap_games": len(snaps),
            "opp_share": statistics.fmean(shares) if shares else None,
            "recent_opp_share": statistics.fmean(shares[-3:]) if shares else None,
            "verified_starts": sum(1 for x in hist if x.verified_start) if pos == "QB" else None,
            "ep": epg * e, "epg": epg,
        }
        forward = {"state": st, "run": run, "p_fwd": p, "p_cell": level, "rate_shrunk": rate,
                   "pos_mean_epg": pm, "epv_fwd": p * rate, "fitted_on": table.fitted_on,
                   "horizon": table.horizon}
        out.append({"pid": pid, "name": hist[0].name, "pos": pos, "team": hist[-1].team, "season": season,
                    "observed": observed, "forward": forward})
    return sorted(out, key=lambda x: (-x["forward"]["epv_fwd"], x["name"]))


# --- Unemployment Line -------------------------------------------------------------------

@dataclass
class Finding:
    label: str
    weeks_in_state: int
    evidence: dict
    explanation: str
    week: int


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.0%}"


def _weeks_text(weeks: list[int]) -> str:
    if len(weeks) > 1 and weeks == list(range(weeks[0], weeks[-1] + 1)):
        return f"wks {weeks[0]}-{weeks[-1]}"
    return ("wk " if len(weeks) == 1 else "wks ") + ", ".join(str(w) for w in weeks)


def _run_length(history: list[PlayerWeek], pred) -> int:
    """Consecutive weeks from the latest backwards where pred holds; bye weeks are skipped."""
    n = 0
    for x in reversed([y for y in history if y.state != BYE]):
        if not pred(x):
            break
        n += 1
    return n


def _material(prior: list[PlayerWeek]) -> bool:
    return (len(prior) >= MIN_BASELINE_GAMES and statistics.median(x.snap_pct for x in prior) >= MATERIAL_SNAP
            and sum(x.in_pool for x in prior) >= MIN_POOL_GAMES)


def is_material(history: list[PlayerWeek], pos: str) -> bool:
    """An established player: K with 3+ played games; otherwise a median snap
    share >= 0.50 over his last <= 6 baseline games (3+ needed), 3+ of them in
    the usage pool. Baseline games are the played games R3g keeps as baseline,
    so the low games of a role reduction do not make him look unestablished."""
    if pos == "K":
        return sum(1 for x in history if x.state == PLAYED) >= 3
    return role_reduction_r3g(history)["material"]


def _neutral(tg: list[PlayerWeek], i: int) -> str | None:
    x = tg[i]
    if i + 1 < len(tg) and tg[i + 1].status in ("INA", "RES"):
        return "game before an inactive/reserve week"
    if i > 0 and tg[i - 1].status in ("INA", "RES"):
        return "first game back"
    if x.margin is not None and abs(x.margin) >= BLOWOUT_MARGIN:
        return f"decided by {abs(x.margin)}"
    return None


def role_reduction_r3g(history: list[PlayerWeek], ratio: float = DROP_RATIO,
                       consecutive: int = CONSECUTIVE) -> dict:
    """Walk one player's season. Neutral games (no snap row, the game before an
    INA/RES week, the first game back, |margin| >= 21) neither count nor break a
    run; any absence resets it. `open` is True when the latest run of low games
    is at least `consecutive` long."""
    tg = [x for x in history if x.team_game]
    hist: list = []
    run: list = []
    run_base = None
    in_episode = False
    neutral_skipped = []
    for i, x in enumerate(tg):
        if x.state not in ACTIVE_STATES:
            run, run_base = [], None
            continue
        if x.snap_pct is None:
            neutral_skipped.append((x.week, "no snap row"))
            continue
        if x.share is None:
            # no play-by-play for the game: unknown, never read as a 0% share (critic 2)
            neutral_skipped.append((x.week, "no opportunity data"))
            continue
        prior = hist[-BASELINE_GAMES:]
        base = base_o = None
        known = [h.share for h in prior if h.share is not None]
        if len(prior) >= MIN_BASELINE_GAMES and len(known) >= MIN_BASELINE_GAMES:
            base = statistics.median(h.snap_pct for h in prior)
            base_o = statistics.median(known)
        material = _material(prior)
        why = _neutral(tg, i)
        low = material and base is not None and x.snap_pct < ratio * base and x.share < ratio * base_o
        if why:
            neutral_skipped.append((x.week, why))
        elif low:
            if not run:
                run_base = (base, base_o, list(prior))
            run.append(x)
        else:
            run, run_base = [], None
            in_episode = False
        if material and len(run) >= consecutive:
            in_episode = True
        if x.state == PLAYED and (not low or (not in_episode and not run)):
            hist.append(x)
    return {"open": len(run) >= consecutive, "run": run, "base": run_base, "neutral": neutral_skipped,
            "material": _material(hist[-BASELINE_GAMES:])}


def _gainer(baseline: list[PlayerWeek], run: list[PlayerWeek]) -> tuple | None:
    """The same-group teammate whose share rose most from the baseline games to
    the low games. Context only: a low baseline may be his own absence."""
    names = {n for x in baseline + run for n in x.teammates_share}
    best = None
    for n in sorted(names):
        before = statistics.fmean(x.teammates_share.get(n, 0.0) for x in baseline)
        after = statistics.fmean(x.teammates_share.get(n, 0.0) for x in run)
        if after - before > 0 and (best is None or after - before > best[2] - best[1]):
            best = (n, before, after)
    return best


def _lost_start(history: list[PlayerWeek]) -> dict | None:
    """QB: 3+ verified starts, then another QB had the verified start in his
    last two team games while he was ACT."""
    tg = [x for x in history if x.team_game]
    if len(tg) < 2:
        return None
    lost = 0
    for x in reversed(tg):
        if x.status == "ACT" and x.verified_start is False:
            lost += 1
        else:
            break
    prior_starts = sum(1 for x in tg[:len(tg) - lost] if x.verified_start)
    if lost >= 2 and prior_starts >= QB_MIN_STARTS:
        return {"weeks": [x.week for x in tg[-lost:]], "verified_starts": prior_starts}
    return None


def _top_teammate(x: PlayerWeek) -> tuple | None:
    if not x.teammates_share:
        return None
    n, s = max(x.teammates_share.items(), key=lambda kv: (kv[1], kv[0]))
    return n, s


def unemployment_label(history: list[PlayerWeek], pos: str, *, material_only: bool = True) -> Finding | None:
    """The label for the LAST week in `history` (one player's season so far, in
    week order). None when nothing is notable, or when material_only and the
    player is not established."""
    if not history:
        return None
    cur = history[-1]
    material = is_material(history, pos)
    if material_only and not material:
        return None
    ev = {"status": cur.status, "status_abbr": cur.status_abbr, "material": material, "week": cur.week}
    if pos == "QB":
        ev["verified_starts"] = sum(1 for x in history if x.verified_start)
    code = f"status {cur.status}" + (f", code {cur.status_abbr}" if cur.status_abbr else "")

    def done(label, n, text):
        return Finding(label, n, ev, text, cur.week)

    if cur.state == BYE:
        return done(LBL_BYE, 1, f"BYE: {cur.team} had no game in week {cur.week}.")
    if cur.state == PENDING:
        return done(LBL_UNKNOWN, 1, f"UNKNOWN: {cur.team}'s week-{cur.week} game is not final.")
    if cur.state == RESERVE:
        n = _run_length(history, lambda x: x.state == RESERVE)
        return done(LBL_RESERVE, n, f"RESERVE LIST {n} week{'s' * (n != 1)} ({code}; the code's meaning is not "
                                    "documented in this repo).")
    if cur.state == INACTIVE:
        n = _run_length(history, lambda x: x.state == INACTIVE)
        return done(LBL_INACTIVE, n, f"INACTIVE {n} week{'s' * (n != 1)} ({code}). A gameday status, "
                                     "not a role finding.")
    if cur.state == OFF_ROSTER:
        n = _run_length(history, lambda x: x.state == OFF_ROSTER)
        how = f"no roster row since status {cur.status}" if cur.status_inferred else code
        return done(LBL_OFF, n, f"OFF ROSTER {n} week{'s' * (n != 1)} ({how}).")
    if cur.state == ACTIVE_DNP or (pos == "K" and cur.state == ACTIVE_NO_OPP and cur.kick_att == 0
                                   and cur.team_kick_att > 0):
        n = _run_length(history, lambda x: x.state == ACTIVE_DNP or (
            pos == "K" and x.state == ACTIVE_NO_OPP and x.kick_att == 0))
        # spec: two straight such weeks for an established player also meets the role-reduction
        # rule; the label stays ACTIVE NO SNAPS (labels are checked in order) and the flag is kept
        ev["two_week_rule"] = material and n >= 2
        top = _top_teammate(cur)
        ev["top_teammate"] = top
        what = "no kick attempts" if pos == "K" else "no offensive snaps"
        text = f"ACTIVE NO SNAPS {n} week{'s' * (n != 1)}: on the active roster, {what}"
        if top:
            text += f"; {top[0]} had {_pct(top[1])} of his team's {OPP_WORD[pos]}"
        return done(LBL_NO_SNAPS, n, text + ". Cause not in the data.")
    if cur.state == UNKNOWN:
        if cur.team is None:
            why = "no roster row and nothing before it"
        elif cur.team_game:
            why = "game final but no usable snap row or roster status for him"
        else:
            why = "no participation evidence"
        return done(LBL_UNKNOWN, 1, f"UNKNOWN: {why}.")
    if pos in SKILL:
        r = role_reduction_r3g(history)
        if r["open"]:
            base, base_o, prior = r["base"]
            run = r["run"]
            g = _gainer(prior, run)
            ev.update({"base_snap": base, "base_share": base_o, "recent_snap": [x.snap_pct for x in run],
                       "recent_share": [x.share for x in run], "weeks": [x.week for x in run],
                       "baseline_weeks": [x.week for x in prior], "gainer": g, "rule": "R3g",
                       "neutral_skipped": r["neutral"]})
            text = (f"ROLE REDUCTION: snaps {_pct(base)} -> {', '.join(_pct(x.snap_pct) for x in run)} and "
                    f"{SHARE_WORD[pos]} {_pct(base_o)} -> {', '.join(_pct(x.share) for x in run)} in "
                    f"{_weeks_text([x.week for x in run])}")
            if g:
                text += f"; {g[0]}'s share rose {_pct(g[1])} -> {_pct(g[2])}"
            return done(LBL_ROLE, len(run), text + ". Cause not in the data.")
    if pos == "QB":
        ls = _lost_start(history)
        if ls:
            top = _top_teammate(cur)
            ev.update({"rule": "QB lost start", "weeks": ls["weeks"], "top_teammate": top})
            text = (f"ROLE REDUCTION (lost start): {ls['verified_starts']} verified starts, then another QB had "
                    f"the verified start in {_weeks_text(ls['weeks'])} while he was active")
            if top:
                text += f"; {top[0]} had {_pct(top[1])} of week {cur.week}'s dropbacks"
            return done(LBL_ROLE, len(ls["weeks"]), text + ". Cause not in the data.")
    return None


def week_findings(rows: list[PlayerWeek], week: int, always: set | frozenset = frozenset()) -> list[dict]:
    """Findings for `week`: every established player, plus every pid in `always`
    (e.g. rostered players) whether established or not. BYE is dropped."""
    out = []
    for (_season, pid), ws in series(rows).items():
        hist = [x for x in ws if x.week <= week]
        if not hist or hist[-1].week != week:
            continue
        f = unemployment_label(hist, hist[0].pos, material_only=pid not in always)
        if f is None or f.label == LBL_BYE:
            continue
        out.append({"pid": pid, "name": hist[-1].name, "pos": hist[0].pos, "team": hist[-1].team, "finding": f})
    order = {LBL_ROLE: 0, LBL_NO_SNAPS: 1, LBL_OFF: 2, LBL_RESERVE: 3, LBL_INACTIVE: 4, LBL_UNKNOWN: 5}
    return sorted(out, key=lambda x: (order.get(x["finding"].label, 9), x["pos"], x["name"]))
