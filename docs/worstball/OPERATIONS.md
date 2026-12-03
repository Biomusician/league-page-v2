# Worst Ball — operations

Everything runs locally. Nothing posts, publishes, deploys or pushes. No LLM
API keys. The Commissioner's Desk is not needed.

## Weekly: nothing to type (tranche 2)

```
.venv/Scripts/python.exe scripts/worstball_auto.py --all-active --job score
.venv/Scripts/python.exe scripts/worstball_auto.py --all-active --job lock
.venv/Scripts/python.exe scripts/worstball_auto.py --all-active --job all --dry-run
.venv/Scripts/python.exe scripts/worstball_auto.py --all-active --job all --now 2026-12-03T23:00:00Z
```

There is no week argument. `worstball_auto.py` reads the nflverse schedule
and works out each week's lock (the first kickoff: Wednesday in 2026 weeks 1
and 12, Christmas Eve in week 16), which weeks have started, and which are
settled. The **score** job syncs nflverse (skip with `--no-network`),
rescores every started week (an unchanged week is a no-op, so a stat
correction anywhere in the season is caught), locks the official result of
every week whose 72-hour settlement window has passed, writes reports for
new runs, and lists corrections that arrived after an official lock (the
official result never moves without a Commissioner ruling). The **lock** job
matters only for an official league (`lock_policy: "snapshot"`): between 4 h
and 2 min before the deadline it captures rosters and transactions from
Sleeper (read-only, that league only); from 20 min after it, it takes a
post-lock capture and certifies the lock. No pre-lock capture means **LOCK
MISSED**: exit 4, a line in `data/worstball/state/ALERT.txt`, scoring
INCOMPLETE until the Commissioner resolves it. A late run never captures to
stand in for a missed one.

`--dry-run` prints the plan and writes nothing; `--now` pretends it is
another time (and implies a dry run). One competition failing never stops
another. Invalid official configs are skipped with their problems listed.
Logs append to `logs/worstball/<job>.log`; per-competition state to
`data/worstball/state/<competition>.json` (derived; the DB is the
authority). Exit codes: 0 ok, 1 a step failed, 2 bad arguments, 3 another
Worst Ball job is running, 4 a lock was missed.

