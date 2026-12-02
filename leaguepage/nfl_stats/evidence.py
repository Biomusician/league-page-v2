"""Per-week evidence bundles: the minimum source data needed to recompute a week later.

A fingerprint proves which file a score came from; it cannot bring that file
back after nflverse replaces it. Keeping every superseded full file would
cost hundreds of megabytes a season (a current-season revision set is about
31 MB), so instead each scored week keeps a BUNDLE: the rows of every source
file that the week's scoring reads -- that week's player, team, play-by-play,
charting, snap, roster and schedule rows, plus the players.csv rows for the
PFR ids in those snaps -- written as gzip CSV under the same names and layout
as the cache, with a manifest giving each slice's sha256 and the full
source file's sha256 and release timestamp.

Because the layout matches the cache, `normalize.load_season(cache_dir=bundle)`
and `eligibility.load_participation(cache_dir=bundle)` read it with the same
code that scored the week: recomputation is independent of the live cache,
not a replay of stored numbers. Bundles are content-addressed (directory name
= sha256 of the slice hashes), so an unchanged week is never stored twice.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import shutil
from pathlib import Path

from leaguepage.nfl_stats import derive, fetch
from leaguepage.nfl_stats import sources as src

EVIDENCE_DIR = src.WB_DATA_DIR / "evidence"

# per-season files sliced by week; (column holding the week, extra filter)
WEEK_SLICED = {
    "stats_player": "week", "stats_team": "week", "pbp": "week", "ftn_charting": "week",
    "snap_counts": "week", "weekly_rosters": "week",
}


def _write_slice(rows: list[dict], fields: list[str], dest: Path) -> str:
    """Write rows under the cache's own file name (gzip when the name says so;
    mtime=0 keeps identical rows byte-identical, so content addressing works)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    with open(tmp, "wb") as raw:
        stream = gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) if dest.suffix == ".gz" else raw
        with io.TextIOWrapper(stream, encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fields)
            w.writeheader()
            w.writerows(rows)
    tmp.replace(dest)
    return fetch.sha256_file(dest)


def _rows(path: Path):
    with derive.open_csv(path) as fh:
        reader = csv.DictReader(fh)
        return reader.fieldnames or [], list(reader)


def build_bundle(season: int, week: int, *, charted: bool = True, cache_dir: Path = src.CACHE_DIR,
                 evidence_dir: Path = EVIDENCE_DIR) -> dict:
    """Write (or find) the bundle for one week. Returns {"bundle_id", "path", "files"}."""
    manifest = fetch.load_manifest(cache_dir / "manifest.json")
    staging = evidence_dir / ".staging" / f"{season}-{week:02d}"
    if staging.exists():
        shutil.rmtree(staging)
    files = {}
    pfr_ids: set = set()
    keys = [k for k in WEEK_SLICED if charted or k != "ftn_charting"] + ["schedules", "players"]
    for key in keys:
        source = src.SOURCES[key]
        s = season if source.per_season else None
        full = fetch.revision(source, s, cache_dir, manifest)
        fields, rows = _rows(src.local_path(source, s, cache_dir))
        if key in WEEK_SLICED:
            rows = [r for r in rows if r.get("week") and int(float(r["week"])) == week]
        elif key == "schedules":
            rows = [r for r in rows if r["season"] == str(season) and int(r["week"]) == week]
        else:   # players: only the ids the week's snap rows need
            rows = [r for r in rows if (r.get("pfr_id") or "") in pfr_ids]
        if key == "snap_counts":
            pfr_ids = {r["pfr_player_id"] for r in rows}
        name = src.asset_name(source, s)
        dest = staging / source.tag / name
        files[key] = {"file": f"{source.tag}/{name}", "rows": len(rows), "sha256": _write_slice(rows, fields, dest),
                      "source_file": full["file"], "source_sha256": full["sha256"],
                      "source_updated_at": full["updated_at"], "license": source.license}
    bundle_id = hashlib.sha256(json.dumps({k: v["sha256"] for k, v in sorted(files.items())},
                                          sort_keys=True).encode()).hexdigest()[:24]
    final = evidence_dir / str(season) / f"week-{week:02d}" / bundle_id
    if final.exists():
        shutil.rmtree(staging)
    else:
        # the bundle's own manifest, in the format fetch.revision checks
        bm = {}
        for key, info in files.items():
            tag, name = info["file"].split("/")
            bm[info["file"]] = {"tag": tag, "asset": name, "season": season, "size": (staging / info["file"]).stat().st_size,
                                "updated_at": info["source_updated_at"], "sha256": info["sha256"],
                                "fetched_at": "evidence-bundle", "license": info["license"],
                                "source_sha256": info["source_sha256"], "source_file": info["source_file"]}
        (staging / "manifest.json").write_text(json.dumps(bm, indent=1, sort_keys=True), encoding="utf-8")
        final.parent.mkdir(parents=True, exist_ok=True)
        staging.replace(final)
    return {"bundle_id": bundle_id, "path": str(final), "files": files}


def bundle_cache_dir(season: int, week: int, bundle_id: str, evidence_dir: Path = EVIDENCE_DIR) -> Path:
    path = evidence_dir / str(season) / f"week-{week:02d}" / bundle_id
    if not path.exists():
        raise FileNotFoundError(f"evidence bundle {bundle_id} for {season} week {week} is missing")
    return path


def storage_bytes(evidence_dir: Path = EVIDENCE_DIR) -> int:
    return sum(p.stat().st_size for p in evidence_dir.rglob("*") if p.is_file()) if evidence_dir.exists() else 0
