"""One table answering "what is this paper standing on, and how old is it".

The freshness machinery already existed and was scattered across three
thresholds in three modules -- `research_sources.MAX_AGE_HOURS` at 96h,
`mission_control.SYNC_STALE_HOURS` at 20h, `command_brief.REFERENCE_STALE_DAYS`
at 21 days -- with no surface that showed them together. The result is the
state this repo was found in: a five-day-old Sleeper sync, a players dict
almost seven times past its window, and two reference boards flagged STALE
for a month, none of it visible in one place.

So this is a reader, not a new model. It calls the same `state_of` the
briefs call and returns the same CURRENT / STALE / UNAVAILABLE verdicts,
with one row per source and one next action per row. Two callers:

* the Desk home, so he can see it before he writes; and
* `publish_assembled_issue`, which freezes these rows into the issue so a
  later reader can answer "what was known when this was written" without
  re-deriving anything from a database that has moved on.

Nothing speculative is listed. A source appears here when the product
actually reads it.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path

from leaguepage import research_sources as rs
from leaguepage import ingest
from leaguepage.config import League
from leaguepage.storage import Storage

CURRENT, STALE, UNAVAILABLE = rs.CURRENT, rs.STALE, rs.UNAVAILABLE
ERROR = "ERROR"

# Sleeper is the spine: every other number in the product is derived from
# it, so its window is the tightest.
# "Is the league dataset due a sync?" -- the daily cadence, with slack.
# `review.PUBLISH_DATA_STALE_HOURS` (12) asks the stricter question at
# publish time. Two windows on purpose.
SYNC_STALE_HOURS = 20
# The refresher's own window, read from the refresher. A separate 24 here
# left a four-hour band where the ingest considered the dictionary due
# and this table still called it CURRENT.
PLAYERS_STALE_HOURS = ingest.PLAYERS_REFRESH_INTERVAL.total_seconds() / 3600
# A reference board is a preseason artifact by nature and ages in days.
REFERENCE_STALE_DAYS = 21


def _age_hours(stamp: str | None) -> float | None:
    when = rs._parse_ts(stamp)
    if when is None:
        return None
    return (rs._now() - when).total_seconds() / 3600


def _ago(hours: float | None) -> str:
    if hours is None:
        return "unknown"
    if hours < 1:
        return f"{int(hours * 60)}m ago"
    if hours < 48:
        return f"{hours:.0f}h ago"
    return f"{hours / 24:.1f}d ago"


def _row(key, name, state, as_of, applies_to, coverage, action, *,
         age_hours=None, detail="", digest=None) -> dict:
    return {"key": key, "name": name, "state": state, "as_of": as_of,
            "age_hours": round(age_hours, 1) if age_hours is not None else None,
            "ago": _ago(age_hours), "applies_to": applies_to,
            "coverage": coverage, "action": action, "detail": detail,
            "sha256": digest}


def file_digest(path: Path) -> str | None:
    """A content hash, so a frozen issue can say which file it read without
    carrying the file."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
    except (OSError, TypeError):
        return None


def sleeper_rows(storage: Storage, league: League, season: str,
                 week: int | None) -> list[dict]:
    sync = storage.get_meta("last_sync_at")
    players = storage.get_meta("players_updated_at")
    sync_age = _age_hours(sync)
    players_age = _age_hours(players)
    rows = [
        _row("sleeper", "Sleeper league data",
             CURRENT if (sync_age is not None and sync_age <= SYNC_STALE_HOURS)
             else (STALE if sync else UNAVAILABLE),
             sync, f"week {week}" if week else season,
             "rosters, matchups, transactions, standings",
             "Sync now" if (sync_age is None or sync_age > SYNC_STALE_HOURS) else "",
             age_hours=sync_age,
             detail=(f"Older than the {SYNC_STALE_HOURS}h window."
                     if sync_age and sync_age > SYNC_STALE_HOURS else "")),
        _row("players", "Sleeper players dictionary",
             CURRENT if (players_age is not None and players_age <= PLAYERS_STALE_HOURS)
             else (STALE if players else UNAVAILABLE),
             players, season, "names, positions, injury designations",
             "Sync now" if (players_age is None or players_age > PLAYERS_STALE_HOURS) else "",
             age_hours=players_age,
             detail=("Injury designations are read from this."
                     if players_age and players_age > PLAYERS_STALE_HOURS else "")),
    ]
    return rows


