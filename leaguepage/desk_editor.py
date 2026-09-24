"""Whole-issue editor for the Commissioner's Desk.

One screen per issue: every included section as an editable card, per-card
autosave with conflict detection, approval, revision history with restore,
structured rewrite requests for Claude Code, side-by-side proposal review,
publication blockers, full private preview, and gated publish / deploy.

Content model (unchanged from the issue builder):
  lowdown/lowdown.md        commissioner-owned final Lowdown
  sections/<module>.md      section prose
  matchups/<slug>/draft.md  weekly matchup previews (weekly issues only)
  proposals/<section>.md    Claude rewrite proposals awaiting accept/discard
The DB adds: prose_revisions (undo), section_prose_state
(generated vs commissioner-edited), issue_revision_requests (rewrite queue).
"""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

from fastapi import Form, Request
from fastapi.responses import JSONResponse, RedirectResponse

from leaguepage import pubqa
from leaguepage import takes as takes_mod
from leaguepage.config import DIST_DIR, REPO_ROOT, SITE_URL, get_league
from leaguepage import (auth, editorial_store, prose, prose_store,
                        provenance, section_defaults)
from leaguepage.issue_builder import (
    BLOCKED_MARKERS, BLURB_MODULES, CUSTOM_DEFAULT_TITLE, WRITING_SKILL,
    assemble_issue, _custom_index, is_custom_key, issue_dir,
    matchup_children, module_defs_for, module_states, next_custom_key,
    ranking_board, ranking_entries,
)
from leaguepage.review import looks_like_ranking
from leaguepage.matchup_packet import ROUGH_DRAFT_MARKER, week_dir

# The one research artifact the application reads on a path that decides
# what gets written: what Reset puts back, and whether a save records
# that AI help was present.
ROUGH_LOWDOWN = "rough-lowdown.md"
from leaguepage.storage import utcnow_iso

# Where the private preview loads the public stylesheet and logos from.
# Private like every other Desk route; the auth middleware covers it.
PREVIEW_ASSETS = "/commissioner/preview-assets"
PREVIEW_ASSET_TYPES = {".png", ".jpg", ".jpeg", ".svg", ".webp", ".ico"}
from leaguepage.team_names import resolve_public_names

# Kinds whose file is public prose, and therefore his to change. A section
# he never opened is still one he can open: automation supplies the default,
# it does not take the pen away.
#
# `all-city` is here because a retired edition still publishes the copy that
# sits under its table, so that copy still needs an owner who is not a text
# editor pointed at the repository.
EDITABLE_KINDS = ("lowdown", "section", "all-city")


PRODUCTION_URL = "https://league-page-ten-sandy.vercel.app"
VERCEL_PROJECT = "league-page"

_SECTION_RE = re.compile(r"^[a-z0-9-]+$")
_MATCHUP_RE = re.compile(r"^matchup:([a-z0-9-]+)$")


def _week_of(issue_key: str) -> int | None:
    return int(issue_key.removeprefix("week-")) if issue_key.startswith("week-") else None


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


_USAGE_RE = re.compile(r"<!--\s*usage:\s*(.+?)\s*-->")
_USAGE_KINDS = ("angle", "frame", "callback", "joke_family", "bit")


def _usage_of(text: str) -> list[tuple[str, str]]:
    """(kind, value) pairs from a preview's `<!-- usage: -->` comment: the
    angle, frame, callback and joke family it spent, for Story Memory."""
    m = _USAGE_RE.search(text or "")
    if not m:
        return []
    out = []
    for part in m.group(1).split():
        key, _, value = part.partition("=")
        if key in _USAGE_KINDS and value and value.lower() != "none":
            out.append((key, value))
    return out


def _split_chunks(text: str) -> list[str]:
    """Split on lines beginning '### ' when there are 2+, else one chunk.
    Chunks are exact substrings; ''.join(chunks) == text (lossless)."""
    starts = [m.start() for m in re.finditer(r"(?m)^### ", text)]
    if len(starts) < 2:
        return [text]
    bounds = ([0] if starts[0] != 0 else []) + starts + [len(text)]
    return [text[a:b] for a, b in zip(bounds, bounds[1:])]


def _chunk_heading(chunk: str) -> str:
    m = re.search(r"(?m)^### +(.+)$", chunk)
    return m.group(1).strip() if m else "(intro)"


# What the rail says about a section, and which token colour carries it.
# Deliberately the reader's language rather than the implementation's: the
# Commissioner needs to know what needs him, not what column changed.
def _rail_state(card: dict) -> tuple[str, str]:
    if not card.get("included"):
        return "excluded", "off"
    if card.get("kind") == "auto":
        return "automatic", "off"
    if card.get("proposal") or (card.get("blurb") or {}).get("proposal"):
        return "AI draft ready", "ai"
    # `not_written` stays ahead of `empty`, deliberately. They can both be
    # true, and then the card does read two things at once -- but the
    # Lowdown is the Commissioner's own column and he writes it whether or
    # not the week produced material, so "needs writing" is the instruction
    # and "nothing this week" would be the wrong one.
    if card.get("editable") and card.get("not_written"):
        return "needs writing", "work"
    if card.get("empty"):
        return "nothing this week", "work"
    total, written = card.get("children_total") or 0, card.get("children_written") or 0
    if total and written != total:
        return f"{written}/{total} written", "work"
    # The same evidence the publish page lists, so the rail and the
    # warning never disagree about which sections may not have been read.
    # Approval used to decide this token; it measured clicks, not reading.
    reasons = card.get("review_reasons") or []
    strong = [r for r in reasons if r["strength"] == "strong"]
    if strong:
        return strong[0]["short"], "need"
    if (card.get("brief") or {}).get("stale_prose"):
        return "research moved on", "ai"
    if reasons:
        return reasons[0]["short"], "ai"
    return "written", "ok"


def _strip_draft_markers(text: str) -> str:
    """Remove the ROUGH DRAFT scaffolding comment lines from accepted prose.

    Only whole comment lines whose content is a blocked marker; a comment
    the author wrote for himself, and anything on a line with real words on
    it, is left exactly alone.
    """
    kept = []
    for line in text.splitlines():
        stripped = line.strip()
        if (stripped.startswith("<!--") and stripped.endswith("-->")
                and any(m in stripped for m in BLOCKED_MARKERS)):
            continue
        kept.append(line)
    return "\n".join(kept).lstrip("\n")


