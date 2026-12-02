"""The Worst Ball database (data/worstball/worstball.sqlite3) and its run lock.

A separate file from League Page's data/league.sqlite3, which Worst Ball only
ever opens read-only. Everything here is insert-only history: a rescore adds a
new score run and moves the week's pointer; it never edits or deletes an
earlier run, a lock or a result.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from leaguepage.nfl_stats.sources import WB_DATA_DIR

DB_PATH = WB_DATA_DIR / "worstball.sqlite3"
LOCK_PATH = WB_DATA_DIR / "worstball.lock"

SCHEMA = """
CREATE TABLE IF NOT EXISTS competitions (
    competition_id TEXT PRIMARY KEY,
    label TEXT NOT NULL,                 -- SHADOW | RECONSTRUCTED | OFFICIAL | FIXTURE
    config_json TEXT NOT NULL,
    config_fingerprint TEXT NOT NULL,
    ruleset_key TEXT NOT NULL,
    ruleset_fingerprint TEXT NOT NULL,
    profile TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS roster_locks (
    competition_id TEXT NOT NULL,
    week INTEGER NOT NULL,
    roster_id INTEGER NOT NULL,
    version INTEGER NOT NULL,
    players_json TEXT NOT NULL,          -- [{sleeper_id, positions}]
    lock_time TEXT NOT NULL,             -- UTC ISO
    method TEXT NOT NULL,                -- SNAPSHOT | RECONSTRUCTED | FIXTURE
    evidence_json TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    reason TEXT NOT NULL,                -- why this version exists (audited corrections)
    created_at TEXT NOT NULL,
    PRIMARY KEY (competition_id, week, roster_id, version)
);
CREATE TABLE IF NOT EXISTS lock_captures (    -- insert-only Sleeper observations (snapshots.py)
    capture_id INTEGER PRIMARY KEY AUTOINCREMENT,
    competition_id TEXT NOT NULL,
    week INTEGER NOT NULL,
    kind TEXT NOT NULL,                  -- A: before the lock (server time) | B: after it
    server_time TEXT NOT NULL,           -- Sleeper's HTTP Date, UTC ISO
    local_time TEXT NOT NULL,
    lock_time TEXT NOT NULL,             -- the lock this capture was taken against
    rosters_json TEXT NOT NULL,          -- [{roster_id, players, reserve, taxi}] -- no owner or user ids
    transactions_json TEXT NOT NULL,     -- [{transaction_id, status, status_updated, type, adds, drops}]
    positions_json TEXT NOT NULL,        -- {sleeper_id: [fantasy positions]} at capture time
    schedule_sha256 TEXT NOT NULL,
    sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lock_proofs (      -- insert-only certification attempts
    proof_id INTEGER PRIMARY KEY AUTOINCREMENT,
    competition_id TEXT NOT NULL,
    week INTEGER NOT NULL,
    verdict TEXT NOT NULL,               -- CERTIFIED | REFUSED | RECONSTRUCTED (Commissioner)
    checks_json TEXT NOT NULL,
    captures_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    decided_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ruleset_bodies (    -- the exact ruleset every competition was registered with
    fingerprint TEXT PRIMARY KEY,
    ruleset_key TEXT NOT NULL,
    body_json TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS ruleset_bodies_no_update BEFORE UPDATE ON ruleset_bodies
    BEGIN SELECT RAISE(ABORT, 'ruleset bodies are insert-only'); END;
CREATE TRIGGER IF NOT EXISTS ruleset_bodies_no_delete BEFORE DELETE ON ruleset_bodies
    BEGIN SELECT RAISE(ABORT, 'ruleset bodies are insert-only'); END;
CREATE TABLE IF NOT EXISTS forecast_batches (  -- insert-only prospective forecasts (forecast.py)
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    season INTEGER NOT NULL,
    week INTEGER NOT NULL,
    method TEXT NOT NULL,
    ruleset_key TEXT NOT NULL,
    ruleset_fingerprint TEXT NOT NULL,
    created_at TEXT NOT NULL,            -- must be before first_kickoff
    first_kickoff TEXT NOT NULL,
    data_through_week INTEGER NOT NULL,
    revisions_json TEXT NOT NULL,        -- source revisions the inputs were read from
    notes TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS forecasts (
    batch_id INTEGER NOT NULL,
    gsis_id TEXT NOT NULL,
    name TEXT NOT NULL,
    position TEXT NOT NULL,
    team TEXT NOT NULL,
    p_available REAL NOT NULL,
    expected_if_plays REAL NOT NULL,
    expected_per_week REAL NOT NULL,
    low80 REAL NOT NULL,
    high80 REAL NOT NULL,
    evidence_json TEXT NOT NULL,
    PRIMARY KEY (batch_id, gsis_id)
);
CREATE TABLE IF NOT EXISTS forecast_batch_meta (
    batch_id INTEGER PRIMARY KEY,
    meta_json TEXT NOT NULL,             -- ruleset body, code version, input fingerprint, source times, params
    batch_sha256 TEXT NOT NULL           -- hash of the batch row and every forecast row
);
-- one batch per (week, method, ruleset): nobody can keep several and pick the best later
CREATE UNIQUE INDEX IF NOT EXISTS forecast_batch_once ON forecast_batches (season, week, method, ruleset_fingerprint);
-- the fingerprint hashes a ruleset's notes too: one batch per ruleset KEY as well
CREATE UNIQUE INDEX IF NOT EXISTS forecast_batch_once_key ON forecast_batches (season, week, method, ruleset_key);
CREATE TRIGGER IF NOT EXISTS forecast_batches_no_update BEFORE UPDATE ON forecast_batches
    BEGIN SELECT RAISE(ABORT, 'forecasts are insert-only'); END;
CREATE TRIGGER IF NOT EXISTS forecast_batches_no_delete BEFORE DELETE ON forecast_batches
    BEGIN SELECT RAISE(ABORT, 'forecasts are insert-only'); END;
CREATE TRIGGER IF NOT EXISTS forecasts_no_update BEFORE UPDATE ON forecasts
    BEGIN SELECT RAISE(ABORT, 'forecasts are insert-only'); END;
CREATE TRIGGER IF NOT EXISTS forecasts_no_delete BEFORE DELETE ON forecasts
    BEGIN SELECT RAISE(ABORT, 'forecasts are insert-only'); END;
CREATE TRIGGER IF NOT EXISTS forecast_meta_no_update BEFORE UPDATE ON forecast_batch_meta
    BEGIN SELECT RAISE(ABORT, 'forecasts are insert-only'); END;
CREATE TRIGGER IF NOT EXISTS forecast_meta_no_delete BEFORE DELETE ON forecast_batch_meta
    BEGIN SELECT RAISE(ABORT, 'forecasts are insert-only'); END;
CREATE TABLE IF NOT EXISTS forecast_outcomes (
    batch_id INTEGER NOT NULL,
    gsis_id TEXT NOT NULL,
    eligible INTEGER NOT NULL,
    observed REAL,                       -- NULL when the player had no eligible appearance
    evaluated_at TEXT NOT NULL,
    PRIMARY KEY (batch_id, gsis_id)
);
CREATE TRIGGER IF NOT EXISTS forecast_outcomes_no_update BEFORE UPDATE ON forecast_outcomes
    BEGIN SELECT RAISE(ABORT, 'forecast outcomes are insert-only'); END;
CREATE TRIGGER IF NOT EXISTS forecast_outcomes_no_delete BEFORE DELETE ON forecast_outcomes
    BEGIN SELECT RAISE(ABORT, 'forecast outcomes are insert-only'); END;
CREATE TABLE IF NOT EXISTS score_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    competition_id TEXT NOT NULL,
    week INTEGER NOT NULL,
    content_fingerprint TEXT NOT NULL,   -- sha256 of every scored value, state and result
    status TEXT NOT NULL,
    status_reasons_json TEXT NOT NULL,
    source_revisions_json TEXT NOT NULL,
    vacancy_rules_json TEXT NOT NULL,
    supersedes_run_id INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS player_scores (
    run_id INTEGER NOT NULL,
    roster_id INTEGER NOT NULL,
    sleeper_id TEXT NOT NULL,
    entity_id TEXT,                      -- GSIS id or NFL team for a DST
    name TEXT NOT NULL,
    positions TEXT NOT NULL,
    nfl_team TEXT,
    game_id TEXT,
    participation TEXT NOT NULL,
    participation_reason TEXT NOT NULL,
    total TEXT,                          -- exact decimal string; NULL when no line
    score_status TEXT,
    contributions_json TEXT NOT NULL,
    stat_line_json TEXT NOT NULL,
    line_fingerprint TEXT,
    PRIMARY KEY (run_id, roster_id, sleeper_id)
);
CREATE TABLE IF NOT EXISTS lineups (
    run_id INTEGER NOT NULL,
    roster_id INTEGER NOT NULL,
    slot_index INTEGER NOT NULL,
    slot TEXT NOT NULL,
    sleeper_id TEXT,                     -- NULL = vacancy
    points TEXT NOT NULL,
    note TEXT NOT NULL,
    PRIMARY KEY (run_id, roster_id, slot_index)
);
CREATE TABLE IF NOT EXISTS team_results (
    run_id INTEGER NOT NULL,
    roster_id INTEGER NOT NULL,
    team_name TEXT NOT NULL,
    opponent_roster_id INTEGER,
    points TEXT NOT NULL,
    opponent_points TEXT,
    result TEXT,
    forfeit INTEGER NOT NULL,
    categories_json TEXT NOT NULL,
    PRIMARY KEY (run_id, roster_id)
);
CREATE TABLE IF NOT EXISTS corrections (
    run_id INTEGER NOT NULL,
    previous_run_id INTEGER NOT NULL,
    details_json TEXT NOT NULL,
    PRIMARY KEY (run_id)
);
CREATE TABLE IF NOT EXISTS official_results (
    competition_id TEXT NOT NULL,
    week INTEGER NOT NULL,
    run_id INTEGER NOT NULL,
    locked_at TEXT NOT NULL,
    how TEXT NOT NULL,                 -- SETTLED | RULING
    PRIMARY KEY (competition_id, week)
);
CREATE TABLE IF NOT EXISTS rulings (
    ruling_id INTEGER PRIMARY KEY AUTOINCREMENT,
    competition_id TEXT NOT NULL,
    week INTEGER NOT NULL,
    from_run_id INTEGER NOT NULL,
    to_run_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    decided_by TEXT NOT NULL,
    decided_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS playoff_seeding (
    competition_id TEXT PRIMARY KEY,
    seeds_json TEXT NOT NULL,          -- [roster_id, ...] seed 1 first
    standings_json TEXT NOT NULL,
    based_on_json TEXT NOT NULL,       -- week -> official run_id
    frozen_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS playoff_rounds (
    competition_id TEXT NOT NULL,
    round INTEGER NOT NULL,
    week INTEGER NOT NULL,
    games_json TEXT NOT NULL,          -- [{high_seed, low_seed, high, low, high_points, low_points, winner}]
    decided_from_run_id INTEGER NOT NULL,
    decided_at TEXT NOT NULL,
    PRIMARY KEY (competition_id, round)
);
CREATE TABLE IF NOT EXISTS week_current (
    competition_id TEXT NOT NULL,
    week INTEGER NOT NULL,
    run_id INTEGER NOT NULL,
    PRIMARY KEY (competition_id, week)
);
"""


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=15, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    # without this, INSERT OR REPLACE deletes the old row WITHOUT firing the
    # insert-only tables' delete triggers, and a forecast could be rewritten
    con.execute("PRAGMA recursive_triggers=ON")
    con.executescript(SCHEMA)
    return con


@contextmanager
def transaction(con: sqlite3.Connection):
    """BEGIN IMMEDIATE ... COMMIT, or ROLLBACK on any error: a run is all or nothing."""
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


class AlreadyRunning(RuntimeError):
    pass


@contextmanager
def run_lock(path: Path = LOCK_PATH):
    """One Worst Ball job at a time. The OS releases the lock if the process
    dies, so a crashed run never leaves a stale lock behind."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise AlreadyRunning(f"another Worst Ball job holds {path}")
        else:
            import fcntl
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise AlreadyRunning(f"another Worst Ball job holds {path}")
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        finally:
            fh.close()
