"""Grade Worst Ball scoring candidates: frozen-framework checks plus excitement,
clarity and gradeability. Local, no network. Writes its report (--out) and a
population cache in data/worstball/cache/ (rebuilt automatically when the base
ruleset, the seasons or the nflverse manifest change; --refresh forces it).

Usage:
    .venv/Scripts/python.exe scripts/candidate_lab_worstball.py config/worstball/candidates/v05/simple.json
    .venv/Scripts/python.exe scripts/candidate_lab_worstball.py A.json B.json --full --out .logs/lab.json
    .venv/Scripts/python.exe scripts/candidate_lab_worstball.py --reference     # half-PPR and Balanced v0.4 rows

Quick mode (default): framework statistics as point estimates on 2022-24,
2025 and 2026 weeks 1-12 (judged against the framework thresholds at the
point only), C2/C3 from 8 simulated leagues, excitement from 24 simulated
2025 leagues. --full adds the framework's own bootstrap verdicts
(evaluation.weekly_checks with 200 resamples on 2022-24 and 1000 on 2026
weeks 7-12; sim_checks with 24 leagues on 2025). Neither mode is an
official verdict: the framework judges candidates on weeks after its record.

Candidates must use rule ids from config/worstball/lab/extraction_base.json
(Balanced v0.4's plus the tranche-5 stats; any subset, any coefficients): the
population is extracted once with that file and scored linearly.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats import normalize as nz
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import candidate_lab as lab
from leaguepage.nfl_stats import sources as src
from leaguepage.worstball import evaluation as ev
from leaguepage.worstball import reports as wr
from leaguepage.worstball import rules
from leaguepage.worstball import volume_criteria as vcr

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "data" / "worstball" / "cache"
BASE = "candidates/balanced_v0.4_candidate"
# every stat's quantity is extracted with this file (Balanced v0.4's rules plus
# one rule per tranche-5 stat); candidates may use any of its rule ids
EXTRACT = str(ROOT / "config" / "worstball" / "lab" / "extraction_base.json")
SEASONS = [2022, 2023, 2024, 2025, 2026]
PERIODS = {
    "2022-24": lambda s, w: s in (2022, 2023, 2024),
    "2025": lambda s, w: s == 2025,
    "2026w1-12": lambda s, w: s == 2026 and w <= 12,
}


def cache_key() -> dict:
    manifest = src.CACHE_DIR / "manifest.json"
    return {"base": rules.load_ruleset(EXTRACT).fingerprint, "seasons": SEASONS,
            "manifest": hashlib.sha256(manifest.read_bytes()).hexdigest() if manifest.exists() else None}


def population(refresh: bool = False):
    key = cache_key()
    cache = CACHE_DIR / f"lab_population_{key['base'][:12]}.pkl"
    if cache.exists() and not refresh:
        with open(cache, "rb") as fh:
            stored = pickle.load(fh)
        if isinstance(stored, dict) and stored.get("key") == key:
            return stored["recs"]
    recs = cb.load_population(SEASONS, rules.load_ruleset(EXTRACT))
    cache.parent.mkdir(parents=True, exist_ok=True)
    with open(cache, "wb") as fh:
        pickle.dump({"key": key, "recs": recs}, fh)
    return recs


def check_ids(rs: rules.Ruleset) -> None:
    """The cached quantities are keyed by rule id, so a candidate rule must
    count the same stat for the same entity as the extraction base's rule of that id."""
    base = {r.id: (r.stat, r.entity) for r in rules.load_ruleset(EXTRACT).rules}
    extra = {r.id for r in rs.rules} - set(base)
    if extra:
        raise SystemExit(f"{rs.key}: rule ids outside the extraction base cannot be scored here: {sorted(extra)}")
    moved = [r.id for r in rs.rules if base[r.id] != (r.stat, r.entity)]
    if moved:
        raise SystemExit(f"{rs.key}: rule ids reused for another stat or entity: {moved}")


