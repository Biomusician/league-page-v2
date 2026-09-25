"""Commissioner's Desk — private, localhost-only FastAPI app.

V1 scope: the draft-review workflow (Story Board, award nominations,
preseason Peer and Near-Peer Competition, Track-as-Take) with decisions
persisted to SQLite. Server-rendered pages, plain POST forms, no JS.

Run: .venv/Scripts/python.exe scripts/desk.py  (binds 127.0.0.1 only)
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from leaguepage.adp import load_adp_for_league
from leaguepage import auth, editorial_store, prose, prose_store
from leaguepage.config import DB_PATH, LEAGUES, TEMPLATES_DIR, get_league, week_of
from leaguepage.matchup_interest import PROMINENCE_LEVELS
from leaguepage.publish import is_published
from leaguepage.draft_analysis import analyze_league_draft
from leaguepage.draft_awards import draft_award_nominations
from leaguepage.draft_stories import draft_story_candidates
from leaguepage.editorial import load_coalitions, load_managers
from leaguepage.issue_builder import (
    BLOCKING_KINDS, assemble_issue, build_lowdown_prep, previous_ranking_label,
    ranking_board, ranking_entries, build_section_authoring, issue_dir,
    module_states, write_authoring_index,
)
from leaguepage.matchup_packet import (ROUGH_DRAFT_MARKER, READY_TO_DRAFT,
                                       compute_week, matchup_stage, week_dir)
from leaguepage.storage import Storage
from leaguepage.team_names import resolve_public_names
from leaguepage.weekly_awards import weekly_award_nominations
from leaguepage.weekly_signals import weekly_story_candidates


# Moved beside the board it labels; kept under this name for callers.
_previous_ranking_label = previous_ranking_label


_week_of = week_of      # the one parser of an issue key, under its local name


def _inbox_open_count(s: Storage, league, season: str) -> int:
    """Undecided rows on the Change Inbox, or 0 when it cannot be built.

    A stage caption is not worth taking the issue workspace down for.
    """
    from leaguepage.change_inbox import build_inbox

    try:
        return int(build_inbox(s, league, season)["open_count"])
    except Exception:                                    # noqa: BLE001
        return 0


def candidates_for(s: Storage, league, season: str, issue_key: str) -> list[dict]:
    """Story candidates for an issue (weekly or draft). Module-level so the
    sync job can refresh research with exactly the Build button's logic."""
    week = _week_of(issue_key)
    coalitions = load_coalitions()
    if week is not None:
        computed = compute_week(s, league, week)
        if not computed:
            return []
        return weekly_story_candidates(s, league, week, computed, coalitions=coalitions)
    analysis = analyze_league_draft(s, league, managers=load_managers(),
                                    adp=load_adp_for_league(league))
    if not analysis:
        return []
    return draft_story_candidates(analysis, storage=s, managers=load_managers(),
                                  coalitions=coalitions)


def awards_for(s: Storage, league, season: str, issue_key: str) -> list[dict]:
    week = _week_of(issue_key)
    if week is not None:
        ranks = {p["roster_id"]: p["rank"]
                 for p in s.get_power_rankings(league.slug, season, "preseason")
                 if p.get("rank")}
        return weekly_award_nominations(s, league, week, preseason_ranks=ranks or None)
    analysis = analyze_league_draft(s, league, managers=load_managers(),
                                    adp=load_adp_for_league(league))
    return draft_award_nominations(analysis) if analysis else []


def refresh_issue_research(s: Storage, league, season: str, issue_key: str) -> None:
    """Regenerate an issue's research layer: matchup packets, prep, section
    authoring, index. Never touches commissioner prose, approvals, decisions,
    or rankings — packet builds preserve commissioner_notes.md, and content
    files are only created when absent."""
    week = _week_of(issue_key)
    if week is not None:
        from leaguepage.matchup_packet import build_weekly_packet

        build_weekly_packet(s, league, week)
    candidates = candidates_for(s, league, season, issue_key)
    # Everything he triaged in the Change Inbox joins the candidate list, so
    # a decision made there reaches the briefs instead of stopping at a
    # stored row nothing reads.
    if week is not None:
        from leaguepage import change_inbox

        known = {c["candidate_id"] for c in candidates}
        board = change_inbox.build_inbox(s, league, season, limit=200)
        candidates += [c for c in change_inbox.as_candidates(board["items"])
                       if c["candidate_id"] not in known]
    awards = awards_for(s, league, season, issue_key)
    # The Command Brief first, so the Lowdown prep can open with its top
    # stories: one ranking, quoted in both places, instead of two lists
    # that disagree about what the week is about.
    from leaguepage.command_brief import build_command_brief, top_story_lines

    try:
        _path, brief = build_command_brief(s, league, season, issue_key,
                                           candidates=candidates)
        lead = top_story_lines(brief)
    except Exception:  # research is advisory; never fail the build on it
        lead = []
    build_lowdown_prep(s, league, season, issue_key, candidates, extra=lead)
    build_section_authoring(s, league, season, issue_key, candidates, awards)
    write_authoring_index(league, season, issue_key)


DEFAULT_PORT = 8026


def probe_health(port: int, timeout: float = 2.0) -> dict | None:
    """Return /health JSON if a Commissioner's Desk answers on this port."""
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        return data if data.get("app") == "commissioner-desk" else None
    except Exception:
        return None


