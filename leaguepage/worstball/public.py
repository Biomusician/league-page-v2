"""The single canonical PUBLIC projection of a Worst Ball week (prepared, not enabled).

Everything a future /worstball/ page may show comes from `project_week`,
and nothing else: it is built by allow-list (fields are copied in by name),
never by deleting private fields from a richer object, so a new private
field can never leak by default.

Never included: Sleeper user, owner, roster or player ids; GSIS ids; source
hashes, evidence strings, run ids, raw status reasons; roster-lock captures
and proofs; forecasts, back-tests and the scoring lab; candidate rulesets or
an unapproved league config; manager handles (team names are reduced to the
part before any parenthetical). Drop counts come from FTN charting (CC-BY-SA
4.0): a public page must carry the attribution and consider share-alike.

Refuses to project a week that is not FINAL/CORRECTED or a competition whose
ruleset approval is not recorded. Nothing here builds or deploys a site:
League Page's site build does not import this module.
"""
from __future__ import annotations

import re
from decimal import Decimal

from leaguepage.worstball import products as pr

PUBLIC_STATUSES = ("FINAL", "CORRECTED")
ATTRIBUTION = ("Statistics: nflverse (CC-BY 4.0). Charting: FTN Data via nflverse (CC-BY-SA 4.0). "
               "Fantasy rosters: Sleeper.")
FORBIDDEN = re.compile(r"sleeper_id|owner_id|user_id|roster_id|gsis|00-\d{7}|run_id|sha256|fingerprint|"
                       r"evidence|forecast|candidate|lock_capture", re.I)


class NotPublishable(ValueError):
    pass


def public_name(name: str) -> str:
    return pr.default_short(name)


def _num(x) -> str:
    return pr.signed(Decimal(x)) if x is not None else "n/a"


def project_week(v: dict, config: dict) -> dict:
    """v: products.enrich(reports.week_view(...)). Returns plain JSON-able data."""
    if v["status"] not in PUBLIC_STATUSES:
        raise NotPublishable(f"week {v['week']} is {v['status']}; only FINAL or CORRECTED weeks are public")
    appr = config.get("ruleset_approval") or {}
    if not (appr.get("approved_by") and appr.get("approved_at")):
        raise NotPublishable("the ruleset has no recorded Commissioner approval")
    slug = {t["roster_id"]: re.sub(r"[^a-z0-9]+", "-", public_name(t["name"]).lower()).strip("-")
            for t in v["teams"].values()}
    teams = []
    for t in sorted(v["teams"].values(), key=lambda t: t["rank_this_week"]):
        starters = []
        for s in t["starters"]:
            if s["vacant"]:
                starters.append({"slot": s["slot"], "empty": True, "points": _num(s["points"]),
                                 "why": s.get("why", "")})
                continue
            starters.append({"slot": s["slot"], "name": s["name"], "position": s["position"],
                             "nfl_team": s["nfl_team"], "points": _num(s["points"]), "line": s.get("stat_line", ""),
                             "scoring": [{"rule": c["label"], "quantity": c["quantity"],
                                          "value": str(c["coefficient"]), "points": _num(c["points"])}
                                         for c in s["contributions"] if c["quantity"]]})
        teams.append({"team": public_name(t["name"]), "slug": slug[t["roster_id"]], "points": _num(t["points"]),
                      "result": t["result"], "rank_this_week": t["rank_this_week"],
                      "components": {k: _num(x) for k, x in t["components"].items()},
                      "starters": starters,
                      "bench": [{"name": b["name"], "position": b["position"],
                                 "points": _num(b["total"]) if b["participation"] == "PLAYED" else None,
                                 "did_not_play": b["participation"] != "PLAYED"} for b in t["bench"]]})
    out = {
        "league": config.get("name", ""), "season": v["season"], "week": v["week"], "status": v["status"],
        "ruleset": {"name": config.get("ruleset_public_name", ""), "approved_at": appr["approved_at"]},
        "matchups": [{"winner": public_name(m["winner"]["name"]), "loser": public_name(m["loser"]["name"]),
                      "tie": m["tie"], "margin": pr.unsigned(m["margin"])} for m in v["matchups"]],
        "teams": teams,
        "standings": [{"team": public_name(s["team"]), "wins": s["wins"], "losses": s["losses"], "ties": s["ties"],
                       "points_for": _num(s["pf"])} for s in v["standings"]],
        "features": list(v.get("superlatives", [])),
        "attribution": ATTRIBUTION,
    }
    assert_public(out)
    return out


def assert_public(obj, path: str = "") -> None:
    """Fail closed: a forbidden key or value pattern anywhere refuses the projection."""
    if isinstance(obj, dict):
        for k, x in obj.items():
            if FORBIDDEN.search(str(k)):
                raise NotPublishable(f"forbidden field {path}.{k}")
            assert_public(x, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, x in enumerate(obj):
            assert_public(x, f"{path}[{i}]")
    elif isinstance(obj, str) and re.search(r"\b\d{15,}\b|00-\d{7}", obj):
        raise NotPublishable(f"a long numeric or GSIS-like id at {path}")
