"""SQLite persistence for everything the League Page knows.

Same design as Fantasy Bot's storage: raw API payloads stored as JSON blobs
(so we never lose data to an incomplete schema) plus indexed columns for the
lookups we actually do, and a fetched_at timestamp so callers can decide
whether cached data is fresh enough to skip a re-fetch.

Beyond the Sleeper mirror this DB also holds the editorial layers:
  - archive_issues: imported historical newsletters, full-text searchable
  - takes: the receipts database (dated claims + eventual resolution)
  - bit_usage: when a recurring joke/storyline was last used, per manager
Editorial identity (managers, coalitions, recurring bits) lives in
editorial/*.json in git, not here — see docs/DECISIONS.md.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from leaguepage import jobs, matchup_identity, request_memo
from leaguepage.config import DB_PATH

# One game's Commissioner intent, keyed on the two rosters that played it.
#
# It was keyed on `matchup_slug`, a display string built from the Sleeper
# team name, and a manager renaming his team on Sleeper moved the key out
# from under the row: The Surfeit's week 1 held seven rows for five games,
# two of them stranded with the angle he chose and no draft, and a third --
# `roster-2-vs-roster-5`, 50 revisions deep and published -- lost to a rename
# that made today's slug `roster-2-vs-reserve-stuff`, which had no row, no
# directory and no draft. The two roster ids do not move.
#
# The row now OWNS the slug: it is the name of the research directory and
# of the `matchup:<slug>` prose key, minted the first time the game is
# written about and never recomputed. `status` is gone. Publication never
# advanced it, the public board stopped reading it, two of its eight values
# were never written, and what the Desk needs to know -- is there a draft,
# has the Commissioner chosen an angle, does CTP's approval cover this text
# -- is all derivable from the draft and `covered_sha`.
MATCHUP_STATE_DDL = """CREATE TABLE IF NOT EXISTS matchup_state (
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    week INTEGER NOT NULL,
    roster_lo INTEGER NOT NULL,
    roster_hi INTEGER NOT NULL,
    slug TEXT NOT NULL,             -- research directory + prose key; minted once
    selected_angle_id TEXT,
    custom_angle TEXT,              -- commissioner-written premise, overrides selection
    angle_note TEXT,
    prominence_override TEXT,       -- FEATURE | MAJOR | STANDARD | CAPSULE
    revision_requests TEXT,         -- JSON list of structured requests for next pass
    covered_sha TEXT,               -- what this preview said when CTP was approved
    updated_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, season, week, roster_lo, roster_hi),
    CHECK (roster_lo < roster_hi)
);"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS players (
    player_id TEXT PRIMARY KEY,
    full_name TEXT,
    position TEXT,
    team TEXT,
    status TEXT,
    data TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leagues (
    league_id TEXT PRIMARY KEY,
    name TEXT,
    season TEXT,
    data TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS league_users (
    league_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    display_name TEXT,
    team_name TEXT,
    data TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (league_id, user_id)
);

CREATE TABLE IF NOT EXISTS rosters (
    league_id TEXT NOT NULL,
    roster_id INTEGER NOT NULL,
    owner_id TEXT,
    data TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (league_id, roster_id)
);

CREATE TABLE IF NOT EXISTS matchups (
    league_id TEXT NOT NULL,
    week INTEGER NOT NULL,
    roster_id INTEGER NOT NULL,
    matchup_id INTEGER,
    points REAL,
    data TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (league_id, week, roster_id)
);

CREATE TABLE IF NOT EXISTS transactions (
    league_id TEXT NOT NULL,
    transaction_id TEXT NOT NULL,
    week INTEGER,
    type TEXT,
    status TEXT,
    data TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (league_id, transaction_id)
);

CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY,
    league_id TEXT NOT NULL,
    season TEXT,
    status TEXT,
    data TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS draft_picks (
    draft_id TEXT NOT NULL,
    pick_no INTEGER NOT NULL,
    round INTEGER,
    roster_id INTEGER,
    player_id TEXT,
    picked_by TEXT,
    data TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (draft_id, pick_no)
);

-- Sleeper's playoff brackets, as returned. The matchup rows of a playoff
-- week pair the title games and the consolation games alike, so only the
-- bracket says which game was for the championship. Local cache, like the
-- rest of the Sleeper mirror: a hosted Desk re-syncs it.
CREATE TABLE IF NOT EXISTS brackets (
    league_id TEXT NOT NULL,
    bracket TEXT NOT NULL,          -- winners | losers
    data TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (league_id, bracket)
);

CREATE TABLE IF NOT EXISTS archive_issues (
    issue_id INTEGER PRIMARY KEY,
    league_slug TEXT NOT NULL,      -- "disco", "daddy", "surfeit", ...
    season TEXT,                    -- inferred NFL season start year; NULL if undated
    week INTEGER,                   -- NULL for draft/preseason/special issues
    title TEXT NOT NULL,            -- original doc title, verbatim
    source_path TEXT NOT NULL UNIQUE,  -- repo-relative path of the imported text
    body TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    doc_created TEXT,               -- source document creation timestamp
    doc_modified TEXT,              -- source document last-modified timestamp
    dating_confidence TEXT,         -- high | medium | low (season inference)
    dating_note TEXT                -- why the inference is what it is, if notable
);

CREATE VIRTUAL TABLE IF NOT EXISTS archive_fts USING fts5(
    title, body, content='archive_issues', content_rowid='issue_id'
);

CREATE TRIGGER IF NOT EXISTS archive_ai AFTER INSERT ON archive_issues BEGIN
    INSERT INTO archive_fts(rowid, title, body) VALUES (new.issue_id, new.title, new.body);
END;
CREATE TRIGGER IF NOT EXISTS archive_ad AFTER DELETE ON archive_issues BEGIN
    INSERT INTO archive_fts(archive_fts, rowid, title, body) VALUES ('delete', old.issue_id, old.title, old.body);
END;
CREATE TRIGGER IF NOT EXISTS archive_au AFTER UPDATE ON archive_issues BEGIN
    INSERT INTO archive_fts(archive_fts, rowid, title, body) VALUES ('delete', old.issue_id, old.title, old.body);
    INSERT INTO archive_fts(rowid, title, body) VALUES (new.issue_id, new.title, new.body);
END;

CREATE TABLE IF NOT EXISTS takes (
    take_id INTEGER PRIMARY KEY,
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    week INTEGER,                   -- NULL for preseason/draft takes
    context TEXT,                   -- "preseason", "draft", "week-4", ...
    source TEXT NOT NULL,           -- "draft-review", "lowdown", "power", "matchup", ...
    author TEXT,                    -- who asserted it (default the commissioner)
    subject TEXT NOT NULL,          -- primary team slug or manager key
    players TEXT,                   -- JSON list of player names, optional
    topic TEXT,                     -- category: "rb-depth", "breakout", "draft-grade", ...
    quote TEXT NOT NULL,            -- original wording, verbatim — never edited
    confidence TEXT,                -- author's stated confidence, freeform
    status TEXT NOT NULL DEFAULT 'open',  -- open | validated | contradicted | retired | too_early
    resolution TEXT,                -- later evaluation; separate from the assertion
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS story_decisions (
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    workflow TEXT NOT NULL,         -- "draft", "week-01", ...
    candidate_id TEXT NOT NULL,     -- stable id emitted by the story engine
    decision TEXT NOT NULL,         -- include | ignore | save
    note TEXT,
    decided_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, season, workflow, candidate_id)
);

CREATE TABLE IF NOT EXISTS award_decisions (
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    workflow TEXT NOT NULL,
    award_key TEXT NOT NULL,
    decision TEXT NOT NULL,         -- awarded | rejected | manual
    winner TEXT,                    -- team slug (or free text for manual winners)
    winner_roster_id INTEGER,       -- the roster `winner` named, fixed at decision time;
                                    -- NULL for a player, free text, or a shared name
    note TEXT,
    decided_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, season, workflow, award_key)
);

CREATE TABLE IF NOT EXISTS power_rankings (
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    label TEXT NOT NULL,            -- "preseason", "week-03", ...
    roster_id INTEGER NOT NULL,
    rank INTEGER,
    tier INTEGER,                   -- 1..4 per Peer and Near-Peer Competition
    note TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, season, label, roster_id)
);