def reference_row(league: League) -> dict:
    from leaguepage.adp import load_adp_for_league

    try:
        src = load_adp_for_league(league)
    except Exception as exc:                      # a broken board is not a crash
        return _row("reference", "Reference ranks", ERROR, None, league.slug,
                    "draft value, positional room ranks",
                    "Check the reference board", detail=str(exc)[:120])
    if src is None:
        return _row("reference", "Reference ranks", UNAVAILABLE, None, league.slug,
                    "draft value, positional room ranks", "Import a board")
    when = getattr(src, "retrieved_at", None) or getattr(src, "imported_at", None)
    age = _age_hours(when)
    days = age / 24 if age is not None else None
    name = getattr(src, "source_name", None) or league.adp_source or "Reference ranks"
    stale = days is not None and days > REFERENCE_STALE_DAYS
    # The board is a file in refdata/, which is git-tracked, so a hash of it
    # is a hash a later reader can actually resolve back to the bytes. That
    # is the whole point of recording one.
    from leaguepage.adp import ADP_DIR

    digest = file_digest(ADP_DIR / f"{getattr(src, 'source_key', '')}.json")
    return _row("reference", name,
                STALE if (stale or days is None) else CURRENT, when, league.slug,
                f"{len(getattr(src, 'players', []) or [])} players",
                "Import a fresher board" if stale else "",
                age_hours=age, digest=digest,
                detail=(f"Past the {REFERENCE_STALE_DAYS}-day window; in-season "
                        "judgements are being made against a preseason board."
                        if stale else ""))


def research_rows(league: League, season: str, week: int | None, *,
                  storage: Storage | None = None) -> list[dict]:
    """The two optional imports. Absent is a normal state, not a failure:
    the week drafts without them and the briefs say UNAVAILABLE."""
    from leaguepage import dfs_lab, fantasy_bot

    if not week:
        return []
    # Called by name rather than through a module picked at runtime. The
    # hosted-safety audit walks these call sites statically to prove what a
    # route can write, and `mod.load(...)` is a target it cannot resolve --
    # which is the correct complaint: a dynamic dispatch hides the answer.
    out = []
    loaders = (
        (fantasy_bot.SOURCE_KEY, fantasy_bot.SOURCE_NAME, league.slug,
         lambda: fantasy_bot.load(league, season, week, storage=storage)),
        (dfs_lab.SOURCE_KEY, dfs_lab.SOURCE_NAME, "both leagues",
         lambda: dfs_lab.load(season, week)),
    )
    for key, name, applies, loader in loaders:
        try:
            state = loader()
        except Exception as exc:
            out.append(_row(key, name, ERROR, None, applies, "",
                            "Check the import", detail=str(exc)[:120]))
            continue
        snap = getattr(state, "snapshot", None)
        path = getattr(snap, "path", None)
        out.append(_row(
            state.source_key, state.source_name, state.state,
            getattr(state, "retrieved_at", None), applies,
            f"week {week}",
            # Never imported and gone stale are different jobs, and an
            # optional source that has simply never been used should not
            # read like something broke.
            ("" if state.state == CURRENT
             else "Import this week" if state.state == UNAVAILABLE
             else "Re-import"),
            age_hours=getattr(state, "age_hours", None),
            detail=getattr(state, "reason", "") or "",
            digest=file_digest(path) if path else None))
    return out


def report(storage: Storage, league: League, season: str,
           week: int | None) -> dict:
    """Every source this product reads, in one table."""
    rows = sleeper_rows(storage, league, season, week)
    rows.append(reference_row(league))
    rows += research_rows(league, season, week, storage=storage)
    worst = CURRENT
    for r in rows:
        if r["state"] == ERROR:
            worst = ERROR
            break
        if r["state"] == STALE and worst == CURRENT:
            worst = STALE
        elif r["state"] == UNAVAILABLE and worst in (CURRENT,):
            worst = UNAVAILABLE
    # An optional source that was never imported must not make the paper
    # look broken: it is a normal state and the brief already says so.
    blocking = [r for r in rows if r["state"] in (STALE, ERROR)
                or (r["state"] == UNAVAILABLE and r["key"] in ("sleeper", "players"))]
    return {"rows": rows, "worst": worst, "needs_action": blocking,
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat()}


def frozen_inputs(storage: Storage, league: League, season: str,
                  week: int | None) -> dict:
    """What publication records about the world it was written in.

    Timestamps, verdicts and content hashes -- never the datasets. The
    question a later reader asks is "what information was available when
    this was written", and that is answered by naming the inputs and their
    state, not by copying megabytes into every issue.
    """
    rep = report(storage, league, season, week)
    snap = None
    try:
        latest = storage.latest_sync_snapshot(league.slug, season)
        if latest:
            snap = {"taken_at": latest.get("taken_at"),
                    "payload_hash": latest.get("payload_hash"),
                    "week": latest.get("week")}
    except Exception:
        pass
    return {
        "recorded_at": rep["generated_at"],
        "worst_state": rep["worst"],
        "sources": [{k: r[k] for k in
                     ("key", "name", "state", "as_of", "age_hours", "coverage",
                      "detail", "sha256")}
                    for r in rep["rows"]],
        "sync_snapshot": snap,
        # Stated rather than implied: this product has no projection source,
        # and an issue that says so is easier to read back in a year than
        # one that is silently missing the field.
        "caveats": ["No projection source: Sleeper's public API does not "
                    "expose projections, so no projected score was available.",
                    "Median game: records include the league median where "
                    "league_average_match is set."],
    }
