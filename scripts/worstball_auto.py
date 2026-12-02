"""Unattended Worst Ball: discover what is due and do it. No week argument.

Usage:
    .venv/Scripts/python.exe scripts/worstball_auto.py --all-active --job score
    .venv/Scripts/python.exe scripts/worstball_auto.py --all-active --job lock
    .venv/Scripts/python.exe scripts/worstball_auto.py --config shadow_surfeit_2026 --job all --dry-run
    .venv/Scripts/python.exe scripts/worstball_auto.py --all-active --job all --now 2026-12-03T23:00:00Z

--job lock    official (lock_policy snapshot) competitions only: inside
              [deadline-4h, deadline-2m) take a pre-lock capture; from
              deadline+20m certify. A week with no pre-lock capture is
              MISSING: exit 4 and data/worstball/state/ALERT.txt; only the
              Commissioner can resolve it. Never captures after a deadline
              to stand in for a missed one.
--job score   sync nflverse (skip with --no-network), rescore every started
              week (unchanged weeks are no-ops), lock official results of
              settled weeks, write reports for new runs, list corrections
              that arrived after an official lock.
--dry-run     plan only: no sync, no capture, nothing written.
--now ISO     pretend it is that time; implies --dry-run.

Configs: every config/worstball/*.json with a competition_id whose season
is in progress (--all-active), or the ones named. An OFFICIAL config that
fails official.validate is skipped with its problems listed. Sleeper is
read-only and only the Worst Ball league's rosters/transactions are fetched;
League Page's own sync (scripts/sync.py) is never called. Logs append to
logs/worstball/<job>.log; per-competition state goes to
data/worstball/state/<competition_id>.json (derived; the DB is the authority).
Exit: 0 ok, 1 a step failed, 2 bad arguments, 3 another job is running,
4 a lock was missed and needs the Commissioner.
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.config import REPO_ROOT
from leaguepage.nfl_stats import fetch
from leaguepage.nfl_stats import normalize as nz
from leaguepage.nfl_stats.sources import WB_DATA_DIR
from leaguepage.worstball import auto
from leaguepage.worstball import competition as comp
from leaguepage.worstball import db
from leaguepage.worstball import eligibility as el
from leaguepage.worstball import league_source as ls
from leaguepage.worstball import official
from leaguepage.worstball import pipeline as pl
from leaguepage.worstball import reports as rp
from leaguepage.worstball import settlement as stl
from leaguepage.worstball import snapshots as snp

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

STATE_DIR = WB_DATA_DIR / "state"
LOG_DIR = REPO_ROOT / "logs" / "worstball"
EXIT_MISSED = 4


class Log:
    def __init__(self, job: str, write: bool):
        self.lines, self.job, self.write = [], job, write

    def __call__(self, msg: str):
        line = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {msg}"
        print(line, flush=True)
        self.lines.append(line)

    def flush(self):
        if self.write:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            with open(LOG_DIR / f"{self.job}.log", "a", encoding="utf-8") as fh:
                fh.write("\n".join(self.lines) + "\n")


def configs(names: list[str] | None) -> list[dict]:
    if names:
        return [pl.load_config(n) for n in names]
    out = []
    for path in sorted(pl.CONFIG_DIR.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        if "competition_id" in raw and "lineup" in raw:
            out.append(pl.load_config(str(path)))
    return out


def active(sd: nz.SeasonData, now: datetime) -> bool:
    dl = auto.deadlines(sd)
    return bool(dl) and min(dl.values()) - timedelta(days=30) <= now <= max(dl.values()) + timedelta(days=21)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument("--all-active", action="store_true")
    who.add_argument("--config", action="append")
    ap.add_argument("--job", choices=("lock", "score", "all"), required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-network", action="store_true")
    ap.add_argument("--now")
    a = ap.parse_args()
    now = datetime.now(timezone.utc)
    if a.now:
        now = datetime.fromisoformat(a.now.replace("Z", "+00:00"))
        a.dry_run = True
    log = Log(a.job, write=not a.dry_run)
    code = 0
    try:
        with db.run_lock():
            for cfg in configs(a.config):
                try:
                    code = max(code, run_one(cfg, a, now, log))
                except Exception as e:      # one competition failing never stops the others
                    log(f"[{cfg['competition_id']}] FAILED: {type(e).__name__}: {e}")
                    log(traceback.format_exc().rstrip().splitlines()[-1])
                    code = max(code, 1)
    except db.AlreadyRunning as e:
        log(f"not started: {e}")
        log.flush()
        return 3
    log.flush()
    return code


def run_one(cfg: dict, a, now: datetime, log) -> int:
    cid = cfg["competition_id"]
    if cfg["label"] == "OFFICIAL":
        errs = official.validate(cfg)
        if errs:
            # An OFFICIAL config that stops validating mid-season must not let a
            # lock pass silently: alert and fail. (The shipped sample is never
            # active: its placeholder league id is caught by --all-active below.)
            msg = f"[{cid}] official config not ready, nothing done: {'; '.join(errs[:3])}"
            log(msg)
            lid = str((cfg.get("sleeper") or {}).get("league_id") or "")
            if lid.isdigit() and not a.dry_run:
                alert(now, msg)
                return 1
            return 0
    charted = cfg["profile"] != "CORE"
    if not a.dry_run and not a.no_network and a.job in ("score", "all"):
        rep = fetch.sync_seasons([cfg["season"]], charted=charted)
        log(f"[{cid}] sync: {len(rep['changed'])} changed, {len(rep['missing_remote'])} missing upstream")
    sd = nz.load_season(cfg["season"], charted=charted)
    if not active(sd, now):
        log(f"[{cid}] season {cfg['season']} not in progress; nothing to do")
        return 0
    con = db.connect() if (not a.dry_run or db.DB_PATH.exists()) else None
    dl = auto.deadlines(sd)
    lock_states, statuses, locked = {}, {}, set()
    if con is not None:
        statuses = comp.week_statuses(con, cid)
        locked = {w for w in statuses if stl.official_run(con, cid, w)}
        if cfg.get("lock_policy") == "snapshot":
            lock_states = {w: snp.lock_state(con, cid, w, lock_at=d, now=now) for w, d in dl.items()}
    p = auto.plan(sd, cfg, now, lock_states=lock_states, run_statuses=statuses, official_locked=locked)
    log(f"[{cid}] plan: stage={p.stage} certify={p.certify} score={p.score} settle={p.settle} {' '.join(p.notes)}")
    code = 0
    if a.job in ("lock", "all"):
        code = max(code, lock_job(cfg, a, now, p, con, log))
        if con is not None and (cfg.get("settlement") or {}).get("accelerated", {}).get("enabled"):
            code = max(code, accelerated_settle(cfg, a, now, p, con, sd, log))
    if a.job in ("score", "all"):
        code = max(code, score_job(cfg, a, now, p, con, sd, log))
    if not a.dry_run:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        state = {"competition_id": cid, "updated_at": now.isoformat(timespec="seconds"), "exit_code": code,
                 "weeks": {str(w): {"deadline": dl[w].isoformat(), "status": comp.week_statuses(con, cid).get(w),
                                    "lock": lock_states.get(w)} for w in sorted(dl)}}
        tmp = STATE_DIR / f"{cid}.json.tmp"
        tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
        tmp.replace(STATE_DIR / f"{cid}.json")
    return code


def lock_job(cfg, a, now, p, con, log) -> int:
    cid = cfg["competition_id"]
    if cfg.get("lock_policy") != "snapshot":
        log(f"[{cid}] lock: not an official snapshot league; locks are reconstructed at scoring time")
        return 0
    code = 0
    if p.stage is not None:
        if a.dry_run or a.no_network:
            log(f"[{cid}] lock: would capture week {p.stage} (deadline {p.deadlines[p.stage].isoformat()})")
        else:
            from leaguepage.sleeper import SleeperClient
            con_l = ls.connect()
            meta = ls.sleeper_players(con_l)
            positions = {pid: m.get("fantasy_positions") or [] for pid, m in meta.items()}
            out = snp.capture(con, cid, p.stage, league_id=cfg["sleeper"]["league_id"],
                              lock_at=p.deadlines[p.stage], fetch=auto.sleeper_fetch(SleeperClient()),
                              player_positions=positions, schedule_sha256=_schedule_sha(cfg))
            log(f"[{cid}] lock: captured week {p.stage} ({out['kind']}, {out['sha256'][:12]})")
    for w in p.certify:
        refused = con is not None and con.execute(
            "SELECT 1 FROM lock_proofs WHERE competition_id=? AND week=? AND verdict='REFUSED'", (cid, w)).fetchone()
        if refused:
            log(f"[{cid}] lock: week {w} was REFUSED earlier; waiting for the Commissioner (no new capture)")
            code = max(code, 1)
            continue
        state = snp.lock_state(con, cid, w, lock_at=p.deadlines[w], now=now) if con is not None else "MISSING"
        if state == snp.MISSING:
            msg = (f"[{cid}] LOCK MISSED for week {w}: no pre-lock capture. Scoring stays INCOMPLETE until the "
                   f"Commissioner resolves it (snapshots.accept_reconstruction with a reason).")
            log(msg)
            if not a.dry_run:
                alert(now, msg)
            code = EXIT_MISSED
            continue
        if a.dry_run or a.no_network:
            log(f"[{cid}] lock: would take a post-lock capture and certify week {w} ({state})")
            continue
        from leaguepage.sleeper import SleeperClient
        con_l = ls.connect()
        meta = ls.sleeper_players(con_l)
        positions = {pid: m.get("fantasy_positions") or [] for pid, m in meta.items()}
        snp.capture(con, cid, w, league_id=cfg["sleeper"]["league_id"], lock_at=p.deadlines[w],
                    fetch=auto.sleeper_fetch(SleeperClient()), player_positions=positions,
                    schedule_sha256=_schedule_sha(cfg))
        out = snp.certify(con, cid, w, lock_at=p.deadlines[w], total_rosters=cfg["sleeper"]["total_rosters"],
                          position_caps=(cfg.get("roster") or {}).get("max_per_position"))
        log(f"[{cid}] lock: week {w} {'CERTIFIED' if out['certified'] else 'REFUSED'} {out['checks']}")
        if not out["certified"]:
            alert(now, f"[{cid}] LOCK REFUSED for week {w}: {out['checks']}. Nothing was locked; the "
                       "Commissioner must review (snapshots.accept_reconstruction with a reason).")
            code = max(code, 1)
    return code


def accelerated_settle(cfg, a, now, p, con, sd, log) -> int:
    """In the three hours before the next roster lock, rescore each consequential
    week that has no official result yet and lock it if its data is complete and
    its accelerated deadline has passed. The daily score task cannot do this: it
    never runs in the hour before a Thursday lock. Incomplete data is never forced."""
    cid = cfg["competition_id"]
    for w in sorted(pl.consequential_weeks(cfg)):
        nxt = p.deadlines.get(w + 1)
        if nxt is None or stl.official_run(con, cid, w) is not None:
            continue
        if not (nxt - timedelta(hours=3) <= now < nxt):
            continue
        if a.dry_run:
            log(f"[{cid}] week {w}: would try accelerated settlement before week {w + 1}'s lock")
            continue
        try:
            run = pl.run_week(cfg, w, season_data=sd, participation=el.load_participation(cfg["season"]),
                              as_of=now)
            log(f"[{cid}] week {w}: {run.status} (accelerated check)")
            settle_and_advance(cfg, con, p, log)
        except stl.SettlementError as e:
            # e.g. playoff seeding not frozen yet: the week waits, as in score_job (critic 3)
            log(f"[{cid}] week {w}: waiting ({e})")
    return 0


def _schedule_sha(cfg) -> str:
    sd = nz.load_season(cfg["season"], charted=cfg["profile"] != "CORE")
    return sd.revisions["schedules"]["sha256"] if "schedules" in sd.revisions else ""


def score_job(cfg, a, now, p, con, sd, log) -> int:
    cid = cfg["competition_id"]
    if a.dry_run:
        log(f"[{cid}] score: would rescore weeks {p.score} and settle {p.settle}")
        return 0
    pidx = el.load_participation(cfg["season"])
    code = 0
    settle_and_advance(cfg, con, p, log)
    for w in p.score:
        try:
            run = pl.run_week(cfg, w, season_data=sd, participation=pidx, as_of=now)
        except stl.SettlementError as e:
            # a playoff week whose pairings are not known yet waits; it never blocks the rest
            log(f"[{cid}] week {w}: waiting ({e})")
            continue
        log(f"[{cid}] week {w}: {run.status}{' new run ' + str(run.run_id) if run.created else ''}"
            + (f" ({run.reasons[0]})" if run.reasons and run.status not in ("FINAL", "CORRECTED") else ""))
        if run.created and run.run_id is not None:
            out = rp.write_week(rp.week_view(con, cfg, w), config=cfg,
                                max_chars=cfg.get("report", {}).get("max_message_chars", 1000))
            log(f"[{cid}] week {w}: reports {out}")
        note = stl.correction_notice(con, cid, w)
        if note:
            log(f"[{cid}] week {w}: correction after the official lock (official result unchanged; "
                f"would flip: {[t['team'] for t in note['would_flip']]})")
    settle_and_advance(cfg, con, p, log)
    return code


def settle_and_advance(cfg, con, p, log) -> None:
    """Lock every settled week, freeze playoff seeding once the regular season
    is locked, and record each playoff round from its official result. Each
    step is idempotent and stored once; none is ever regenerated."""
    cid = cfg["competition_id"]
    for w in sorted(set(p.settle) | {w for w, s in comp.week_statuses(con, cid).items()
                                     if s in ("FINAL", "CORRECTED")}):
        out = stl.settle_week(con, cid, w)
        if out["action"] == "locked":
            log(f"[{cid}] week {w}: official result locked (run {out['official_run']})")
    po = cfg.get("playoffs") or {}
    if not po.get("weeks") or not cfg.get("regular_season_weeks"):
        return
    if stl.playoff_seeding(con, cid) is None:
        if all(stl.official_run(con, cid, w) for w in cfg["regular_season_weeks"]):
            log(f"[{cid}] playoff seeding frozen: {stl.freeze_seeding(con, cfg)}")
        else:
            return
    for w in po["weeks"]:
        if stl.official_run(con, cid, w) is None:
            break
        decided = con.execute("SELECT 1 FROM playoff_rounds WHERE competition_id=? AND week=?", (cid, w)).fetchone()
        games = stl.decide_round(con, cfg, w)
        if not decided:
            log(f"[{cid}] playoff week {w} decided: winners {[g['winner'] for g in games]}")


def alert(now, msg: str) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(STATE_DIR / "ALERT.txt", "a", encoding="utf-8") as fh:
        fh.write(f"{now.isoformat(timespec='seconds')} {msg}\n")


if __name__ == "__main__":
    raise SystemExit(main())