def register_editor(app, storage, templates) -> None:  # noqa: C901 - route registry
    """Attach editor routes. `storage` is the desk's Storage factory."""

    _db_path: list = []

    def _repo():
        """The one authoritative prose store for this run.

        Which backend that is comes from configuration, and there is only
        ever one; nothing here knows or cares whether the words are in a
        file or a table.
        """
        if not _db_path:
            with storage() as s:
                _db_path.append(s.db_path)
        return prose_store.repository(_db_path[0])

    def _editorial():
        """The one editorial store for this run.

        `_repo()` is still here and still correct for reading. This is for
        writing: prose and everything that describes it, under a single
        transaction owner. Which backend that is comes from the same
        configuration the repository uses, because a run with prose in one
        store and its metadata in another is the split brain every tranche
        so far has been avoiding.
        """
        if not _db_path:
            with storage() as st:
                _db_path.append(st.db_path)
        return editorial_store.store(_db_path[0])

    def _key(league, season: str, issue_key: str, section: str):
        """A section string from the Desk to a logical prose key, or None
        if it names nothing this issue can hold."""
        try:
            return prose_store.ProseKey.for_section(
                league.slug, season, issue_key, section)
        except prose_store.ProseError:
            return None

    def _prop_key(league, season: str, issue_key: str, section: str):
        try:
            return prose_store.ProseKey.proposal(
                league.slug, season, issue_key, section)
        except prose_store.ProseError:
            return None

    def _get(league, season: str, issue_key: str, section: str, repo=None):
        """The stored record for a section: text, version, content hash."""
        key = _key(league, season, issue_key, section)
        return (repo or _repo()).get(key) if key else None

    def _text_of(league, season: str, issue_key: str, section: str,
                 repo=None) -> str | None:
        """Current text, or None when the section has never been written.
        The `None` is meaningful: several callers distinguish an empty
        section from one that does not exist."""
        rec = _get(league, season, issue_key, section)
        return rec.text if (rec is not None and rec.exists) else None

    def _proposal_is_the_section(league, season: str, issue_key: str,
                                 section: str) -> bool:
        """The proposal says exactly what the section already says.

        Which means it was accepted and the file outlived the acceptance
        -- two prose objects, no transaction across them. Offering it as
        a change would be offering him a rewrite he already took.
        """
        proposed = _proposal_text(league, season, issue_key, section)
        if proposed is None:
            return False
        current = _text_of(league, season, issue_key, section) or ""
        return (provenance.text_sha(_strip_draft_markers(proposed))
                == provenance.text_sha(current))

    OPEN_DRAFT_ACTOR = "system:open-draft"

    def _untouched_claude(league, season: str, issue_key: str, section: str,
                          text: str) -> bool:
        """The field holds Claude's text and nothing else, byte for byte.

        Provenance says the origin is AI and its hash still matches, so no
        character in it is his. A newer Claude draft may replace it; the
        replaced one goes to History like any other overwrite. One edited
        character and this is False, and the field is his."""
        with storage() as s:
            row = s.get_prose_provenance(league.slug, season, issue_key, section)
        return (provenance.origin_of(row) == "ai"
                and provenance.claims_exact(row, text))

    def _open_one(league, season: str, issue_key: str, section: str) -> bool:
        """Open one Claude proposal as the text of its field, if the field
        has nothing of his in it. True when it did.

        Zero clicks between a draft existing and him typing into it. The
        rules that make that honest:

        - It only ever fills a vacuum. A field that already says something
          he wrote is left alone, and the proposal stays beside it for the
          side-by-side comparison, which is where a genuine collision
          belongs. A field holding nothing but the untouched proposal
          itself (opened under the old design, marker and all) counts as
          empty, because nothing in it is his.
        - It records the origin as Claude's, at the moment it opens, via
          the same transactional accept that writes the text and retires
          the proposal. Publishing later can never turn that into his: the
          claim is frozen into the snapshot as AI-generated, and his edits
          make it "AI-generated · Commish edited", never Commish-written.
        - The ROUGH DRAFT marker comes off. With approval gone it gated
          nothing, and the provenance row now says what the marker used to
          stand in for: that this is Claude's text and nobody has touched
          it. `review.review_signals` reads that row, so an untouched
          opened draft still shows up on the publish page.
        """
        prop_key = _prop_key(league, season, issue_key, section)
        target = _key(league, season, issue_key, section)
        if prop_key is None or target is None:
            return False
        repo = _repo()
        proposal = repo.get(prop_key)
        if not proposal.exists or not proposal.text.strip():
            return False
        current = repo.get(target)
        marked = prose.canonicalize(proposal.text)
        if (current.exists and current.text.strip()
                and current.text != marked
                and not _untouched_claude(league, season, issue_key, section,
                                          current.text)):
            return False
        text = prose.canonicalize(_strip_draft_markers(proposal.text))
        method = "matchup-brief" if section.startswith("matchup:") else "section-brief"
        try:
            with _editorial().action(actor=OPEN_DRAFT_ACTOR) as act:
                act.accept_proposal(
                    target, prop_key, text,
                    expected_version=current.version,
                    week=_week_of(issue_key),
                    provenance_row=provenance.record_row(
                        act.state.provenance(target), generator="claude-code",
                        method=method, text=text, event="proposal-opened"))
        except prose_store.ProseError:
            # Something else filled the field between the read and the
            # write. Whatever that was wins; this only fills a vacuum.
            return False
        return True

    def _open_ranking(league, season: str, issue_key: str) -> bool:
        """A Claude ranking proposal becomes the ranking, if none is saved.

        The ranking is the table; the intro above it is a separate optional
        paragraph. A ranking proposal therefore opens into the table, which
        is what stops it being printed a second time as intro prose. Only a
        complete ranking is read (see `ranking_from_proposal`); anything
        less stays a proposal for him to look at.
        """
        from leaguepage.issue_builder import (
            power_content_md, ranking_from_proposal)

        prop_key = _prop_key(league, season, issue_key, "power")
        if prop_key is None:
            return False
        label = "preseason" if issue_key == "draft" else issue_key
        proposal = _repo().get(prop_key)
        if not proposal.exists:
            return False
        with storage() as s:
            if s.get_power_rankings(league.slug, season, label):
                return False
            names = {rid: v["name"] or f"Roster {rid}"
                     for rid, v in resolve_public_names(s, league).items()}
        rows = ranking_from_proposal(proposal.text, names)
        if not rows:
            return False
        target = prose_store.ProseKey.section(league.slug, season, issue_key, "power")
        intro = (_repo().get(target).text if _repo().get(target).exists else "")
        # The origin claim is signed over what the section will print: the
        # intro, if any, and the table. `power_content_md` is the same code
        # the assembler uses, so the hash here and the text at publish are
        # computed identically. Any rank, tier or note he changes moves it,
        # and the claim becomes "AI-generated · Commish edited".
        content = power_content_md(intro, rows, names) or ""
        with _editorial().action(actor=OPEN_DRAFT_ACTOR) as act:
            # Rows, origin and retirement in one action. `set_rankings`
            # rather than `save_rankings` on purpose: the latter decides who
            # wrote the notes, and here the answer is already known.
            act.state.set_rankings(league.slug, season, label, rows)
            act.state.set_provenance(target, provenance.record_row(
                act.state.provenance(target), generator="claude-code",
                method="section-brief", text=content, event="proposal-opened"))
            act.prose.delete(prop_key)
        return True

    def _open_drafts(league, season: str, issue_key: str) -> None:
        """Every empty field with a Claude draft waiting gets the draft.

        The only thing a page load writes, done in one pass before the page
        reads anything, so the render never holds a connection open across
        a write. Sections, every matchup preview, and the ranking.
        """
        from leaguepage.issue_builder import module_states

        with storage() as s:
            modules = module_states(s, league, season, issue_key,
                                    week=_week_of(issue_key))
        for m in modules:
            if not m["included"]:
                continue
            if m["kind"] in EDITABLE_KINDS:
                _open_one(league, season, issue_key, m["module_key"])
            elif m["kind"] == "ctp":
                for child in m.get("children") or []:
                    _open_one(league, season, issue_key, child["section"])
            elif m["kind"] == "power":
                _open_ranking(league, season, issue_key)

    def _proposal_text(league, season: str, issue_key: str, section: str) -> str | None:
        """A Claude proposal, as the editor should see it.

        Canonicalized on the way out. Claude Code writes these files
        hard-wrapped at about 78 columns because that is what reads well
        in a diff, and `nl2br` turns every one of those wraps into a real
        line break in the box and on the page. Unwrapping here means the
        editor, the comparison against the current section, and the accept
        path all agree about what the proposal says, and none of them can
        hand him a paragraph he has to repair by hand.
        """
        key = _prop_key(league, season, issue_key, section)
        if key is None:
            return None
        rec = _repo().get(key)
        return prose.canonicalize(rec.text) if rec.exists else None

    def _conflict(exc, section: str):
        """One shape for every refused write, so the browser can tell the
        Commissioner what happened without guessing.

        It carries both sides deliberately: the version he started from,
        the version that is stored now, and the stored text. Nothing is
        merged and nothing of his is thrown away here.
        """
        return JSONResponse(
            {"ok": False, "error": "conflict", "section": section,
             "expected_version": exc.expected, "current_version": exc.actual,
             "current_text": exc.current_text,
             "message": "This section changed elsewhere after you opened it."},
            status_code=409)

    def _expected(body: dict, key_name: str = "expected_version"):
        """The version an edit claims to be based on.

        Absent is not "overwrite whatever is there": it means the caller
        believes nothing is stored yet. A save that skipped this check is
        how a phone silently replaces a laptop.
        """
        value = body.get(key_name)
        return str(value) if value not in (None, "") else None

    def _paths(league, season: str, issue_key: str):
        idir = issue_dir(league, season, issue_key)
        return idir, idir / "proposals"

    # Both of these used to be the authority on where prose lives. They
    # are now thin views onto the repository's own mapping, and they
    # survive only because a couple of callers legitimately want to SHOW a
    # path (the Claude Code handoff names files for it to open). Nothing
    # reads or writes content through them any more.

    def _proposal_path(idir: Path, section: str) -> Path:
        league_slug, season, issue_key = (idir.parent.name, idir.parent.parent.name,
                                          idir.name)
        return prose_store.path_for(prose_store.ProseKey.proposal(
            league_slug, season, issue_key, section))

    def _section_path(league, season: str, issue_key: str, section: str) -> Path | None:
        key = _key(league, season, issue_key, section)
        if key is None:
            return None
        try:
            return prose_store.path_for(key)
        except prose_store.ProseError:
            return None

    def _read(p: Path | None) -> str | None:
        """Left for the research files (briefs, rough drafts, prep) that
        are not prose and deliberately stay on disk."""
        return p.read_text(encoding="utf-8") if p and p.exists() else None

    def _authority(prov_row: dict | None, text: str, prose_state: str,
                   not_written: bool) -> str:
        """Who wrote what is on the page right now, in one line.

        Every branch is a stored fact. A recorded provenance hash says
        generated text was accepted here; whether it still matches says
        whether he has been through it since. Nothing is inferred from how
        the writing sounds, which is the whole reason the hash exists.
        """
        if not_written:
            return "Not written yet"
        line = provenance.desk_line(prov_row, text)
        if line == "Origin not recorded" and prose_state == "generated":
            # It arrived in the issue directory rather than through the
            # Desk, so nothing here knows who wrote it. Saying so beats
            # guessing in either direction.
            return "In the issue; no generator recorded, and no Desk edits since"
        return line

    def _ai_help_present(act, league, season: str, issue_key: str,
                         section: str) -> bool:
        """An AI draft sits beside the box he writes in: a Claude proposal
        for the section, or the Lowdown's rough draft. Presence on the
        Desk at the moment he saves, nothing inferred later.

        Both halves are read through the action, so the answer describes
        the store the save is about to land in. The old version stat'd
        the issue directory, which on a hosted Desk answers "no AI help"
        for every section forever -- silently, and in the direction that
        looks like an honest absence.
        """
        key = _prop_key(league, season, issue_key, section)
        if key is not None and act.prose.exists(key):
            return True
        return section == "lowdown" and act.state.research(
            league.slug, season, issue_key, "lowdown", ROUGH_LOWDOWN) is not None

    def _origin_intent(act, key, league, season: str, issue_key: str,
                       section: str, current: str):
        """What a save implies about who wrote the section.

        Settles origin the first time the Desk writes a section. A file
        carrying the ROUGH DRAFT marker arrived under the Claude Code
        authoring contract, so the text before his first edit is the
        generated baseline. An empty section he writes into is his. Text
        of no known origin stays unknown: an edit to it proves nothing
        about who wrote the rest.

        Decides only, and reads the prior row through the action, so the
        decision is made from the same state the write will land in.
        Returns what `save_section` takes: a whole row to replace, and an
        assistance level to raise on whatever row ends up there.
        """
        row = act.state.provenance(key)
        method = "matchup-brief" if section.startswith("matchup:") else "section-brief"
        prov = None
        if provenance.origin_of(row) == "unknown":
            if current and ROUGH_DRAFT_MARKER in current:
                prov = provenance.record_row(
                    row, generator="claude-code", method=method,
                    text=current, event="marker-arrival")
            elif not current.strip():
                prov = provenance.commissioner_row(
                    row, method=method, event="commissioner-save")
        assist = None
        if _ai_help_present(act, league, season, issue_key, section):
            created, assist = provenance.assistance_intent(row or prov,
                                                           method=method)
            prov = prov or created
        return prov, assist

    def _changed_since_approval(s, league, season: str, issue_key: str,
                                modules: list[dict]) -> dict[str, bool]:
        """{section: True} for everything edited since it was signed off.

        Derived, not stored. This used to be a `meta` row that every
        mutating path had to remember to set and every approval had to
        remember to clear -- and a process that died between the prose
        write and that row left the Desk saying nothing had changed. Now
        it is the approval signature failing to match the text, which
        cannot be out of step with the text by construction.

        Matchup previews carry `covered_sha`: what each one said when
        Common Tactical Picture was approved over all of them. That is not
        a per-preview approval -- there is exactly one approval and it is
        CTP's -- it is a record of what that approval covered, so the card
        can say which preview moved rather than flagging all of them.
        """
        out = {m["module_key"]: True for m in modules if m.get("approval_stale")}
        week = _week_of(issue_key)
        if week is None:
            return out
        for st in s.list_matchup_states(league.slug, season, week).values():
            covered = st.get("covered_sha")
            if not covered:
                continue
            section = f"matchup:{st['slug']}"
            text = _text_of(league, season, issue_key, section) or ""
            if covered != provenance.text_sha(text):
                out[section] = True
        return out

    def _blockers(s, league, season: str, issue_key: str, modules: list[dict]) -> list[dict]:
        """What stops a publish. Only the kinds in BLOCKING_KINDS: a team
        with no public name, an empty issue, test or provisional content,
        a structured section whose data fails validation.

        This used to be every warning the assembler raised, including "not
        approved" and "included but not written", so the publish page hid
        its form behind editorial choices that were his to make. Those are
        advice now, and `review.review_signals` puts them in front of him.
        """
        from leaguepage.issue_builder import BLOCKING_KINDS

        assembled = assemble_issue(s, league, season, issue_key, week=_week_of(issue_key))
        titles = {m["module_key"]: m["title"] for m in modules}
        out = []
        # Each warning names its own module now. Matching on the displayed
        # title used to send two sections with the same name to the same
        # anchor, and pointed a custom section called "Fades" at the
        # standing Fades module's Exclude button.
        for row in assembled.get("warning_rows") or []:
            key, kind, text = row["module_key"], row["kind"], row["text"]
            if kind not in BLOCKING_KINDS:
                continue
            # A warning about the issue as a whole belongs to no section.
            # It used to fall through to the team-name anchor, which sent
            # him to the wrong end of the page.
            anchor = (f"sec-{key}" if key
                      else ("blockers" if kind == "empty-issue" else "sec-team-names"))
            if kind == "empty-section":
                text = (f"'{titles.get(key, key)}' is included but not written "
                        f"yet — write it or exclude it from this issue.")
            out.append({"text": text, "anchor": anchor, "kind": kind,
                        "module_key": key})
        return out

    def _takes_rows(league_slug: str, season: str) -> list[dict]:
        """Tracked takes with the engine's last reading attached. A receipt
        is 'ready' when the engine has leaned one way and the Commissioner
        has not yet ruled."""
        with storage() as s:
            rows = s.all_takes(league_slug, season)
        out = []
        for t in rows:
            rec = t.get("recommended_status")
            out.append({
                **t,
                "status_label": takes_mod.STATUS_LABELS.get(t["status"], t["status"]),
                "recommended_label": takes_mod.STATUS_LABELS.get(rec) if rec else None,
                "why": t.get("resolution"),
                "receipt_ready": bool(
                    rec in (takes_mod.LEANING_RIGHT, takes_mod.LEANING_WRONG,
                            takes_mod.RESOLVED_RIGHT, takes_mod.RESOLVED_WRONG)
                    and rec != t["status"]),
            })
        out.sort(key=lambda t: (not t["receipt_ready"], t["take_id"]))
        return out

    def _editor_context(league_slug: str, season: str, issue_key: str) -> dict:
        from leaguepage.ghost_briefs import brief_for_section

        league = get_league(league_slug)
        week = _week_of(issue_key)
        idir, pdir = _paths(league, season, issue_key)
        # Claude drafts waiting for an empty field become that field's text
        # before anything is read, so the boxes open already holding them.
        # Never for an issue that has gone out: published text is frozen,
        # and a field in it being empty is a decision, not a vacancy.
        with storage() as s:
            _issue = s.get_issue(league_slug, season, issue_key)
        if not (_issue and _issue.get("status") == "published"):
            _open_drafts(league, season, issue_key)
        with storage() as s:
            modules = module_states(s, league, season, issue_key, week=week)
            prose_rows = s.get_prose_state_rows(league_slug, season, issue_key)
            prose_states = {k: v["state"] for k, v in prose_rows.items()}
            issue_row = s.get_issue(league_slug, season, issue_key)
            resolved = resolve_public_names(s, league)
            blockers = _blockers(s, league, season, issue_key, modules)
            qa = pubqa.check_issue(s, league, season, issue_key, week=week)
            open_requests = s.list_rewrite_requests(league_slug, season, issue_key)
            # Repair the derived file if a crash left it behind the queue.
            _write_requests_file(s, league, season, issue_key)
            # Through the repository, because history belongs to whichever
            # store holds the prose. Asking SQLite directly was correct only
            # for as long as those were the same store.
            rev_counts = _repo().revision_counts(league_slug, season, issue_key)
            label = "preseason" if week is None else issue_key
            rankings = s.get_power_rankings(league_slug, season, label)
            board = ranking_board(s, league, season, label)
            stale = _changed_since_approval(s, league, season, issue_key,
                                            modules)
            prov_rows = s.all_prose_provenance(league_slug, season, issue_key)
            # The computed half of Weekly Hardware: decided awards and the
            # basis each was decided on. Shown as evidence, and the source
            # the generated copy is composed from, so the page computes it
            # once rather than once per use.
            evidence_rows = {}
            if any(m["module_key"] == "hardware" for m in modules):
                evidence_rows["hardware"] = section_defaults.evidence_for(
                    s, league, season, issue_key, "hardware")

            def _brief(section: str) -> dict:
                b = brief_for_section(s, league, season, issue_key, section, week)
                written_at = (prose_rows.get(section) or {}).get("updated_at")
                # `data_as_of` is the leagues-table fetched_at, which moves on
                # every sync, so this chip lit up on every section every week
                # whether or not anything relevant had changed. It is a "we
                # synced" chip, not a "this is now wrong" chip. Compare the
                # brief's own content instead: if the research behind the
                # section is byte-identical to what it was when he wrote,
                # nothing he wrote has gone stale.
                b["stale_prose"] = False
                if written_at and b.get("data_as_of") and b["data_as_of"] > written_at:
                    digest = hashlib.sha1(
                        (b.get("text") or "").encode("utf-8")).hexdigest()[:16]
                    key = (f"brief_digest:{league_slug}:{season}:{issue_key}:"
                           f"{section}")
                    seen = s.get_meta(key)
                    b["stale_prose"] = bool(seen and seen != digest)
                    if seen != digest:
                        s.set_meta(key, digest)
                return b

            # The editing payload for each matchup preview. It hangs off the
            # Common Tactical Picture card below rather than living in a
            # second top-level list, because a preview is a piece of that
            # section and never a section of its own.
            matchup_editing = {}
            if week is not None:
                for child in next((m["children"] for m in modules
                                   if m["kind"] == "ctp"), []):
                    section = child["section"]
                    rec = _get(league, season, issue_key, section)
                    text = rec.text if rec else ""
                    st = s.get_matchup_state(league_slug=league_slug, season=season,
                                             week=week, roster_ids=child["roster_ids"]) or {}
                    matchup_editing[section] = {
                        **child,
                        "text": text, "sha": _sha(text),
                        "version": rec.version if rec else None,
                        "angle": st.get("custom_angle") or st.get("selected_angle_id") or "(no angle)",
                        "brief": _brief(section),
                        "proposal": _proposal_text(league, season, issue_key, section),
                        "proposal_identical": _proposal_is_the_section(
                            league, season, issue_key, section),
                        "revisions": rev_counts.get(section, 0),
                    }
            briefs = {m["module_key"]: _brief(m["module_key"])
                      for m in modules
                      if m["kind"] in ("lowdown", "section", "power", "all-city")}
        requests_by_section: dict[str, list[dict]] = {}
        for r in open_requests:
            requests_by_section.setdefault(r["section"], []).append(r)
        for sec, me in matchup_editing.items():
            me["authority"] = _authority(prov_rows.get(sec), me["text"], "commissioner-edited",
                                         not me["text"].strip())
            me["origin"] = provenance.origin_of(prov_rows.get(sec))

        cards = []
        for m in modules:
            key, kind = m["module_key"], m["kind"]
            card = {**m, "anchor": f"sec-{key}", "editable": False,
                    "children": [{**matchup_editing[c["section"]],
                                   "requests": requests_by_section.get(c["section"], []),
                                   "changed_since_approval": bool(stale.get(c["section"]))}
                                  for c in m["children"] if c["section"] in matchup_editing],
                    "prose_state": prose_states.get(key, "generated"),
                    "requests": requests_by_section.get(key, []),
                    "revisions": rev_counts.get(key, 0), "proposal": None,
                    "blurb": None, "generated_available": False,
                    "evidence_rows": evidence_rows.get(key) or [],
                    "changed_since_approval": bool(stale.get(key)),
                    "brief": briefs.get(key)}
            if kind in EDITABLE_KINDS:
                rec = _get(league, season, issue_key, key)
                text = rec.text if (rec and rec.exists) else None
                card["editable"] = True
                card["not_written"] = not (text or "").strip()
                text = text or ""
                # The version an edit to this card must be based on. The
                # per-chunk sha below still says WHICH chunk; this says the
                # whole object has not moved underneath him.
                card["version"] = rec.version if rec else None
                card["file_sha"] = _sha(text)
                chunks = _split_chunks(text) if kind != "lowdown" else [text]
                card["chunks"] = [{"index": i, "text": c, "sha": _sha(c),
                                   "heading": _chunk_heading(c) if len(chunks) > 1 else None}
                                  for i, c in enumerate(chunks)]
                card["chunk_count"] = len(chunks)
                card["proposal"] = _proposal_text(league, season, issue_key, key)
                card["proposal_identical"] = _proposal_is_the_section(
                    league, season, issue_key, key)
                card["authority"] = _authority(prov_rows.get(key), text,
                                               card["prose_state"],
                                               card["not_written"])
                card["origin"] = provenance.origin_of(prov_rows.get(key))
                if kind == "lowdown":
                    card["generated_source"] = _read(idir / "lowdown" / "rough-lowdown.md")
            elif key in BLURB_MODULES and not (kind == "ctp" and not m["children_total"]):
                # Its body is assembled by code; this is his voice on top of
                # it. Same file, same autosave, same history as any written
                # section, so the card offers the same controls and the
                # section keeps its own readiness rules.
                rec = _get(league, season, issue_key, key)
                text = rec.text if rec else ""
                card["version"] = rec.version if rec else None
                card["blurb"] = {
                    "text": text, "sha": _sha(text),
                    "written": bool(text.strip()),
                    "proposal": _proposal_text(league, season, issue_key, key),
                    "proposal_identical": _proposal_is_the_section(
                        league, season, issue_key, key),
                }
            if kind == "ctp" and week is not None:
                # The week's CTP theme, read where the research port wrote it.
                # Private: it steers the matchup briefs and is never
                # assembled. Deliberately not `card["brief"]`, which writes
                # a digest on every GET and drives the staleness chip.
                from leaguepage import ctp_theme

                rec = ctp_theme.read(league, season, issue_key)
                planned = ctp_theme.plan_state(
                    league, season, issue_key, rec["theme"],
                    slugs={ch["slug"] for ch in (m.get("children") or [])})
                pkg = issue_dir(league, season, issue_key) / "generated" / ctp_theme.PACKAGE_NAME
                try:
                    pkg_rel = pkg.relative_to(REPO_ROOT).as_posix()
                except ValueError:
                    pkg_rel = pkg.as_posix()
                card["ctp_theme"] = {
                    **rec,
                    "recent": ctp_theme.recent(league, season, issue_key),
                    "suggestions": ctp_theme.suggestions(league, season, issue_key),
                    "planned": sorted(planned["riffs"]),
                    "stale_for": planned["stale_for"],
                    "package": pkg_rel,
                    "package_built": pkg.exists(),
                }
            if key in section_defaults.GENERATED_DEFAULTS:
                card["generated_available"] = bool(
                    section_defaults.compose(key, evidence_rows.get(key) or []))
            if kind == "power":
                card["rankings"] = rankings
                card["label"] = "preseason" if week is None else issue_key
                card["board"] = board
                # The intro is optional prose above the table. A ranking
                # typed into it prints the league twice.
                if card.get("blurb"):
                    card["blurb"]["is_ranking"] = looks_like_ranking(
                        card["blurb"]["text"])
                    card["blurb"]["proposal_is_ranking"] = looks_like_ranking(
                        card["blurb"]["proposal"])
            cards.append(card)

        from leaguepage.team_analytics import player_values
        from leaguepage.team_names import identity_rows

        with storage() as s:
            values, _stage = player_values(s, league)
            name_rows = identity_rows(s, league, player_values=values)
        for r in name_rows:
            r["neutral"] = (r["public_name"] is None
                            or bool(re.fullmatch(r"Roster \d+", r["public_name"] or "")))
        base = f"/commissioner/{league_slug}/{season}/issue/{issue_key}"
        return {
            "league": league, "season": season, "issue_key": issue_key, "week": week,
            "cards": cards, "blockers": blockers,
            "qa": qa,
            "takes_rows": _takes_rows(league_slug, season),
            "take_topics": takes_mod.TOPICS,
            "take_statuses": [(k, takes_mod.STATUS_LABELS[k])
                              for k in takes_mod.STATUS_LABELS],
            "take_horizons": list(takes_mod.HORIZON_LABELS.items()),
            "base_takes": f"/commissioner/{league_slug}/{season}/take",
            "issue_row": issue_row, "name_rows": name_rows,
            "open_request_count": len(open_requests),
            "base": base, "edit_base": f"{base}/edit",
            "production_url": PRODUCTION_URL,
        }

    def _write_requests_file(s, league, season: str, issue_key: str) -> None:
        """Regenerate REVISION_REQUESTS.md from the queue.

        DERIVED, not a second source of truth. `issue_revision_requests`
        in SQLite is authoritative for what has been asked for; this file
        exists so a local Claude Code session can read the queue without
        the Desk running. It is rewritten from the rows every time, and
        the Issue Room regenerates it on load, so a crash between the row
        and the file leaves the file stale for as long as it takes him to
        open the page -- and never makes the file the truth.
        """
        idir = issue_dir(league, season, issue_key)
        rows = s.list_rewrite_requests(league.slug, season, issue_key)
        path = idir / "REVISION_REQUESTS.md"
        if not rows:
            if path.exists():
                path.unlink()
            return
        lines = [
            f"# Pending rewrite requests — {league.display_name} {season} {issue_key}",
            "",
            "Claude Code: read `.claude/skills/my-writing-style/SKILL.md` first and",
            "follow it. For each request below, write a FULL replacement for the",
            "section to `proposals/<section>.md` inside this issue directory",
            "(matchup sections use `proposals/matchup--<slug>.md`).",
            "Do NOT edit the section files directly: the commissioner's current text",
            "is authoritative until a proposal is explicitly accepted on the Desk.",
            "Facts still come only from the issue's generated briefs and evidence.",
            "",
        ]
        for r in rows:
            lines.append(f"- [request {r['id']}] `{r['section']}`: {r['note']}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # ------------------------------------------------------------ pages

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit")
    def issue_edit(request: Request, league_slug: str, season: str, issue_key: str):
        ctx = _editor_context(league_slug, season, issue_key)
        return templates.TemplateResponse(request, "desk/editor.html", ctx)

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/full-preview")
    def full_preview(request: Request, league_slug: str, season: str, issue_key: str):
        """The issue as a reader will see it, through the reader's renderer.

        Not a Desk imitation of the public page: the same snapshot shape,
        the same `public/issue_page.html`, the same stylesheet. Assets come
        from this process rather than production so local template and CSS
        changes show up here before they ship.
        """
        from leaguepage.site_build import _issue_ctx, preview_snapshot

        league = get_league(league_slug)
        with storage() as s:
            snap = preview_snapshot(s, league, season, issue_key, week=_week_of(issue_key))
        ctx = _issue_ctx(snap, preview=True)
        return templates.TemplateResponse(request, "desk/canonical_preview.html", {
            "request": request,
            # exactly what the static build passes public/issue_page.html
            "league": league, "season": season, "issue": ctx,
            "css_name": league.slug,
            "lroot": f"{SITE_URL}/{league.slug}/",
            "asset_root": PREVIEW_ASSETS + "/",
            "team_links": {}, "team_slugs": "",
            "page_description": "", "canonical": None,
            "preview_mode": True, "current_nav": None, "comments": None,
            # ...plus the two things only a private preview has
            "preview_warnings": snap["warnings"],
            "room_base": f"/commissioner/{league_slug}/{season}/issue/{issue_key}/room",
        })

    @app.get(PREVIEW_ASSETS + "/{name}")
    def preview_asset(name: str):
        """The public site's own stylesheet and images, served to the
        private preview. The CSS is rendered from the same template the
        build writes into dist/assets, so a change to the site's styling is
        visible here before anything is published."""
        from fastapi.responses import FileResponse, Response

        from leaguepage.config import LEAGUES_BY_SLUG, STATIC_DIR
        from leaguepage.site_build import _env

        if name.endswith(".css"):
            league = LEAGUES_BY_SLUG.get(name[:-4])
            if league is None:
                return JSONResponse({"error": "unknown stylesheet"}, status_code=404)
            css = _env().get_template("public/_site_css.html").render(league=league)
            return Response(css, media_type="text/css")
        # Names are matched against the directory listing rather than joined
        # into a path: a traversal cannot name a file that is not in it.
        f = next((x for x in STATIC_DIR.iterdir()
                  if x.is_file() and x.name == name
                  and x.suffix.lower() in PREVIEW_ASSET_TYPES), None)
        if f is None:
            return JSONResponse({"error": "unknown asset"}, status_code=404)
        return FileResponse(f)

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/section-state")
    def section_state(league_slug: str, season: str, issue_key: str, section: str):
        """What is stored for one section, and the version to edit it from.

        The read half of optimistic concurrency. A page that has been open
        a while can refresh a single section without reloading, and a
        client that means to write can find out what it would be writing
        over.
        """
        league = get_league(league_slug)
        key = _key(league, season, issue_key, section)
        if key is None:
            return JSONResponse({"ok": False, "error": "unknown section"}, status_code=400)
        rec = _repo().get(key)
        return JSONResponse({"ok": True, "section": section, "exists": rec.exists,
                             "text": rec.text, "version": rec.version,
                             "sha": _sha(rec.text),
                             "content_hash": rec.content_hash,
                             "updated_at": rec.updated_at})

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/preview-section")
    def preview_section(league_slug: str, season: str, issue_key: str, section: str):
        league = get_league(league_slug)
        text = _text_of(league, season, issue_key, section)
        if text is None:
            return JSONResponse({"ok": False, "error": "no content"}, status_code=404)
        return JSONResponse({"ok": True, "html": prose.render(text)})

    # ------------------------------------------------------------ saving

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/save")
    async def editor_save(request: Request, league_slug: str, season: str, issue_key: str):
        """Save a section, or refuse because it moved.

        This is the automatic path: autosave fires while he types, from
        whichever device he happens to have open. It therefore may never
        write blind. `expected_version` says which stored version he is
        editing, and a save that does not name one is claiming the section
        does not exist yet. There is no "just overwrite it" here, because
        that is precisely how a phone replaces a laptop mid-sentence.

        `base_sha` still guards a CHUNK, which is a different question:
        the version says the object has not moved, the chunk sha says
        which piece of it this box holds.
        """
        body = await request.json()
        section = str(body.get("section") or "")
        text = str(body.get("text") or "").replace("\r\n", "\n")
        base_sha = str(body.get("base_sha") or "")
        expected = _expected(body)
        chunk_index = body.get("chunk_index")
        league = get_league(league_slug)
        key = _key(league, season, issue_key, section)
        if key is None:
            return JSONResponse({"ok": False, "error": "unknown section"}, status_code=400)
        try:
            with _editorial().action(actor=auth.actor_of(request)) as act:
                # Everything from here to the end of the block is one
                # action. The read of the current text, the decision about
                # who wrote it, the write and everything describing the
                # write see the same state, and on Postgres they commit
                # together or not at all.
                rec = act.prose.get(key)
                current = rec.text
                if chunk_index is None:
                    new_text = text
                else:
                    chunks = _split_chunks(current)
                    i = int(chunk_index)
                    if i >= len(chunks) or int(body.get("chunk_count") or 0) != len(chunks):
                        return JSONResponse({"ok": False, "error": "conflict"},
                                            status_code=409)
                    if base_sha and base_sha != _sha(chunks[i]):
                        return JSONResponse({"ok": False, "error": "conflict"},
                                            status_code=409)
                    chunks[i] = text
                    new_text = "".join(chunks)
                prov, assist = _origin_intent(act, key, league, season, issue_key,
                                              section, current)
                saved = act.save_section(
                    key, new_text, expected_version=expected,
                    prior_version=rec.version, week=_week_of(issue_key),
                    provenance_row=prov, assistance=assist)
        except prose_store.ProseConflict as exc:
            # Nothing was written, so nothing downstream of the write runs:
            # no revision, no provenance, and the approval still describes
            # the text that is actually stored.
            return _conflict(exc, section)
        if saved.version == rec.version:
            # The same bytes saved twice. Not an edit, so history, origin
            # and approval were all left exactly as they were.
            return JSONResponse({"ok": True, "sha": _sha(text), "unchanged": True,
                                 "version": saved.version})
        # Approval is not touched here and does not need to be. It carries
        # a signature over the text it approved, so this write has already
        # retired it: an approval that no longer matches what is stored is
        # not an approval of what is stored.
        return JSONResponse({"ok": True, "sha": _sha(text),
                             "file_sha": _sha(new_text), "version": saved.version,
                             "state": "commissioner-edited"})

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/approve")
    async def editor_approve(request: Request, league_slug: str, season: str, issue_key: str):
        body = await request.json()
        section = str(body.get("section") or "")
        action = str(body.get("action") or "")
        if action not in ("approve", "unapprove"):
            return JSONResponse({"ok": False, "error": "bad action"}, status_code=400)
        league = get_league(league_slug)
        m = _MATCHUP_RE.match(section)
        with storage() as s, _editorial().action(actor=auth.actor_of(request)) as act:
            # `s` is analytics: which matchups the week has, what the
            # module definitions are. `act` is everything authored. The
            # two are different questions and only one of them is a claim.
            if m:
                # A preview has no approval of its own. Common Tactical
                # Picture is what publishes, signed off once over every
                # preview it is made of; the per-preview stage word this
                # used to write was never read by anything that mattered.
                return JSONResponse({"ok": False, "error": "a matchup preview is "
                                     "approved by approving Common Tactical "
                                     "Picture"}, status_code=400)
            # Validated in both directions. Unapprove used to skip this
            # and write a row anyway, and `included` defaults to 1 in the
            # schema, so unapproving a retired key resurrected it --
            # included -- on an issue that had never carried it.
            kind = dict((k, kd) for k, _t, kd
                        in module_defs_for(
                            league, issue_key,
                            act.state.modules(league_slug, season, issue_key))
                        ).get(section)
            if kind is None:
                return JSONResponse({"ok": False, "error": "unknown section"},
                                    status_code=404)
            # Common Tactical Picture holds no prose of its own: it is
            # made of the week's matchup previews. This one click is the
            # sign-off for all of them, so the gate is that they are
            # written; asking him to approve each preview and then approve
            # the section that IS those previews was ceremony.
            if action == "approve":
                from leaguepage.issue_builder import approval_refusal

                week = _week_of(issue_key)
                kids = (matchup_children(s, league, season, issue_key, week)
                        if kind == "ctp" and week is not None else [])
                refusal = approval_refusal(
                    kind, children=kids if kind == "ctp" else None,
                    text=_text_of(league, season, issue_key, section, act.prose) or "")
                if refusal:
                    return JSONResponse({"ok": False, "error": refusal},
                                        status_code=400)
            # Sign the approval over exactly what it covers, whatever
            # kind it is. An approval that carries no signature is a
            # record that he clicked and nothing about the current text,
            # so unapprove clears it rather than leaving a bare true.
            from leaguepage.issue_builder import module_signature

            week = _week_of(issue_key)
            approving = action == "approve"
            # Read through the action, so the signature describes the
            # state this transaction is about to write into. Read
            # elsewhere, an approval can record text that a save replaced
            # between the reading and the writing.
            covered = {}
            usage = []
            if kind == "ctp" and week is not None:
                # What each preview said at the moment the one approval
                # was given, so the card can name the preview that moved.
                # Not an approval of its own.
                for child in matchup_children(s, league, season, issue_key, week):
                    text = _text_of(league, season, issue_key,
                                    child["section"], act.prose) or ""
                    covered[(week, tuple(child["roster_ids"]), child["slug"])] = (
                        provenance.text_sha(text))
                    # The repetition log. The Lab's per-preview "done" button
                    # was the only writer of it and is gone; this is the
                    # approval that actually happens, so it feeds Story
                    # Memory from every preview it covers, in the same
                    # transaction, so a bit is remembered only when the
                    # approval that spent it went through.
                    usage += [(child["slug"], k, v)
                              for k, v in _usage_of(text)]
            if approving:
                act.approve(
                    league_slug, season, issue_key, section,
                    module_signature(
                        s, league, season, issue_key, section, kind, week,
                        repo=act.prose,
                        rankings=(act.state.rankings(
                            league_slug, season,
                            "preseason" if issue_key == "draft" else issue_key)
                            if kind == "power" else None)),
                    covered=covered)
                for slug, k, v in usage:
                    act.state.log_usage(league_slug, season, week, k, v,
                                        matchup_slug=slug,
                                        note="logged on CTP approval")
            else:
                act.unapprove(league_slug, season, issue_key, section,
                              covered_weeks=list(covered))
        return JSONResponse({"ok": True, "approved": approving})

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/module")
    def editor_module(request: Request, league_slug: str, season: str,
                      issue_key: str, module_key: str = Form(...),
                      action: str = Form(...), position: str = Form("")):
        fields: dict = {}
        if action == "include":
            fields["included"] = 1
        elif action == "exclude":
            fields["included"] = 0
        elif action == "move":
            # `.lstrip("-")` accepted "--5", which then raised out of int()
            # as an unhandled 500.
            try:
                fields["position"] = int(position.strip())
            except (TypeError, ValueError):
                pass
        if fields:
            with _editorial().action(actor=auth.actor_of(request)) as act:
                act.state.set_module(league_slug, season, issue_key, module_key,
                                     **fields)
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/issue/{issue_key}/edit#sec-{module_key}",
            status_code=303)

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/custom")
    def editor_custom(request: Request, league_slug: str, season: str,
                      issue_key: str, action: str = Form("add"),
                      module_key: str = Form(""), title: str = Form("")):
        """Create or rename one special section.

        A custom section exists because he made one, which is why nothing
        creates them in advance: an issue with no custom row has no custom
        section, and a new week does not invent an empty one to ignore. The
        row IS the section, so creating it is a single insert and the prose,
        preview, history and approval machinery all work on it unchanged.

        There is no delete. Excluding a section keeps its prose and takes it
        out of the paper, which is the recoverable version of the same
        intent; a button that could silently destroy writing is not worth
        the two clicks it saves.
        """
        with _editorial().action(actor=auth.actor_of(request)) as act:
            # Choosing the key and writing the row are now one action, so
            # two clicks arriving together cannot both pick the same free
            # number and race each other into one row.
            saved = act.state.modules(league_slug, season, issue_key)
            if action == "add":
                key = next_custom_key(saved)
                # Numbered from the key it actually got. Counting existing
                # rows instead meant that reusing a freed key handed the new
                # section the wrong number and a duplicate position.
                n = _custom_index(key)
                act.state.set_module(
                    league_slug, season, issue_key, key,
                    included=1, approved=0, position=n,
                    custom_title=(title.strip() or f"{CUSTOM_DEFAULT_TITLE} {n}"))
            elif action == "rename" and is_custom_key(module_key):
                if module_key not in saved:
                    return JSONResponse({"ok": False, "error": "no such section"},
                                        status_code=404)
                act.state.set_module(
                    league_slug, season, issue_key, module_key,
                    custom_title=(title.strip() or CUSTOM_DEFAULT_TITLE))
                key = module_key
            else:
                return JSONResponse({"ok": False, "error": "bad action"},
                                    status_code=400)
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/issue/{issue_key}/edit#sec-{key}",
            status_code=303)

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/rankings")
    async def editor_rankings(request: Request, league_slug: str, season: str, issue_key: str):
        form = await request.form()
        label = str(form.get("label") or ("preseason" if _week_of(issue_key) is None else issue_key))
        entries = ranking_entries(form)
        with _editorial().action(actor=auth.actor_of(request)) as act:
            act.save_rankings(league_slug, season, label, entries)
        where = ("room#power" if form.get("back") == "room" else "edit#sec-power")
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/issue/{issue_key}/{where}",
            status_code=303)

    # ------------------------------------------------- revisions / restore

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/revisions")
    def editor_revisions(league_slug: str, season: str, issue_key: str, section: str):
        league = get_league(league_slug)
        key = _key(league, season, issue_key, section)
        if key is None:
            return JSONResponse({"ok": False, "error": "unknown section"},
                                status_code=400)
        revs = _repo().history(key, limit=15)
        return JSONResponse({"ok": True, "revisions": [
            {"id": r["id"], "created_at": r["created_at"], "source": r["source"],
             "preview": r["prior_text"][:160], "chars": len(r["prior_text"])}
            for r in revs]})

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/restore")
    async def editor_restore(request: Request, league_slug: str, season: str, issue_key: str):
        body = await request.json()
        section = str(body.get("section") or "")
        league = get_league(league_slug)
        key = _key(league, season, issue_key, section)
        if key is None:
            return JSONResponse({"ok": False, "error": "unknown section"}, status_code=400)
        try:
            with _editorial().action(actor=auth.actor_of(request)) as act:
                # The revision is read inside the action, so it cannot be
                # deleted between being chosen and being used.
                #
                # A deliberate, confirmed action rather than an autosave, so
                # the version is enforced when the page says what it was
                # looking at and falls back to the stored one when it
                # cannot. The Desk's own client always says.
                saved = act.restore(
                    key, int(body.get("revision_id") or 0),
                    expected_version=_expected(body) or act.prose.get(key).version,
                    week=_week_of(issue_key))
        except prose_store.ProseConflict as exc:
            return _conflict(exc, section)
        except prose_store.UnknownRevision:
            return JSONResponse({"ok": False, "error": "unknown revision"},
                                status_code=404)
        return JSONResponse({"ok": True, "version": saved.version})

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/reset-generated")
    async def editor_reset_generated(request: Request, league_slug: str, season: str, issue_key: str):
        """Put the generated version back, whatever generated it.

        Two kinds of generated version exist and they arrive differently.
        The Lowdown's is a Claude rough draft sitting in a file. Weekly
        Hardware's is composed from the week's decided awards at the moment
        it is asked for, because the awards are the source and a stale copy
        of them would be worse than none.

        His current text is snapshotted to History first either way. An
        override is never silently destroyed: it is one click away in the
        revision list for as long as the issue exists.

        Provenance follows the source. Text this code composed is
        deterministic in origin. A rough draft carrying the ROUGH DRAFT
        marker arrived under the Claude Code authoring contract and is AI in
        origin; a file without the marker has no known author and gets no
        claim.
        """
        body = await request.json()
        section = str(body.get("section") or "")
        if str(body.get("confirm")) != "yes":
            return JSONResponse({"ok": False, "error": "confirmation required"},
                                status_code=400)
        league = get_league(league_slug)
        idir = issue_dir(league, season, issue_key)
        key = _key(league, season, issue_key, section)
        if key is None:
            return JSONResponse({"ok": False, "error": "unknown section"}, status_code=400)
        composed = None
        try:
            with storage() as s, _editorial().action(
                    actor=auth.actor_of(request)) as act:
                # `s` is analytics: Weekly Hardware is composed from the
                # week's decided awards. `act` is where the words and the
                # research live, and both are read here so the text that
                # goes back is the text this transaction is about to
                # write, not a version something replaced in between.
                if section == "lowdown":
                    generated = act.state.research(
                        league_slug, season, issue_key, "lowdown",
                        ROUGH_LOWDOWN)
                elif section in section_defaults.GENERATED_DEFAULTS:
                    generated = composed = section_defaults.generated_md(
                        s, league, season, issue_key, section)
                else:
                    return JSONResponse(
                        {"ok": False,
                         "error": "this section has no generated version"},
                        status_code=400)
                if generated is None:
                    return JSONResponse(
                        {"ok": False, "error": "no generated draft exists"},
                        status_code=404)
                prior = act.state.provenance(key)
                prov = None
                if composed is not None:
                    prov = provenance.record_row(
                        prior, generator=provenance.DETERMINISTIC,
                        method=section_defaults.GENERATED_METHOD.get(section),
                        text=composed, event="reset-generated")
                elif ROUGH_DRAFT_MARKER in generated:
                    prov = provenance.record_row(
                        prior, generator="claude-code", method="section-brief",
                        text=generated, event="reset-generated")
                # `describe_unchanged`: this click is a claim about origin,
                # and it is true whether or not the bytes happened to move.
                act.save_section(
                    key, generated,
                    expected_version=_expected(body) or act.prose.get(key).version,
                    source="restore", state="generated", describe_unchanged=True,
                    week=_week_of(issue_key), provenance_row=prov)
        except prose_store.ProseConflict as exc:
            return _conflict(exc, section)
        return JSONResponse({"ok": True, "section": section})

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/replace-origin")
    async def editor_replace_origin(request: Request, league_slug: str, season: str,
                                    issue_key: str):
        """Replace with my copy: a deliberate change of authorship.

        The generated text goes to History and the box is cleared, so what
        he writes next is his in origin. The AI draft he is setting aside
        counts as assistance, because he read it. No similarity score can
        reach this state; only this click.
        """
        body = await request.json()
        section = str(body.get("section") or "")
        if str(body.get("confirm")) != "yes":
            return JSONResponse({"ok": False, "error": "confirmation required"},
                                status_code=400)
        league = get_league(league_slug)
        key = _key(league, season, issue_key, section)
        if key is None:
            return JSONResponse({"ok": False, "error": "unknown section"}, status_code=400)
        try:
            with _editorial().action(actor=auth.actor_of(request)) as act:
                # Reading the origin inside the action closes a race the
                # old code had: it checked with one connection and wrote
                # with another, so a concurrent save could settle origin in
                # between and this click would overwrite the answer.
                row = act.state.provenance(key)
                origin = provenance.origin_of(row)
                if origin not in ("ai", "deterministic"):
                    # Nothing has been written, so leaving the block here
                    # commits an empty transaction and changes nothing.
                    return JSONResponse({"ok": False, "error": "this section is not "
                                         "generated in origin"}, status_code=400)
                # Clearing is storing empty text, not deleting the object:
                # the section still exists, he is simply about to write it
                # himself. `describe_unchanged`, because this is a claim
                # about authorship and an already-empty box does not make
                # it less true.
                act.save_section(
                    key, "",
                    expected_version=_expected(body) or act.prose.get(key).version,
                    source="replace-with-my-copy", describe_unchanged=True,
                    week=_week_of(issue_key),
                    provenance_row=provenance.commissioner_row(
                        row, assistance="ai-writing" if origin == "ai" else None,
                        event="replace-with-my-copy"))
        except prose_store.ProseConflict as exc:
            return _conflict(exc, section)
        return JSONResponse({"ok": True, "section": section})

    # ------------------------------------------------ rewrite requests

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/request-rewrite")
    async def request_rewrite(request: Request, league_slug: str, season: str, issue_key: str):
        body = await request.json()
        section, note = str(body.get("section") or ""), str(body.get("note") or "").strip()
        if not note:
            return JSONResponse({"ok": False, "error": "note required"}, status_code=400)
        league = get_league(league_slug)
        if _section_path(league, season, issue_key, section) is None:
            return JSONResponse({"ok": False, "error": "unknown section"}, status_code=400)
        with _editorial().action(actor=auth.actor_of(request)) as act:
            rid = act.state.add_rewrite_request(league_slug, season, issue_key,
                                                section, note)
        # Outside the action on purpose: the file is DERIVED from the
        # queue, not part of it. A crash before it leaves the file stale
        # and the database right, and the next regeneration repairs it.
        # Inside, it would look like the file were being committed, which
        # neither store can do.
        with storage() as s:
            _write_requests_file(s, league, season, issue_key)
        return JSONResponse({"ok": True, "request_id": rid})

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/claude-prompt")
    def claude_prompt(league_slug: str, season: str, issue_key: str, section: str,
                      to: str = "claude"):
        """The brief for this section, addressed to one assistant.

        Both come from the same `WritingPacket`, so what Claude Code and
        ChatGPT are told about a section does not depend on which button was
        pressed. Only the envelope differs: Claude Code runs on this machine
        and is given repo-relative paths to read, which keeps the research
        private by construction; ChatGPT is a website and gets the packet
        inline, which is why the packet carries no path, no handle and no
        private note.

        Either way the answer arrives as a proposal in `proposals/`, never
        as a write to his section file. His text stays authoritative until
        he accepts it on the Desk.
        """
        from leaguepage import writing_packet as wp

        delivery = {"claude": "copy-for-claude", "chatgpt": "copy-for-chatgpt"}.get(to)
        if delivery is None:
            return JSONResponse({"ok": False, "error": "unknown assistant"},
                                status_code=400)
        league = get_league(league_slug)
        target = _section_path(league, season, issue_key, section)
        if target is None:
            return JSONResponse({"ok": False, "error": "unknown section"}, status_code=404)
        idir = issue_dir(league, season, issue_key)
        m = _MATCHUP_RE.match(section)
        with storage() as s:
            modules = {x["module_key"]: x for x in
                       module_states(s, league, season, issue_key, week=_week_of(issue_key))}
            title = None
            if m:
                for c in modules.get("ctp", {}).get("children", []):
                    if c["slug"] == m.group(1):
                        title = c["title"]
            elif section in modules:
                title = modules[section]["title"]
        # `_section_path` will happily build a path for any lowercase word,
        # so ask the issue what it actually contains before writing a prompt
        # to draft something that is not in it.
        if title is None:
            return JSONResponse({"ok": False, "error": "unknown section"}, status_code=404)
        def rel(pth: Path) -> str:
            try:
                return pth.relative_to(REPO_ROOT).as_posix()
            except ValueError:
                return pth.as_posix()
        research = (target.parent / "generated" / "AUTHORING.md" if m
                    else idir / "sections" / f"AUTHORING-{section}.md")
        with storage() as s:
            packet = wp.build(s, league, season, issue_key, section,
                              week=_week_of(issue_key), delivery=delivery)
        from leaguepage.ctp_theme import PACKAGE_NAME

        prompt = wp.handoff(packet, paths={
            "skill": WRITING_SKILL, "research": rel(research),
            "package": rel(idir / "generated" / PACKAGE_NAME) if m else None,
            "proposal": rel(_proposal_path(idir, section)), "target": rel(target),
            "marker": ROUGH_DRAFT_MARKER})
        return JSONResponse({"ok": True, "section": section, "title": title,
                             "to": to, "prompt": prompt})

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/proposal")
    async def proposal_action(request: Request, league_slug: str, season: str, issue_key: str):
        body = await request.json()
        section = str(body.get("section") or "")
        action = str(body.get("action") or "")
        league = get_league(league_slug)
        target_key = _key(league, season, issue_key, section)
        prop_key = _prop_key(league, season, issue_key, section)
        if target_key is None or prop_key is None:
            return JSONResponse({"ok": False, "error": "unknown section"}, status_code=400)
        if action not in ("accept", "discard"):
            return JSONResponse({"ok": False, "error": "bad action"}, status_code=400)
        method = ("matchup-brief" if section.startswith("matchup:")
                  else "section-brief")
        try:
            with _editorial().action(actor=auth.actor_of(request)) as act:
                proposal = act.prose.get(prop_key)
                if not proposal.exists:
                    return JSONResponse({"ok": False, "error": "no proposal"},
                                        status_code=404)
                if action == "accept":
                    # The draft marker is scaffolding, not prose: it exists
                    # so unreviewed text cannot publish. Accepting IS the
                    # review, so it comes off here rather than being left
                    # for him to delete -- which would edit the text, break
                    # the hash, and retire a provenance claim that was
                    # true. Left in, the marker also blocks approval and
                    # publication outright, so no accepted proposal could
                    # ever reach a page labelled.
                    accepted = prose.canonicalize(
                        _strip_draft_markers(proposal.text))
                    # Remember what was accepted, so the page can say so
                    # honestly for as long as it is still exactly this. The
                    # moment he edits a character the hash stops matching
                    # and the claim retires itself.
                    #
                    # A proposal can be rewritten by a second Claude run
                    # while the review page is open. If the page said which
                    # one it was reading, accepting a different one is
                    # refused rather than silently publishing text he never
                    # saw -- and now the check and the accept are one
                    # transaction, so nothing can move between them.
                    act.accept_proposal(
                        target_key, prop_key, accepted,
                        expected_version=(_expected(body)
                                          or act.prose.get(target_key).version),
                        proposal_version=_expected(body, "proposal_version"),
                        week=_week_of(issue_key),
                        provenance_row=provenance.record_row(
                            act.state.provenance(target_key),
                            generator="claude-code", method=method,
                            text=accepted, event="proposal-accept"))
                    # Accepting replaces the section outright, so whatever
                    # was approved before is gone -- and it goes on its own,
                    # because the approval signature no longer matches the
                    # text. Nothing is written here to make that true.
                else:
                    # He read it and kept his own. AI help reached the
                    # section either way, and the origin of his text is
                    # unchanged.
                    seen = _expected(body, "proposal_version")
                    if seen and seen != proposal.version:
                        return _conflict(prose_store.ProseConflict(
                            prop_key, seen, proposal.version, proposal.text), section)
                    created, assist = provenance.assistance_intent(
                        act.state.provenance(target_key), method=method)
                    act.describe(target_key, state=None, provenance_row=created,
                                 assistance=assist)
                    act.prose.delete(prop_key)
                    act.state.resolve_rewrite_requests(
                        league_slug, season, issue_key, section, "withdrawn")
        except prose_store.ProseConflict as exc:
            return _conflict(exc, section)
        # DERIVED, and deliberately outside the transaction: the requests
        # file is a convenience copy for a Claude Code session, regenerated
        # whenever the Issue Room loads. A crash before this line loses
        # nothing that is not rebuilt on the next page view.
        with storage() as s:
            _write_requests_file(s, league, season, issue_key)
        return JSONResponse({"ok": True, "action": action})

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/use-sleeper-name")
    def use_sleeper_name(request: Request, league_slug: str, season: str,
                         issue_key: str, roster_id: str = Form(...)):
        """Drop the commissioner override so this roster follows its Sleeper
        team name automatically (per-row and explicit: never bulk-destroys
        deliberate overrides)."""
        from leaguepage.team_names import sleeper_team_names

        league = get_league(league_slug)
        # `s` answers what Sleeper calls the team, which is synced cache.
        # `act` drops the override, which is his.
        with storage() as s, _editorial().action(actor=auth.actor_of(request)) as act:
            if roster_id.strip().isdigit() and sleeper_team_names(s, league).get(int(roster_id)):
                act.state.clear_team_name(league_slug, int(roster_id))
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/issue/{issue_key}/edit#sec-team-names",
            status_code=303)

    # ------------------------------------------------------------ takes

    def _take_context(league, season: str) -> dict:
        """Everything take inference needs, computed once per request."""
        from leaguepage.pubqa import _norm_tokens
        from leaguepage.site_build import _team_slugs

        with storage() as s:
            names = resolve_public_names(s, league)
            public = {rid: v["name"] or f"Roster {rid}" for rid, v in names.items()}
            slugs = _team_slugs(s, league, names)
            players: dict[str, str] = {}
            for r in s.get_rosters(league.league_id):
                for pid in (r.get("players") or []):
                    p = s.get_player(pid) or {}
                    if p.get("full_name"):
                        players.setdefault(p["full_name"],
                                           (p.get("position") or "").upper())
            drafts = s.get_drafts_for_league(league.league_id)
            if drafts:
                for p in s.get_draft_picks(drafts[0]["draft_id"]):
                    meta = p.get("metadata") or {}
                    nm = " ".join(x for x in (meta.get("first_name"),
                                              meta.get("last_name")) if x).strip()
                    if nm:
                        players.setdefault(nm, (meta.get("position") or "").upper())
            settings = (s.get_league(league.league_id) or {}).get("settings") or {}
        return {"name_tokens": {rid: _norm_tokens(nm) for rid, nm in public.items()},
                "public_names": public, "slugs": slugs,
                "player_positions": players,
                "author_roster_id": league.author_roster_id,
                "playoff_week_start": settings.get("playoff_week_start")}

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/take")
    async def track_take(request: Request, league_slug: str, season: str, issue_key: str):
        """Track this take.

        Metadata the Commissioner left blank is inferred; anything he typed
        wins. `verbatim` records whether the quote is the published text
        unchanged — a paraphrase must never be presented to a reader as a
        quotation, and the public renderer reads this flag."""
        from leaguepage import takes as takes_mod

        body = await request.json()
        quote = str(body.get("quote") or "").strip()
        if not quote:
            return JSONResponse({"ok": False, "error": "a take needs a quote"},
                                status_code=400)
        league = get_league(league_slug)
        ctx = _take_context(league, season)
        section = str(body.get("section") or "lowdown")

        # Is this the published text, unchanged? Compare against the section
        # source rather than trusting a checkbox.
        source = _text_of(league, season, issue_key, section) or ""
        verbatim = bool(quote) and " ".join(quote.split()) in " ".join(source.split())

        subject_rid = body.get("subject_roster_id")
        subject_rid = int(subject_rid) if str(subject_rid or "").isdigit() else None
        if subject_rid is None:
            inferred = takes_mod.infer_subject(
                quote, name_tokens=ctx["name_tokens"],
                public_names=ctx["public_names"], slugs=ctx["slugs"])
            subject_rid = inferred.get("subject_roster_id")
            subject_type = inferred.get("subject_type") or "league"
            # A capsule sentence names its team in the heading above it, not
            # in the sentence. Without this a take tracked straight from the
            # rankings has no subject and can never be evaluated.
            if subject_rid is None and source:
                subject_rid = takes_mod.subject_from_heading(
                    quote, source, name_tokens=ctx["name_tokens"])
                if subject_rid is not None:
                    subject_type = "team"
        else:
            subject_type = "team"
        with _editorial().action(actor=auth.actor_of(request)) as act:
            take_id = act.state.add_take(**takes_mod.take_row(
                league, season, quote=quote, issue_key=issue_key,
                section=section, week=_week_of(issue_key),
                topic=(body.get("topic") or None),
                subject_type=subject_type, subject_roster_id=subject_rid,
                subject=ctx["slugs"].get(subject_rid) if subject_rid else None,
                subject_name=ctx["public_names"].get(subject_rid) if subject_rid else None,
                confidence=(body.get("confidence") or None),
                review_after=(body.get("review_after") or None),
                verbatim=verbatim,
                # land the reader on the section the claim came from
                href=f"{season}/{issue_key}/index.html#{section}",
                note=(body.get("note") or None),
                players=takes_mod.infer_players(quote, ctx["player_positions"]),
                playoff_week_start=ctx["playoff_week_start"]))
        return JSONResponse({"ok": True, "take_id": take_id, "verbatim": verbatim})

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/take-candidates")
    def take_candidates(league_slug: str, season: str, issue_key: str):
        """Possible takes from this issue. Offers only; creates nothing."""
        import json as _json

        from leaguepage import takes as takes_mod
        from leaguepage.config import PUBLISHED_DIR
        from leaguepage.publish import snapshot_family

        league = get_league(league_slug)
        ctx = _take_context(league, season)
        family = snapshot_family(PUBLISHED_DIR, league_slug, season, issue_key)
        if family:
            snap = _json.loads(family[-1].read_text(encoding="utf-8"))
            snap["issue_key"] = issue_key
            snap.setdefault("href", f"{season}/{issue_key}/index.html")
        else:
            # Not published yet: offer candidates from the live workspace, so
            # a take can be tracked while the issue is still being written.
            with storage() as s:
                a = assemble_issue(s, league, season, issue_key,
                                   week=_week_of(issue_key))
            snap = {"issue_key": issue_key, "issue_label": issue_key,
                    "href": f"{season}/{issue_key}/index.html",
                    "sections": [{"module_key": m["module_key"], "title": m["title"],
                                  "content_md": m.get("content_md") or ""}
                                 for m in a["sections"] if m.get("content_md")]}
        with storage() as s:
            tracked = {t["quote"] for t in s.all_takes(league_slug, season)}
        cands = takes_mod.candidate_takes(
            snap, existing_quotes=tracked,
            **{k: ctx[k] for k in ("name_tokens", "public_names", "slugs",
                                   "player_positions", "author_roster_id")})
        return JSONResponse({"candidates": cands})

    @app.post("/commissioner/{league_slug}/{season}/take/{take_id}")
    async def take_action(request: Request, league_slug: str, season: str,
                          take_id: int):
        """Commissioner verdict. The engine's recommendation is untouched by
        this, so a disagreement stays visible in the ledger."""
        from leaguepage.storage import Storage as _S

        body = await request.json()
        action = str(body.get("action") or "")
        with _editorial().action(actor=auth.actor_of(request)) as act:
            # Reading the take inside the action is what makes the check
            # mean something: it used to be possible for a take to be
            # deleted between "does this belong to this league" and the
            # write that assumed it did.
            take = act.state.take(take_id)
            if not take or take["league_slug"] != league_slug:
                return JSONResponse({"ok": False, "error": "unknown take"},
                                    status_code=404)
            if action == "status":
                status = str(body.get("status") or "")
                if status not in _S.TAKE_STATUSES:
                    return JSONResponse({"ok": False, "error": "bad status"},
                                        status_code=400)
                act.state.set_take_status(take_id, status,
                                          body.get("resolution") or None)
            elif action == "public":
                act.state.set_take_public(take_id, bool(body.get("public")))
            elif action == "delete":
                act.state.delete_take(take_id)
            else:
                return JSONResponse({"ok": False, "error": "bad action"},
                                    status_code=400)
        return JSONResponse({"ok": True})

    # -------------------------------------------- publication check panel

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/qa-action")
    async def qa_action(request: Request, league_slug: str, season: str, issue_key: str):
        """Accept / Ignore one proofread suggestion.

        Accept is a LITERAL replacement of the exact text the panel showed —
        never a regenerated sentence, never a style edit. The prior text is
        snapshotted into revision history first, so the Commissioner can
        restore it from the section's own History like any other edit."""
        body = await request.json()
        action = str(body.get("action") or "")
        finding_id = str(body.get("finding_id") or "")
        league = get_league(league_slug)
        week = _week_of(issue_key)
        if action in ("ignore", "unignore"):
            with storage() as s:
                fn = pubqa.ignore_finding if action == "ignore" else pubqa.unignore_finding
                fn(s, league_slug, season, issue_key, finding_id)
            return JSONResponse({"ok": True})
        if action != "accept":
            return JSONResponse({"ok": False, "error": "bad action"}, status_code=400)

        with storage() as s:
            rep = pubqa.check_issue(s, league, season, issue_key, week=week)
            found = next((f for g in rep["groups"] for f in g["findings"]
                          if f["finding_id"] == finding_id), None)
            if not found:
                return JSONResponse({"ok": False, "error": "finding no longer present"},
                                    status_code=409)
            if not found.get("fix_from") or not found.get("fix_to"):
                return JSONResponse({"ok": False, "error": "no mechanical fix for this finding"},
                                    status_code=400)
            key = _key(league, season, issue_key, found["module_key"] or "")
            rec = _repo().get(key) if key else None
            if rec is None or not rec.exists:
                return JSONResponse({"ok": False, "error": "section not found"},
                                    status_code=404)
            if rec.text.count(found["fix_from"]) != 1:
                return JSONResponse(
                    {"ok": False, "error": "the text moved since the check ran; "
                                           "reload and try again"}, status_code=409)
            fixed = rec.text.replace(found["fix_from"], found["fix_to"], 1)
        try:
            with _editorial().action(actor=auth.actor_of(request)) as act:
                act.save_section(key, fixed, expected_version=rec.version,
                                 prior_version=rec.version,
                                 source="qa-suggestion-accepted",
                                 week=_week_of(issue_key))
        except prose_store.ProseConflict as exc:
            return _conflict(exc, found["module_key"] or "")
        return JSONResponse({"ok": True})

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/qa")
    def qa_panel(request: Request, league_slug: str, season: str, issue_key: str):
        league = get_league(league_slug)
        with storage() as s:
            rep = pubqa.check_issue(s, league, season, issue_key,
                                    week=_week_of(issue_key))
        return JSONResponse(rep)

    # ------------------------------------------------ publish / deploy


    def _add_publication_state(ctx: dict, league_slug: str, season: str,
                               issue_key: str) -> dict:
        """What is frozen, what is live, and whether the text has moved.

        One implementation for the publish screen and the Issue Room's
        publish drawer: two readings of publication state that could
        disagree is exactly the bug this project keeps fixing.
        """
        from leaguepage import publish_jobs

        ctx["job"] = publish_jobs.get_job_for(db_path_of(), league_slug,
                                              season, issue_key)
        with storage() as s:
            ctx["deploy_state"] = publish_jobs.deploy_state(s, league_slug, season, issue_key)
            ctx["published_rev"], ctx["text_changed"] = _publication_state(
                s, league_slug, season, issue_key)
            ctx["last_change"] = publish_jobs.last_public_change(s, league_slug)
            # What may not have been read. Shown once, above the publish
            # button, and never a reason the button is missing.
            from leaguepage.review import review_signals

            ctx["review"] = review_signals(s, get_league(league_slug), season,
                                           issue_key, week=_week_of(issue_key))
        ds, rev = ctx["deploy_state"], ctx["published_rev"]
        # Is what production carries the latest frozen revision?
        ctx["live"] = bool(ds and ds.get("state") in publish_jobs.LIVE_STATES and rev
                           and ds.get("revision") == rev["n"])
        ctx["live_ago"] = publish_jobs.ago(ds["at"]) if ds and ds.get("at") else None
        return ctx

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/publish")
    def publish_confirm(request: Request, league_slug: str, season: str, issue_key: str):
        ctx = _add_publication_state(_editor_context(league_slug, season, issue_key),
                                     league_slug, season, issue_key)
        return templates.TemplateResponse(request, "desk/publish_confirm.html", ctx)

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/room")
    def issue_room(request: Request, league_slug: str, season: str, issue_key: str):
        """The week's work in one place.

        The same context the long-form editor renders, the same section
        card partial, the same endpoints. What it adds is a rail, a state
        token per section, the reader's preview beside the writing, and
        publication within reach — so a week does not cost a dozen page
        loads. The old editor stays until this has run a real week.
        """
        from leaguepage import mission_control, sync_jobs

        ctx = _add_publication_state(_editor_context(league_slug, season, issue_key),
                                     league_slug, season, issue_key)
        flagged: dict[str, list[dict]] = {}
        for item in (ctx.get("review") or {}).get("items") or []:
            flagged.setdefault(item["module_key"], []).extend(item["reasons"])
        for card in ctx["cards"]:
            card["review_reasons"] = flagged.get(card["module_key"], [])
            card["state_label"], card["tone"] = _rail_state(card)
        with storage() as s:
            _hours, said = mission_control._age(s.get_meta(sync_jobs.LAST_SYNC_KEY))
            current = int(s.get_meta("current_week") or 1)
        ctx["sync_age"] = said
        # There was no week navigation anywhere in the Desk: week 2 was
        # reachable only by editing the URL. The season to date plus the
        # draft issue, which is the whole set of issues that exist.
        ctx["current_week"] = current
        ctx["issue_links"] = (
            [{"key": "draft", "label": "draft"}]
            + [{"key": f"week-{w:02d}", "label": f"wk {w}"}
               for w in range(1, current + 1)])
        ctx["room_view"] = True
        ctx["weekly"] = [c for c in ctx["cards"] if c.get("checklist")]
        ctx["admin"] = [c for c in ctx["cards"] if not c.get("checklist")]
        return templates.TemplateResponse(request, "desk/issue_room.html", ctx)

    def _publication_state(s, league_slug: str, season: str, issue_key: str):
        """(latest frozen revision or None, whether the Desk text differs
        from it). Tells the page whether the next publish is a republish,
        a no-op, or a correction that needs a note."""
        import json as _json

        from leaguepage import config as cfg
        from leaguepage.publish import snapshot_family, text_changed_since_publish

        family = snapshot_family(cfg.PUBLISHED_DIR, league_slug, season, issue_key)
        if not family:
            return None, None
        latest = _json.loads(family[-1].read_text(encoding="utf-8"))
        rev = {"n": int(latest.get("revision") or 1),
               "at": latest.get("revised_at") or latest.get("published_at") or "",
               "count": len(family), "note": latest.get("revision_note")}
        try:
            changed = text_changed_since_publish(
                s, get_league(league_slug), season, issue_key, week=_week_of(issue_key))
        except Exception:
            changed = None
        return rev, changed

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/publish-start")
    def publish_start(league_slug: str, season: str, issue_key: str,
                      mode: str = Form(...), confirm: str = Form(""),
                      confirm_deploy: str = Form(""), note: str = Form("")):
        from leaguepage import publish_jobs

        back = f"/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/publish"
        if mode not in ("local", "deploy") or confirm != "yes"                 or (mode == "deploy" and confirm_deploy != "yes"):
            return RedirectResponse(back + "?error=confirm", status_code=303)
        note = note.strip()
        with storage() as s:
            _rev, changed = _publication_state(s, league_slug, season, issue_key)
        if changed and not note:
            # Refuse before a job exists: the snapshot stage would refuse
            # anyway, but a form field is a better place to learn that.
            return RedirectResponse(back + "?error=note", status_code=303)
        publish_jobs.start_publish_job(db_path_of(), league_slug, season, issue_key, mode,
                                       note=note or None)
        return RedirectResponse(back, status_code=303)

    def db_path_of():
        # the desk's storage factory closes over its db_path; jobs need it
        with storage() as s:
            return s.db_path

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/publish-status")
    def publish_status(league_slug: str, season: str, issue_key: str):
        from leaguepage import publish_jobs

        job = publish_jobs.get_job_for(db_path_of(), league_slug, season, issue_key)
        with storage() as s:
            dstate = publish_jobs.deploy_state(s, league_slug, season, issue_key)
        payload: dict = {"deploy_state": dstate}
        if job:
            payload["job"] = {k: job[k] for k in
                              ("job_id", "mode", "state", "active", "created_at",
                               "ended_at", "stages", "production_url", "issue_url",
                               "deployment_id", "revision", "error", "error_code")}
            if job["state"] == "lost":
                # The Desk cannot say on its own what a lost job did, so it
                # goes and looks: the event log, the checkpoints, the
                # publish log and production itself. It reports; it never
                # re-runs the stage that may already have shipped.
                from leaguepage import job_recovery

                payload["recovery"] = job_recovery.probe(db_path_of(),
                                                         job["job_id"])
            # "lost" is not "failed": the worker stopped reporting, so the
            # log is the only account of how far it got, and the reader
            # needs it more here than after an ordinary failure.
            if job["state"] in ("failed", "lost"):
                try:
                    payload["log_tail"] = Path(job["log_path"]).read_text(
                        encoding="utf-8")[-3000:]
                except OSError:
                    payload["log_tail"] = "(log unavailable)"
        return JSONResponse(payload)
