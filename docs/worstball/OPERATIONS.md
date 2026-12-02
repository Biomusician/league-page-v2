# Worst Ball — operations

Everything runs locally. Nothing posts, publishes, deploys or pushes. No LLM
API keys. The Commissioner's Desk is not needed.

## Weekly (the one command)

```
.venv/Scripts/python.exe scripts/sync.py
.venv/Scripts/python.exe scripts/worstball_week.py --league shadow_surfeit_2026 --week 12
```

`scripts/sync.py` refreshes League Page's Sleeper data (rosters, matchups,
transactions). `worstball_week.py` then runs SYNC (changed nflverse files) →
VALIDATE (week status and its reasons) → SCORE (new run only if anything
changed) → REPORT (files under `data/worstball/reports/<competition>/week-NN/`).
It writes `data/worstball/last_run.json`. Exit codes: 0 done, 1 a step failed
(the message names the step), 2 bad arguments, 3 another Worst Ball job holds
the lock. Use `--no-sync` to work from the cache.

Copy `league_chat.txt` into the group chat by hand, one `[i/n]` message at a
time. Provisional weeks are marked with `*` and a reason line.

## Individual commands

```
.venv/Scripts/python.exe scripts/sync_worstball.py --season 2026
.venv/Scripts/python.exe scripts/sync_worstball.py --from-season 2022 --to-season 2026
.venv/Scripts/python.exe scripts/score_worstball.py --league shadow_surfeit_2026 --week 12
.venv/Scripts/python.exe scripts/score_worstball.py --league shadow_surfeit_2026 --weeks 1-12
.venv/Scripts/python.exe scripts/report_worstball.py --league shadow_surfeit_2026 --week 12 --print
.venv/Scripts/python.exe scripts/backtest_worstball.py --from-season 2022 --to-season 2026
.venv/Scripts/python.exe scripts/calibrate_worstball.py
.venv/Scripts/python.exe scripts/scoring_lab_worstball.py --season 2026 --week 11 --player "Lawrence" --set pass_int=6
```

`calibrate_worstball.py` takes several minutes; run it in the background.

## Failure handling

- **Interrupted downloads**: files arrive as `.part`, are checked against the
  published size and sha256, then `os.replace`d. A failure leaves the old
  file and exits 1.
- **Changed cache file**: a file whose sha256 no longer matches the manifest
  stops scoring ("re-run the sync").
- **Interrupted scoring**: each run is one `BEGIN IMMEDIATE` transaction; a
  crash leaves the previous run current.
- **Overlapping jobs**: `data/worstball/worstball.lock` (OS file lock,
  released by the OS if the process dies). The second job exits 3 (weekly) /
  1 (others) without touching anything.
- **Provider rename**: a missing required column raises; no stat ever
  silently becomes zero.
- **Unresolved identity**: the player is UNKNOWN, the week stays INCOMPLETE.
  Settle it in `config/worstball/identity_overrides.json`
  (`{"overrides": [{"sleeper_id": "...", "gsis_id": "00-...", "reason": "..."}]}`,
  reason required).

## Proposed Task Scheduler workflow (NOT installed)

Run Tuesday 10:00 and Thursday 10:00 local (after Monday night's charting
usually lands), catching up if the PC was off; one instance at a time;
2-hour limit; retry hourly up to 3 times. A wrapper keeps the two steps and
the log together:

`C:\Users\Jonathan\League-Page\.logs\worstball_weekly.cmd` (proposed):

```
@echo off
cd /d "C:\Users\Jonathan\League-Page"
".venv\Scripts\python.exe" scripts\sync.py >> logs\worstball_weekly.log 2>&1
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" scripts\worstball_week.py --league shadow_surfeit_2026 --week %1 >> logs\worstball_weekly.log 2>&1
exit /b %errorlevel%
```

The week number changes weekly; an official league would add a
`--current-week` mode that derives it from the schedule (roadmap). To
install, Jonathan would run (not done):

```
schtasks /Create /TN "LeaguePage\WorstBallWeekly" /SC WEEKLY /D TUE,THU /ST 10:00 /TR "\"C:\Users\Jonathan\League-Page\.logs\worstball_weekly.cmd\" 13" /RL LIMITED /F
```

Then in Task Scheduler: Settings → "Run task as soon as possible after a
scheduled start is missed", "If the task fails, restart every 1 hour, up to
3 times", "Stop the task if it runs longer than 2 hours", "Do not start a
new instance". Check `data/worstball/last_run.json` and
`logs/worstball_weekly.log` after each run.

## What lives where

- `data/worstball/worstball.sqlite3` — competitions, locks, runs, scores,
  lineups, results, corrections. Insert-only history. Gitignored.
- `data/worstball/cache/nflverse/` — release files + `manifest.json`;
  `cache/derived/` — per-file derivations keyed by sha256.
- `data/worstball/reports/` and `backtests/` — generated, gitignored.
- `config/worstball/` — git-tracked rulesets, candidates, league configs,
  references, feasibility matrix.

Deleting `data/worstball/` loses run history (corrections, original results)
but not source data; a resync plus rescoring reproduces current results
only if upstream data has not changed since.
