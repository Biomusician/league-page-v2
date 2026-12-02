"""Official roster locks from real Sleeper snapshots (tranche-2 launch blocker).

A reconstructed lock (pipeline.reconstruct_lock) rebuilds the roster after the
fact from Sleeper's weekly record; fine for a shadow league, not proof for an
official one. Here the lock is OBSERVED:

  capture A   before the lock (by Sleeper's server clock): rosters, then every
              transaction leg, plus the positions League Page's player cache
              reports for every player involved. Several A captures may exist.
  capture B   after the lock (any later capture serves).
  certify     P1  T_A < L < T_B by server time
              P2  the transaction log is append-only between A and B
              P3  forward: A's rosters + complete transactions in (T_A-15m, L]
              P4  rewind:  B's rosters - complete transactions in (L, T_B]
              P5  forward == rewind for every roster, and every roster present
              P6  every A capture forward-replays to the same lock
              All six pass -> roster_locks rows (method SNAPSHOT), positions
              frozen from A, and a CERTIFIED proof row. Anything else -> a
              REFUSED proof row with the failed checks; nothing is locked.

States (lock_state): MISSING (now >= L and no A), SNAPSHOT_UNVERIFIED (an A
exists but no certified proof), SNAPSHOT_CERTIFIED, RECONSTRUCTED (only by an
explicit Commissioner command with a reason). An unattended run never writes
a lock without a pre-lock capture and never creates RECONSTRUCTED.

Captures keep roster ids, player ids and transaction fields only: owner ids,
co-owners and the transaction creator are dropped before anything is stored.
Nothing here performs network I/O itself: the caller passes `fetch`
(a read-only Sleeper GET returning (payload, server_time)). Tests pass fakes.
Selection is by `status_updated` time, never by `leg` (leg is the week a
transaction was CREATED, not when it was processed).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

from leaguepage.worstball import competition as comp
from leaguepage.worstball import db

MISSING = "MISSING"
UNVERIFIED = "SNAPSHOT_UNVERIFIED"
CERTIFIED = "SNAPSHOT_CERTIFIED"
RECONSTRUCTED = "RECONSTRUCTED"
MAX_SKEW = timedelta(seconds=60)
REPLAY_OVERLAP = timedelta(minutes=15)


class SnapshotError(RuntimeError):
    pass


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def _ms(t: datetime) -> int:
    return int(t.timestamp() * 1000)


def _parse(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def clean_rosters(payload: list) -> list[dict]:
    return sorted(({"roster_id": int(r["roster_id"]), "players": sorted(r.get("players") or []),
                    "reserve": sorted(r.get("reserve") or []), "taxi": sorted(r.get("taxi") or [])}
                   for r in payload), key=lambda r: r["roster_id"])


def clean_transactions(payload: list) -> list[dict]:
    keep = ("transaction_id", "status", "status_updated", "type", "adds", "drops")
    return [{k: t.get(k) for k in keep} for t in payload]


def capture(con, cid: str, week: int, *, league_id: str, lock_at: datetime, fetch, player_positions: dict,
            schedule_sha256: str, now: datetime | None = None) -> dict:
    """Take one observation. Rosters first, transactions AFTER, so every change
    the rosters reflect is in the list."""
    local = now or datetime.now(timezone.utc)
    rosters, server_time = fetch(f"league/{league_id}/rosters")
    if abs(server_time - local) > MAX_SKEW:
        raise SnapshotError(f"local clock differs from Sleeper's by {abs(server_time - local)}; refusing to capture")
    state, _ = fetch("state/nfl")
    txs: dict = {}
    for leg in range(1, int(state.get("leg") or week) + 2):
        page, _ = fetch(f"league/{league_id}/transactions/{leg}")
        for t in clean_transactions(page or []):
            txs[str(t["transaction_id"])] = t
    rosters = clean_rosters(rosters or [])
    tx_list = [txs[k] for k in sorted(txs)]
    involved = {p for r in rosters for p in r["players"] + r["reserve"] + r["taxi"]} | \
               {p for t in tx_list for p in list((t["adds"] or {})) + list((t["drops"] or {}))}
    positions = {p: list(player_positions.get(p) or []) for p in sorted(involved)}
    kind = "A" if server_time < lock_at else "B"
    body = {"rosters": rosters, "transactions": tx_list, "positions": positions}
    sha = hashlib.sha256(_canon(body).encode()).hexdigest()
    with db.transaction(con):
        cur = con.execute(
            "INSERT INTO lock_captures (competition_id, week, kind, server_time, local_time, lock_time, rosters_json, "
            "transactions_json, positions_json, schedule_sha256, sha256) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (cid, week, kind, _iso(server_time), _iso(local), _iso(lock_at), _canon(rosters), _canon(tx_list),
             _canon(positions), schedule_sha256, sha))
    return {"capture_id": cur.lastrowid, "kind": kind, "sha256": sha, "server_time": _iso(server_time)}


def captures(con, cid: str, week: int) -> list[dict]:
    out = []
    for r in con.execute("SELECT * FROM lock_captures WHERE competition_id=? AND week=? ORDER BY capture_id",
                         (cid, week)):
        out.append({"capture_id": r["capture_id"], "kind": r["kind"], "server_time": _parse(r["server_time"]),
                    "lock_time": _parse(r["lock_time"]), "rosters": json.loads(r["rosters_json"]),
                    "transactions": json.loads(r["transactions_json"]),
                    "positions": json.loads(r["positions_json"]), "sha256": r["sha256"]})
    return out


def _complete(txs, after_ms: int, until_ms: int) -> list[dict]:
    """Complete transactions processed in (after, until], oldest first; waiver
    batches share a millisecond, so ties fall back to the id."""
    sel = [t for t in txs if t["status"] == "complete" and t["status_updated"]
           and after_ms < int(t["status_updated"]) <= until_ms]
    return sorted(sel, key=lambda t: (int(t["status_updated"]), str(t["transaction_id"])))


def _rid(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def forward(rosters: list[dict], txs: list[dict]) -> dict[int, set]:
    """Replay oldest first, drops before adds. Idempotent per (roster, player):
    the last operation decides, so a change the rosters already reflect is harmless."""
    out = {r["roster_id"]: set(r["players"]) for r in rosters}
    for t in txs:
        for pid, rid in (t["drops"] or {}).items():
            if _rid(rid) in out:
                out[_rid(rid)].discard(pid)
        for pid, rid in (t["adds"] or {}).items():
            if _rid(rid) in out:
                out[_rid(rid)].add(pid)
    return out


def rewind(rosters: list[dict], txs: list[dict]) -> dict[int, set]:
    """Undo newest first: an add is removed, a drop restored."""
    out = {r["roster_id"]: set(r["players"]) for r in rosters}
    for t in reversed(txs):
        for pid, rid in (t["adds"] or {}).items():
            if _rid(rid) in out:
                out[_rid(rid)].discard(pid)
        for pid, rid in (t["drops"] or {}).items():
            if _rid(rid) in out:
                out[_rid(rid)].add(pid)
    return out


def prove(caps: list[dict], lock_at: datetime, total_rosters: int) -> tuple[bool, dict, dict | None]:
    """P1-P6 on the stored captures. Pure: returns (ok, checks, lock)."""
    A = [c for c in caps if c["server_time"] < lock_at]
    B = [c for c in caps if c["server_time"] > lock_at]
    checks: dict = {"P1": bool(A) and bool(B)}
    if not checks["P1"]:
        checks["P1_detail"] = f"{len(A)} capture(s) before the lock, {len(B)} after"
        return False, checks, None
    L = _ms(lock_at)
    # Replay each A with the post-lock capture's transaction list: an early A
    # cannot know about moves made between it and the lock, and P2 below
    # checks that B's list extends A's without rewriting it.
    log = B[0]["transactions"]
    by_a = {}
    for a in A:
        start = _ms(a["server_time"] - REPLAY_OVERLAP)
        by_a[a["capture_id"]] = forward(a["rosters"], _complete(log, start, L))
    a = A[-1]
    bad_p2, rewinds = [], {}
    for b in B:
        b_tx = {str(t["transaction_id"]): t for t in b["transactions"]}
        for earlier in A:
            for t in earlier["transactions"]:
                tid = str(t["transaction_id"])
                if t["status"] == "complete" and _canon(t) != _canon(b_tx.get(tid)):
                    bad_p2.append(f"capture {b['capture_id']}: transaction {tid} changed or vanished")
        rewinds[b["capture_id"]] = rewind(b["rosters"], _complete(b["transactions"], L, _ms(b["server_time"])))
    checks["P2"] = not bad_p2
    if bad_p2:
        checks["P2_detail"] = bad_p2[:10]
    fwd = by_a[a["capture_id"]]
    checks["P3"] = len(fwd) > 0
    first_rew = next(iter(rewinds.values()))
    checks["P4"] = all(r == first_rew for r in rewinds.values())
    if not checks["P4"]:
        checks["P4_detail"] = "two post-lock captures rewind to different rosters"
    diffs = {rid: {"forward_only": sorted(fwd.get(rid, set()) - first_rew.get(rid, set())),
                   "rewind_only": sorted(first_rew.get(rid, set()) - fwd.get(rid, set()))}
             for rid in sorted(set(fwd) | set(first_rew)) if fwd.get(rid) != first_rew.get(rid)}
    checks["P5"] = not diffs and len(fwd) == total_rosters
    if diffs:
        checks["P5_detail"] = diffs
    elif len(fwd) != total_rosters:
        checks["P5_detail"] = f"{len(fwd)} rosters observed, league has {total_rosters}"
    checks["P6"] = all(r == fwd for r in by_a.values())
    ok = all(checks[k] for k in ("P1", "P2", "P3", "P4", "P5", "P6"))
    return ok, checks, ({rid: sorted(ps) for rid, ps in fwd.items()} if ok else None)


def cap_violations(lock: dict, positions: dict, caps: dict) -> list[str]:
    """Rosters over the league's position caps at the lock (e.g. {"QB": 2,
    "K": 2, "DEF": 2}). Reported for the Commissioner; Sleeper's own position
    limits should prevent them, and Worst Ball never edits a roster."""
    out = []
    for rid, pids in sorted(lock.items()):
        for pos, cap in sorted(caps.items()):
            n = sum(1 for p in pids if pos in (positions.get(p) or [])[:1])
            if n > cap:
                out.append(f"roster {rid}: {n} {pos} (cap {cap})")
    return out


def certify(con, cid: str, week: int, *, lock_at: datetime, total_rosters: int, now: datetime | None = None,
            position_caps: dict | None = None) -> dict:
    """Prove and, on success, write the official lock. Re-certifying an
    identical lock is a no-op (save_lock is fingerprinted)."""
    caps = captures(con, cid, week)
    ok, checks, lock = prove(caps, lock_at, total_rosters)
    if ok and position_caps:
        a_pos = [c for c in caps if c["server_time"] < lock_at][-1]["positions"]
        checks["cap_violations"] = cap_violations(lock, a_pos, position_caps)
    stamp = _iso(now or datetime.now(timezone.utc))
    used = [{"capture_id": c["capture_id"], "kind": c["kind"], "sha256": c["sha256"]} for c in caps]
    with db.transaction(con):
        if ok:
            a = [c for c in caps if c["server_time"] < lock_at][-1]
            for rid, pids in lock.items():
                players = [{"sleeper_id": p, "positions": a["positions"].get(p) or []} for p in pids]
                comp.save_lock(con, cid, week, rid, players, lock_time=_iso(lock_at), method="SNAPSHOT",
                               evidence={"captures": used, "proof": "P1-P6",
                                         "positions": "frozen from the last pre-lock capture"}, now=stamp)
        con.execute("INSERT INTO lock_proofs (competition_id, week, verdict, checks_json, captures_json, reason, "
                    "decided_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (cid, week, "CERTIFIED" if ok else "REFUSED", _canon(checks), _canon(used), "",
                     "unattended", stamp))
    return {"certified": ok, "checks": checks}


def lock_state(con, cid: str, week: int, *, lock_at: datetime, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    proofs = [r["verdict"] for r in con.execute(
        "SELECT verdict FROM lock_proofs WHERE competition_id=? AND week=? ORDER BY proof_id", (cid, week))]
    if "RECONSTRUCTED" in proofs:
        return RECONSTRUCTED
    if "CERTIFIED" in proofs:
        return CERTIFIED
    has_a = any(c["server_time"] < lock_at for c in captures(con, cid, week))
    if has_a:
        return UNVERIFIED
    return MISSING if now >= lock_at else "PENDING"


def accept_reconstruction(con, cid: str, week: int, rebuilt: dict, *, lock_at: datetime, reason: str,
                          decided_by: str, total_rosters: int, now: datetime | None = None) -> None:
    """Commissioner-only recovery for a MISSING or refused week: store a
    reconstructed lock, flagged as such forever, with a written reason."""
    if not reason.strip() or not decided_by.strip():
        raise SnapshotError("a reconstructed official lock needs a reason and who decided it")
    if len(rebuilt) != total_rosters:
        raise SnapshotError(f"a lock must cover every roster: got {len(rebuilt)}, the league has {total_rosters}")
    stamp = _iso(now or datetime.now(timezone.utc))
    with db.transaction(con):
        for rid, lk in rebuilt.items():
            comp.save_lock(con, cid, week, rid, lk["players"], lock_time=_iso(lock_at), method="RECONSTRUCTED",
                           evidence={**lk.get("evidence", {}), "note": "no pre-lock observation exists"},
                           correction_reason=reason, now=stamp)
        con.execute("INSERT INTO lock_proofs (competition_id, week, verdict, checks_json, captures_json, reason, "
                    "decided_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (cid, week, "RECONSTRUCTED", "{}", "[]", reason, decided_by, stamp))
