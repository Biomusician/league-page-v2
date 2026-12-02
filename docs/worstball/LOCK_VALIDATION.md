# Worst Ball — supervised lock validation (NOT YET RUN)

Snapshot certification (`leaguepage/worstball/snapshots.py`) has never been
observed against a real Thursday. This is the procedure to observe it on an
existing SHADOW source, The Surfeit's real Sleeper league, read-only. It does
not create, claim or imply an official league. Nothing here has been run yet;
do not report it as done until the checklist below is filled in from a real
week.

First suitable kickoff: 2026 week 13, Thursday 2026-12-03 20:15 ET
(2026-12-04 01:15 UTC). If it is missed, use any later week: change
`regular_season_weeks` and the competition ids in both configs.

## Setup (already done, gitignored)

- `data/worstball/lockcheck/lockcheck-early.json` and `lockcheck-late.json`:
  label SHADOW, `lock_policy: "snapshot"`, Surfeit's league id from
  `leaguepage/config.py`, `regular_season_weeks: [13]` only (otherwise weeks
  1-12 would be declared MISSING and raise alerts), distinct competition ids.
  Passed by path, so `--all-active` never sees them. `official.validate` is
  not applied because they are not OFFICIAL.
- `scripts/lockcheck_reconcile_worstball.py --week 13`: read-only three-way
  comparison of the two snapshot locks with the shadow league's
  RECONSTRUCTED lock, plus the transaction log against League Page's copy.
- Dry run on 2026-12-02: both configs report "would capture week 13 (deadline
  2026-12-04T01:15:00+00:00)".

## Commands (PowerShell, repo root)

```
$e='data\worstball\lockcheck\lockcheck-early.json'; $l='data\worstball\lockcheck\lockcheck-late.json'
```

| When (ET) | Command |
|---|---|
| Thu morning | `Copy-Item data\worstball\worstball.sqlite3 data\worstball\worstball.sqlite3.pre-lockcheck-20261203.bak` |
| Thu morning | `.venv\Scripts\python.exe scripts\sync_worstball.py --season 2026` (fresh schedule) |
| Thu morning | `.venv\Scripts\python.exe scripts\worstball_auto.py --config $e --job lock --now 2026-12-03T23:45:00Z` (expect "would capture week 13") |
| 16:20, 18:45, 19:30, 20:00 | `.venv\Scripts\python.exe scripts\worstball_auto.py --config $e --config $l --job lock` (pre-lock captures; each must finish by 20:13) |
| 20:45 | the same with `--config $e` only (early post-lock capture, then certify) |
| Tue 12-08, 12:00 | the same with `--config $l` only (late capture after weekend moves and waivers) |
| After that | `.venv\Scripts\python.exe scripts\sync.py`, then `.venv\Scripts\python.exe scripts\worstball_auto.py --config shadow_surfeit_2026 --job score` |
| After that | `.venv\Scripts\python.exe scripts\lockcheck_reconcile_worstball.py --week 13` |

These commands read Sleeper (rosters, transactions, state) for The Surfeit
only. Captures store roster ids, player ids and transaction fields; owner,
co-owner and creator ids are dropped before storage.

## Record

Each capture's server time, clock skew, lock time and sha256; the lock and its
schedule revision; transactions within 6 h either side of the lock and the
count after it; the roster diff from week 12; the P1-P6 details; the three-way
lock comparison; the transaction log against `league.sqlite3`; any
`data/worstball/state/ALERT.txt` line.

## Acceptance checklist

- [ ] At least 3 pre-lock captures, all before the lock, skew <= 60 s, the last within 20 minutes of it.
- [ ] No capture in the final 2 minutes before the lock.
- [ ] Early post-lock capture CERTIFIED (P1-P6).
- [ ] Late post-lock capture CERTIFIED, with at least one post-lock move rewound.
- [ ] All three locks identical across all 10 rosters.
- [ ] 0 source mismatches.
- [ ] No owner, co-owner or creator ids in `lock_captures`.
- [ ] No OFFICIAL competition row and no lock-check alert.

A REFUSED proof is a result, not a failed procedure: record the failing check
and the roster diff, then repeat in the next week under new competition ids.
If a snapshot lock and the RECONSTRUCTED lock disagree, check
`pipeline.reconstruct_lock` first: it still selects transactions by `leg`
(the week a transaction was created), a latent bug Specialist D found; the
snapshot path selects by processing time.

## Critic's dry run (2026-12-02, read-only, `--now` only)

Simulated times behaved as planned: 21:10Z nothing staged; 21:20Z and 01:12Z
"would capture week 13" for both configs; 01:14Z inside the 2-minute
cutoff, no capture; 01:45Z with no pre-lock captures, MISSED (exit 4, as
designed). The reconcile script ran read-only (week 13 SKIPPED; on week 12
the three RECONSTRUCTED locks are identical). The database uses
journal_mode=delete, so the morning Copy-Item backup is safe. No scheduled
task exists, so nothing else can hold the run lock. Two cautions: the final
`--job score` step syncs nflverse and rescores every shadow week, which is
more than the lock check needs (expected and harmless, but its output will
include those weeks); and the week-18 kickoff in the schedule is a
placeholder until flexed games are re-synced (the lock job never syncs).
The procedure itself is unverified until Thursday.