`scripts/sync.py` (League Page's own Sleeper sync) is never called by
Worst Ball's automation. The shadow league still reads League Page's Sleeper
copy, so run `scripts/sync.py` yourself as before when you want fresh shadow
rosters.

The three report products land in `data/worstball/reports/<competition>/week-NN/`:
`league_chat.txt` (A, one message within 1,000 characters), `scorecards.txt`
(B, one message per team), `team_<slug>.txt/.md` (C, the full audit with
components and every revision). Copy them by hand; nothing is posted.
`scripts/dashboard_worstball.py --league X` writes a static page with all of
them and copy buttons to `data/worstball/dashboard/<competition>/index.html`.

The tranche-1 command still works for one week by hand:
`scripts/worstball_week.py --league shadow_surfeit_2026 --week 12`.

## Starting an official league

```
.venv/Scripts/python.exe scripts/init_worstball_competition.py --config config/worstball/official_sample.json --check
```

`--check` lists every missing essential; `--init` registers a valid config
(insert-only). The sample is deliberately not ready: it needs the real
Sleeper league id and the Commissioner's ruleset approval pinned to the
ruleset's fingerprint. Set Sleeper's own position limits to match
`roster.max_per_position`; certification reports any roster over a cap.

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
# grade candidate rulesets: framework statistics plus excitement, clarity, gradeability
.venv/Scripts/python.exe scripts/candidate_lab_worstball.py config/worstball/candidates/clear_v0.5_candidate.json --out .logs/lab.json
.venv/Scripts/python.exe scripts/candidate_lab_worstball.py --reference --full --out .logs/lab_ref.json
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

Retires the tranche-1 proposal (a `.cmd` in scratch `.logs/`, a week number
edited by hand, and a hard stop on any `scripts/sync.py` failure). Checked
(Specialist H): the Python path exists, the repo path has no spaces, the
machine is on Eastern time, `logs/` is gitignored. Use
`Register-ScheduledTask` (it can set wake, battery and single-instance
policies; `schtasks` cannot). To install, Jonathan runs in PowerShell (not
done):

```
$py='C:\Users\Jonathan\League-Page\.venv\Scripts\python.exe'; $repo='C:\Users\Jonathan\League-Page'
$s1=New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
$a1=New-ScheduledTaskAction -Execute $py -Argument 'scripts\worstball_auto.py --all-active --job lock' -WorkingDirectory $repo
$t1=New-ScheduledTaskTrigger -Once -At '2027-08-01 00:00' -RepetitionInterval (New-TimeSpan -Minutes 15)
Register-ScheduledTask -TaskPath '\LeaguePage\' -TaskName 'WorstBall-Lock' -Action $a1 -Trigger $t1 -Settings $s1
$s2=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 45) -RestartCount 3 -RestartInterval (New-TimeSpan -Hours 1)
$a2=New-ScheduledTaskAction -Execute $py -Argument 'scripts\worstball_auto.py --all-active --job score' -WorkingDirectory $repo
Register-ScheduledTask -TaskPath '\LeaguePage\' -TaskName 'WorstBall-Score' -Action $a2 -Trigger @((New-ScheduledTaskTrigger -Daily -At 07:00),(New-ScheduledTaskTrigger -Daily -At 21:00)) -Settings $s2
```

- The lock task runs every 15 minutes and is a no-op outside a lock window;
  "wake the computer" matters only for an official league.
- Missed runs: scoring self-heals (idempotent, rescans every week); a lock
  job that starts late cannot manufacture a pre-lock capture (exit 4).
- About 9 GitHub requests per score run, well under the anonymous limit.
- Check `logs/worstball/*.log` and `data/worstball/state/ALERT.txt`.

## What lives where

- `data/worstball/worstball.sqlite3` — competitions, locks, runs, scores,
  lineups, results, corrections. Insert-only history. Gitignored.
- `data/worstball/cache/nflverse/` — release files + `manifest.json`;
  `cache/derived/` — per-file derivations keyed by sha256.
- `data/worstball/reports/`, `backtests/`, `dashboard/`, `state/`,
  `evidence/` (per-week source slices a run can be recomputed from) —
  generated, gitignored.
- `config/worstball/` — git-tracked rulesets, candidates, league configs,
  references, feasibility matrix.

Deleting `data/worstball/` loses run history (corrections, original results)
but not source data; a resync plus rescoring reproduces current results
only if upstream data has not changed since.


## Tranche 3 commands

```
# Prospective forecasts: once per (week, method, ruleset), before the week's first kickoff
.venv/Scripts/python.exe scripts/forecast_worstball.py --season 2026 --week 14 --method wb-baseline-1 --ruleset candidates/balanced_v0.4_candidate --ruleset candidates/volume_v0.4_candidate --ruleset balanced_v0.2
.venv/Scripts/python.exe scripts/forecast_worstball.py --season 2026 --week 14 --method wb-forecast-0.1 --ruleset candidates/balanced_v0.4_candidate --ruleset candidates/volume_v0.4_candidate --ruleset balanced_v0.2
# After the week is FINAL: record outcomes once and print the protocol's measures
.venv/Scripts/python.exe scripts/forecast_worstball.py --season 2026 --week 13 --evaluate

.venv/Scripts/python.exe scripts/draft_board_worstball.py --season 2026 --through-week 12 --ruleset candidates/balanced_v0.4_candidate
.venv/Scripts/python.exe scripts/features_worstball.py --league shadow_surfeit_2026 --through-week 12
.venv/Scripts/python.exe scripts/compare_objectives_worstball.py --filled shadow_surfeit_2026 --points shadow_surfeit_2026_points_first
.venv/Scripts/python.exe scripts/dashboard_worstball.py --league shadow_surfeit_2026
```

Forecast rules (FORECAST_PROTOCOL.md): the script refuses a batch at or
after the week's first kickoff; the database refuses a second batch for the
same week, method and ruleset, and refuses any edit or delete. Each batch
stores the ruleset body, code version (git HEAD plus a dirty flag), an input
fingerprint, the source revisions and their update times, and the batch's
sha256. Make batches from a clean tree.

**Week 13 lock validation** (Thursday 2026-12-03, lock 20:15 ET): follow
LOCK_VALIDATION.md step by step. It uses two gitignored SHADOW configs in
`data/worstball/lockcheck/`, passed by path, so nothing official or
`--all-active` is touched; `scripts/lockcheck_reconcile_worstball.py --week
13` compares both certifications with the reconstructed lock.

**Accelerated settlement**: in a config with
`settlement.accelerated.enabled`, the lock job settles a consequential week
(last regular-season week, first two playoff rounds) at the earlier of the
72-hour mark and one hour before the next lock, only if the week is
DATA_COMPLETE, the lock is certified and data was refreshed in the previous
90 minutes; otherwise it waits. The official row says SETTLED_ACCELERATED.