def port_is_free(port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def pick_port(preferred: int = DEFAULT_PORT) -> tuple[int, str]:
    """(port, situation) where situation is 'free', 'already-running'
    (a healthy Desk owns the preferred port), or 'fallback' (a foreign
    process owns it; a nearby free port was chosen instead)."""
    if port_is_free(preferred):
        return preferred, "free"
    if probe_health(preferred):
        return preferred, "already-running"
    for candidate in range(preferred + 1, preferred + 21):
        if port_is_free(candidate):
            return candidate, "fallback"
    raise RuntimeError(f"No free port found in {preferred}-{preferred + 20}.")


def create_app(db_path: Path | str = DB_PATH) -> FastAPI:
    # docs_url/redoc_url only turn off the two HTML viewers; the schema
    # itself stayed live at /openapi.json, publishing the whole private
    # route map to anything that could reach the port. Nothing consumes it.
    app = FastAPI(title="Commissioner's Desk", docs_url=None, redoc_url=None,
                  openapi_url=None)
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    # ---- Auth and the database must be the same Supabase project ----
    # They were not, for weeks, and nothing said so. RLS was never fooled
    # -- the claim it reads is one this application asserts from its own
    # session -- but the allowlist that decides access and the accounts
    # that vouch for people sat in different projects with nothing linking
    # them, which is a question with two answers. This refuses
    # the configuration where the two halves actually meet -- a Postgres
    # backend, or sign-in switched on -- and only warns otherwise, because
    # a local filesystem Desk that signs nobody in never brings them
    # together. See leaguepage/project_check.py.
    from leaguepage import project_check

    _warning = project_check.enforce(backend=prose_store.backend_name(),
                                     auth_required=auth.auth_required())
    if _warning:
        print("WARNING: " + _warning)

    # Job history is operational, not editorial: it records what the Desk
    # did, and none of it can be reconstructed into a lost issue. So it is
    # kept for a month and for the last fifty jobs of each type, whichever
    # is more generous, and trimmed once at boot rather than on a timer.
    # A job still running is never touched.
    try:
        from leaguepage.jobs import SQLiteJobRepository

        SQLiteJobRepository(db_path).purge(keep_days=30, keep_per_type=50)
    except Exception:                                       # noqa: BLE001
        # Housekeeping must never be the reason the Desk will not start.
        pass

    # ---- central authorization -------------------------------------
    # Every route is private by default. Exemptions are listed here and
    # nowhere else, so a new route cannot be born public by accident (the
    # audit in tests/test_auth.py enumerates the app and enforces this).
    from starlette.responses import JSONResponse
    from starlette.middleware.base import BaseHTTPMiddleware

    from leaguepage import auth as authmod

    PUBLIC_PATHS = {"/health", "/login", "/auth/request", "/auth/verify",
                    "/auth/callback", "/static/sortable.js",
                    "/static/desk.js"}

    class RequireCommissioner(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            if not authmod.auth_required() or request.url.path in PUBLIC_PATHS:
                request.state.session = authmod.read_session(
                    request.cookies.get(authmod.SESSION_COOKIE))
                return await call_next(request)

            session = authmod.read_session(
                request.cookies.get(authmod.SESSION_COOKIE))
            if session is None:
                # HTML navigation gets a login page; anything else gets a
                # flat 401 so an unauthenticated fetch never sees content.
                if request.method == "GET" and "text/html" in (
                        request.headers.get("accept") or ""):
                    nxt = request.url.path
                    return RedirectResponse(f"/login?next={nxt}", status_code=303)
                return JSONResponse({"detail": "authentication required"},
                                    status_code=401)
            if request.method in ("POST", "PUT", "PATCH", "DELETE"):
                submitted = request.headers.get("x-csrf-token")
                if submitted is None:
                    # Reading the form here CONSUMES the request body, and
                    # the route downstream then sees an empty one. It does
                    # not fail: it saves the empty string and answers 303,
                    # so a hosted save would silently blank the thing being
                    # edited. Every ordinary form POST takes this path --
                    # `static/desk.js` puts the token in a hidden field and
                    # only sets the header for `fetch` -- and none of it is
                    # reachable with sign-in off, which is why nothing here
                    # ever saw it. Cache the bytes and hand them back.
                    body = await request.body()

                    async def replay() -> dict:
                        return {"type": "http.request", "body": body,
                                "more_body": False}

                    request._receive = replay
                    try:
                        form = await request.form()
                        submitted = form.get("csrf_token")
                    except Exception:
                        submitted = None
                    request._receive = replay
                if not authmod.check_csrf(session, submitted):
                    return JSONResponse({"detail": "csrf check failed"},
                                        status_code=403)
            request.state.session = session
            return await call_next(request)

    app.add_middleware(RequireCommissioner)

    from leaguepage import request_memo

    class MemoiseReads:
        """One request, one computation.

        The Issue Room computed the same week eighteen times and read
        eight thousand player rows per page, because every helper opens
        its own Storage and computes what it needs. Inside a GET the
        decorated reads compute once per distinct argument. A write never
        opens a scope: a POST that changes intent and then reads it back
        must see its own write. Pure ASGI, so it costs the request nothing
        but a context variable.
        """

        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] != "http" or scope.get("method") != "GET":
                await self.app(scope, receive, send)
                return
            token = request_memo.begin()
            try:
                await self.app(scope, receive, send)
            finally:
                request_memo.end(token)

    app.add_middleware(MemoiseReads)

    PENDING_COOKIE = "lp_pending"

    def _pending_email(request: Request) -> str:
        """The address a sign-in was started for, carried in a short-lived
        signed cookie rather than the URL: an email address does not belong
        in browser history or server access logs."""
        try:
            body = authmod.unsign(request.cookies.get(PENDING_COOKIE) or "",
                                  kind="pending")
            return body.get("email", "")
        except authmod.AuthError:
            return ""

    @app.get("/login")
    def login_page(request: Request, next: str = "/commissioner",
                   sent: int = 0, error: int = 0):
        from leaguepage import supabase_client

        return templates.TemplateResponse(request, "desk/login.html", {
            "next": next, "sent": bool(sent), "error": bool(error),
            "email": _pending_email(request),
            "otp": supabase_client.configured(),
            "mode": authmod.auth_mode()})

    @app.post("/auth/request")
    def auth_request(request: Request, email: str = Form(...),
                     next: str = Form("/commissioner")):
        """Start sign-in. With Supabase configured this emails a six-digit
        code; otherwise it falls back to a locally-signed magic link so the
        localhost Desk works with no provider at all.

        The response is identical whether or not the address is allowed — a
        stranger learns nothing about who may use this application."""
        from leaguepage import supabase_client
        from leaguepage.mailer import deliver_login_link

        client = (request.client.host if request.client else "?")
        if not authmod.rate_limited(f"login:{client}") and authmod.is_allowed(email):
            if supabase_client.configured():
                try:
                    supabase_client.send_email_otp(email)
                except supabase_client.SupabaseError as exc:
                    # logged, never surfaced: a provider error would reveal
                    # whether the address exists
                    print(f"  [auth] supabase otp failed: {exc}", flush=True)
            elif authmod.auth_required():
                # Hosted, and no OTP provider configured. The local magic
                # link is single-use only within the process that minted it
                # -- the jti set is a module dict -- so a second instance,
                # or the same one after a restart, would honour a captured
                # link again. That is acceptable on localhost, where the
                # link is written to this machine's own console, and it is
                # not acceptable on a hosted Desk. Refusing is the failure
                # that cannot be exploited.
                #
                # Logged, never surfaced: the browser gets the same reply
                # for every address, as everywhere else on this route.
                print("  [auth] refusing to mint a local magic link: auth is "
                      "required and no OTP provider is configured", flush=True)
            else:
                token = authmod.issue_login_token(email)
                base = str(request.base_url).rstrip("/")
                deliver_login_link(email, f"{base}/auth/callback"
                                          f"?token={token}&next={next}")
        resp = RedirectResponse(f"/login?sent=1&next={next}", status_code=303)
        # remember which address the code was sent to, without putting it in
        # the URL; 15 minutes matches the OTP's own lifetime
        resp.set_cookie(PENDING_COOKIE,
                        authmod.sign({"kind": "pending",
                                      "email": email.strip().lower()}, 15 * 60),
                        httponly=True, samesite="lax", path="/",
                        secure=authmod.auth_required(), max_age=15 * 60)
        return resp

    @app.post("/auth/verify")
    def auth_verify(request: Request, code: str = Form(...),
                    email: str = Form(""), next: str = Form("/commissioner")):
        """Exchange a Supabase OTP for a Commissioner session.

        Two independent gates: Supabase proves the person controls the
        mailbox, and the allowlist decides whether that person may use this
        application. A perfectly valid Supabase user who is not on the
        allowlist is refused here."""
        from leaguepage import supabase_client

        client = (request.client.host if request.client else "?")
        if authmod.rate_limited(f"verify:{client}"):
            return RedirectResponse(f"/login?error=1&next={next}", status_code=303)
        # prefer the signed pending cookie over anything the form carries
        target_email = _pending_email(request) or email
        try:
            verified = supabase_client.verify_email_otp(target_email, code)
        except supabase_client.SupabaseError:
            return RedirectResponse(f"/login?error=1&next={next}", status_code=303)
        # authorize the address SUPABASE returned, never the posted field
        if not authmod.is_allowed(verified):
            return RedirectResponse(f"/login?error=1&next={next}", status_code=303)
        target = next if next.startswith("/") and not next.startswith("//") \
            else "/commissioner"
        resp = RedirectResponse(target, status_code=303)
        resp.set_cookie(authmod.SESSION_COOKIE,
                        authmod.create_session(verified),
                        **authmod.cookie_kwargs())
        resp.delete_cookie(PENDING_COOKIE, path="/")
        return resp

    @app.get("/auth/callback")
    def auth_callback(token: str = "", next: str = "/commissioner"):
        try:
            email = authmod.consume_login_token(token)
        except authmod.AuthError:
            return RedirectResponse("/login?error=1", status_code=303)
        # only ever redirect to our own paths: no open redirect
        target = next if next.startswith("/") and not next.startswith("//") \
            else "/commissioner"
        resp = RedirectResponse(target, status_code=303)
        resp.set_cookie(authmod.SESSION_COOKIE, authmod.create_session(email),
                        **authmod.cookie_kwargs())
        return resp

    @app.post("/auth/logout")
    def auth_logout():
        resp = RedirectResponse("/login", status_code=303)
        resp.delete_cookie(authmod.SESSION_COOKIE, path="/")
        return resp

    def storage() -> Storage:
        return Storage(db_path)

    def _editorial():
        """Prose and everything describing it, under one transaction owner.

        `storage()` is still the right thing for analytics and for the
        screens that only read. This is for the routes that write words.
        """
        return editorial_store.store(db_path)

    def _draft_context(league_slug: str, season: str) -> dict:
        league = get_league(league_slug)
        managers = load_managers()
        coalitions = load_coalitions()
        with storage() as s:
            analysis = analyze_league_draft(
                s, league, managers=managers, adp=load_adp_for_league(league)
            )
            # analysis carries raw Sleeper team names; display must honor
            # commissioner overrides from the team_names table
            resolved = resolve_public_names(s, league)
            if analysis:
                # A copy, never a write: the analysis is memoised for the
                # request and every other reader of it gets the same object.
                analysis = {**analysis, "teams": [
                    {**t, "team_name": (resolved.get(t["roster_id"], {}).get("name")
                                        or t["team_name"] or f"Roster {t['roster_id']}")}
                    for t in analysis["teams"]]}
            candidates = (
                draft_story_candidates(analysis, storage=s, managers=managers, coalitions=coalitions)
                if analysis else []
            )
            story_decisions = s.get_story_decisions(league_slug, season, "draft")
            award_decisions = s.get_award_decisions(league_slug, season, "draft")
            power = s.get_power_rankings(league_slug, season, "preseason")
            takes = s.all_takes(league_slug, season)
            issue = s.get_issue(league_slug, season, "draft")
        awards = draft_award_nominations(analysis) if analysis else []
        power_by_roster = {p["roster_id"]: p for p in power}
        return {
            "league": league,
            "season": season,
            "analysis": analysis,
            "candidates": candidates,
            "story_decisions": story_decisions,
            "awards": awards,
            "award_decisions": award_decisions,
            "power_by_roster": power_by_roster,
            "takes": takes,
            "issue": issue,
        }

    @app.get("/")
    def root():
        return RedirectResponse("/commissioner", status_code=302)

    @app.get("/static/sortable.js")
    def sortable_js():
        from fastapi.responses import FileResponse

        from leaguepage.config import STATIC_DIR

        return FileResponse(STATIC_DIR / "sortable.js",
                            media_type="text/javascript")

    @app.get("/static/desk-editor.js")
    def desk_editor_js():
        """The editing behaviour both issue surfaces load. Same reasoning as
        desk.js: named explicitly rather than mounted as a directory."""
        from fastapi.responses import FileResponse

        from leaguepage.config import STATIC_DIR

        return FileResponse(STATIC_DIR / "desk-editor.js",
                            media_type="text/javascript")

    @app.get("/static/desk.js")
    def desk_js():
        """Named explicitly rather than mounted as a directory: a mount
        would serve whatever ends up in static/, and this app has exactly
        two scripts. Public because the login page loads it and it carries
        no secret -- the CSRF token reaches it from the page's meta tag."""
        from fastapi.responses import FileResponse

        from leaguepage.config import STATIC_DIR

        return FileResponse(STATIC_DIR / "desk.js",
                            media_type="text/javascript")

    @app.get("/health")
    def health():
        """Launcher readiness probe. Status facts only — no private values."""
        try:
            with storage() as s:
                leagues_loaded = sum(1 for lg in LEAGUES if s.get_league(lg.league_id))
                season = None
                for lg in LEAGUES:
                    data = s.get_league(lg.league_id) or {}
                    season = season or data.get("season")
            # Which store his words are actually in. He is about to be
            # able to edit from a phone, and "am I writing to the same
            # place I was this morning" must be answerable without reading
            # the configuration file.
            backend = prose_store.backend_name()
            prose_health = {"prose_backend": backend}
            if backend != prose_store.FILESYSTEM:
                try:
                    prose_health.update(prose_store.repository(db_path).health())
                except Exception as exc:                        # noqa: BLE001
                    # Safe facts only: never the DSN, the host or a credential.
                    prose_health.update({"reachable": False,
                                         "error": type(exc).__name__})
            # The VERDICT only. A project ref is public but it is still a
            # fact about somebody's infrastructure, and /health is the one
            # route a launcher reads without signing in.
            from leaguepage import project_check

            return {
                "status": "ok",
                "app": "commissioner-desk",
                "database": "ok",
                "supabase_projects": project_check.describe()["verdict"],
                "season": season,
                "leagues_loaded": leagues_loaded,
                "leagues_configured": len(LEAGUES),
                **prose_health,
            }
        except Exception as exc:
            return {"status": "error", "app": "commissioner-desk",
                    "error": type(exc).__name__}

    @app.post("/commissioner/sync-start")
    def sync_start():
        from leaguepage import sync_jobs

        sync_jobs.start_sync_job(db_path)
        return RedirectResponse("/commissioner", status_code=303)

    @app.get("/commissioner/sync-status")
    def sync_status():
        from leaguepage import sync_jobs

        job = sync_jobs.get_sync_job(db_path)
        return {"job": job}

    @app.get("/commissioner")
    def home(request: Request):
        from leaguepage import sync_jobs

        # One card per league. The second card this page used to carry said
        # the league's name, season and week again underneath the first, so
        # the answer to "what needs me?" arrived twice and disagreed about
        # which was the primary action. The few facts only it had — the
        # draft's own state, and the way into the standing screens — are
        # merged into the cockpit below.
        extra = {}
        with storage() as s:
            for league in LEAGUES:
                league_data = s.get_league(league.league_id) or {}
                season = str(league_data.get("season") or "")
                drafts = s.get_drafts_for_league(league.league_id)
                draft = drafts[0] if drafts else None
                picks = len(s.get_draft_picks(draft["draft_id"])) if draft else 0
                decided = len(s.get_story_decisions(league.slug, season, "draft"))
                awards_decided = len(s.get_award_decisions(league.slug, season, "draft"))
                issue = s.get_issue(league.slug, season, "draft")
                wk = int(s.get_meta("current_week") or 1)
                week_issue = s.get_issue(league.slug, season, f"week-{wk:02d}")
                extra[league.slug] = {
                    # Published is the directory's answer, everywhere.
                    "week_issue_status": (
                        "published" if is_published(league.slug, season, f"week-{wk:02d}")
                        else week_issue["status"] if week_issue else "not started"),
                    "season": season,
                    "current_week": wk,
                    "league_status": league_data.get("status"),
                    "draft_status": draft.get("status") if draft else "none",
                    "picks": picks,
                    "story_decisions": decided,
                    "award_decisions": awards_decided,
                    "issue_status": (
                        "published" if is_published(league.slug, season, "draft")
                        else issue["status"] if issue else "not started"),
                }
            last_sync = s.get_meta(sync_jobs.LAST_SYNC_KEY)
            # What to do next, computed rather than left to be inferred from
            # two status words and a pick count.
            from leaguepage.mission_control import mission_control

            control = mission_control(s, LEAGUES)
        for row in control:
            row.update(extra.get(row["league"].slug, {}))
        job = sync_jobs.get_sync_job(db_path)
        return templates.TemplateResponse(request, "desk/home.html", {
            "last_sync": last_sync, "sync_job": job, "control": control})

    # ---------------------------------------------------------- Change Inbox

    @app.get("/commissioner/inbox")
    def change_inbox_view(request: Request, league: str = ""):
        """What changed since the last reviewed sync, ranked. The Desk's
        operational home after a sync: one screen instead of five pages."""
        import time as _time

        from leaguepage import change_inbox as ci
        from leaguepage import sync_jobs

        boards, elapsed = [], {}
        route_choices = ci.ROUTE_CHOICES
        with storage() as s:
            wanted = [lg for lg in LEAGUES if not league or lg.slug == league]
            for lg in wanted:
                data = s.get_league(lg.league_id) or {}
                season = str(data.get("season") or "")
                if not season:
                    continue
                t0 = _time.monotonic()
                board = ci.build_inbox(s, lg, season)
                elapsed[lg.slug] = round(_time.monotonic() - t0, 3)
                board["league_obj"] = lg
                boards.append(board)
            last_sync = s.get_meta(sync_jobs.LAST_SYNC_KEY)
        from leaguepage.front_page import LEAD_FLOOR
        from leaguepage.significance import HISTORICAL

        return templates.TemplateResponse(request, "desk/inbox.html", {
            "boards": boards, "last_sync": last_sync, "elapsed": elapsed,
            "route_choices": route_choices,
            "surfeit_only": ci.SURFEIT_ONLY_ROUTES,
            # The feature box is offered only where the front page could
            # honour it: an item that may lead. The same floor and the
            # same horizon the page applies, so the box never promises
            # what curation then refuses.
            "lead_floor": LEAD_FLOOR, "historical": HISTORICAL})

    @app.post("/commissioner/{league_slug}/{season}/inbox/decide")
    def inbox_decide(
        request: Request, league_slug: str, season: str,
        # `decision` defaults empty: Reopen posts an empty value, which a
        # required form field reads as missing (422) before the handler
        # ever runs.
        item_id: str = Form(...), decision: str = Form(""),
        route: str = Form(""), issue_key: str = Form(...), note: str = Form(""),
        featured: str = Form(""),
    ):
        """Add to Issue / Ignore This Week / Save for Later, plus Reopen.

        These are the three values story_decisions has always carried, so an
        inbox decision is the same decision the issue builder and the briefs
        already read. An empty decision clears the row: triage with no undo
        makes a misclick permanent.

        `featured` is the one explicit front-page intent there is: it rides
        on an include and nothing else, and a matchup story cannot carry it
        because the game is on the board already."""
        if featured and item_id.startswith("story:matchup:"):
            raise HTTPException(
                400, "a matchup is on the front-page board already; feature something else")
        with _editorial().action(actor=auth.actor_of(request)) as act:
            if not decision.strip():
                # Reopen. The row goes and the item is undecided again;
                # this used to reach the store as decision="" and 500.
                act.state.clear_story_decision(
                    league=league_slug, season=season, workflow=issue_key,
                    candidate_id=item_id)
            else:
                act.state.set_story_decision(
                    league=league_slug, season=season, workflow=issue_key,
                    candidate_id=item_id, decision=decision,
                    route=route.strip() or None, note=note.strip() or None,
                    featured=(decision == "include" and bool(featured)))
        # Land back on the row just decided, not at the top of a nine-screen
        # board. The Draft Review's identical handler has always redirected
        # to an anchor (see decide_story below) and has 22 decisions in it;
        # this one has 8, all from week 1, with 54 items waiting.
        from leaguepage.change_inbox import anchor_for

        return RedirectResponse(
            f"/commissioner/inbox?league={league_slug}"
            f"#{anchor_for(league_slug, item_id)}", status_code=303)

    @app.post("/commissioner/{league_slug}/{season}/inbox/reviewed")
    def inbox_reviewed(request: Request, league_slug: str, season: str):
        """Pin the baseline forward: everything currently shown is now 'seen',
        and the next sync's inbox starts from here."""
        with _editorial().action(actor=auth.actor_of(request)) as act:
            act.state.mark_sync_reviewed(league_slug, season)
        return RedirectResponse(f"/commissioner/inbox?league={league_slug}", status_code=303)

    @app.get("/commissioner/{league_slug}/{season}/draft-review")
    def draft_review(request: Request, league_slug: str, season: str):
        ctx = _draft_context(league_slug, season)
        ctx["request"] = request
        return templates.TemplateResponse(request, "desk/draft_review.html", ctx)

    @app.post("/commissioner/{league_slug}/{season}/draft-review/story")
    def decide_story(
        request: Request, league_slug: str, season: str,
        candidate_id: str = Form(...), decision: str = Form(...), note: str = Form(""),
    ):
        with _editorial().action(actor=auth.actor_of(request)) as act:
            act.state.set_story_decision(
                league=league_slug, season=season, workflow="draft",
                candidate_id=candidate_id, decision=decision,
                note=note.strip() or None)
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/draft-review#stories", status_code=303
        )

    def _winner_roster_id(league_slug: str, winner: str | None) -> int | None:
        """The roster a typed winner names, fixed now, while the name he
        typed and the names in force are the same names: a rename later
        cannot move the award. A player, free text, or a name two teams
        share names no roster, and the text stands on its own."""
        winner = (winner or "").strip()
        if not winner:
            return None
        from leaguepage import matchup_identity
        from leaguepage.team_names import public_slugs, resolve_public_names

        league = get_league(league_slug)
        with storage() as s:
            names = resolve_public_names(s, league)
            slugs = public_slugs(s, league, names)
        plain = {rid: v["name"] for rid, v in names.items() if v.get("name")}
        # Exact forms only. The heading resolver also accepts a name he
        # extended ("Swanson's Army" for Swanson); a winner box holding a
        # player whose name starts with a team's is not that.
        rid = matchup_identity.resolve_side(winner, plain, extend=False)
        if rid is not None:
            return rid
        by_slug = [r for r, sl in slugs.items() if sl == winner.lower()]
        return by_slug[0] if len(by_slug) == 1 else None

    @app.post("/commissioner/{league_slug}/{season}/draft-review/award")
    def decide_award(
        request: Request, league_slug: str, season: str,
        award_key: str = Form(...), decision: str = Form(...),
        winner: str = Form(""), note: str = Form(""),
    ):
        with _editorial().action(actor=auth.actor_of(request)) as act:
            act.state.set_award_decision(
                league=league_slug, season=season, workflow="draft",
                award_key=award_key, decision=decision,
                winner=winner.strip() or None,
                winner_roster_id=_winner_roster_id(league_slug, winner),
                note=note.strip() or None)
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/draft-review#awards", status_code=303
        )

    @app.post("/commissioner/{league_slug}/{season}/draft-review/power")
    async def save_power(request: Request, league_slug: str, season: str):
        form = await request.form()
        entries = []
        for key, value in form.items():
            if key.startswith("rank_"):
                roster_id = int(key.removeprefix("rank_"))
                rank = int(value) if str(value).strip().isdigit() else None
                tier_raw = str(form.get(f"tier_{roster_id}", "")).strip()
                entries.append({
                    "roster_id": roster_id,
                    "rank": rank,
                    "tier": int(tier_raw) if tier_raw.isdigit() else None,
                    "note": str(form.get(f"note_{roster_id}", "")).strip() or None,
                })
        with _editorial().action(actor=auth.actor_of(request)) as act:
            act.save_rankings(league_slug, season, "preseason", entries)
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/draft-review#power", status_code=303
        )

    @app.post("/commissioner/{league_slug}/{season}/draft-review/take")
    def add_take(
        request: Request, league_slug: str, season: str,
        subject: str = Form(...), quote: str = Form(...),
        topic: str = Form(""), players: str = Form(""), confidence: str = Form(""),
    ):
        player_list = [p.strip() for p in players.split(",") if p.strip()]
        with _editorial().action(actor=auth.actor_of(request)) as act:
            act.state.add_take(
                league_slug=league_slug, season=season, week=None,
                context="draft", source="draft-review", author="commissioner",
                subject=subject.strip(), quote=quote.strip(),
                topic=topic.strip() or None, players=player_list or None,
                confidence=confidence.strip() or None)
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/draft-review#takes", status_code=303
        )

    @app.post("/commissioner/{league_slug}/{season}/draft-review/take/{take_id}/resolve")
    def resolve_take(
        request: Request, league_slug: str, season: str, take_id: int,
        status: str = Form(...), resolution: str = Form(""),
    ):
        if status == "open":
            # `resolve_take` refused this and the port does not have the
            # concept, so the refusal is stated here rather than relying
            # on a helper that no longer exists: reopening a take is the
            # verdict screen's job, not the resolution form's.
            return RedirectResponse(
                f"/commissioner/{league_slug}/{season}/draft-review#takes",
                status_code=303)
        with _editorial().action(actor=auth.actor_of(request)) as act:
            act.state.set_take_status(take_id, status,
                                      resolution.strip() or None)
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/draft-review#takes", status_code=303
        )

    # ------------------------------------------------------------------
    # Matchup Lab
    # ------------------------------------------------------------------

    def _week_board(league_slug: str, week: int):
        league = get_league(league_slug)
        with storage() as s:
            computed = compute_week(s, league, week)
        return league, computed

    def _mdir(league, season: str, week: int, slug: str) -> Path:
        """The matchup's research directory. Its draft is prose and comes
        from the repository; the generated packet beside it does not."""
        return week_dir(league, season, week) / "matchups" / slug

    def _draft_key(league, season: str, week: int, slug: str):
        return prose_store.ProseKey.matchup(league.slug, season,
                                            f"week-{week:02d}", slug)

    def _draft(league, season: str, week: int, slug: str) -> str:
        with storage() as st:
            repo = prose_store.repository(st.db_path)
        return repo.get(_draft_key(league, season, week, slug)).text

    def _pair_of(computed, slug: str) -> list[int] | None:
        """The two rosters behind a Lab URL, or None if the slug names no
        game this week. The URL keeps the slug -- it is what the queue links
        and what a bookmark holds -- and every write goes to the store under
        the roster pair, which is the identity that does not move."""
        sm = next((x for x in (computed or {}).get("scored", [])
                   if x["matchup"]["matchup_slug"] == slug), None)
        return [t["roster_id"] for t in sm["matchup"]["teams"]] if sm else None

    @app.get("/commissioner/{league_slug}/{season}/week/{week}/matchups")
    def matchup_queue(request: Request, league_slug: str, season: str, week: int):
        league, computed = _week_board(league_slug, week)
        rows = []
        if computed:
            for sm in computed["scored"]:
                slug = sm["matchup"]["matchup_slug"]
                rows.append({
                    **sm,
                    "slug": slug,
                    "stage": matchup_stage(sm["state"], _draft(league, season, week, slug)),
                    "effective_prominence": (sm["state"] or {}).get("prominence_override")
                                            or sm["recommended_prominence"],
                })
        return templates.TemplateResponse(request, "desk/matchup_queue.html", {
            "league": league, "season": season, "week": week,
            "computed": computed, "rows": rows,
        })

    @app.get("/commissioner/{league_slug}/{season}/week/{week}/matchups/{slug}")
    def matchup_detail(request: Request, league_slug: str, season: str, week: int, slug: str):
        league, computed = _week_board(league_slug, week)
        sm = next((x for x in (computed or {}).get("scored", [])
                   if x["matchup"]["matchup_slug"] == slug), None)
        draft_text = _draft(league, season, week, slug)
        with storage() as s:
            angle_decisions = s.get_story_decisions(league_slug, season, f"week-{week:02d}")
        return templates.TemplateResponse(request, "desk/matchup_detail.html", {
            "league": league, "season": season, "week": week, "slug": slug,
            "sm": sm,
            "stage": matchup_stage((sm or {}).get("state"), draft_text) if sm else None,
            "ready_to_draft": READY_TO_DRAFT,
            "draft_text": draft_text,
            "marker_present": ROUGH_DRAFT_MARKER in draft_text,
            "angle_decisions": angle_decisions,
        })

    def _back(league_slug, season, week, slug, anchor=""):
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/week/{week}/matchups/{slug}{anchor}",
            status_code=303)

    @app.post("/commissioner/{league_slug}/{season}/week/{week}/matchups/{slug}/angle")
    def matchup_angle(
        request: Request, league_slug: str, season: str, week: int, slug: str,
        angle_id: str = Form(""), action: str = Form(...),
        custom_angle: str = Form(""), note: str = Form(""),
    ):
        workflow = f"week-{week:02d}"
        _league, computed = _week_board(league_slug, week)
        pair = _pair_of(computed, slug)
        if pair is None:
            return _back(league_slug, season, week, slug)
        with _editorial().action(actor=auth.actor_of(request)) as act:
            if action == "select" and angle_id:
                # Two writes, one intent. Selecting an angle and recording
                # that the candidate was included are the same click, and
                # a preview sitting at ready-to-draft with no decision
                # behind it is how a story gets written twice.
                act.state.set_matchup(league_slug, season, week, pair, slug=slug,
                                      selected_angle_id=angle_id,
                                      custom_angle=None)
                act.state.set_story_decision(
                    league=league_slug, season=season, workflow=workflow,
                    candidate_id=angle_id, decision="include",
                    note=note.strip() or None)
            elif action in ("save", "reject") and angle_id:
                act.state.set_story_decision(
                    league=league_slug, season=season, workflow=workflow,
                    candidate_id=angle_id,
                    decision="save" if action == "save" else "ignore",
                    note=note.strip() or None)
            elif action == "custom" and custom_angle.strip():
                act.state.set_matchup(league_slug, season, week, pair, slug=slug,
                                      custom_angle=custom_angle.strip(),
                                      selected_angle_id=None)
            elif action == "note":
                act.state.set_matchup(league_slug, season, week, pair, slug=slug,
                                      angle_note=note.strip() or None)
            elif action == "stale" and angle_id:
                act.state.set_story_decision(
                    league=league_slug, season=season, workflow=workflow,
                    candidate_id=angle_id, decision="ignore",
                    note="marked stale")
        return _back(league_slug, season, week, slug, "#story")

    @app.post("/commissioner/{league_slug}/{season}/week/{week}/matchups/{slug}/prominence")
    def matchup_prominence(
        request: Request, league_slug: str, season: str, week: int, slug: str,
        prominence: str = Form(...),
    ):
        override = prominence if prominence in PROMINENCE_LEVELS else None
        _league, computed = _week_board(league_slug, week)
        pair = _pair_of(computed, slug)
        if pair is None:
            return _back(league_slug, season, week, slug)
        with _editorial().action(actor=auth.actor_of(request)) as act:
            act.state.set_matchup(league_slug, season, week, pair, slug=slug,
                                  prominence_override=override)
        return _back(league_slug, season, week, slug)

    @app.post("/commissioner/{league_slug}/{season}/week/{week}/matchups/{slug}/draft")
    def matchup_draft_save(
        request: Request, league_slug: str, season: str, week: int, slug: str,
        draft_text: str = Form(...),
    ):
        league = get_league(league_slug)
        key = _draft_key(league, season, week, slug)
        _league, computed = _week_board(league_slug, week)
        pair = _pair_of(computed, slug)
        with _editorial().action(actor=auth.actor_of(request)) as act:
            # This form has no version field and one Commissioner at a
            # keyboard, so it writes against what is stored right now. The
            # Issue Room is the surface that carries a version through.
            #
            # `state=None`: this screen has never set a prose state. The
            # stage a preview is at is read off the draft itself now, so
            # there is no second write to keep in step with this one; what
            # is pinned is the name the draft was written under.
            act.save_section(key, draft_text.replace("\r\n", "\n"),
                             expected_version=act.prose.get(key).version,
                             source="matchup-screen-save", state=None)
            if pair is not None:
                act.state.set_matchup(league_slug, season, week, pair, slug=slug)
        return _back(league_slug, season, week, slug, "#draft")

    # ------------------------------------------------------------------
    # Phase 6: Issue workspace (weekly and draft issues share these routes)
    # ------------------------------------------------------------------

    def _candidates_for(s: Storage, league, season: str, issue_key: str) -> list[dict]:
        return candidates_for(s, league, season, issue_key)

    def _awards_for(s: Storage, league, season: str, issue_key: str) -> list[dict]:
        return awards_for(s, league, season, issue_key)

    def _workspace_context(league_slug: str, season: str, issue_key: str) -> dict:
        league = get_league(league_slug)
        week = _week_of(issue_key)
        with storage() as s:
            candidates = _candidates_for(s, league, season, issue_key)
            decisions = s.get_story_decisions(league_slug, season, issue_key)
            awards = _awards_for(s, league, season, issue_key)
            award_decisions = s.get_award_decisions(league_slug, season, issue_key)
            modules = module_states(s, league, season, issue_key, week=week)
            issue_row = s.get_issue(league_slug, season, issue_key)
            resolved = resolve_public_names(s, league)
            inbox_open = _inbox_open_count(s, league, season)
            try:
                assembled = assemble_issue(s, league, season, issue_key, week=week)
                warnings = assembled["warnings"]
                blocking = [w["text"] for w in assembled["warning_rows"]
                            if w["kind"] in BLOCKING_KINDS]
            except Exception as exc:  # assembly itself should not 500 the desk
                assembled, warnings = None, [str(exc)]
                blocking = list(warnings)
        unresolved = [rid for rid, v in resolved.items() if v["name"] is None]
        decided_awards = sum(1 for d in award_decisions.values()
                             if d["decision"] in ("awarded", "manual"))
        lowdown = next((m for m in modules if m["module_key"] == "lowdown"), None)
        ctp = next((m for m in modules if m["module_key"] == "ctp"), None)
        stages = [
            ("DATA", "ready" if candidates or week is None else "not ready",
             f"/commissioner/{league_slug}/{season}/issue/{issue_key}"),
            # The Story Board used to live here. It wrote the same three
            # values to the same story_decisions table through the same
            # transaction as the Change Inbox, offered the same nine routes,
            # and showed a strict subset of the same items: measured on the
            # live data its only exclusive rows were the four the Inbox
            # deliberately drops because the snapshot diff covers them
            # better. Triage has one surface now.
            # Counted from the board this links to, not from the
            # candidate list. The stage kept rendering the length of
            # `candidates` after the link moved to the Inbox, so it
            # described a page nobody could open: 16 against 18 rendered
            # rows on Disco, 31 against 40 on The Surfeit. The "selected"
            # half read from story_decisions and tracked correctly, which
            # made one number right and the one beside it wrong.
            ("STORIES", f"{inbox_open} open in the inbox, "
                        f"{sum(1 for d in decisions.values() if d['decision'] == 'include')} included",
             f"/commissioner/inbox?league={league_slug}"),
            ("MATCHUPS", (ctp["detail"] if ctp and week is not None else "n/a"),
             f"/commissioner/{league_slug}/{season}/week/{week}/matchups" if week else None),
            ("AWARDS", f"{decided_awards} decided of "
                       f"{sum(1 for a in awards if a['nominees'])} with nominees",
             f"/commissioner/{league_slug}/{season}/issue/{issue_key}/awards"),
            ("LOWDOWN", lowdown["status"] if lowdown else "n/a",
             f"/commissioner/{league_slug}/{season}/issue/{issue_key}/lowdown"),
            ("ISSUE", f"{len(blocking)} blocking warning(s)" if blocking
                      else (f"{len(warnings)} warning(s)" if warnings else "assembles clean"),
             f"/commissioner/{league_slug}/{season}/issue/{issue_key}/builder"),
            ("PUBLISH", ("published" if is_published(league_slug, season, issue_key)
                         else (issue_row or {}).get("status") or "not started"),
             f"/commissioner/{league_slug}/{season}/issue/{issue_key}/builder"),
        ]
        return {
            "league": league, "season": season, "issue_key": issue_key, "week": week,
            "stages": stages, "candidates": candidates, "decisions": decisions,
            "awards": awards, "award_decisions": award_decisions,
            "modules": modules, "warnings": warnings, "blocking": blocking,
            "issue_row": issue_row,
            "resolved": resolved, "unresolved": unresolved,
        }

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}")
    def issue_workspace(request: Request, league_slug: str, season: str, issue_key: str):
        ctx = _workspace_context(league_slug, season, issue_key)
        return templates.TemplateResponse(request, "desk/workspace.html", ctx)

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/build")
    def issue_build(league_slug: str, season: str, issue_key: str):
        league = get_league(league_slug)
        with storage() as s:
            refresh_issue_research(s, league, season, issue_key)
            if not s.get_issue(league_slug, season, issue_key):
                s.set_issue_status(league_slug=league_slug, season=season,
                                   issue_key=issue_key, status="generated")
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/issue/{issue_key}", status_code=303)

    @app.post("/commissioner/{league_slug}/{season}/team-names")
    async def set_team_names(request: Request, league_slug: str, season: str):
        form = await request.form()
        back = str(form.get("back") or f"/commissioner/{league_slug}/{season}/issue/draft")
        with _editorial().action(actor=auth.actor_of(request)) as act:
            # One click renames as many teams as the form carries, so it is
            # one transaction: half a rename is not a state he asked for.
            for key, value in form.items():
                if key.startswith("name_") and str(value).strip():
                    act.state.set_team_name(
                        league_slug, int(key.removeprefix("name_")), str(value))
        return RedirectResponse(back, status_code=303)

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/theme")
    def set_theme(request: Request, league_slug: str, season: str,
                  issue_key: str, theme: str = Form("")):
        with _editorial().action(actor=auth.actor_of(request)) as act:
            act.state.set_issue(league_slug, season, issue_key,
                                theme=theme.strip() or None)
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/issue/{issue_key}", status_code=303)

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/ctp-theme")
    def set_ctp_theme(request: Request, league_slug: str, season: str,
                      issue_key: str, ctp_theme: str = Form(""),
                      ctp_guidance: str = Form(""), back: str = Form("")):
        """The week's CTP theme: set once, and every matchup brief carries it.

        Separate from `set_theme` on purpose. That is the issue-wide gimmick
        steering the Lowdown and section briefs; this is private guidance
        for the matchup package, stored as a research artifact, which is
        what keeps it off the page and off the schema.
        """
        from leaguepage import ctp_theme as ct

        import re as _re

        league = get_league(league_slug)
        # Canonical keys only. `week-3` would save under one directory and
        # refresh the briefs of `week-03`; a season of `..` would put a
        # private file outside the gitignored editorial tree.
        week = _week_of(issue_key)
        if (week is None or issue_key != f"week-{week:02d}"
                or not _re.fullmatch(r"[0-9]{4}", season)):
            return JSONResponse({"ok": False, "error": "only a weekly issue "
                                 "has matchups, so only a weekly issue has "
                                 "a CTP theme"}, status_code=400)
        body = ct.render(ctp_theme, ctp_guidance)
        with _editorial().action(actor=auth.actor_of(request)) as act:
            act.state.set_research(league_slug, season, issue_key, ct.SCOPE,
                                   ct.THEME_NAME, body)
        # The briefs are recomputable research, rewritten after the save
        # commits: only the delimited theme block in each generated brief
        # changes, so the next brief Claude reads carries it without a
        # packet rebuild. Commissioner prose is never opened.
        ct.refresh_briefs(league, season, week, record=ct.parse(body))
        where = "room#ctp" if back == "room" else "edit#sec-ctp"
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/issue/{issue_key}/{where}",
            status_code=303)

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/brief")
    def command_brief(request: Request, league_slug: str, season: str, issue_key: str):
        """The Editorial Command Brief, rebuilt on every open so it is never
        a stale file about a league that has moved on."""
        import markdown as md

        from leaguepage.command_brief import build_command_brief

        league = get_league(league_slug)
        with storage() as s:
            candidates = _candidates_for(s, league, season, issue_key)
            path, _data = build_command_brief(s, league, season, issue_key,
                                              candidates=candidates)
        html = md.markdown(path.read_text(encoding="utf-8"), extensions=["tables"])
        return templates.TemplateResponse(request, "desk/review.html", {
            "league": league, "season": season, "issue_key": issue_key,
            "packet_html": html, "packet_path": path.as_posix(),
            "page_title": "Editorial Command Brief",
        })

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/review")
    def review_packet(request: Request, league_slug: str, season: str, issue_key: str):
        import markdown as md

        from leaguepage.review_packet import packet_path, review_packet_text

        league = get_league(league_slug)
        with storage() as s:
            candidates = _candidates_for(s, league, season, issue_key)
            awards = _awards_for(s, league, season, issue_key)
            # Rendered, not written. Opening this page used to rewrite a
            # git-tracked file in the issue directory, so reading the
            # review dirtied the working tree.
            text = review_packet_text(s, league, season, issue_key,
                                      awards=awards, candidates=candidates)
        path = packet_path(league, season, issue_key)
        # Not prose.render: this is a generated report, hard-wrapped for a
        # diff, and honoring its line breaks would only make it ragged.
        html = md.markdown(text, extensions=["tables"])
        on_disk = path.read_text(encoding="utf-8") if path.exists() else None
        return templates.TemplateResponse(request, "desk/review.html", {
            "league": league, "season": season, "issue_key": issue_key,
            "packet_html": html, "packet_path": path.as_posix(),
            "packet_saved": on_disk == text, "packet_exists": on_disk is not None,
        })

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/review/save")
    def review_packet_save(league_slug: str, season: str, issue_key: str):
        """Write the packet into the issue directory, because he asked.

        A Claude Code authoring session reads this file, so writing it has
        to stay possible; it just stopped happening as a side effect of
        looking at the page."""
        from leaguepage.review_packet import build_review_packet

        league = get_league(league_slug)
        with storage() as s:
            build_review_packet(
                s, league, season, issue_key,
                awards=_awards_for(s, league, season, issue_key),
                candidates=_candidates_for(s, league, season, issue_key))
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/issue/{issue_key}/review",
            status_code=303)

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/awards")
    def awards_board(request: Request, league_slug: str, season: str, issue_key: str):
        ctx = _workspace_context(league_slug, season, issue_key)
        slate = {"strong": [], "possible": [], "none": []}
        for aw in ctx["awards"]:
            slate[aw.get("slate") or ("possible" if aw["nominees"] else "none")].append(aw["award_name"])
        ctx["slate"] = slate
        return templates.TemplateResponse(request, "desk/awards.html", ctx)

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/awards")
    def award_decide(
        request: Request, league_slug: str, season: str, issue_key: str,
        award_key: str = Form(...), decision: str = Form(...),
        winner: str = Form(""), note: str = Form(""),
    ):
        with _editorial().action(actor=auth.actor_of(request)) as act:
            act.state.set_award_decision(
                league=league_slug, season=season, workflow=issue_key,
                award_key=award_key, decision=decision,
                winner=winner.strip() or None,
                winner_roster_id=_winner_roster_id(league_slug, winner),
                note=note.strip() or None)
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/issue/{issue_key}/awards", status_code=303)

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/lowdown")
    def lowdown_screen(request: Request, league_slug: str, season: str, issue_key: str):
        league = get_league(league_slug)
        idir = issue_dir(league, season, issue_key)
        files = {}
        # Everything here but the Lowdown itself is research that Claude
        # Code leaves on disk for him to read; only the last one is prose.
        for name in ("PREP.md", "AUTHORING.md", "themes.md", "outline.md",
                     "rough-lowdown.md"):
            p = idir / "lowdown" / name
            files[name] = p.read_text(encoding="utf-8") if p.exists() else None
        with storage() as s:
            lowdown = prose_store.repository(s.db_path).get(
                prose_store.ProseKey.section(league_slug, season, issue_key, "lowdown"))
        files["lowdown.md"] = lowdown.text if lowdown.exists else None
        ctx = _workspace_context(league_slug, season, issue_key)
        ctx["files"] = files
        ctx["lowdown_dir"] = (idir / "lowdown").as_posix()
        return templates.TemplateResponse(request, "desk/lowdown.html", ctx)

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/lowdown")
    def lowdown_save(
        request: Request, league_slug: str, season: str, issue_key: str,
        lowdown_text: str = Form(""), action: str = Form("save"),
    ):
        get_league(league_slug)   # 404s an unknown league before writing
        key = prose_store.ProseKey.section(league_slug, season, issue_key, "lowdown")
        back = RedirectResponse(
            f"/commissioner/{league_slug}/{season}/issue/{issue_key}/lowdown",
            status_code=303)
        if action == "save" and lowdown_text.strip():
            with _editorial().action(actor=auth.actor_of(request)) as act:
                # `state=None`: this screen has never set a prose state and
                # the Issue Room is the surface that owns that idea.
                act.save_section(key, lowdown_text.replace("\r\n", "\n"),
                                 expected_version=act.prose.get(key).version,
                                 source="lowdown-screen-save", state=None)
            return back
        # `s` for the module kinds, which are definitions; `act` for
        # reading the text and writing the claim about it, so the
        # signature cannot describe a version a save replaced in between.
        with storage() as s, _editorial().action(actor=auth.actor_of(request)) as act:
            if action == "approve":
                text = act.prose.get(key).text
                if text and ROUGH_DRAFT_MARKER not in text:
                    act.approve(league_slug, season, issue_key, "lowdown",
                                _approval_signature(s, league_slug, season,
                                                    issue_key, "lowdown", act))
            elif action == "unapprove":
                act.unapprove(league_slug, season, issue_key, "lowdown")
        return back

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/builder")
    def issue_builder_screen(request: Request, league_slug: str, season: str,
                             issue_key: str, refused: str = ""):
        ctx = _workspace_context(league_slug, season, issue_key)
        ctx["refused"] = refused
        return templates.TemplateResponse(request, "desk/builder.html", ctx)

    def _approval_signature(s, league_slug: str, season: str, issue_key: str,
                            module_key: str, act=None) -> str:
        """What this module says right now, as the approval will record it.

        Three screens can approve -- the editor, the Lowdown page and the
        builder -- and an approval that records no signature is a record
        that he clicked rather than a claim about the text. One helper so
        they cannot drift.

        With an action, the prose and the rankings are read through it, so
        the signature describes the state the approval is about to be
        written into. Without one, this is a fresh read and fine for a
        screen that is only displaying something.
        """
        from leaguepage.issue_builder import module_signature, module_states

        league = get_league(league_slug)
        week = _week_of(issue_key)
        kinds = {m["module_key"]: m["kind"]
                 for m in module_states(s, league, season, issue_key, week=week)}
        kind = kinds.get(module_key, "section")
        label = "preseason" if issue_key == "draft" else issue_key
        return module_signature(
            s, league, season, issue_key, module_key, kind, week,
            repo=act.prose if act is not None else None,
            rankings=(act.state.rankings(league_slug, season, label)
                      if act is not None and kind == "power" else None))

    def _approval_refusal(s, league_slug: str, season: str, issue_key: str,
                          module_key: str, act) -> str:
        """Why this module cannot be approved from here, or "".

        The gate lives in `issue_builder` so the editor and this screen ask
        the same question; what differs is only how each one reads the text
        it is judging.
        """
        from leaguepage import prose_store
        from leaguepage.issue_builder import (
            approval_refusal, matchup_children, module_states)

        league = get_league(league_slug)
        week = _week_of(issue_key)
        kind = {m["module_key"]: m["kind"]
                for m in module_states(s, league, season, issue_key, week=week)
                }.get(module_key, "section")
        kids = (matchup_children(s, league, season, issue_key, week)
                if kind == "ctp" and week is not None else None)
        text = ""
        try:
            rec = act.prose.get(prose_store.ProseKey.for_section(
                league.slug, season, issue_key, module_key))
            text = rec.text if rec.exists else ""
        except prose_store.ProseError:
            text = ""
        return approval_refusal(kind, children=kids, text=text) or ""

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/builder/module")
    def issue_module_update(
        request: Request, league_slug: str, season: str, issue_key: str,
        module_key: str = Form(...), action: str = Form(...),
        position: str = Form(""), custom_title: str = Form(""),
    ):
        fields: dict = {}
        if action == "include":
            fields["included"] = 1
        elif action == "exclude":
            fields["included"] = 0
        elif action == "approve":
            fields["approved"] = 1
        elif action == "unapprove":
            fields["approved"] = 0
            fields["approved_sha"] = None
        elif action == "retitle":
            fields["custom_title"] = custom_title.strip() or None
        elif action == "move" and position.strip().lstrip("-").isdigit():
            fields["position"] = int(position)
        refused = ""
        if fields:
            with storage() as s, _editorial().action(actor=auth.actor_of(request)) as act:
                if action == "approve":
                    # The same gates the long-form editor applies. This
                    # screen used to apply none of them and still write a
                    # signature, so an empty or ROUGH-DRAFT-marked section
                    # could be signed into the record from here and read
                    # as audited afterwards. Asked inside the action, so
                    # the text it judges is the text a signature would
                    # cover; refused, nothing is written at all.
                    refused = _approval_refusal(s, league_slug, season, issue_key,
                                                module_key, act)
                    if not refused:
                        fields["approved_sha"] = _approval_signature(
                            s, league_slug, season, issue_key, module_key, act)
                if not refused:
                    act.state.set_module(league_slug, season, issue_key, module_key,
                                         **fields)
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/issue/{issue_key}/builder"
            + (f"?refused={quote(refused)}" if refused else ""), status_code=303)

    @app.get("/commissioner/{league_slug}/{season}/issue/{issue_key}/preview")
    def issue_preview(request: Request, league_slug: str, season: str, issue_key: str):
        league = get_league(league_slug)
        with storage() as s:
            assembled = assemble_issue(s, league, season, issue_key, week=_week_of(issue_key))
        sections = [
            {"title": x["title"],
             "html": prose.render(x["content_md"])
             if x.get("content_md") else "<p><i>(no content)</i></p>",
             "approved": x["approved"]}
            for x in assembled["sections"] if x["kind"] != "auto"
        ]
        return templates.TemplateResponse(request, "desk/preview.html", {
            "league": league, "season": season, "issue_key": issue_key,
            "sections": sections, "warnings": assembled["warnings"],
        })

    @app.post("/commissioner/{league_slug}/{season}/issue/{issue_key}/publish")
    def issue_publish(league_slug: str, season: str, issue_key: str):
        from leaguepage import publish_jobs
        from leaguepage.publish import PublishError, publish_assembled_issue

        league = get_league(league_slug)
        with storage() as s:
            # The one caller that did not go through the job table, so it
            # could run beside a publish job for the same issue. The atomic
            # write means the loser of that race raises rather than
            # corrupts, but a second publish of a week already in flight is
            # not something to start at all.
            live = publish_jobs.get_job_for(s.db_path, league_slug, season, issue_key)
            if live and live.get("active"):
                return RedirectResponse(
                    f"/commissioner/{league_slug}/{season}/issue/{issue_key}/edit/publish",
                    status_code=303)
            try:
                publish_assembled_issue(s, league, season, issue_key, week=_week_of(issue_key))
            except PublishError:
                return RedirectResponse(
                    f"/commissioner/{league_slug}/{season}/issue/{issue_key}/builder",
                    status_code=303)
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/issue/{issue_key}", status_code=303)

    @app.get("/commissioner/{league_slug}/{season}/rankings/{label}")
    def rankings_screen(request: Request, league_slug: str, season: str, label: str):
        """The same editor the Issue Room's power card shows, on its own page.

        One board, one table, one save. This page stays because the
        preseason board has no weekly issue of its own and links to it
        exist; for a week it points at the room, where the section is.
        """
        league = get_league(league_slug)
        with storage() as s:
            board = ranking_board(s, league, season, label)
        room = (f"/commissioner/{league_slug}/{season}/issue/{label}/room"
                if week_of(label) is not None else None)
        return templates.TemplateResponse(request, "desk/rankings.html", {
            "league": league, "season": season, "label": label, "board": board,
            "issue_room": room,
        })

    @app.post("/commissioner/{league_slug}/{season}/rankings/{label}")
    async def rankings_save(request: Request, league_slug: str, season: str, label: str):
        form = await request.form()
        entries = ranking_entries(form)
        with _editorial().action(actor=auth.actor_of(request)) as act:
            act.save_rankings(league_slug, season, label, entries)
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/rankings/{label}", status_code=303)

    @app.get("/commissioner/{league_slug}/{season}/false-assumptions")
    def false_assumptions(request: Request, league_slug: str, season: str):
        league = get_league(league_slug)
        with storage() as s:
            takes = s.all_takes(league_slug, season)
        return templates.TemplateResponse(request, "desk/false_assumptions.html", {
            "league": league, "season": season, "takes": takes,
        })

    @app.post("/commissioner/{league_slug}/{season}/false-assumptions/{take_id}")
    def false_assumption_decide(
        request: Request, league_slug: str, season: str, take_id: int,
        action: str = Form(...), resolution: str = Form(""), issue_key: str = Form(""),
    ):
        # `validated` and `retired` are the pre-lifecycle spellings that
        # migration 0003 rewrote in the data. Storage's alias map has been
        # translating them ever since; naming the current statuses here
        # means the route says what the ledger says.
        verdicts = {"too_early": "too_early", "validate": "resolved_right",
                    "retire": "void"}
        with _editorial().action(actor=auth.actor_of(request)) as act:
            if action == "use" and issue_key:
                act.state.set_story_decision(
                    league=league_slug, season=season, workflow=issue_key,
                    candidate_id=f"story:take:{take_id}", decision="include",
                    route="false-assumptions",
                    note="commissioner: use as False Assumption")
            elif action in verdicts:
                act.state.set_take_status(take_id, verdicts[action],
                                          resolution.strip() or None)
            # "ignore" records nothing — the take stays untouched
        return RedirectResponse(
            f"/commissioner/{league_slug}/{season}/false-assumptions", status_code=303)

    @app.post("/commissioner/{league_slug}/{season}/week/{week}/matchups/{slug}/revision")
    def matchup_revision(
        request: Request, league_slug: str, season: str, week: int, slug: str,
        request_type: str = Form(...), detail: str = Form(""),
    ):
        _league, computed = _week_board(league_slug, week)
        pair = _pair_of(computed, slug)
        if pair is None:
            return _back(league_slug, season, week, slug, "#draft")
        with _editorial().action(actor=auth.actor_of(request)) as act:
            # Read-modify-write on a list, so the read has to be inside
            # the same transaction as the write. Two requests filed at
            # once used to be able to lose one.
            state = act.state.matchup(league_slug, season, week, pair) or {}
            existing = state.get("revision_requests")
            reqs = (json.loads(existing) if isinstance(existing, str)
                    else list(existing or []))
            entry = request_type + (f": {detail.strip()}" if detail.strip() else "")
            reqs.append(entry)
            act.state.set_matchup(league_slug, season, week, pair, slug=slug,
                                  revision_requests=reqs)
        return _back(league_slug, season, week, slug, "#draft")

    from leaguepage.desk_editor import register_editor
    from leaguepage.desk_site import register_site

    register_editor(app, storage, templates)
    # Site-wide surfaces: the About page's copy and the Force Flow review
    # queue. Neither is weekly editorial, and neither can block an issue.
    register_site(app, storage, templates)

    return app