def point_checks(recs, coefs, cuts) -> dict:
    out = {}
    for label, keep in PERIODS.items():
        sub = [r for r in recs if keep(r.season, r.week)]
        st = ev.weekly_stats(sub, coefs, cuts)
        row = {"C4": round(st["C4"], 3), "C4_ok": st["C4"] >= 0.80}
        for key in ("C1", "C5", "C6", "C7"):
            vals = st[key]
            row[key] = {p: round(v, 3) for p, v in vals.items()}
            row[key + "_fail"] = sorted(p for p, v in vals.items()
                                        if not (ev._thresholds(key, p)[0] <= v <= ev._thresholds(key, p)[1]))
        row["T1"] = {p: round(v, 3) for p, v in st["T1"].items()}
        row["T2_ok"] = all(st["T2a"][p] > 0 and st["T2b"][p] < 0 for p in st["T2a"])
        out[label] = row
    return out


def full_checks(recs, coefs, cuts) -> dict:
    out = {}
    for label, weeks, n in (("2022-24", {(r.season, r.week) for r in recs if r.season in (2022, 2023, 2024)}, 200),
                            ("2026w7-12", {(2026, w) for w in range(7, 13)}, 1000)):
        res = ev.weekly_checks(recs, coefs, weeks, cuts, n=n)
        out[label] = {k: res[k]["verdict"] for k in ("C1", "C4", "C5", "C6", "C7")}
        out[label]["detail"] = {k: ({p: (round(v["value"], 3), [round(i, 3) for i in v["interval"]], v["verdict"])
                                     for p, v in res[k]["positions"].items()} if "positions" in res[k]
                                    else (round(res[k]["value"], 3), [round(i, 3) for i in res[k]["interval"]]))
                                for k in ("C1", "C4", "C5", "C6", "C7")}
    s = ev.sim_checks(recs, coefs, 2025)
    out["sims2025"] = {k: (round(s[k]["value"], 3), [round(i, 3) for i in s[k]["interval"]], s[k]["verdict"])
                       for k in ("C2", "qb", "kdst")}
    return out


def grade(path: str, recs, cuts, schedule, full: bool) -> dict:
    rs = rules.load_ruleset(path) if path.endswith(".json") else rules.load_ruleset(path)
    check_ids(rs)
    coefs = cb.coefs(rs)
    t = time.time()
    s = ev.sim_checks(recs, coefs, 2025, leagues=8, n=200)
    row = {
        "file": path, "key": rs.key, "fingerprint": rs.fingerprint,
        "clarity": lab.clarity(rs, [r for r in recs if r.season == 2025]),
        "gradeability": lab.gradeability(rs),
        "framework_points": point_checks(recs, coefs, cuts),
        "sims2025_quick": {k: (round(s[k]["value"], 3), [round(i, 3) for i in s[k]["interval"]], s[k]["verdict"])
                           for k in ("C2", "qb", "kdst")},
        "excitement2025": lab.excitement(recs, 2025, lab.scorer(coefs), schedule),
        "event_share2025": lab.event_share([r for r in recs if r.season == 2025], rs),
    }
    if full:
        row["framework_full"] = full_checks(recs, coefs, cuts)
    row["seconds"] = round(time.time() - t)
    return row


def reference(recs, schedule) -> dict:
    hp = lambda r: r.half_ppr   # noqa: E731
    return {"half_ppr": lab.excitement(recs, 2025, hp, schedule)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("candidates", nargs="*")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--reference", action="store_true")
    ap.add_argument("--refresh", action="store_true", help="rebuild the cached population")
    ap.add_argument("--out", help="write the JSON report here")
    a = ap.parse_args()
    recs = population(a.refresh)
    cuts = vcr.prepare([r for r in recs if r.season in (2022, 2023, 2024)])["cuts"]
    schedule = nz.load_schedule()
    report = {}
    if a.reference:
        report["reference"] = reference(recs, schedule)
        report["balanced_v0.4"] = grade(BASE, recs, cuts, schedule, a.full)
    for p in a.candidates:
        report[p] = grade(p, recs, cuts, schedule, a.full)
    text = json.dumps(report, indent=1, default=str)
    if a.out:
        wr.safe_output_path(Path(a.out)).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
