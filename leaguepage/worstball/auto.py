"""The unattended weekly cycle: discover what is due, from the NFL schedule alone.

There is no week argument and nothing to edit each week. `plan` is pure:
given the season's schedule, the competition's stored state and the time,
it says which lock to stage or certify, which weeks to (re)score, and which
weeks to settle. scripts/worstball_auto.py executes the plan.

Discovery uses nflverse's schedule, never Sleeper's displayed week:
  deadline(W)      first kickoff of week W (Wednesday in 2026 weeks 1 and 12,
                   Christmas Eve in week 16, Saturday flexes in week 18)
  stage window     [deadline - 4 h, deadline - 2 min): take a pre-lock capture
  certify window   deadline + 20 min onward, until certified or declared missed
  score            every week up to the latest one that has started; the
                   fingerprint makes an unchanged week a no-op, so a stat
                   correction anywhere in the season is picked up
  settle           weeks whose current run is FINAL/CORRECTED and not yet
                   officially locked

A missed pre-lock capture is never repaired by a late run: the lock job
only captures before the deadline, and after it the state is MISSING until
the Commissioner resolves it (exit 4).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from leaguepage.nfl_stats import normalize as nz
from leaguepage.worstball import pipeline as pl

STAGE_BEFORE = timedelta(hours=4)
STAGE_CUTOFF = timedelta(minutes=2)
CERTIFY_AFTER = timedelta(minutes=20)


@dataclass
class Plan:
    now: datetime
    deadlines: dict = field(default_factory=dict)       # week -> first kickoff (UTC)
    stage: int | None = None                            # week to take a pre-lock capture for
    certify: list = field(default_factory=list)         # weeks past deadline+20m, lock not yet certified
    score: list = field(default_factory=list)
    settle: list = field(default_factory=list)
    notes: list = field(default_factory=list)


def deadlines(sd: nz.SeasonData) -> dict[int, datetime]:
    weeks = sorted({int(r["week"]) for r in sd.schedule.values() if r["game_type"] == "REG"})
    return {w: pl.week_window(sd, w)[0] for w in weeks}


def plan(sd: nz.SeasonData, config: dict, now: datetime, *, lock_states: dict | None = None,
         run_statuses: dict | None = None, official_locked: set | None = None) -> Plan:
    """lock_states: week -> snapshots state; run_statuses: week -> current run
    status; official_locked: weeks with an official result."""
    lock_states = lock_states or {}
    run_statuses = run_statuses or {}
    official_locked = official_locked or set()
    p = Plan(now=now, deadlines=deadlines(sd))
    weeks = set(config.get("regular_season_weeks") or []) | set((config.get("playoffs") or {}).get("weeks") or [])
    weeks &= set(p.deadlines)
    snapshot = config.get("lock_policy") == "snapshot"
    for w in sorted(weeks):
        d = p.deadlines[w]
        if snapshot and d - STAGE_BEFORE <= now < d - STAGE_CUTOFF:
            p.stage = w
        if snapshot and now >= d + CERTIFY_AFTER and lock_states.get(w) not in ("SNAPSHOT_CERTIFIED",
                                                                                 "RECONSTRUCTED"):
            p.certify.append(w)
        if now >= d:
            p.score.append(w)
        if run_statuses.get(w) in ("FINAL", "CORRECTED") and w not in official_locked:
            p.settle.append(w)
    if p.stage is None and snapshot:
        upcoming = [w for w in sorted(weeks) if p.deadlines[w] > now]
        if upcoming:
            w = upcoming[0]
            p.notes.append(f"next lock: week {w} at {p.deadlines[w].isoformat(timespec='minutes')}")
    return p


def sleeper_fetch(client):
    """A read-only GET returning (payload, Sleeper's server time from the
    HTTP Date header). Used only by the lock job."""
    def fetch(path: str):
        client._throttle()
        resp = client.session.get(f"{client.base_url}/{path}", timeout=20)
        resp.raise_for_status()
        server = parsedate_to_datetime(resp.headers["Date"]).astimezone(timezone.utc)
        return (resp.json() if resp.content else None), server
    return fetch
