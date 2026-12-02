"""The weekly Worst Ball run on real data: lock -> identify -> score -> status -> persist.

Inputs: a league config (config/worstball/*.json), the nflverse cache, and
League Page's Sleeper data read through league_source (read-only).

Roster locks follow the league's policy: frozen at the week's first
scheduled kickoff. For a past week the lock is RECONSTRUCTED from Sleeper's
own weekly roster record (the matchup `players` array, fetched after the
week was played) with every transaction processed after the lock reversed.
A week whose Sleeper record was fetched before it was played (a preseason
copy) cannot be locked that way and is not scored.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from leaguepage.nfl_stats import identity as idn
from leaguepage.nfl_stats import normalize as nz
from leaguepage.nfl_stats import sources as src
from leaguepage.worstball import competition as comp
from leaguepage.worstball import db
from leaguepage.worstball import eligibility as el
from leaguepage.worstball import league_source as ls
from leaguepage.worstball import lineup as lu
from leaguepage.worstball import rules
from leaguepage.worstball import scoring
from leaguepage.worstball import stats as st
from leaguepage.worstball import vacancy as vc
from leaguepage.worstball import weekly as wk

CONFIG_DIR = rules.RULES_DIR
FANTASY_POSITIONS = ("QB", "RB", "WR", "TE", "K", "DEF")
EASTERN = ZoneInfo("America/New_York")


def load_config(name_or_path: str) -> dict:
    path = Path(name_or_path)
    if path.suffix != ".json":
        path = CONFIG_DIR / f"{name_or_path}.json"
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    for key in ("competition_id", "label", "season", "ruleset", "profile", "lineup", "slot_eligibility", "vacancy"):
        if key not in cfg:
            raise ValueError(f"{path.name}: missing {key}")
    for slot in cfg["lineup"]:
        if slot not in cfg["slot_eligibility"]:
            raise ValueError(f"{path.name}: slot {slot} has no eligibility rule")
    return cfg


# --- time -------------------------------------------------------------------

def kickoff_utc(sched_row: dict) -> datetime:
    """nflverse schedules give gameday + gametime in US Eastern."""
    local = datetime.strptime(f"{sched_row['gameday']} {sched_row['gametime']}", "%Y-%m-%d %H:%M")
    return local.replace(tzinfo=EASTERN).astimezone(timezone.utc)


def week_window(sd: nz.SeasonData, week: int) -> tuple[datetime, datetime]:
    games = nz.scheduled_games(sd, week)
    if not games:
        raise LookupError(f"no {sd.season} week {week} games in the schedule")
    times = [kickoff_utc(sd.schedule[g]) for g in games]
    return min(times), max(times)


# --- locks -----------------------------------------------------------------

def reconstruct_lock(con_league, league_id: str, week: int, lock_at: datetime, last_kickoff: datetime,
                     sleeper_meta: dict) -> dict[int, dict]:
    rosters = ls.week_rosters(con_league, league_id, week)
    if not rosters:
        raise LookupError(f"no Sleeper record for week {week}")
    out = {}
    lock_ms = int(lock_at.timestamp() * 1000)
    all_tx = [t for t in ls.transactions(con_league, league_id) if t["leg"] == week]
    undated = [t["transaction_id"] for t in all_tx if not t["status_updated"]]
    if undated:
        raise LookupError(f"week {week}: transactions {undated} have no processing time; cannot place "
                          "them before or after the lock")
    txs = [t for t in all_tx if t["status_updated"] > lock_ms]
    for rid, info in rosters.items():
        fetched = datetime.fromisoformat(info["fetched_at"].replace("Z", "+00:00"))
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        if fetched < last_kickoff:
            raise LookupError(f"week {week} Sleeper record was fetched {info['fetched_at']}, before the week was "
                              "played; it is not that week's roster")
        players = set(info["players"])
        reversed_tx = []
        # Undo newest first. Waiver batches share a millisecond, so ties fall
        # back to the transaction id (Sleeper ids increase with creation).
        for t in sorted(txs, key=_tx_order, reverse=True):
            for pid, r in t["adds"].items():
                if _rid(r) == rid:
                    players.discard(pid)
                    reversed_tx.append(f"undo add {pid} ({t['type']})")
            for pid, r in t["drops"].items():
                if _rid(r) == rid:
                    players.add(pid)
                    reversed_tx.append(f"undo drop {pid} ({t['type']})")
        out[rid] = {
            "players": [{"sleeper_id": pid, "positions": positions_for(pid, sleeper_meta)} for pid in sorted(players)],
            "evidence": {"source": "sleeper weekly matchup roster record", "fetched_at": info["fetched_at"],
                         "reversed_after_lock": reversed_tx,
                         "positions": "Sleeper fantasy_positions as of the last player sync (not historical)"},
        }
    return out


def _tx_order(t: dict) -> tuple:
    tid = str(t.get("transaction_id") or "")
    return (t["status_updated"] or 0, int(tid) if tid.isdigit() else 0, tid)


def _rid(r) -> int | None:
    try:
        return int(r)
    except (TypeError, ValueError):
        return None


def positions_for(pid: str, sleeper_meta: dict) -> list[str]:
    if idn.dst_team(pid):
        return ["DEF"]
    meta = sleeper_meta.get(pid) or {}
    return [p for p in meta.get("fantasy_positions") or [] if p in FANTASY_POSITIONS]


# --- the week --------------------------------------------------------------

@dataclass
class WeekRun:
    config: dict
    week: int
    status: str
    reasons: list
    result: wk.WeekResult | None
    run_id: int | None
    created: bool
    names: dict
    lock_method: str


def _nfl_team_index(sd: nz.SeasonData, week: int) -> dict:
    games = set(nz.scheduled_games(sd, week))
    return {gsis: row["team"] for (gid, gsis), row in sd.stats_player.items() if gid in games}


def build_player_weeks(sd: nz.SeasonData, week: int, locked: dict, sleeper_meta: dict, mappings: dict,
                       pidx: el.ParticipationIndex) -> dict:
    completed = set(nz.completed_games(sd, week))
    team_by_stats = _nfl_team_index(sd, week)
    out = {}
    for rid, lock in locked.items():
        players = {}
        for p in lock["players"]:
            pid = p["sleeper_id"]
            positions = tuple(p["positions"])
            meta = sleeper_meta.get(pid) or {}
            dst = idn.dst_team(pid)
            if dst:
                gid = nz.team_game(sd, week, dst)
                part = el.dst_participation(game_id=gid, game_completed=gid in completed)
                line = nz.dst_line(sd, gid, dst) if gid in completed else None
                players[pid] = wk.PlayerWeek(pid, f"{dst} D/ST", positions, dst, line, part)
                continue
            m = mappings.get(pid)
            name = meta.get("name") or pid
            if not idn.usable(m):
                why = "identity unresolved" if m is None or m.state == idn.UNRESOLVED else \
                    f"identity conflict: {'; '.join(m.conflicts)}"
                players[pid] = wk.PlayerWeek(pid, name, positions, meta.get("team") or "", None,
                                             el.Participation(el.UNKNOWN, why), why)
                continue
            gsis = m.gsis_id
            status_team = pidx.roster_status.get((week, gsis), (None, None))[1]
            team = team_by_stats.get(gsis) or status_team or meta.get("team")
            gid = nz.team_game(sd, week, team) if team else None
            line = None
            if gid in completed:
                line = nz.player_line(sd, gid, gsis, team=team, name=name)
            part = el.player_participation(game_id=gid, game_completed=gid in completed, gsis=gsis, week=week,
                                           line=line, index=pidx,
                                           kickers_in_game=el.kicker_ids(sd.pbp, gid) if gid else None)
            if not team:
                part = el.Participation(el.NOT_ON_NFL_ROSTER, "no NFL team")
            if (not el.eligible(part) and line is not None and not line.source.get("stats_row")
                    and all(v == st.OK for v in line.status.values() if v != st.NOT_APPLICABLE)):
                line = None      # no evidence of a game line; do not show a manufactured zero
            players[pid] = wk.PlayerWeek(pid, name, positions, team or "", line, part)
        out[rid] = players
    return out


def pool_minimums(sd: nz.SeasonData, week: int, ruleset, profile: str) -> dict:
    scored = []
    for line in nz.week_player_lines(sd, week):
        s = scoring.score_line(line, ruleset, profile)
        pos = {"FB": "RB", "HB": "RB"}.get(line.position, line.position)
        scored.append((pos, line, s.total, el.had_opportunity(line)))
    for line in nz.week_dst_lines(sd, week):
        scored.append(("DEF", line, scoring.score_line(line, ruleset, profile).total, True))
    return vc.starter_pool_minimums(scored)


def consequential_weeks(config: dict) -> set:
    """Weeks whose official result the next week's pairings depend on: the last
    regular-season week (it sets the seeds) and every playoff week but the last."""
    reg = list(config.get("regular_season_weeks") or [])
    po = list((config.get("playoffs") or {}).get("weeks") or [])
    return ({reg[-1]} if reg and po else set()) | set(po[:-1])


def settle_deadline(ended: datetime, *, hours: int, accelerated: dict | None = None,
                    next_lock: datetime | None = None) -> tuple[datetime, bool]:
    """When a week's result may settle. Ordinarily `hours` after its last game
    ENDED. For a consequential week with accelerated settlement enabled:
    min(ordinary, next roster lock - margin), but never earlier than
    min_hours_after_end. Returns (deadline, accelerated?). Settlement still
    requires complete data: an early deadline never forces a result."""
    ordinary = ended + timedelta(hours=hours)
    if not accelerated or not accelerated.get("enabled") or next_lock is None:
        return ordinary, False
    early = next_lock - timedelta(minutes=int(accelerated.get("lock_margin_minutes", 60)))
    floor = ended + timedelta(hours=float(accelerated.get("min_hours_after_end", 36)))
    if early < ordinary and early >= floor:
        return early, True
    return ordinary, False


def week_status(sd: nz.SeasonData, week: int, result: wk.WeekResult, *, settlement_hours: int,
                as_of: datetime, lock_ok: bool, accelerated: dict | None = None,
                next_lock: datetime | None = None) -> tuple[str, list]:
    scheduled = nz.scheduled_games(sd, week)
    completed = nz.completed_games(sd, week)
    if not completed:
        return wk.SCHEDULED, ["no game of the week has finished"]
    if len(completed) < len(scheduled):
        return wk.IN_PROGRESS, [f"{len(completed)}/{len(scheduled)} games final"]
    reasons = []
    incomplete = False
    if not lock_ok:
        incomplete = True
        reasons.append("no valid roster lock")
    stat_games = {g for g, _ in sd.stats_player}
    team_games = {g for g, _ in sd.stats_team}
    for g in completed:
        if g not in stat_games or g not in team_games or g not in sd.pbp["games"]:
            incomplete = True
            reasons.append(f"{g}: source rows missing")
    provisional = False
    for t in result.teams.values():
        for severity, text in t.provisional_reasons:
            if severity == wk.INCOMPLETE:
                incomplete = True
            else:
                provisional = True
            reasons.append(text)
    _, last = week_window(sd, week)
    ended = week_completed_at(sd, week)
    settling = False
    if ended is None:
        provisional = True
        reasons.append("no completion time for the week's last game yet")
    else:
        # 72 h after the final game actually ENDED (its last play), not after kickoff;
        # a consequential playoff week may settle one hour before the next lock instead
        settle_at, early = settle_deadline(ended, hours=settlement_hours, accelerated=accelerated,
                                           next_lock=next_lock)
        if as_of < settle_at:
            settling = True
            why = (f"accelerated: {int((accelerated or {}).get('lock_margin_minutes', 60))} min before the next "
                   f"roster lock" if early else f"{settlement_hours} h after the last game ended "
                   f"{ended.isoformat(timespec='minutes')}")
            reasons.append(f"settles {settle_at.isoformat(timespec='minutes')} ({why})")
        elif early and as_of < ended + timedelta(hours=settlement_hours):
            # only a week that really settles before the ordinary deadline is "early"; one
            # whose data arrived after it settles the ordinary way (critic 3)
            reasons.append(f"settled early ({settle_at.isoformat(timespec='minutes')}, before the next roster lock)")
    data_ts = sd.revisions["stats_player"]["updated_at"]
    try:
        # the stat files must postdate the end of the last game (by its last play when known)
        if datetime.fromisoformat(data_ts.replace("Z", "+00:00")) < (ended or last + timedelta(hours=4)):
            provisional = True
            reasons.append("stat files predate the end of the week")
    except ValueError:
        provisional = True
        reasons.append("stat file timestamp unknown")
    if incomplete:
        return wk.INCOMPLETE, reasons
    if provisional:
        return wk.PROVISIONAL, reasons
    if settling:
        return wk.DATA_COMPLETE, reasons
    return wk.FINAL, reasons


def week_completed_at(sd: nz.SeasonData, week: int) -> datetime | None:
    """When the week's last game ended: the latest last-play timestamp across its
    games. None until every scheduled game is complete and timestamped."""
    games = nz.scheduled_games(sd, week)
    if not games or len(nz.completed_games(sd, week)) < len(games):
        return None
    stamps = []
    for g in games:
        t = sd.pbp["games"].get(g, {}).get("last_play_utc")
        if not t:
            return None
        stamps.append(datetime.fromisoformat(t.replace("Z", "+00:00")))
    return max(stamps)


def run_week(config: dict, week: int, *, wb_db_path: Path = db.DB_PATH, league_db_path: Path | None = None,
             as_of: datetime | None = None, season_data: nz.SeasonData | None = None,
             participation: el.ParticipationIndex | None = None, persist: bool = True,
             ruleset: rules.Ruleset | None = None, identity_map: dict | None = None,
             evidence: bool = True, pairings: list | None = None) -> WeekRun:
    """persist=False computes without touching any database (the scoring lab)."""
    as_of = as_of or datetime.now(timezone.utc)
    if ruleset is not None and persist:
        raise ValueError("an override ruleset is for read-only experiments; it can never be persisted")
    ruleset = ruleset or rules.load_ruleset(config["ruleset"])
    profile = config["profile"]
    sd = season_data or nz.load_season(config["season"], charted=profile != "CORE")
    pidx = participation or el.load_participation(config["season"])
    con_l = ls.connect(league_db_path) if league_db_path else ls.connect()
    sl = config["sleeper"]
    league_id = ls.find_league(con_l, sl.get("total_rosters"), sl["season"], sl.get("league_id", ""))
    first, last = week_window(sd, week)
    con = db.connect(wb_db_path) if persist or Path(wb_db_path).exists() else None
    if persist:
        comp.ensure_competition(con, config, ruleset)
    locks = comp.load_locks(con, config["competition_id"], week) if con is not None else {}
    method = "STORED"
    all_meta = ls.sleeper_players(con_l)
    if not locks and config.get("lock_policy") == "snapshot":
        # An official competition never manufactures a lock after the fact:
        # only a certified snapshot or an audited Commissioner reconstruction.
        state = "no lock"
        if con is not None:
            from leaguepage.worstball import snapshots as snp
            state = snp.lock_state(con, config["competition_id"], week, lock_at=first, now=as_of)
        return WeekRun(config, week, wk.INCOMPLETE,
                       [f"roster lock {state}: needs a certified snapshot or a Commissioner reconstruction"],
                       None, None, False, {}, "NONE")
    if not locks:
        try:
            rebuilt = reconstruct_lock(con_l, league_id, week, first, last, all_meta)
            method = "RECONSTRUCTED"
            if persist:
                with db.transaction(con):
                    for rid, lk in rebuilt.items():
                        comp.save_lock(con, config["competition_id"], week, rid, lk["players"],
                                       lock_time=first.isoformat(), method=method, evidence=lk["evidence"])
                locks = comp.load_locks(con, config["competition_id"], week)
            else:
                locks = {rid: {"players": lk["players"], "method": method} for rid, lk in rebuilt.items()}
        except LookupError as e:
            return WeekRun(config, week, wk.INCOMPLETE, [str(e)], None, None, False, {}, "NONE")
    else:
        method = next(iter(locks.values()))["method"]
    sleeper_ids = sorted({p["sleeper_id"] for lk in locks.values() for p in lk["players"]
                          if not idn.dst_team(p["sleeper_id"])})
    index = idn.roster_file_index([src.local_path(src.SOURCES["weekly_rosters"], y)
                                   for y in range(max(2022, config["season"] - 4), config["season"] + 1)
                                   if src.local_path(src.SOURCES["weekly_rosters"], y).exists()])
    if identity_map is not None:
        # recomputing a stored run: use the crosswalk that run used, not today's
        mappings = {sid: idn.Mapping(sid, g, idn.RESOLVED, {}, ["stored with the run"]) if g else
                    idn.Mapping(sid, None, idn.UNRESOLVED) for sid, g in identity_map.items()}
    else:
        mappings = idn.resolve(sleeper_ids, all_meta, index, idn.load_overrides())
    rosters = build_player_weeks(sd, week, locks, all_meta, mappings, pidx)
    if week in (config.get("playoffs") or {}).get("weeks", []):
        # Worst Ball's own bracket, never Sleeper's (which follows conventional standings)
        from leaguepage.worstball import settlement
        pairs = settlement.playoff_pairings(con, config, week) if con is not None else []
    else:
        pairs = ls.pairings(con_l, league_id, week)
    names = ls.public_team_names(con_l, sl["league_slug"], sorted(rosters))
    pool = pool_minimums(sd, week, ruleset, profile)
    slots = tuple(config["lineup"])
    elig = {k: tuple(v) for k, v in config["slot_eligibility"].items()}
    if pairings is not None:
        if persist:
            raise ValueError("stored pairings are for recomputation; a persisted run reads its own")
        pairs = [tuple(p) for p in pairings]
    result = wk.compute_week(week, rosters, pairs, ruleset, profile, slots, elig, config["vacancy"], pool,
                             objective=config.get("lineup_objective", lu.FILLED_FIRST))
    accel = (config.get("settlement") or {}).get("accelerated")
    next_lock = None
    if accel and week in consequential_weeks(config):
        try:
            next_lock = week_window(sd, week + 1)[0]
        except LookupError:
            next_lock = None
    status, reasons = week_status(sd, week, result, settlement_hours=config.get("settlement_hours", 72),
                                  accelerated=accel, next_lock=next_lock,
                                  as_of=as_of,
                                  lock_ok=bool(locks) and len(locks) == sl.get("total_rosters", len(locks)))
    run_id, created = None, False
    if persist:
        revisions = {k: {"sha256": v["sha256"], "updated_at": v["updated_at"]} for k, v in sd.revisions.items()}
        for k, v in (pidx.revisions or {}).items():
            revisions[k] = {"sha256": v["sha256"], "updated_at": v["updated_at"]}
        revisions["vacancy_rules"] = {s: [str(r.points), r.forfeit] for s, r in sorted(result.vacancy_rules.items())}
        # what a later recompute must not read live (tranche-3 red team): the code that scored,
        # the moment the status was decided, the pairings used and the ruleset by fingerprint
        from leaguepage.worstball import forecast as fc
        revisions["code"] = fc.code_version()
        revisions["as_of"] = as_of.isoformat(timespec="seconds")
        revisions["pairings"] = [list(p) for p in pairs]
        revisions["ruleset_fingerprint"] = ruleset.fingerprint
        revisions["identity"] = {sid: (m.gsis_id if idn.usable(m) else None) for sid, m in sorted(mappings.items())}
        if evidence and sd.season == config["season"]:
            from leaguepage.nfl_stats import evidence as ev
            bundle = ev.build_bundle(sd.season, week, charted=profile != "CORE")
            revisions["evidence_bundle"] = bundle["bundle_id"]
        revisions["roster_locks"] = {str(rid): {"version": lk.get("version"), "fingerprint": lk.get("fingerprint"),
                                                "method": lk.get("method")} for rid, lk in sorted(locks.items())}
        run_id, created = comp.record_week(con, config["competition_id"], result, status=status, reasons=reasons,
                                           source_revisions=revisions, names=names)
    return WeekRun(config, week, status, reasons, result, run_id, created, names, method)


def recompute_run(config: dict, run_id: int, *, wb_db_path: Path = db.DB_PATH,
                  league_db_path: Path | None = None) -> dict:
    """Recompute a stored run from its own evidence bundle, identity crosswalk and
    locks -- not from the live cache -- and compare every team and player total.

    This is independent recomputation: the scores are produced again by the
    engine from source rows. Reading the stored contributions back would only
    REPRODUCE them."""
    from leaguepage.nfl_stats import evidence as ev
    con = db.connect(wb_db_path)
    run = con.execute("SELECT * FROM score_runs WHERE run_id=?", (run_id,)).fetchone()
    if run is None or run["competition_id"] != config["competition_id"]:
        raise LookupError(f"run {run_id} is not a run of {config['competition_id']}")
    revs = json.loads(run["source_revisions_json"])
    if "evidence_bundle" not in revs:
        raise LookupError(f"run {run_id} predates evidence bundles; it can be reproduced, not recomputed")
    bundle = ev.bundle_cache_dir(config["season"], run["week"], revs["evidence_bundle"])
    sd = nz.load_season(config["season"], charted=config["profile"] != "CORE", cache_dir=bundle)
    pidx = el.load_participation(config["season"], cache_dir=bundle)
    # the run's own ruleset body and pairings when it stored them (runs since bc7878f);
    # otherwise the live file and Sleeper pairings, and the result says so
    ruleset, used = None, {"ruleset": "live file", "pairings": "live"}
    fp = revs.get("ruleset_fingerprint")
    row = con.execute("SELECT body_json FROM ruleset_bodies WHERE fingerprint=?", (fp,)).fetchone() if fp else None
    if row is not None:
        ruleset = rules.ruleset_from_dict(json.loads(row["body_json"]))
        if ruleset.fingerprint != fp:
            raise ValueError(f"run {run_id}: stored ruleset body does not hash to {fp[:12]}")
        used["ruleset"] = "stored body"
    elif fp and rules.load_ruleset(config["ruleset"]).fingerprint != fp:
        raise ValueError(f"run {run_id}: ruleset file changed since the run and no body was stored")
    if "pairings" in revs:
        used["pairings"] = "stored"
    again = run_week(config, run["week"], wb_db_path=wb_db_path, league_db_path=league_db_path,
                     season_data=sd, participation=pidx, persist=False, identity_map=revs.get("identity", {}),
                     evidence=False, ruleset=ruleset, pairings=revs.get("pairings"))
    stored_teams = {r["roster_id"]: r["points"] for r in
                    con.execute("SELECT roster_id, points FROM team_results WHERE run_id=?", (run_id,))}
    stored_players = {(r["roster_id"], r["sleeper_id"]): r["total"] for r in
                      con.execute("SELECT roster_id, sleeper_id, total FROM player_scores WHERE run_id=?", (run_id,))}
    team_diffs = [(rid, pts, str(again.result.teams[rid].total)) for rid, pts in stored_teams.items()
                  if str(again.result.teams[rid].total) != pts]
    player_diffs = []
    for (rid, sid), total in stored_players.items():
        sc = again.result.teams[rid].scores.get(sid)
        new = None if sc is None or sc.total is None else str(sc.total)
        if new != total:
            player_diffs.append((rid, sid, total, new))
    return {"run_id": run_id, "week": run["week"], "bundle": revs["evidence_bundle"], "teams": len(stored_teams),
            "players": len(stored_players), "team_diffs": team_diffs, "player_diffs": player_diffs,
            "identical": not team_diffs and not player_diffs, "inputs": used}
