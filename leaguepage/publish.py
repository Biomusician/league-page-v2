"""Publication: an assembled issue becomes an immutable snapshot under published/.

The public site renders issues from snapshots only, so later editorial-file
changes never mutate an already-published issue. A correction is a new file
beside the original (`revise_issue`), never a rewrite.

Generated prose can never reach the public site directly: publication
refuses anything still carrying a blocked marker, and the quality gate runs
before a snapshot is frozen.
"""
from __future__ import annotations

import json as _json
import os
import time
from pathlib import Path

from leaguepage import provenance
from leaguepage.config import League
from leaguepage.storage import Storage

import re as _re

ROUGH_DRAFT_MARKER = "ROUGH DRAFT - COMMISSIONER EDIT REQUIRED"
# Any of these in source text marks material that must never publish.
BLOCKED_MARKERS = (ROUGH_DRAFT_MARKER, "TEST DRAFT", "provisional label")

_HTML_COMMENT_RE = _re.compile(r"<!--.*?-->", _re.DOTALL)


def strip_editorial_comments(text: str) -> str:
    """HTML comments carry commissioner-only metadata (usage trackers, naming
    notes); they never reach published page source."""
    return _HTML_COMMENT_RE.sub("", text)


class PublishError(RuntimeError):
    pass


def _prose_only(sections: list[dict] | None) -> list[dict]:
    """Sections stripped of everything that is not the writing.

    Whether an issue has changed is a question about its prose. Provenance
    is a fact ABOUT that prose and lives in a gitignored database, so a
    fresh clone or a rebuilt DB would otherwise make an unchanged issue
    look changed -- refusing an identical republish with an error that says
    the text moved when it did not, and offering a correction whose only
    effect is to delete a true AI disclosure.
    """
    return [{k: v for k, v in s.items() if k != "provenance"}
            for s in (sections or [])]


def names_for_snapshot(storage, league) -> dict:
    """roster_id -> the public name, as it stands at publication."""
    from leaguepage.team_names import resolve_public_names

    try:
        return {rid: (v.get("name") or f"Roster {rid}")
                for rid, v in resolve_public_names(storage, league).items()}
    except Exception:
        return {}


def _frozen_matchups(sections: list[dict], week, names: dict) -> list[dict]:
    """Each Common Tactical Picture heading paired with the rosters it is
    about. Best effort: a draft issue has no week and no such section, and
    an issue whose headings cannot be placed still publishes its prose."""
    from leaguepage import matchup_identity

    if not week:
        return []
    ctp = next((s for s in sections
                if s.get("module_key") == matchup_identity.CTP_MODULE), None)
    if not ctp:
        return []
    try:
        return matchup_identity.frozen_matchups(
            int(week), ctp.get("content_md") or "", names)
    except Exception:
        return []


def _frozen_teams(storage, league) -> list[dict]:
    """Best effort, like the other frozen lists: an unreadable table must
    never block publication, and an issue without `teams` reads like one
    published before they existed."""
    from leaguepage.team_names import frozen_teams

    try:
        return frozen_teams(storage, league)
    except Exception:
        return []


def _frozen_inputs(storage, league, season: str, week) -> dict:
    """Best effort: an unreadable source must never block publication."""
    from leaguepage import source_health

    try:
        return source_health.frozen_inputs(storage, league, season, week)
    except Exception as exc:
        return {"error": str(exc)[:200]}


# ------------------------------------------------------ the publish transaction
#
# A publication is two things: a file under published/, which is the
# artefact (git-tracked, what the site renders, what the inbox trusts), and
# derived state in the database (the issue row, the inbox baseline). Each
# used to be written in a way that could stop halfway. A plain write_text
# could leave a truncated snapshot, and a truncated snapshot took the whole
# site build down for BOTH leagues and 500ed three Desk pages, with no way
# in the app to repair it. The baseline pin swallowed its own failure, so
# a publish could report success with the inbox still diffing against the
# week before. The identical-republish branch set the status and never
# pinned at all.
#
# Order: the file first, then one database transaction. The file is the
# publication; the row and the pin are regenerable from it. A crash between
# the two leaves the artefact and loses only cache, and the next attempt
# sees an identical snapshot on disk and adopts it -- status and pin, in
# the same transaction. The other order would create the state the inbox's
# own docstring warns about: a row claiming publication with nothing on
# disk, believed by three readers.