CREATE TABLE IF NOT EXISTS issues (
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    issue_key TEXT NOT NULL,        -- "draft", "week-01", ...
    status TEXT NOT NULL DEFAULT 'generated',  -- generated | edited | approved | published
    source_path TEXT,               -- markdown source under editorial/
    published_path TEXT,            -- rendered html under site/
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, season, issue_key)
);

CREATE TABLE IF NOT EXISTS bit_usage (
    usage_id INTEGER PRIMARY KEY,
    manager_key TEXT NOT NULL,      -- key into editorial/managers.json
    bit TEXT NOT NULL,              -- short label of the joke/storyline
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    week INTEGER,
    note TEXT,
    used_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS editorial_usage (
    usage_id INTEGER PRIMARY KEY,
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    week INTEGER,
    matchup_slug TEXT,
    kind TEXT NOT NULL,             -- angle | frame | callback | joke_family | bit
    value TEXT NOT NULL,            -- e.g. "gripen-procurement", "archive:issue:12"
    note TEXT,
    used_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS team_names (
    league_slug TEXT NOT NULL,
    roster_id INTEGER NOT NULL,
    public_name TEXT NOT NULL,      -- commissioner-confirmed public display name
    confirmed_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, roster_id)
);

CREATE TABLE IF NOT EXISTS issue_modules (
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    issue_key TEXT NOT NULL,        -- "draft", "week-01", ...
    module_key TEXT NOT NULL,       -- "lowdown", "ctp", "awards", ...
    position INTEGER,
    included INTEGER NOT NULL DEFAULT 1,
    custom_title TEXT,
    approved INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, season, issue_key, module_key)
);

{MATCHUP_STATE_DDL}

CREATE TABLE IF NOT EXISTS prose_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    issue_key TEXT NOT NULL,
    section TEXT NOT NULL,          -- module key ("lowdown", "hardware", ...)
    source TEXT NOT NULL,           -- what replaced this text: commissioner-save |
                                    -- restore | proposal-accept
    prior_text TEXT NOT NULL,       -- the text as it was BEFORE that change
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS section_prose_state (
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    issue_key TEXT NOT NULL,
    section TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'generated',  -- generated | commissioner-edited
    updated_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, season, issue_key, section)
);

CREATE TABLE IF NOT EXISTS force_flow_notes (
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    txn_id TEXT NOT NULL,           -- Sleeper transaction id
    note TEXT NOT NULL,             -- the Commissioner's optional blurb
    updated_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, season, txn_id)
);

CREATE TABLE IF NOT EXISTS prose_provenance (
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    issue_key TEXT NOT NULL,
    section TEXT NOT NULL,
    generator TEXT,                 -- claude-code | chatgpt | NULL when unknown
    method TEXT,                    -- a key into provenance.METHODS, never free text
    generated_sha TEXT NOT NULL,    -- hash of exactly what was accepted
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, season, issue_key, section)
);

CREATE TABLE IF NOT EXISTS issue_revision_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    issue_key TEXT NOT NULL,
    section TEXT NOT NULL,
    note TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',      -- open | done | withdrawn
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

-- One row per SYNC whose league state actually differs from the previous one.
-- This is what makes "what changed since my last sync" answerable: playoff
-- odds and positional ranks at a past moment cannot be recomputed later, so
-- the historical record has to be kept rather than derived. Identical
-- back-to-back syncs are not stored, so the previous row is always a real
-- change and the Change Inbox baseline is well defined.
-- snapshot_id, not taken_at, is the ordering key: two syncs inside the same
-- second are ordinary (a retry, a two-league sync) and a timestamp primary key
-- silently overwrote the earlier one.
CREATE TABLE IF NOT EXISTS sync_snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    league_slug TEXT NOT NULL,
    season TEXT NOT NULL,
    taken_at TEXT NOT NULL,         -- ISO UTC, for display
    week INTEGER NOT NULL,
    payload_hash TEXT NOT NULL,
    payload TEXT NOT NULL,          -- JSON: standings, odds, positional, results
    reviewed_at TEXT                -- set when the commissioner clears the inbox
);
CREATE INDEX IF NOT EXISTS idx_sync_snapshots_league
    ON sync_snapshots(league_slug, season, snapshot_id DESC);
