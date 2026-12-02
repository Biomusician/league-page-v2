"""Supervised shadow lock check: reconcile SNAPSHOT locks against the RECONSTRUCTED shadow lock.

Read-only (mode=ro) on worstball.sqlite3 and league.sqlite3. No network.
Usage: .venv/Scripts/python.exe <this> --week 13 [--early shadow-surfeit-2026-lockcheck-early]
       [--late shadow-surfeit-2026-lockcheck-late] [--recon shadow-surfeit-2026]
"""
import argparse, json, sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def ro(path):
    con = sqlite3.connect("file:" + str(path).replace("\\", "/") + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def locks(con, cid, week):
    out, meta = {}, {}
    for r in con.execute("SELECT * FROM roster_locks WHERE competition_id=? AND week=? ORDER BY roster_id, version",
                         (cid, week)):
        out[r["roster_id"]] = {p["sleeper_id"] for p in json.loads(r["players_json"])}
        meta = {"method": r["method"], "lock_time": r["lock_time"]}
    return out, meta


def ms_iso(ms):
    return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat(timespec="seconds")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--week", type=int, required=True)
    ap.add_argument("--early", default="shadow-surfeit-2026-lockcheck-early")
    ap.add_argument("--late", default="shadow-surfeit-2026-lockcheck-late")
    ap.add_argument("--recon", default="shadow-surfeit-2026")
    a = ap.parse_args()
    wb = ro(ROOT / "data/worstball/worstball.sqlite3")
    lg = ro(ROOT / "data/league.sqlite3")
    w = a.week
    verdict = {}
    sets = {}
    for cid in (a.early, a.late, a.recon):
        lk, meta = locks(wb, cid, w)
        sets[cid] = lk
        print(f"[{cid}] week {w}: {len(lk)} roster locks {meta}")
        for r in wb.execute("SELECT proof_id, verdict, checks_json, captures_json, created_at FROM lock_proofs "
                            "WHERE competition_id=? AND week=? ORDER BY proof_id", (cid, w)):
            print(f"   proof {r['proof_id']} {r['verdict']} at {r['created_at']} checks {r['checks_json'][:300]}")
        caps = wb.execute("SELECT capture_id, kind, server_time, local_time, lock_time, schedule_sha256, sha256, "
                          "transactions_json FROM lock_captures WHERE competition_id=? AND week=? ORDER BY capture_id",
                          (cid, w)).fetchall()
        for c in caps:
            skew = (datetime.fromisoformat(c["local_time"]) - datetime.fromisoformat(c["server_time"])).total_seconds()
            print(f"   capture {c['capture_id']} {c['kind']} server {c['server_time']} skew {skew:+.1f}s "
                  f"lock {c['lock_time']} sched {c['schedule_sha256'][:12]} sha {c['sha256'][:12]}")
        if caps:
            last = caps[-1]
            L = int(datetime.fromisoformat(last["lock_time"]).timestamp() * 1000)
            txs = json.loads(last["transactions_json"])
            near = sorted((t for t in txs if t["status"] == "complete" and t["status_updated"]
                           and abs(int(t["status_updated"]) - L) <= 6 * 3600 * 1000),
                          key=lambda t: int(t["status_updated"]))
            after = [t for t in txs if t["status"] == "complete" and t["status_updated"] and int(t["status_updated"]) > L]
            print(f"   last capture: {len(txs)} transactions; {len(after)} complete after L; within +-6h of L:")
            for t in near:
                print(f"      {ms_iso(t['status_updated'])} {t['type']} {t['transaction_id']} "
                      f"{'BEFORE' if int(t['status_updated']) <= L else 'AFTER'} L")
            # source consistency: the capture's log vs League Page's own synced copy
            lp = {}
            for r in lg.execute("SELECT data FROM transactions"):
                d = json.loads(r["data"])
                lp[str(d.get("transaction_id"))] = d
            mism = [t["transaction_id"] for t in txs if str(t["transaction_id"]) in lp
                    and (lp[str(t["transaction_id"])].get("status") != t["status"]
                         or lp[str(t["transaction_id"])].get("status_updated") != t["status_updated"]
                         or (lp[str(t["transaction_id"])].get("adds") or {}) != (t["adds"] or {})
                         or (lp[str(t["transaction_id"])].get("drops") or {}) != (t["drops"] or {}))]
            missing = [t["transaction_id"] for t in txs if str(t["transaction_id"]) not in lp]
            print(f"   vs league.sqlite3: {len(mism)} field mismatches {mism[:5]}; {len(missing)} not in League Page "
                  f"(expected if scripts/sync.py has not run since)")
            verdict[f"{cid}_source_mismatch"] = len(mism)
    names = [a.early, a.late, a.recon]
    for i in range(3):
        for j in range(i + 1, 3):
            x, y = sets[names[i]], sets[names[j]]
            if not x or not y:
                print(f"compare {names[i]} vs {names[j]}: SKIPPED (one side has no lock)")
                continue
            diffs = {rid: (sorted(x.get(rid, set()) - y.get(rid, set())), sorted(y.get(rid, set()) - x.get(rid, set())))
                     for rid in sorted(set(x) | set(y)) if x.get(rid) != y.get(rid)}
            print(f"compare {names[i]} vs {names[j]}: {'IDENTICAL' if not diffs else diffs}")
            verdict[f"{names[i]}=={names[j]}"] = not diffs
    print("VERDICT", json.dumps(verdict))


if __name__ == "__main__":
    main()
