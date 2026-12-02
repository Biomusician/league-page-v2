"""Download nflverse release files into the local cache, safely and only when changed.

One GitHub API call per release tag lists its assets with size, updated_at
and (where GitHub provides it) a sha256 digest. A file is downloaded only
when it is missing locally or the remote asset changed. Downloads go to a
`.part` file, are checked against the published size and digest, then moved
into place with os.replace, so an interrupted run never leaves a truncated
file where a good one was.

The manifest (cache/nflverse/manifest.json) records, per file, the asset's
updated_at, its sha256 and when it was fetched. That sha256 is the "source
revision" every normalized stat line carries.

Network access happens only here, and only when a caller passes real
transport functions; tests pass fakes.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from leaguepage.nfl_stats import sources as src

API = "https://api.github.com/repos/{repo}/releases/tags/{tag}"


class FetchError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest(path: Path = src.MANIFEST) -> dict:
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def save_manifest(manifest: dict, path: Path = src.MANIFEST) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1, sort_keys=True)
    _replace(tmp, path)


def _replace(tmp: Path, final: Path) -> None:
    # Windows refuses os.replace while another process has the target open
    # (an antivirus scan, a reader); a short retry clears it.
    for attempt in range(5):
        try:
            os.replace(tmp, final)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.2 * (attempt + 1))


def httpx_transport() -> tuple[Callable[[str], dict], Callable[[str, Path], None]]:
    """Real network functions. Imported lazily so tests never touch httpx."""
    import httpx

    headers = {"Accept": "application/vnd.github+json", "User-Agent": "league-page-worstball"}

    def get_json(url: str) -> dict:
        r = httpx.get(url, headers=headers, timeout=30, follow_redirects=True)
        if r.status_code != 200:
            raise FetchError(f"GET {url} -> HTTP {r.status_code}")
        return r.json()

    def download(url: str, dest: Path) -> None:
        with httpx.stream("GET", url, headers={"User-Agent": headers["User-Agent"]},
                          timeout=120, follow_redirects=True) as r:
            if r.status_code != 200:
                raise FetchError(f"GET {url} -> HTTP {r.status_code}")
            with open(dest, "wb") as fh:
                for chunk in r.iter_bytes(1 << 20):
                    fh.write(chunk)

    return get_json, download


def sync_sources(wanted: list[tuple[src.Source, int | None]], *, get_json, download,
                 cache_dir: Path = src.CACHE_DIR, manifest_path: Path | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> dict:
    """Bring every wanted file up to date. Returns {changed, unchanged, missing_remote}."""
    manifest_path = manifest_path or cache_dir / "manifest.json"
    manifest = load_manifest(manifest_path)
    tags: dict[str, dict] = {}
    report = {"changed": [], "unchanged": [], "missing_remote": []}
    for source, season in wanted:
        if source.tag not in tags:
            release = get_json(API.format(repo=src.REPO, tag=source.tag))
            tags[source.tag] = {a["name"]: a for a in release.get("assets", [])}
        name = src.asset_name(source, season)
        asset = tags[source.tag].get(name)
        key = f"{source.tag}/{name}"
        dest = cache_dir / source.tag / name
        if asset is None:
            report["missing_remote"].append(key)
            continue
        digest = (asset.get("digest") or "").removeprefix("sha256:")
        entry = manifest.get(key, {})
        if dest.exists() and entry.get("updated_at") == asset["updated_at"] and entry.get("size") == asset["size"]:
            report["unchanged"].append(key)
            continue
        if dest.exists() and digest and sha256_file(dest) == digest:
            # Same bytes as published (first run after a manual download).
            fresh = False
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            part = dest.with_name(dest.name + ".part")
            download(asset["browser_download_url"], part)
            size = part.stat().st_size
            if size != asset["size"]:
                part.unlink(missing_ok=True)
                raise FetchError(f"{key}: got {size} bytes, release says {asset['size']}")
            if digest and sha256_file(part) != digest:
                part.unlink(missing_ok=True)
                raise FetchError(f"{key}: sha256 does not match the release digest")
            _replace(part, dest)
            fresh = True
        manifest[key] = {
            "tag": source.tag, "asset": name, "season": season, "size": asset["size"],
            "updated_at": asset["updated_at"], "sha256": sha256_file(dest),
            "fetched_at": now().isoformat(timespec="seconds") if fresh else entry.get("fetched_at")
            or now().isoformat(timespec="seconds"),
            "license": source.license,
        }
        report["changed"].append(key)
        save_manifest(manifest, manifest_path)
    save_manifest(manifest, manifest_path)
    return report


def revision(source: src.Source, season: int | None, cache_dir: Path = src.CACHE_DIR,
             manifest: dict | None = None) -> dict:
    """The provenance of one cached file: sha256 plus the release timestamp."""
    path = src.local_path(source, season, cache_dir)
    if not path.exists():
        raise FetchError(f"{path} is not in the cache; run scripts/sync_worstball.py")
    manifest = manifest if manifest is not None else load_manifest(cache_dir / "manifest.json")
    entry = manifest.get(f"{source.tag}/{path.name}")
    if entry is None:
        # A file with no manifest record has no provenance to check it against.
        raise FetchError(f"{path.name} is not in the manifest; run scripts/sync_worstball.py")
    sha = sha256_file(path)
    if entry.get("sha256") != sha:
        raise FetchError(f"{path.name} changed on disk since it was fetched; re-run the sync")
    return {
        "file": f"{source.tag}/{path.name}", "sha256": sha,
        "updated_at": entry.get("updated_at", "unknown"),
        "fetched_at": entry.get("fetched_at", "unknown"),
        "license": source.license,
    }


def sync_seasons(seasons: list[int], charted: bool = True) -> dict:
    """The real network sync used by the scripts."""
    get_json, download = httpx_transport()
    return sync_sources(src.needed(seasons, charted=charted), get_json=get_json, download=download)
