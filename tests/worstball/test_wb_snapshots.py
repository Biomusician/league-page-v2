"""Official snapshot locks: captures, the P1-P6 proof, states, Commissioner recovery.
Every Sleeper response here is a synthetic fake; nothing touches the network."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

import pytest

from leaguepage.worstball import competition as comp
from leaguepage.worstball import db
from leaguepage.worstball import snapshots as snp

CID = "official-test"
LOCK = datetime(2026, 10, 8, 0, 15, tzinfo=timezone.utc)      # Thursday 20:15 ET
MS = lambda t: int(t.timestamp() * 1000)                       # noqa: E731
POS = {"p1": ["RB"], "p2": ["WR"], "p3": ["QB"], "p4": ["TE"], "p5": ["WR"], "p6": ["RB"]}


class FakeSleeper:
    """Rosters and transactions as Sleeper would return them at a moment."""

    def __init__(self):
        self.rosters = [{"roster_id": 1, "players": ["p1", "p2"], "owner_id": "SECRET-OWNER", "co_owners": ["X"]},
                        {"roster_id": 2, "players": ["p3", "p4"], "owner_id": "SECRET-OWNER-2"}]
        self.txs = {}            # leg -> list
        self.server_time = None

    def add_tx(self, tid, when, leg, adds=None, drops=None, status="complete"):
        self.txs.setdefault(leg, []).append({"transaction_id": tid, "status": status, "status_updated": MS(when),
                                             "type": "free_agent", "adds": adds, "drops": drops, "leg": leg,
                                             "creator": "SECRET-USER", "roster_ids": [1]})
        if status == "complete":
            for pid, rid in (drops or {}).items():
                next(r for r in self.rosters if r["roster_id"] == rid)["players"].remove(pid)
            for pid, rid in (adds or {}).items():
                next(r for r in self.rosters if r["roster_id"] == rid)["players"].append(pid)

    def fetch(self, path):
        if path.endswith("/rosters"):
            return copy.deepcopy(self.rosters), self.server_time
        if path == "state/nfl":
            return {"leg": 5}, self.server_time
        leg = int(path.rsplit("/", 1)[1])
        return copy.deepcopy(self.txs.get(leg, [])), self.server_time


@pytest.fixture
def con(tmp_path):
    return db.connect(tmp_path / "wb.sqlite3")


def take(con, fake, when):
    fake.server_time = when
    return snp.capture(con, CID, 5, league_id="L", lock_at=LOCK, fetch=fake.fetch, player_positions=POS,
                       schedule_sha256="sched", now=when)


def test_certified_lock_excludes_every_post_lock_move(con):
    fake = FakeSleeper()
    take(con, fake, LOCK - timedelta(minutes=45))
    fake.add_tx("10", LOCK - timedelta(minutes=30), 5, adds={"p5": 1})              # before the lock: counts
    take(con, fake, LOCK - timedelta(minutes=15))
    fake.add_tx("11", LOCK + timedelta(hours=60), 5, adds={"p6": 2}, drops={"p4": 2})   # Sunday: excluded
    fake.add_tx("12", LOCK + timedelta(hours=90), 6, drops={"p1": 1})                # next-leg move: excluded
    take(con, fake, LOCK + timedelta(hours=100))
    assert snp.lock_state(con, CID, 5, lock_at=LOCK, now=LOCK + timedelta(hours=1)) == snp.UNVERIFIED
    out = snp.certify(con, CID, 5, lock_at=LOCK, total_rosters=2, now=LOCK + timedelta(hours=101))
    assert out["certified"], out["checks"]
    locks = comp.load_locks(con, CID, 5)
    assert [p["sleeper_id"] for p in locks[1]["players"]] == ["p1", "p2", "p5"]
    assert [p["sleeper_id"] for p in locks[2]["players"]] == ["p3", "p4"]
    assert locks[1]["method"] == "SNAPSHOT" and locks[1]["players"][2]["positions"] == ["WR"]
    assert snp.lock_state(con, CID, 5, lock_at=LOCK) == snp.CERTIFIED
    # re-certifying is a no-op, not a new version
    snp.certify(con, CID, 5, lock_at=LOCK, total_rosters=2)
    assert comp.load_locks(con, CID, 5)[1]["version"] == 1


def test_a_trade_created_last_week_but_accepted_after_the_lock_is_excluded(con):
    """leg is the CREATION week: selecting by leg would miss this; we select by time."""
    fake = FakeSleeper()
    take(con, fake, LOCK - timedelta(minutes=20))
    fake.add_tx("20", LOCK + timedelta(minutes=5), 4, adds={"p3": 1, "p2": 2}, drops={"p2": 1, "p3": 2})
    take(con, fake, LOCK + timedelta(minutes=30))
    out = snp.certify(con, CID, 5, lock_at=LOCK, total_rosters=2)
    assert out["certified"]
    assert [p["sleeper_id"] for p in comp.load_locks(con, CID, 5)[1]["players"]] == ["p1", "p2"]


def test_no_pre_lock_capture_means_missing_and_nothing_is_locked(con):
    fake = FakeSleeper()
    assert snp.lock_state(con, CID, 5, lock_at=LOCK, now=LOCK - timedelta(hours=1)) == "PENDING"
    take(con, fake, LOCK + timedelta(minutes=30))           # only a post-lock capture
    assert snp.lock_state(con, CID, 5, lock_at=LOCK, now=LOCK + timedelta(hours=1)) == snp.MISSING
    out = snp.certify(con, CID, 5, lock_at=LOCK, total_rosters=2)
    assert not out["certified"] and not out["checks"]["P1"]
    assert comp.load_locks(con, CID, 5) == {}


def test_a_rewritten_transaction_log_is_refused(con):
    fake = FakeSleeper()
    fake.add_tx("30", LOCK - timedelta(hours=2), 5, adds={"p5": 1})
    take(con, fake, LOCK - timedelta(minutes=15))
    fake.txs[5][0]["status_updated"] = MS(LOCK + timedelta(minutes=1))    # history changed under us
    take(con, fake, LOCK + timedelta(minutes=30))
    out = snp.certify(con, CID, 5, lock_at=LOCK, total_rosters=2)
    assert not out["certified"] and not out["checks"]["P2"]
    assert comp.load_locks(con, CID, 5) == {}


def test_forward_and_rewind_disagreeing_is_refused(con):
    fake = FakeSleeper()
    take(con, fake, LOCK - timedelta(minutes=15))
    # a roster change with no transaction behind it (e.g. a commissioner edit Sleeper doesn't log)
    fake.rosters[0]["players"].append("p6")
    take(con, fake, LOCK + timedelta(minutes=30))
    out = snp.certify(con, CID, 5, lock_at=LOCK, total_rosters=2)
    assert not out["certified"] and out["checks"]["P5_detail"][1]["rewind_only"] == ["p6"]


def test_position_caps_are_reported_at_certification(con):
    fake = FakeSleeper()
    take(con, fake, LOCK - timedelta(minutes=15))
    take(con, fake, LOCK + timedelta(minutes=30))
    out = snp.certify(con, CID, 5, lock_at=LOCK, total_rosters=2, position_caps={"QB": 0, "RB": 2})
    assert out["certified"] and out["checks"]["cap_violations"] == ["roster 2: 1 QB (cap 0)"]


def test_a_missing_roster_is_refused(con):
    fake = FakeSleeper()
    take(con, fake, LOCK - timedelta(minutes=15))
    take(con, fake, LOCK + timedelta(minutes=30))
    assert not snp.certify(con, CID, 5, lock_at=LOCK, total_rosters=12)["certified"]


def test_captures_never_store_owner_or_user_ids(con):
    fake = FakeSleeper()
    fake.add_tx("40", LOCK - timedelta(hours=1), 5, adds={"p5": 1})
    take(con, fake, LOCK - timedelta(minutes=15))
    dump = " ".join(str(tuple(r)) for r in con.execute("SELECT * FROM lock_captures"))
    assert "SECRET" not in dump and "owner" not in dump and "creator" not in dump


def test_clock_skew_refuses_the_capture(con):
    fake = FakeSleeper()
    fake.server_time = LOCK - timedelta(minutes=15)
    with pytest.raises(snp.SnapshotError):
        snp.capture(con, CID, 5, league_id="L", lock_at=LOCK, fetch=fake.fetch, player_positions=POS,
                    schedule_sha256="s", now=LOCK - timedelta(minutes=5))


def test_commissioner_reconstruction_needs_a_reason_and_is_labelled(con):
    rebuilt = {1: {"players": [{"sleeper_id": "p1", "positions": ["RB"]}], "evidence": {}}}
    with pytest.raises(snp.SnapshotError):
        snp.accept_reconstruction(con, CID, 5, rebuilt, lock_at=LOCK, reason="", decided_by="commissioner",
                                  total_rosters=1)
    with pytest.raises(snp.SnapshotError):      # a partial lock is refused
        snp.accept_reconstruction(con, CID, 5, rebuilt, lock_at=LOCK, reason="PC off", decided_by="c",
                                  total_rosters=2)
    snp.accept_reconstruction(con, CID, 5, rebuilt, lock_at=LOCK, reason="PC was off Thursday",
                              decided_by="commissioner", total_rosters=1)
    assert snp.lock_state(con, CID, 5, lock_at=LOCK) == snp.RECONSTRUCTED
    assert comp.load_locks(con, CID, 5)[1]["method"] == "RECONSTRUCTED"