""".replace('{MATCHUP_STATE_DDL}', MATCHUP_STATE_DDL)

# The job control plane's own tables. Defined beside the model that owns
# them rather than inlined here, so the repository can guarantee them when
# it is used without a Storage, and both paths apply the same text.
SCHEMA += jobs.JOBS_DDL


def utcnow_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class TransactionAborted(RuntimeError):
    """A transaction body swallowed a failure that had already poisoned it.

    Raised instead of committing, because committing half of a
    Commissioner action is the failure this whole scope exists to
    prevent, and doing it silently would be worse than raising.
    """


class Storage:
    def __init__(self, db_path: Path | str = DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # A publish job holds BEGIN IMMEDIATE on the jobs tables while the
        # Desk reads and writes editorial state beside it. The default
        # five seconds was enough to turn that into "database is locked"
        # inside the publish transaction; fifteen matches the job repo.
        self._conn = sqlite3.connect(self.db_path, timeout=15)
        self._conn.row_factory = sqlite3.Row
        # Depth, not a boolean: helpers call helpers, and an inner scope
        # must never be able to commit the outer one's work.
        self._tx_depth = 0
        self._tx_failed = False
        self._conn.executescript(SCHEMA)
        self._migrate()
        self._conn.commit()

    def _migrate(self) -> None:
        """Add columns introduced after a table already existed on disk.
        CREATE TABLE IF NOT EXISTS won't alter existing tables, so new columns
        are added here; safe to run every startup."""
        # The one shape change this database has had: matchup_state went
        # from slug-keyed to roster-pair-keyed on 2026-09-24, carried across
        # by a re-key script that went with the table it read. A database
        # from before that is named and refused rather than migrated in
        # silence, because the mapping needed the week's Sleeper rows and
        # a dry run a person could read.
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(matchup_state)")}
        if cols and "roster_lo" not in cols:
            raise RuntimeError(
                "matchup_state is slug-keyed (the schema before 2026-09-24); re-key it "
                "with scripts/rekey_matchup_state.py from commit 1be934b before opening")
        added = {
            "award_decisions": ["winner_roster_id INTEGER"],
            "archive_issues": ["doc_created TEXT", "doc_modified TEXT",
                               "dating_confidence TEXT", "dating_note TEXT"],
            # Takes gained a lifecycle in the 2026-09-03 tranche. roster_id is
            # the stable subject link: team slugs derive from the public name
            # and move on a rename, which would orphan a take.
            "takes": ["context TEXT", "author TEXT", "players TEXT", "topic TEXT",
                      "issue_key TEXT", "subject_type TEXT", "subject_name TEXT",
                      "subject_roster_id INTEGER", "review_after TEXT",
                      "review_week INTEGER", "verbatim INTEGER DEFAULT 1",
                      "evidence TEXT", "last_evaluated_at TEXT",
                      "recommended_status TEXT", "public INTEGER DEFAULT 0",
                      "href TEXT", "note TEXT"],
            "story_decisions": ["route TEXT",   # lowdown | matchup | award | blackbox | custom
                                # the front page may lead with this one (include only)
                                "featured INTEGER NOT NULL DEFAULT 0"],
            "issues": ["theme TEXT"],           # optional issue-wide gimmick
            # An approval is a statement about a particular text. For
            # Common Tactical Picture that text is its previews, so the
            # approval carries a signature over them (2026-09-05); a row
            # approved before this existed has NULL and is grandfathered.
            "issue_modules": ["approved_sha TEXT"],
            # What each preview said when Common Tactical Picture was
            # approved over all of them (2026-09-07). Not a per-preview
            # approval: there is one approval and it is CTP's. This lets a
            # card name the preview that moved instead of flagging every
            # one of them.
            "matchup_state": ["covered_sha TEXT"],
            # Provenance grew from "was this generated and is it still exact"
            # into origin / edited / assistance (2026-09-05). baseline_text
            # is the private generated text the Desk's edit metric measures
            # against; it never enters a snapshot.
            "prose_provenance": ["origin TEXT", "assistance TEXT",
                                 "baseline_text TEXT", "event TEXT"],
        }
        for table, columns in added.items():
            existing = {r["name"] for r in self._conn.execute(f"PRAGMA table_info({table})")}
            for col in columns:
                if col.split()[0] not in existing:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col}")

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Storage":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator["Storage"]:
        """Make one Commissioner click one SQLite transaction.

            with s.transaction():
                s.set_prose_state(...)
                s.set_issue_module(...)

        Inside the scope, mutating methods stop committing on their own;
        the outermost scope commits once, or rolls the whole thing back.
        Outside a scope nothing changes: a single method call is still its
        own transaction, so no existing caller has to learn about this.

        NESTING is by depth, deliberately, rather than by SAVEPOINT.
        Helpers call helpers here, and the property that matters is that
        an inner scope cannot commit the outer one's work -- not that an
        inner scope can be rolled back on its own, which nothing needs.
        A failure anywhere poisons the whole scope: if the body catches
        the exception and returns normally, the outermost scope rolls back
        and raises TransactionAborted rather than committing a half-done
        action quietly.

        Reads are unaffected -- they go straight to the connection and
        never take a cursor scope.
        """
        self._tx_depth += 1
        outermost = self._tx_depth == 1
        if outermost:
            self._tx_failed = False
        body_returned = False
        try:
            yield self
            body_returned = True
        except Exception:
            self._tx_failed = True
            raise
        finally:
            self._tx_depth -= 1
            if outermost:
                if self._tx_failed:
                    self._conn.rollback()
                else:
                    self._conn.commit()
        if outermost and body_returned and self._tx_failed:
            self._tx_failed = False
            raise TransactionAborted(
                "a write inside this transaction failed and the failure was "
                "swallowed; the transaction was rolled back rather than "
                "committing part of it")

    @contextmanager
    def _cursor(self) -> Iterator[sqlite3.Cursor]:
        cur = self._conn.cursor()
        try:
            yield cur
            if self._tx_depth == 0:
                self._conn.commit()
        except Exception:
            if self._tx_depth == 0:
                self._conn.rollback()
            else:
                # Inside a scope the decision belongs to the outermost
                # one; rolling back here would discard its earlier writes
                # without telling it.
                self._tx_failed = True
            raise
        finally:
            cur.close()

    # -- meta ----------------------------------------------------------

    def get_meta(self, key: str) -> str | None:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )


    def list_meta(self, prefix: str) -> dict[str, str]:
        """Every meta row whose key starts with `prefix` (deploy records
        are one row per issue under deploy_state:{league}:)."""
        rows = self._conn.execute(
            "SELECT key, value FROM meta WHERE key LIKE ? ORDER BY key",
            (prefix + "%",)).fetchall()
        # LIKE treats _ as a wildcard; the exact-prefix test is done here
        return {r["key"]: r["value"] for r in rows if r["key"].startswith(prefix)}

    # -- players -------------------------------------------------------

    def players_last_updated(self) -> dt.datetime | None:
        raw = self.get_meta("players_updated_at")
        return dt.datetime.fromisoformat(raw) if raw else None

    def save_players(self, players: dict[str, dict]) -> None:
        now = utcnow_iso()
        rows = []
        for player_id, p in players.items():
            full_name = p.get("full_name") or " ".join(
                filter(None, [p.get("first_name"), p.get("last_name")])
            )
            rows.append(
                (player_id, full_name or None, p.get("position"), p.get("team"),
                 p.get("status"), json.dumps(p), now)
            )
        with self._cursor() as cur:
            cur.executemany(
                "INSERT INTO players (player_id, full_name, position, team, status, data, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(player_id) DO UPDATE SET "
                "full_name=excluded.full_name, position=excluded.position, team=excluded.team, "
                "status=excluded.status, data=excluded.data, updated_at=excluded.updated_at",
                rows,
            )
        self.set_meta("players_updated_at", now)

    @request_memo.cached(lambda self, player_id: (request_memo.db_of(self), str(player_id)))
    def get_player(self, player_id: str) -> dict | None:
        row = self._conn.execute("SELECT data FROM players WHERE player_id = ?", (player_id,)).fetchone()
        return json.loads(row["data"]) if row else None

    def player_count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) c FROM players").fetchone()["c"]

    def player_rows(self) -> list[dict]:
        """Promoted columns for every player, without parsing 12k blobs.

        For questions about the dict as a whole, such as which names more
        than one player answers to.
        """
        rows = self._conn.execute(
            "SELECT player_id, full_name, position, team, status FROM players"
        ).fetchall()
        return [dict(r) for r in rows]

    # -- leagues -------------------------------------------------------

    def save_league(self, league_id: str, data: dict) -> None:
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO leagues (league_id, name, season, data, fetched_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(league_id) DO UPDATE SET "
                "name=excluded.name, season=excluded.season, data=excluded.data, fetched_at=excluded.fetched_at",
                (league_id, data.get("name"), data.get("season"), json.dumps(data), utcnow_iso()),
            )

    def get_league(self, league_id: str) -> dict | None:
        row = self._conn.execute("SELECT data FROM leagues WHERE league_id = ?", (league_id,)).fetchone()
        return json.loads(row["data"]) if row else None

    # -- league users --------------------------------------------------

    def save_league_users(self, league_id: str, users: list[dict]) -> None:
        now = utcnow_iso()
        rows = [
            (league_id, u["user_id"], u.get("display_name"),
             (u.get("metadata") or {}).get("team_name"), json.dumps(u), now)
            for u in users
        ]
        with self._cursor() as cur:
            cur.executemany(
                "INSERT INTO league_users (league_id, user_id, display_name, team_name, data, fetched_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(league_id, user_id) DO UPDATE SET "
                "display_name=excluded.display_name, team_name=excluded.team_name, "
                "data=excluded.data, fetched_at=excluded.fetched_at",
                rows,
            )

    def get_league_users(self, league_id: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT data FROM league_users WHERE league_id = ?", (league_id,)
        ).fetchall()
        return [json.loads(r["data"]) for r in rows]

    # -- rosters -------------------------------------------------------

    def save_rosters(self, league_id: str, rosters: list[dict]) -> None:
        now = utcnow_iso()
        rows = [(league_id, r["roster_id"], r.get("owner_id"), json.dumps(r), now) for r in rosters]
        with self._cursor() as cur:
            cur.execute("DELETE FROM rosters WHERE league_id = ?", (league_id,))
            cur.executemany(
                "INSERT INTO rosters (league_id, roster_id, owner_id, data, fetched_at) "
                "VALUES (?, ?, ?, ?, ?)",
                rows,
            )

    def get_rosters(self, league_id: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT data FROM rosters WHERE league_id = ? ORDER BY roster_id", (league_id,)
        ).fetchall()
        return [json.loads(r["data"]) for r in rows]

    # -- matchups ------------------------------------------------------

    def save_matchups(self, league_id: str, week: int, matchups: list[dict]) -> None:
        now = utcnow_iso()
        rows = [
            (league_id, week, m["roster_id"], m.get("matchup_id"), m.get("points"), json.dumps(m), now)
            for m in matchups
        ]
        with self._cursor() as cur:
            cur.execute("DELETE FROM matchups WHERE league_id = ? AND week = ?", (league_id, week))
            cur.executemany(
                "INSERT INTO matchups (league_id, week, roster_id, matchup_id, points, data, fetched_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )

    # The week loops in weekly_scores, derived_records and week_states each
    # read every week again: 259 of one Room page's 2,879 statements.
    @request_memo.cached(lambda self, league_id, week: (request_memo.db_of(self),
                                                        str(league_id), int(week)))
    def get_matchups(self, league_id: str, week: int) -> list[dict]:
        rows = self._conn.execute(
            "SELECT data FROM matchups WHERE league_id = ? AND week = ?", (league_id, week)
        ).fetchall()
        return [json.loads(r["data"]) for r in rows]

    # -- transactions --------------------------------------------------

    def save_transactions(self, league_id: str, week: int, transactions: list[dict]) -> None:
        now = utcnow_iso()
        rows = [
            (league_id, t["transaction_id"], t.get("leg", week), t.get("type"),
             t.get("status"), json.dumps(t), now)
            for t in transactions
        ]
        with self._cursor() as cur:
            cur.executemany(
                "INSERT INTO transactions (league_id, transaction_id, week, type, status, data, fetched_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(league_id, transaction_id) DO UPDATE SET "
                "week=excluded.week, type=excluded.type, status=excluded.status, "
                "data=excluded.data, fetched_at=excluded.fetched_at",
                rows,
            )

    def get_transactions(self, league_id: str, week: int) -> list[dict]:
        rows = self._conn.execute(
            "SELECT data FROM transactions WHERE league_id = ? AND week = ?", (league_id, week)
        ).fetchall()
        return [json.loads(r["data"]) for r in rows]

    # -- drafts --------------------------------------------------------

    def save_draft(self, draft: dict) -> None:
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO drafts (draft_id, league_id, season, status, data, fetched_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(draft_id) DO UPDATE SET "
                "league_id=excluded.league_id, season=excluded.season, status=excluded.status, "
                "data=excluded.data, fetched_at=excluded.fetched_at",
                (draft["draft_id"], draft.get("league_id"), draft.get("season"),
                 draft.get("status"), json.dumps(draft), utcnow_iso()),
            )

    def get_drafts_for_league(self, league_id: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT data FROM drafts WHERE league_id = ?", (league_id,)
        ).fetchall()
        return [json.loads(r["data"]) for r in rows]

    def save_draft_picks(self, draft_id: str, picks: list[dict]) -> None:
        now = utcnow_iso()
        rows = [
            (draft_id, p["pick_no"], p.get("round"), p.get("roster_id"),
             p.get("player_id"), p.get("picked_by"), json.dumps(p), now)
            for p in picks
        ]
        with self._cursor() as cur:
            cur.execute("DELETE FROM draft_picks WHERE draft_id = ?", (draft_id,))
            cur.executemany(
                "INSERT INTO draft_picks (draft_id, pick_no, round, roster_id, player_id, picked_by, data, fetched_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )

    def get_draft_picks(self, draft_id: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT data FROM draft_picks WHERE draft_id = ? ORDER BY pick_no", (draft_id,)
        ).fetchall()
        return [json.loads(r["data"]) for r in rows]

    # -- brackets ------------------------------------------------------

    def save_bracket(self, league_id: str, bracket: str, rows: list[dict]) -> None:
        if bracket not in ("winners", "losers"):
            raise ValueError(f"unknown bracket {bracket!r}")
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO brackets (league_id, bracket, data, fetched_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(league_id, bracket) DO UPDATE SET "
                "data=excluded.data, fetched_at=excluded.fetched_at",
                (league_id, bracket, json.dumps(rows), utcnow_iso()),
            )

    def get_bracket(self, league_id: str, bracket: str) -> list[dict]:
        row = self._conn.execute(
            "SELECT data FROM brackets WHERE league_id = ? AND bracket = ?", (league_id, bracket)
        ).fetchone()
        return json.loads(row["data"]) if row else []

    # -- archive -------------------------------------------------------

    def upsert_archive_issue(
        self,
        *,
        league_slug: str,
        season: str | None,
        week: int | None,
        title: str,
        source_path: str,
        body: str,
        doc_created: str | None = None,
        doc_modified: str | None = None,
        dating_confidence: str | None = None,
        dating_note: str | None = None,
    ) -> None:
        with self._cursor() as cur:
            row = cur.execute(
                "SELECT issue_id FROM archive_issues WHERE source_path = ?", (source_path,)
            ).fetchone()
            if row:
                cur.execute(
                    "UPDATE archive_issues SET league_slug=?, season=?, week=?, title=?, body=?, "
                    "imported_at=?, doc_created=?, doc_modified=?, dating_confidence=?, dating_note=? "
                    "WHERE issue_id=?",
                    (league_slug, season, week, title, body, utcnow_iso(),
                     doc_created, doc_modified, dating_confidence, dating_note, row["issue_id"]),
                )
            else:
                cur.execute(
                    "INSERT INTO archive_issues (league_slug, season, week, title, source_path, body, "
                    "imported_at, doc_created, doc_modified, dating_confidence, dating_note) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (league_slug, season, week, title, source_path, body, utcnow_iso(),
                     doc_created, doc_modified, dating_confidence, dating_note),
                )

    def archive_count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) c FROM archive_issues").fetchone()["c"]

    def list_archive_issues(self, league_slug: str | None = None) -> list[dict]:
        q = ("SELECT issue_id, league_slug, season, week, title, source_path, "
             "doc_created, doc_modified, dating_confidence, dating_note FROM archive_issues")
        params: tuple = ()
        if league_slug:
            q += " WHERE league_slug = ?"
            params = (league_slug,)
        q += " ORDER BY league_slug, season, week"
        return [dict(r) for r in self._conn.execute(q, params).fetchall()]

    # Story memory searches the archive per team per matchup and the same
    # terms recur across a page: 90 FTS queries on one Room GET, 18 of them
    # distinct, each a dozen shadow-table reads.
    @request_memo.cached(lambda self, query, limit=20, league_slugs=None: (
        request_memo.db_of(self), str(query), int(limit),
        tuple(sorted(league_slugs)) if league_slugs else None))
    def search_archive(self, query: str, limit: int = 20,
                       league_slugs=None) -> list[dict]:
        """Full-text search across imported newsletters. Returns snippets.

        `league_slugs` scopes the search to those leagues' issues. The
        scoping used to happen after the query: a caller asked for four
        hits and filtered them by league, so a term that another league's
        archive used more often filled the four and the caller's own
        league got nothing. "McLovin" returned no Disco issue in its top
        four while forty-two of them name him."""
        sql = ("SELECT a.issue_id, a.league_slug, a.season, a.week, a.title, a.source_path, "
               "snippet(archive_fts, 1, '[', ']', ' … ', 20) AS snippet "
               "FROM archive_fts JOIN archive_issues a ON a.issue_id = archive_fts.rowid "
               "WHERE archive_fts MATCH ?")
        params: list = [query]
        if league_slugs:
            slugs = sorted(set(league_slugs))
            sql += " AND a.league_slug IN (" + ",".join("?" * len(slugs)) + ")"
            params += slugs
        sql += " ORDER BY rank LIMIT ?"
        params.append(limit)
        rows = self._conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    @request_memo.cached(lambda self, issue_id: (request_memo.db_of(self), int(issue_id)))
    def get_archive_issue(self, issue_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM archive_issues WHERE issue_id = ?", (issue_id,)
        ).fetchone()
        return dict(row) if row else None

    # -- takes (receipts) ----------------------------------------------
    # A take stores the exact original wording forever; later evaluation goes
    # in status/resolution so assertion and judgment stay separately auditable.

    # The lifecycle deliberately puts two hedged rungs between "open" and a
    # verdict. A take that loses one week is not wrong; a system that says so
    # stops being funny and starts being stupid.
    TAKE_STATUSES = ("open", "too_early", "leaning_right", "leaning_wrong",
                     "resolved_right", "resolved_wrong", "void")
    UNSETTLED_STATUSES = ("open", "too_early", "leaning_right", "leaning_wrong")

    def add_take(
        self,
        *,
        league_slug: str,
        season: str,
        week: int | None,
        source: str,
        subject: str,
        quote: str,
        context: str | None = None,
        author: str | None = None,
        players: list[str] | None = None,
        topic: str | None = None,
        confidence: str | None = None,
        issue_key: str | None = None,
        subject_type: str | None = None,
        subject_name: str | None = None,
        subject_roster_id: int | None = None,
        review_after: str | None = None,
        review_week: int | None = None,
        verbatim: bool = True,
        href: str | None = None,
        note: str | None = None,
    ) -> int:
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO takes (league_slug, season, week, context, source, author, "
                "subject, players, topic, quote, confidence, created_at, issue_key, "
                "subject_type, subject_name, subject_roster_id, review_after, "
                "review_week, verbatim, href, note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (league_slug, season, week, context, source, author, subject,
                 json.dumps(players) if players else None, topic, quote, confidence,
                 utcnow_iso(), issue_key, subject_type, subject_name,
                 subject_roster_id, review_after, review_week, 1 if verbatim else 0,
                 href, note),
            )
            return cur.lastrowid

    def set_take_status(self, take_id: int, status: str,
                        resolution: str | None = None, *,
                        by_commissioner: bool = True) -> None:
        """Move a take along the lifecycle. `open` is a legal destination:
        a Commissioner reopening a take the engine leaned on is the whole
        point of him being editorially authoritative."""
        if status not in self.TAKE_STATUSES:
            raise ValueError(f"Invalid take status {status!r}")
        settled = status in ("resolved_right", "resolved_wrong", "void")
        with self._cursor() as cur:
            cur.execute(
                "UPDATE takes SET status=?, resolution=COALESCE(?, resolution), "
                "resolved_at=? WHERE take_id=?",
                (status, resolution, utcnow_iso() if settled else None, take_id),
            )

    def record_take_evaluation(self, take_id: int, *, recommended_status: str,
                               evidence: list[str]) -> None:
        """Persist what the engine computed. This never touches `status`:
        the recommendation and the Commissioner's verdict stay separate
        columns so a disagreement is visible rather than silently lost."""
        rec = recommended_status
        if rec not in self.TAKE_STATUSES:
            raise ValueError(f"Invalid recommended status {rec!r}")
        with self._cursor() as cur:
            cur.execute(
                "UPDATE takes SET recommended_status=?, evidence=?, "
                "last_evaluated_at=? WHERE take_id=?",
                (rec, json.dumps(evidence), utcnow_iso(), take_id))

    def set_take_public(self, take_id: int, public: bool) -> None:
        with self._cursor() as cur:
            cur.execute("UPDATE takes SET public=? WHERE take_id=?",
                        (1 if public else 0, take_id))

    def get_take(self, take_id: int) -> dict | None:
        row = self._conn.execute("SELECT * FROM takes WHERE take_id=?",
                                 (take_id,)).fetchone()
        return self._take_row(row) if row else None

    def delete_take(self, take_id: int) -> None:
        with self._cursor() as cur:
            cur.execute("DELETE FROM takes WHERE take_id=?", (take_id,))

    def _take_row(self, row) -> dict:
        d = dict(row)
        d["status"] = d.get("status") or "open"
        try:
            d["players"] = json.loads(d["players"]) if d.get("players") else []
        except (TypeError, ValueError):
            d["players"] = []
        try:
            d["evidence"] = json.loads(d["evidence"]) if d.get("evidence") else []
        except (TypeError, ValueError):
            d["evidence"] = []
        d["verbatim"] = bool(d.get("verbatim", 1))
        d["public"] = bool(d.get("public", 0))
        return d

    def open_takes(self, league_slug: str, season: str | None = None) -> list[dict]:
        """Takes still awaiting a verdict. 'too_early' and the two 'leaning'
        rungs all mean looked at, not settled."""
        marks = ",".join("?" * len(self.UNSETTLED_STATUSES))
        q = f"SELECT * FROM takes WHERE league_slug=? AND status IN ({marks})"
        params: list = [league_slug, *self.UNSETTLED_STATUSES]
        if season:
            q += " AND season=?"
            params.append(season)
        q += " ORDER BY created_at"
        return [self._take_row(r) for r in self._conn.execute(q, params).fetchall()]

    def public_takes(self, league_slug: str, season: str | None = None) -> list[dict]:
        """Takes the Commissioner has explicitly cleared for public surfaces.
        Nothing reaches a reader without this flag being set by hand."""
        q = "SELECT * FROM takes WHERE league_slug=? AND public=1"
        params: list = [league_slug]
        if season:
            q += " AND season=?"
            params.append(season)
        q += " ORDER BY created_at"
        return [self._take_row(r) for r in self._conn.execute(q, params).fetchall()]

    def all_takes(self, league_slug: str, season: str | None = None) -> list[dict]:
        q = "SELECT * FROM takes WHERE league_slug = ?"
        params: list = [league_slug]
        if season:
            q += " AND season = ?"
            params.append(season)
        q += " ORDER BY created_at"
        return [self._take_row(r) for r in self._conn.execute(q, params).fetchall()]

    # -- commissioner decisions ----------------------------------------

    def set_story_decision(
        self, *, league_slug: str, season: str, workflow: str, candidate_id: str,
        decision: str, note: str | None = None, route: str | None = None,
        featured: bool | None = None,
    ) -> None:
        if decision not in ("include", "ignore", "save"):
            raise ValueError(f"Invalid story decision {decision!r}")
        # Feature intent rides on an include and on nothing else: an item he
        # ignored or saved is not on the front page. None leaves the flag as
        # it was, for the callers that decide without the box in front of
        # them.
        feat = None if featured is None else int(bool(featured))
        if decision != "include":
            feat = 0
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO story_decisions (league_slug, season, workflow, candidate_id, "
                "decision, note, route, featured, decided_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE(?, 0), ?) "
                "ON CONFLICT(league_slug, season, workflow, candidate_id) DO UPDATE SET "
                "decision=excluded.decision, note=excluded.note, "
                "route=COALESCE(excluded.route, route), "
                "featured=COALESCE(?, featured), decided_at=excluded.decided_at",
                (league_slug, season, workflow, candidate_id, decision, note, route,
                 feat, utcnow_iso(), feat),
            )

    def clear_story_decision(self, *, league_slug: str, season: str,
                             workflow: str, candidate_id: str) -> None:
        """Reopen: the item is undecided again. `set_story_decision`
        refuses an empty decision, and the Reopen button posted one."""
        with self._cursor() as cur:
            cur.execute(
                "DELETE FROM story_decisions WHERE league_slug=? AND season=? "
                "AND workflow=? AND candidate_id=?",
                (league_slug, season, workflow, candidate_id))

    # -- confirmed public team names (5.1B safeguard) -------------------

    def set_public_team_name(self, league_slug: str, roster_id: int, public_name: str) -> None:
        name = public_name.strip()
        if not name:
            raise ValueError("public_name must be non-empty")
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO team_names (league_slug, roster_id, public_name, confirmed_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(league_slug, roster_id) DO UPDATE SET "
                "public_name=excluded.public_name, "
                # Re-saving the name he already confirmed is not a new
                # confirmation. The date is when THIS name came into force,
                # and a historical issue is read against it: overwriting it
                # on every save made names confirmed in August inadmissible
                # for issues shipped in September.
                "confirmed_at=CASE WHEN team_names.public_name=excluded.public_name "
                "THEN team_names.confirmed_at ELSE excluded.confirmed_at END",
                (league_slug, roster_id, name, utcnow_iso()),
            )

    def get_public_team_names(self, league_slug: str) -> dict[int, str]:
        rows = self._conn.execute(
            "SELECT roster_id, public_name FROM team_names WHERE league_slug=?",
            (league_slug,),
        ).fetchall()
        return {r["roster_id"]: r["public_name"] for r in rows}

    def get_public_team_name_rows(self, league_slug: str) -> dict[int, dict]:
        """roster_id -> {public_name, confirmed_at}: when the CURRENT name
        came into force. A re-save of the same name keeps its date."""
        rows = self._conn.execute(
            "SELECT roster_id, public_name, confirmed_at FROM team_names "
            "WHERE league_slug=?", (league_slug,),
        ).fetchall()
        return {r["roster_id"]: {"public_name": r["public_name"],
                                 "confirmed_at": r["confirmed_at"]} for r in rows}

    # -- issue modules (Issue Builder) ---------------------------------

    def set_issue_module(
        self, *, league_slug: str, season: str, issue_key: str, module_key: str, **fields,
    ) -> None:
        allowed = {"position", "included", "custom_title", "approved", "approved_sha"}
        bad = set(fields) - allowed
        if bad:
            raise ValueError(f"Unknown issue module fields: {bad}")
        now = utcnow_iso()
        with self._cursor() as cur:
            row = cur.execute(
                "SELECT 1 FROM issue_modules WHERE league_slug=? AND season=? AND issue_key=? AND module_key=?",
                (league_slug, season, issue_key, module_key),
            ).fetchone()
            if row:
                sets = ", ".join(f"{k}=?" for k in fields)
                cur.execute(
                    f"UPDATE issue_modules SET {sets}, updated_at=? "
                    "WHERE league_slug=? AND season=? AND issue_key=? AND module_key=?",
                    (*fields.values(), now, league_slug, season, issue_key, module_key),
                )
            else:
                cols = ["league_slug", "season", "issue_key", "module_key", *fields, "updated_at"]
                cur.execute(
                    f"INSERT INTO issue_modules ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                    (league_slug, season, issue_key, module_key, *fields.values(), now),
                )

    def get_issue_modules(self, league_slug: str, season: str, issue_key: str) -> dict[str, dict]:
        rows = self._conn.execute(
            "SELECT * FROM issue_modules WHERE league_slug=? AND season=? AND issue_key=?",
            (league_slug, season, issue_key),
        ).fetchall()
        return {r["module_key"]: dict(r) for r in rows}

    # -- Force Flow commissioner notes ---------------------------------
    #
    # Optional everywhere. A flagged move with no note publishes on its
    # evidence alone; a missing note is never a blocker.

    def set_force_flow_note(self, *, league_slug: str, season: str,
                            txn_id: str, note: str) -> None:
        with self._cursor() as cur:
            if not note.strip():
                cur.execute("DELETE FROM force_flow_notes WHERE league_slug=? "
                            "AND season=? AND txn_id=?", (league_slug, season, txn_id))
                return
            cur.execute(
                "INSERT INTO force_flow_notes (league_slug, season, txn_id, note, updated_at) "
                "VALUES (?,?,?,?,?) "
                "ON CONFLICT(league_slug, season, txn_id) DO UPDATE SET "
                "note=excluded.note, updated_at=excluded.updated_at",
                (league_slug, season, txn_id, note.strip(), utcnow_iso()))

    def force_flow_notes(self, league_slug: str, season: str) -> dict[str, dict]:
        rows = self._conn.execute(
            "SELECT * FROM force_flow_notes WHERE league_slug=? AND season=?",
            (league_slug, season)).fetchall()
        return {r["txn_id"]: dict(r) for r in rows}

    # -- AI provenance -------------------------------------------------
    #
    # Structural, not inferred: a row says "this exact text was generated",
    # and a section is fully machine-written only while its current text
    # still hashes to the stored value.

    def set_prose_provenance(self, *, league_slug: str, season: str, issue_key: str,
                             section: str, generator: str | None, method: str | None,
                             generated_sha: str, origin: str | None = None,
                             assistance: str | None = None,
                             baseline_text: str | None = None,
                             event: str | None = None) -> None:
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO prose_provenance (league_slug, season, issue_key, "
                "section, generator, method, generated_sha, recorded_at, origin, "
                "assistance, baseline_text, event) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(league_slug, season, issue_key, section) DO UPDATE SET "
                "generator=excluded.generator, method=excluded.method, "
                "generated_sha=excluded.generated_sha, recorded_at=excluded.recorded_at, "
                "origin=excluded.origin, assistance=excluded.assistance, "
                "baseline_text=excluded.baseline_text, event=excluded.event",
                (league_slug, season, issue_key, section, generator, method,
                 generated_sha, utcnow_iso(), origin, assistance, baseline_text, event))

    def set_prose_assistance(self, *, league_slug: str, season: str, issue_key: str,
                             section: str, assistance: str) -> None:
        """The assistance axis alone; origin, hash and baseline untouched."""
        with self._cursor() as cur:
            cur.execute(
                "UPDATE prose_provenance SET assistance=? WHERE league_slug=? "
                "AND season=? AND issue_key=? AND section=?",
                (assistance, league_slug, season, issue_key, section))

    def get_prose_provenance(self, league_slug: str, season: str, issue_key: str,
                             section: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM prose_provenance WHERE league_slug=? AND season=? "
            "AND issue_key=? AND section=?",
            (league_slug, season, issue_key, section)).fetchone()
        return dict(row) if row else None

    def clear_prose_provenance(self, *, league_slug: str, season: str,
                               issue_key: str, section: str) -> None:
        with self._cursor() as cur:
            cur.execute(
                "DELETE FROM prose_provenance WHERE league_slug=? AND season=? "
                "AND issue_key=? AND section=?",
                (league_slug, season, issue_key, section))

    def all_prose_provenance(self, league_slug: str, season: str,
                             issue_key: str) -> dict[str, dict]:
        rows = self._conn.execute(
            "SELECT * FROM prose_provenance WHERE league_slug=? AND season=? AND issue_key=?",
            (league_slug, season, issue_key)).fetchall()
        return {r["section"]: dict(r) for r in rows}

    def set_issue_theme(self, league_slug: str, season: str, issue_key: str, theme: str | None) -> None:
        self.set_issue_status(league_slug=league_slug, season=season, issue_key=issue_key,
                              status=(self.get_issue(league_slug, season, issue_key) or {}).get("status", "generated"))
        with self._cursor() as cur:
            cur.execute(
                "UPDATE issues SET theme=?, updated_at=? WHERE league_slug=? AND season=? AND issue_key=?",
                (theme, utcnow_iso(), league_slug, season, issue_key),
            )

    # -- sync snapshots (Change Inbox baseline) ------------------------

    @staticmethod
    def snapshot_hash(payload: dict) -> str:
        import hashlib

        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]

    def record_sync_snapshot(self, *, league_slug: str, season: str, week: int,
                             payload: dict, taken_at: str | None = None) -> dict | None:
        """Store this sync's league state. Returns the stored row, or None when
        nothing changed since the last snapshot: a sync that moved no numbers
        is not a new baseline, and storing it would make the inbox go blank
        the second time the commissioner pressed the button."""
        digest = self.snapshot_hash(payload)
        latest = self.latest_sync_snapshot(league_slug, season)
        if latest and latest["payload_hash"] == digest:
            return None
        stamp = taken_at or utcnow_iso()
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO sync_snapshots (league_slug, season, taken_at, week, "
                "payload_hash, payload, reviewed_at) VALUES (?, ?, ?, ?, ?, ?, NULL)",
                (league_slug, season, stamp, int(week), digest, json.dumps(payload)),
            )
            snapshot_id = cur.lastrowid
        return {"snapshot_id": snapshot_id, "league_slug": league_slug,
                "season": season, "taken_at": stamp, "week": int(week),
                "payload_hash": digest, "payload": payload, "reviewed_at": None}

    def sync_snapshot_id(self, league_slug: str, season: str, *,
                         payload_hash: str, taken_at: str) -> int | None:
        """The row a publication's frozen `inputs.sync_snapshot` names.
        The hash alone can recur (a state, a change, the state again); the
        stamp beside it makes the pair the row's identity."""
        found = self._conn.execute(
            "SELECT snapshot_id FROM sync_snapshots WHERE league_slug=? AND season=? "
            "AND payload_hash=? AND taken_at=? ORDER BY snapshot_id DESC LIMIT 1",
            (league_slug, season, payload_hash, taken_at)).fetchone()
        return int(found[0]) if found else None

    def _snapshot_row(self, row) -> dict:
        d = dict(row)
        d["payload"] = json.loads(d["payload"])
        return d

    def list_sync_snapshots(self, league_slug: str, season: str,
                            limit: int = 20) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM sync_snapshots WHERE league_slug=? AND season=? "
            "ORDER BY snapshot_id DESC LIMIT ?", (league_slug, season, limit)).fetchall()
        return [self._snapshot_row(r) for r in rows]

    def latest_sync_snapshot(self, league_slug: str, season: str) -> dict | None:
        rows = self.list_sync_snapshots(league_slug, season, limit=1)
        return rows[0] if rows else None

    def baseline_sync_snapshot(self, league_slug: str, season: str) -> dict | None:
        """What the Change Inbox compares against. The most recent snapshot the
        commissioner marked reviewed, if one is older than the current state;
        otherwise the previous stored snapshot, which is by construction a
        genuinely different league state."""
        rows = self.list_sync_snapshots(league_slug, season, limit=50)
        if len(rows) < 2:
            return None
        for r in rows[1:]:
            if r["reviewed_at"]:
                return r
        return rows[1]

    def mark_sync_reviewed(self, league_slug: str, season: str,
                           *, through_week: int | None = None,
                           upto: int | None = None) -> str | None:
        """Pin the inbox baseline. Returns the taken_at stamped, or None.

        `upto` bounds the pin by identity: a publication marks the newest
        sync it could have seen, never one taken after it shipped, so
        adopting or reconciling a publication later marks the same
        snapshot the publish would have and no other. It is a snapshot
        id rather than a stamp because ids are the order syncs happened
        in and stamps are to the second, which two syncs can share. A
        snapshot already marked is left as it is, which is what makes
        that idempotent.

        `through_week` says how far the Commissioner has actually got, and
        matters when the pin is not a button he pressed. Publishing week 2
        means weeks up to 2 are handled; it says nothing about weeks 3 and
        4, which may well have synced since. Without it the newest snapshot
        in the season was marked instead, so shipping a late week-2 issue
        told the inbox that everything after it had been seen -- and the
        next sync would then diff against week 4, taking week 3's changes
        with it silently. The Mark all reviewed button passes nothing,
        because there it IS the current state he is looking at.
        """
        if through_week is None and upto is None:
            row = self.latest_sync_snapshot(league_slug, season)
        else:
            sql = "SELECT * FROM sync_snapshots WHERE league_slug=? AND season=?"
            args: list = [league_slug, season]
            if through_week is not None:
                sql += " AND week<=?"
                args.append(int(through_week))
            if upto is not None:
                sql += " AND snapshot_id<=?"
                args.append(int(upto))
            found = self._conn.execute(sql + " ORDER BY snapshot_id DESC LIMIT 1",
                                       args).fetchone()
            row = self._snapshot_row(found) if found else None
        if not row:
            return None
        if row.get("reviewed_at"):
            return row["taken_at"]
        with self._cursor() as cur:
            cur.execute("UPDATE sync_snapshots SET reviewed_at=? WHERE snapshot_id=?",
                        (utcnow_iso(), row["snapshot_id"]))
        return row["taken_at"]

    def get_story_decisions(self, league_slug: str, season: str, workflow: str) -> dict[str, dict]:
        rows = self._conn.execute(
            "SELECT * FROM story_decisions WHERE league_slug=? AND season=? AND workflow=?",
            (league_slug, season, workflow),
        ).fetchall()
        return {r["candidate_id"]: dict(r) for r in rows}

    def set_award_decision(
        self, *, league_slug: str, season: str, workflow: str, award_key: str,
        decision: str, winner: str | None = None, winner_roster_id: int | None = None,
        note: str | None = None,
    ) -> None:
        if decision not in ("awarded", "rejected", "manual"):
            raise ValueError(f"Invalid award decision {decision!r}")
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO award_decisions (league_slug, season, workflow, award_key, decision, "
                "winner, winner_roster_id, note, decided_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(league_slug, season, workflow, award_key) DO UPDATE SET "
                "decision=excluded.decision, winner=excluded.winner, "
                "winner_roster_id=excluded.winner_roster_id, note=excluded.note, "
                "decided_at=excluded.decided_at",
                (league_slug, season, workflow, award_key, decision, winner,
                 winner_roster_id, note, utcnow_iso()),
            )

    def get_award_decisions(self, league_slug: str, season: str, workflow: str) -> dict[str, dict]:
        rows = self._conn.execute(
            "SELECT * FROM award_decisions WHERE league_slug=? AND season=? AND workflow=?",
            (league_slug, season, workflow),
        ).fetchall()
        return {r["award_key"]: dict(r) for r in rows}

    # -- power rankings (commissioner-owned) ---------------------------

    def save_power_rankings(self, league_slug: str, season: str, label: str, entries: list[dict]) -> None:
        """entries: [{roster_id, rank, tier, note}] — replaces the whole label."""
        now = utcnow_iso()
        with self._cursor() as cur:
            cur.execute(
                "DELETE FROM power_rankings WHERE league_slug=? AND season=? AND label=?",
                (league_slug, season, label),
            )
            cur.executemany(
                "INSERT INTO power_rankings (league_slug, season, label, roster_id, rank, tier, note, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (league_slug, season, label, e["roster_id"], e.get("rank"),
                     e.get("tier"), e.get("note"), now)
                    for e in entries
                ],
            )

    def get_power_rankings(self, league_slug: str, season: str, label: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM power_rankings WHERE league_slug=? AND season=? AND label=? "
            "ORDER BY rank IS NULL, rank",
            (league_slug, season, label),
        ).fetchall()
        return [dict(r) for r in rows]

    # -- issue lifecycle -----------------------------------------------

    ISSUE_STATUSES = ("generated", "edited", "approved", "published")

    def set_issue_status(
        self, *, league_slug: str, season: str, issue_key: str, status: str,
        source_path: str | None = None, published_path: str | None = None,
    ) -> None:
        if status not in self.ISSUE_STATUSES:
            raise ValueError(f"Invalid issue status {status!r}")
        now = utcnow_iso()
        # One statement. SELECT-then-INSERT let two publishers of the same
        # issue both pass the SELECT and the loser die on the primary key,
        # after its file had already landed.
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO issues (league_slug, season, issue_key, status, source_path, "
                "published_path, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(league_slug, season, issue_key) DO UPDATE SET "
                "status=excluded.status, "
                "source_path=COALESCE(excluded.source_path, source_path), "
                "published_path=COALESCE(excluded.published_path, published_path), "
                "updated_at=excluded.updated_at",
                (league_slug, season, issue_key, status, source_path, published_path, now, now),
            )

    def list_issues(self, league_slug: str, season: str | None = None) -> list[dict]:
        """Every issue this league has a workspace row for, newest first.

        scripts/qa_issues.py --workspace has called this since it was
        written; it never existed, so that flag has never run. Season is
        optional because the caller usually wants "whatever exists".
        """
        sql = "SELECT * FROM issues WHERE league_slug=?"
        args: list = [league_slug]
        if season:
            sql += " AND season=?"
            args.append(season)
        rows = self._conn.execute(sql + " ORDER BY season DESC, issue_key DESC",
                                  args).fetchall()
        return [dict(r) for r in rows]

    def get_issue(self, league_slug: str, season: str, issue_key: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM issues WHERE league_slug=? AND season=? AND issue_key=?",
            (league_slug, season, issue_key),
        ).fetchone()
        return dict(row) if row else None

    # -- bit usage -----------------------------------------------------

    def log_bit_usage(
        self,
        *,
        manager_key: str,
        bit: str,
        league_slug: str,
        season: str,
        week: int | None,
        note: str | None = None,
    ) -> None:
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO bit_usage (manager_key, bit, league_slug, season, week, note, used_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (manager_key, bit, league_slug, season, week, note, utcnow_iso()),
            )

    def recent_bit_usage(self, manager_key: str, limit: int = 10) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM bit_usage WHERE manager_key = ? ORDER BY used_at DESC LIMIT ?",
            (manager_key, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    # -- editorial usage (repetition control) --------------------------

    EDITORIAL_USAGE_KINDS = ("angle", "frame", "callback", "joke_family", "bit")

    def log_editorial_usage(
        self, *, league_slug: str, season: str, week: int | None,
        kind: str, value: str, matchup_slug: str | None = None, note: str | None = None,
    ) -> None:
        if kind not in self.EDITORIAL_USAGE_KINDS:
            raise ValueError(f"Invalid editorial usage kind {kind!r}")
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO editorial_usage (league_slug, season, week, matchup_slug, kind, value, note, used_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (league_slug, season, week, matchup_slug, kind, value, note, utcnow_iso()),
            )

    def recent_editorial_usage(
        self, league_slug: str, season: str, *,
        since_week: int | None = None, kind: str | None = None,
    ) -> list[dict]:
        """Usage log for a league-season, newest first. In-league only by
        design: repetition in one league never suppresses the other's jokes."""
        q = "SELECT * FROM editorial_usage WHERE league_slug=? AND season=?"
        params: list = [league_slug, season]
        if since_week is not None:
            q += " AND (week IS NULL OR week >= ?)"
            params.append(since_week)
        if kind:
            q += " AND kind=?"
            params.append(kind)
        q += " ORDER BY week DESC, used_at DESC"
        return [dict(r) for r in self._conn.execute(q, params).fetchall()]

    def usage_count(self, league_slug: str, season: str, kind: str, value: str) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) c FROM editorial_usage WHERE league_slug=? AND season=? AND kind=? AND value=?",
            (league_slug, season, kind, value),
        ).fetchone()["c"]

    # -- matchup intent, keyed on the roster pair ------------------------

    MATCHUP_FIELDS = ("selected_angle_id", "custom_angle", "angle_note",
                      "prominence_override", "revision_requests", "covered_sha")

    @staticmethod
    def _pair(roster_ids) -> tuple[int, int]:
        lo, hi = sorted(int(r) for r in roster_ids)
        if lo == hi:
            raise ValueError(f"a matchup is two different rosters, not {roster_ids!r}")
        return lo, hi

    def set_matchup_state(
        self, *, league_slug: str, season: str, week: int, roster_ids,
        slug: str | None = None, **fields,
    ) -> None:
        """Partial update; only provided fields change.

        Creates the row if new, which needs `slug` -- the name the game's
        research directory and prose key were minted under. An existing
        row keeps its slug whatever is passed: that is the whole point.
        """
        bad = set(fields) - set(self.MATCHUP_FIELDS)
        if bad:
            raise ValueError(f"Unknown matchup_state fields: {bad}")
        if "revision_requests" in fields and not isinstance(fields["revision_requests"], (str, type(None))):
            fields["revision_requests"] = json.dumps(fields["revision_requests"])
        lo, hi = self._pair(roster_ids)
        now = utcnow_iso()
        with self._cursor() as cur:
            row = cur.execute(
                "SELECT 1 FROM matchup_state WHERE league_slug=? AND season=? "
                "AND week=? AND roster_lo=? AND roster_hi=?",
                (league_slug, season, week, lo, hi),
            ).fetchone()
            if row:
                if not fields:
                    return
                sets = ", ".join(f"{k}=?" for k in fields)
                cur.execute(
                    f"UPDATE matchup_state SET {sets}, updated_at=? "
                    "WHERE league_slug=? AND season=? AND week=? AND roster_lo=? AND roster_hi=?",
                    (*fields.values(), now, league_slug, season, week, lo, hi),
                )
            else:
                if not slug:
                    raise ValueError(
                        f"no matchup_state row for {league_slug} {season} week {week} "
                        f"rosters {lo}-{hi}; a new row needs its slug")
                cols = ["league_slug", "season", "week", "roster_lo", "roster_hi",
                        "slug", *fields, "updated_at"]
                cur.execute(
                    f"INSERT INTO matchup_state ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                    (league_slug, season, week, lo, hi, slug, *fields.values(), now),
                )

    def get_matchup_state(self, *, league_slug: str, season: str, week: int,
                          roster_ids) -> dict | None:
        lo, hi = self._pair(roster_ids)
        row = self._conn.execute(
            "SELECT * FROM matchup_state WHERE league_slug=? AND season=? "
            "AND week=? AND roster_lo=? AND roster_hi=?",
            (league_slug, season, week, lo, hi),
        ).fetchone()
        return dict(row) if row else None

    def list_matchup_states(self, league_slug: str, season: str, week: int) -> dict[str, dict]:
        """Rows for one week keyed by `matchup_identity.matchup_key`."""
        rows = self._conn.execute(
            "SELECT * FROM matchup_state WHERE league_slug=? AND season=? AND week=?",
            (league_slug, season, week),
        ).fetchall()
        return {matchup_identity.matchup_key(int(r["week"]), (r["roster_lo"], r["roster_hi"])): dict(r)
                for r in rows}

    # -- issue editor: revisions, prose state, rewrite requests ---------

    def add_prose_revision(self, league_slug: str, season: str, issue_key: str,
                           section: str, prior_text: str, source: str) -> int:
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO prose_revisions "
                "(league_slug, season, issue_key, section, source, prior_text, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (league_slug, season, issue_key, section, source, prior_text, utcnow_iso()),
            )
            rid = cur.lastrowid
            # keep the last 50 per section; this is undo, not an archive
            cur.execute(
                "DELETE FROM prose_revisions WHERE league_slug=? AND season=? "
                "AND issue_key=? AND section=? AND id NOT IN ("
                "  SELECT id FROM prose_revisions WHERE league_slug=? AND season=? "
                "  AND issue_key=? AND section=? ORDER BY id DESC LIMIT 50)",
                (league_slug, season, issue_key, section) * 2,
            )
        return rid

    def get_prose_revisions(self, league_slug: str, season: str, issue_key: str,
                            section: str, limit: int = 10) -> list[dict]:
        rows = self._conn.execute(
            "SELECT id, source, prior_text, created_at FROM prose_revisions "
            "WHERE league_slug=? AND season=? AND issue_key=? AND section=? "
            "ORDER BY id DESC LIMIT ?",
            (league_slug, season, issue_key, section, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def prose_revision_counts(self, league_slug: str, season: str,
                              issue_key: str) -> dict[str, int]:
        """How many undo steps each section of one issue has.

        One query for the whole issue. The editor page needs this for every
        card at once, and asking per section opened a connection per
        section.
        """
        rows = self._conn.execute(
            "SELECT section, COUNT(*) AS n FROM prose_revisions "
            "WHERE league_slug=? AND season=? AND issue_key=? GROUP BY section",
            (league_slug, season, issue_key),
        ).fetchall()
        return {r["section"]: r["n"] for r in rows}

    def get_prose_revision(self, revision_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM prose_revisions WHERE id=?", (revision_id,)).fetchone()
        return dict(row) if row else None

    def set_prose_state(self, league_slug: str, season: str, issue_key: str,
                        section: str, state: str) -> None:
        if state not in ("generated", "commissioner-edited"):
            raise ValueError(f"unknown prose state: {state}")
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO section_prose_state "
                "(league_slug, season, issue_key, section, state, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(league_slug, season, issue_key, section) DO UPDATE SET "
                "state=excluded.state, updated_at=excluded.updated_at",
                (league_slug, season, issue_key, section, state, utcnow_iso()),
            )

    def get_prose_states(self, league_slug: str, season: str, issue_key: str) -> dict[str, str]:
        rows = self._conn.execute(
            "SELECT section, state FROM section_prose_state "
            "WHERE league_slug=? AND season=? AND issue_key=?",
            (league_slug, season, issue_key),
        ).fetchall()
        return {r["section"]: r["state"] for r in rows}

    def add_rewrite_request(self, league_slug: str, season: str, issue_key: str,
                            section: str, note: str) -> int:
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO issue_revision_requests "
                "(league_slug, season, issue_key, section, note, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (league_slug, season, issue_key, section, note.strip(), utcnow_iso()),
            )
            return cur.lastrowid

    def list_rewrite_requests(self, league_slug: str, season: str, issue_key: str,
                              status: str | None = "open") -> list[dict]:
        q = ("SELECT * FROM issue_revision_requests "
             "WHERE league_slug=? AND season=? AND issue_key=?")
        params: list = [league_slug, season, issue_key]
        if status:
            q += " AND status=?"
            params.append(status)
        rows = self._conn.execute(q + " ORDER BY id", params).fetchall()
        return [dict(r) for r in rows]

    def resolve_rewrite_requests(self, league_slug: str, season: str, issue_key: str,
                                 section: str, status: str = "done") -> None:
        with self._cursor() as cur:
            cur.execute(
                "UPDATE issue_revision_requests SET status=?, resolved_at=? "
                "WHERE league_slug=? AND season=? AND issue_key=? AND section=? AND status='open'",
                (status, utcnow_iso(), league_slug, season, issue_key, section),
            )

    def get_prose_state_rows(self, league_slug: str, season: str, issue_key: str) -> dict[str, dict]:
        rows = self._conn.execute(
            "SELECT section, state, updated_at FROM section_prose_state "
            "WHERE league_slug=? AND season=? AND issue_key=?",
            (league_slug, season, issue_key),
        ).fetchall()
        return {r["section"]: {"state": r["state"], "updated_at": r["updated_at"]}
                for r in rows}

    def delete_public_team_name(self, league_slug: str, roster_id: int) -> None:
        with self._cursor() as cur:
            cur.execute("DELETE FROM team_names WHERE league_slug=? AND roster_id=?",
                        (league_slug, roster_id))