def _rename_with_retry(tmp: Path, path: Path, attempts: int = 5) -> None:
    """os.replace, tolerating the brief lock an indexer or scanner can hold
    on a freshly written file on Windows. Never onto an existing snapshot."""
    for i in range(attempts):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.05 * (i + 1))


def write_snapshot_atomically(path: Path, snapshot: dict) -> None:
    """Either the complete file appears under its final name, or nothing does.

    Temp file beside the target (its `.json.tmp` name is invisible to every
    `*.json` glob that reads this directory), flushed and fsynced, re-parsed
    and compared to what was meant, then renamed into place. A stale temp
    from a crashed attempt is simply overwritten. Snapshots are immutable,
    so the rename refuses an existing target rather than replacing it.

    Directory fsync is not available on Windows; a power loss can lose the
    rename while keeping the data, which leaves a `.tmp` and no snapshot --
    the "nothing" outcome, and the next attempt proceeds.
    """
    tmp = path.with_name(path.name + ".tmp")
    data = _json.dumps(snapshot, indent=1, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if _json.loads(tmp.read_text(encoding="utf-8")) != snapshot:
        tmp.unlink(missing_ok=True)
        raise PublishError(f"snapshot did not round-trip through {tmp.name}")
    if path.exists():
        tmp.unlink(missing_ok=True)
        raise PublishError(f"{path.name} already exists; a frozen snapshot is never overwritten")
    _rename_with_retry(tmp, path)


def record_publication(storage, league, season: str, issue_key: str,
                       snap_path: Path, week) -> str | None:
    """The database's half, as one transaction: the issue row says
    published and points at the file, and the inbox baseline is pinned.

    Publication is the moment he has finished with this week's changes.
    `mark_sync_reviewed` was wired to a button nobody pressed, so the
    week-2 queue diffed against week 1; shipping the issue IS the statement
    that the week was handled. Bounded by the week being published: a late
    week-2 issue shipped after weeks 3 and 4 synced must not claim those
    were seen too. And it no longer swallows its own failure -- a pin that
    cannot be written rolls the status back with it, and the next attempt
    adopts the file on disk and tries both again.
    """
    with storage.transaction():
        storage.set_issue_status(league_slug=league.slug, season=season,
                                 issue_key=issue_key, status="published",
                                 published_path=snap_path.as_posix())
        return storage.mark_sync_reviewed(league.slug, season,
                                          through_week=int(week) if week else None)


def is_published(league_slug: str, season: str, issue_key: str, *,
                 published_dir: Path | None = None) -> bool:
    """Whether an issue has shipped, answered by the directory the site
    renders from rather than by the issue row.

    The row is written after the file, so between the two it says nothing
    over a published file; before this it could also say published over
    nothing, and four screens believed it. Every screen that asks the
    question asks it here now.
    """
    from leaguepage.config import PUBLISHED_DIR

    return bool(snapshot_family(published_dir or PUBLISHED_DIR, league_slug,
                                season, issue_key))


def reconcile_publication(storage, league, season: str, issue_key: str, week,
                          *, published_dir: Path | None = None) -> Path | None:
    """Finish a publication whose file landed and whose row did not.

    The newest file on disk is the publication. If the issue row does not
    point at it, the database half is written now, exactly as the attempt
    that wrote the file would have -- status and baseline pin in one
    transaction. Nothing on disk is touched. Returns the file adopted, or
    None when nothing is published.
    """
    from leaguepage.config import PUBLISHED_DIR

    family = snapshot_family(published_dir or PUBLISHED_DIR, league.slug,
                             season, issue_key)
    if not family:
        return None
    latest = family[-1]
    row = storage.get_issue(league.slug, season, issue_key) or {}
    if (row.get("status") != "published"
            or row.get("published_path") != latest.as_posix()):
        record_publication(storage, league, season, issue_key, latest, week)
    return latest


def publish_assembled_issue(
    storage: Storage,
    league: League,
    season: str,
    issue_key: str,
    *,
    published_dir: Path | None = None,
    base_dir: Path | None = None,
    week: int | None = None,
) -> Path:
    """Publish a fully assembled issue: enforce the gates (every included
    module approved, no blocked markers, all public team names resolved),
    then FREEZE a snapshot under published/. The public site renders issues
    from snapshots only, so later editorial-file changes never mutate an
    already-published issue; running this again deliberately republishes."""
    from leaguepage.config import PUBLISHED_DIR
    from leaguepage.issue_builder import assemble_issue
    from leaguepage.storage import utcnow_iso

    try:
        assembled = assemble_issue(storage, league, season, issue_key,
                                   base_dir=base_dir, week=week, enforce=True)
    except ValueError as exc:
        raise PublishError(str(exc)) from exc

    # Publication quality gate. Warnings are advisory by design (the
    # Commissioner overrides them by publishing); blockers are things no
    # reader should ever see and stop the pipeline here, before a snapshot
    # is frozen. Privacy blockers have no override path at all.
    from leaguepage import pubqa

    qa = pubqa.report(pubqa.check_sections(
        [s for s in assembled["sections"] if s.get("included", True)],
        pubqa.build_context(storage, league, season, issue_key, week=week)))
    if qa["blockers"]:
        raise PublishError(
            "Publication check failed — " + qa["headline"] + ": "
            + " | ".join(f"{b['category_label']}: {b['title']}"
                         + (f" ({b['excerpt'][:60]})" if b["excerpt"] and not b["privacy"] else "")
                         for b in qa["blockers"][:6]))

    sections = []
    for s in assembled["sections"]:
        if s["kind"] == "auto" or not s.get("content_md"):
            continue
        # Provenance is frozen with the content it describes. The claim
        # "nobody edited this" is only true of a particular text, so it
        # belongs in the snapshot beside that text rather than being looked
        # up later against a database that has moved on.
        prov = provenance.section_state(
            storage, league_slug=league.slug, season=season, issue_key=issue_key,
            section=s["module_key"], text=s["content_md"])
        sections.append({
            "module_key": s["module_key"],
            "title": s["title"],
            "content_md": strip_editorial_comments(s["content_md"]).strip(),
            "credit": "by the Commissioner" if s["module_key"] == "lowdown" else None,
            "provenance": prov,
        })
    snapshot = {
        "league": league.slug, "season": season, "issue_key": issue_key,
        "issue_label": issue_key.replace("week-", "Week ").replace("draft", "Draft Issue"),
        "published_at": utcnow_iso(),
        "sections": sections,
        # Which game each Common Tactical Picture heading is about, resolved
        # while the names in the heading are still the names in force. The
        # public board reads his preview out of this file rather than out of
        # Desk workflow state, and without this it would have to match a
        # heading he typed against whatever the teams are called on the day
        # of the build. Two issues already shipped without it and are
        # immutable, so the reader falls back to name matching for those.
        "matchups": _frozen_matchups(sections, week, names_for_snapshot(storage, league)),
        # Every roster's public identity as it stood: name, source, when it
        # was confirmed, team-page slug. Two kilobytes that let any later
        # renderer of this issue name a roster as it was named that day
        # instead of reading today's overrides back into old prose. Display
        # is his text, untouched; this is identity.
        "teams": _frozen_teams(storage, league),
        # What the world looked like when this was written. Timestamps,
        # verdicts and content hashes, never the datasets: the question a
        # later reader asks is "what information was available", and that is
        # answered by naming the inputs and their state. Every week that
        # published without this lost its inputs permanently -- the matchup
        # table is deleted and re-inserted on every sync, rosters and
        # players keep one row each, and the Disco week-2 board was
        # overwritten four and a half hours after that issue shipped.
        "inputs": _frozen_inputs(storage, league, season, week),
    }
    snap_path = ((published_dir or PUBLISHED_DIR) / league.slug / season
                 / f"{issue_key}.json")
    snap_path.parent.mkdir(parents=True, exist_ok=True)
    if snap_path.exists():
        # The whole promise of this directory is that what shipped that day
        # is still on disk. A republish used to overwrite it in place with
        # no revision and no "Updated" line, and the ordinary way to reach
        # that was a deploy that failed after the snapshot stage and got
        # retried. So: an identical re-entry is a no-op, and a changed one
        # is refused and pointed at the correction mechanism, which keeps
        # the original and adds a sibling.
        # ...measured against the latest revision: after a correction the
        # Desk text matches r2, not the original, and that is unchanged.
        latest = snapshot_family(snap_path.parent.parent.parent, league.slug, season,
                                 issue_key)[-1]
        prior = _json.loads(latest.read_text(encoding="utf-8"))
        if _prose_only(prior.get("sections")) == _prose_only(sections):
            # Adopt. The file on disk IS this publication; whatever the
            # database says about it is brought up to date -- status AND
            # baseline, which is how a publish that crashed between the
            # file and the row is finished by simply publishing again.
            record_publication(storage, league, season, issue_key, latest, week)
            return snap_path
        raise PublishError(
            f"{issue_key} was already published on "
            f"{(prior.get('published_at') or '')[:10]} and the text has changed "
            f"since. Publishing again would rewrite the record of what shipped. "
            f"Publish it as a correction instead: add a correction note on the "
            f"publish page (revise_issue) so the original is kept and the "
            f"change travels with a note.")
    write_snapshot_atomically(snap_path, snapshot)
    record_publication(storage, league, season, issue_key, snap_path, week)
    return snap_path


# ------------------------------------------------------------- corrections

def text_changed_since_publish(
    storage: Storage,
    league: League,
    season: str,
    issue_key: str,
    *,
    published_dir: Path | None = None,
    base_dir: Path | None = None,
    week: int | None = None,
) -> bool | None:
    """Whether the prose on the Desk differs from the latest frozen
    revision. None when the issue has never been published. The same
    comparison publish_assembled_issue makes, so the publish page can say
    "a correction note is required" before a job is started and fails."""
    from leaguepage.config import PUBLISHED_DIR
    from leaguepage.issue_builder import assemble_issue

    family = snapshot_family(published_dir or PUBLISHED_DIR, league.slug, season, issue_key)
    if not family:
        return None
    latest = _json.loads(family[-1].read_text(encoding="utf-8"))
    assembled = assemble_issue(storage, league, season, issue_key,
                               base_dir=base_dir, week=week, enforce=False)
    current = [{
        "module_key": s["module_key"], "title": s["title"],
        "content_md": strip_editorial_comments(s["content_md"]).strip(),
        "credit": "by the Commissioner" if s["module_key"] == "lowdown" else None,
    } for s in assembled["sections"]
        if s["kind"] != "auto" and s.get("content_md") and s.get("included", True)]
    return _prose_only(current) != _prose_only(latest.get("sections"))


REVISION_RE = _re.compile(r"^(?P<key>.+?)\.r(?P<n>\d+)$")


def snapshot_family(published_dir: Path, league_slug: str, season: str,
                    issue_key: str) -> list[Path]:
    """Every frozen file for one issue, oldest first: the original snapshot
    then each correction. Nothing here is ever rewritten or deleted."""
    root = published_dir / league_slug / season
    if not root.exists():
        return []
    out = [root / f"{issue_key}.json"] if (root / f"{issue_key}.json").exists() else []
    revs = []
    for p in root.glob(f"{issue_key}.r*.json"):
        m = REVISION_RE.match(p.stem)
        if m and m.group("key") == issue_key:
            revs.append((int(m.group("n")), p))
    return out + [p for _, p in sorted(revs)]


def revise_issue(
    storage: Storage,
    league: League,
    season: str,
    issue_key: str,
    *,
    note: str,
    sections: list[dict] | None = None,
    published_dir: Path | None = None,
    base_dir: Path | None = None,
    week: int | None = None,
) -> Path:
    """Publish a CORRECTION to an already-published issue.

    Published snapshots are immutable, and they stay that way: a correction
    is a NEW file (`<key>.r2.json`, then `.r3`, …) sitting beside the
    original, carrying what changed and why. The public site renders the
    latest revision and prints an 'Updated <date> · <note>' line; the
    original remains on disk and in git as the record of what was actually
    published on the day. Nothing about provenance is destroyed to fix a
    typo.

    `sections` defaults to re-assembling from the current editorial files,
    which is the normal path: the Commissioner fixes the prose, then issues
    a correction. The publication quality gate runs exactly as it does for a
    first publication."""
    from leaguepage.config import PUBLISHED_DIR
    from leaguepage.storage import utcnow_iso

    if not note or not note.strip():
        raise PublishError("A correction needs a note saying what was corrected.")
    pdir = published_dir or PUBLISHED_DIR
    family = snapshot_family(pdir, league.slug, season, issue_key)
    if not family:
        raise PublishError(
            f"{league.slug} {season} {issue_key} has never been published; "
            "there is nothing to correct.")
    original = _json.loads(family[0].read_text(encoding="utf-8"))
    latest = _json.loads(family[-1].read_text(encoding="utf-8"))

    if sections is None:
        from leaguepage.issue_builder import assemble_issue

        try:
            assembled = assemble_issue(storage, league, season, issue_key,
                                       base_dir=base_dir, week=week, enforce=True)
        except ValueError as exc:
            raise PublishError(str(exc)) from exc
        # Same shape as publish_assembled_issue builds, provenance included.
        # It has to be: the "nothing changed" check below compares this
        # against the stored snapshot, and a section dict missing a key the
        # snapshot has can never compare equal, so an identical re-entry
        # would sail through as a correction.
        sections = [{
            "module_key": s["module_key"], "title": s["title"],
            "content_md": strip_editorial_comments(s["content_md"]).strip(),
            "credit": "by the Commissioner" if s["module_key"] == "lowdown" else None,
            "provenance": provenance.section_state(
                storage, league_slug=league.slug, season=season,
                issue_key=issue_key, section=s["module_key"],
                text=s["content_md"]),
        } for s in assembled["sections"] if s["kind"] != "auto" and s.get("content_md")]

    from leaguepage import pubqa

    qa = pubqa.report(pubqa.check_sections(
        sections, pubqa.build_context(storage, league, season, issue_key, week=week)))
    if qa["blockers"]:
        raise PublishError(
            "Correction refused — " + qa["headline"] + ": "
            + " | ".join(f"{b['category_label']}: {b['title']}"
                         for b in qa["blockers"][:6]))

    if _prose_only(sections) == _prose_only(latest.get("sections")):
        # A correction that wrote its file and then lost the database half
        # looks exactly like this on retry: the Desk text equals the newest
        # revision. Finish it rather than refuse it.
        row = storage.get_issue(league.slug, season, issue_key) or {}
        if row.get("published_path") != family[-1].as_posix():
            record_publication(storage, league, season, issue_key, family[-1], week)
            return family[-1]
        raise PublishError("The corrected text is identical to what is already "
                           "published; nothing to revise.")

    n = int(latest.get("revision") or 1) + 1
    snapshot = {
        **{k: v for k, v in original.items() if k != "sections"},
        "revision": n,
        "revises": issue_key,
        "original_published_at": original.get("published_at"),
        "revised_at": utcnow_iso(),
        "revision_note": note.strip(),
        "sections": sections,
        # A correction is new prose and the world has moved since the
        # original. Copying the original's `inputs` forward would have the
        # revision -- which is the file the public site actually renders --
        # claim it was written from a sync that may be weeks old, and the
        # frozen heading map would still be resolved against names that may
        # since have changed. Both are re-derived here, and the original's
        # remain untouched in its own file, which is the record of what
        # shipped that day.
        "inputs": _frozen_inputs(storage, league, season, week),
        "matchups": _frozen_matchups(sections, week,
                                     names_for_snapshot(storage, league)),
        # Current names: a correction's headings are regenerated from them
        # (issue_builder), so they are the names this text uses. The
        # original keeps its own.
        "teams": _frozen_teams(storage, league),
        "corrects_inputs_of": original.get("published_at"),
    }
    path = pdir / league.slug / season / f"{issue_key}.r{n}.json"
    # The same two halves as a first publication. A correction is what the
    # public site renders from now on, so the issue row points at it, and
    # the week it corrects is still the week he has finished with. Two
    # corrections racing to the same number cannot both land: the rename
    # refuses an existing file, so the loser raises instead of overwriting.
    write_snapshot_atomically(path, snapshot)
    record_publication(storage, league, season, issue_key, path, week)
    return path
