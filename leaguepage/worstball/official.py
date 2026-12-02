"""Official competition configs: validation before anything is registered.

A shadow config may be loose; an OFFICIAL one must state every essential
explicitly, and `validate` returns every problem at once (an empty list
means it may be initialized). Nothing here registers a league or touches
the network; scripts/init_worstball_competition.py calls `validate` and
only then `competition.ensure_competition`.

Essentials (tranche-2 brief): explicit Sleeper league id (not Disco's or
The Surfeit's), an approved ruleset pinned by fingerprint, certified
snapshot locks, a monotone lineup objective, a stated vacancy policy,
roster limits, a settlement window, a playoff format, and no starting stake
in official scores.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from leaguepage import config as lp_config
from leaguepage.worstball import lineup as lu
from leaguepage.worstball import rules

PROFILES = ("CORE", "CHARTED")
POSITIONS = ("QB", "RB", "WR", "TE", "K", "DEF")
VACANCY_POLICIES = ("A", "B", "C", "D", "G")
PLACEHOLDER = "REPLACE"
FORBIDDEN_KEYS = ("owner_id", "user_id", "owners", "users", "handles", "starting_stake")


def _rounds(teams: int) -> int:
    n, r = 1, 0
    while n < teams:
        n, r = n * 2, r + 1
    return r


def validate(cfg: dict) -> list[str]:
    errs = []
    need = ("competition_id", "label", "name", "season", "sleeper", "ruleset", "ruleset_approval", "profile",
            "lineup", "slot_eligibility", "roster", "lock_policy", "lineup_objective", "vacancy",
            "settlement_hours", "regular_season_weeks", "median_game", "playoffs")
    for k in need:
        if k not in cfg:
            errs.append(f"missing {k}")
    if errs:
        return errs
    if cfg["label"] != "OFFICIAL":
        errs.append("label must be OFFICIAL (a shadow league uses its own config)")
    for k in FORBIDDEN_KEYS:
        if _has_key(cfg, k):
            errs.append(f"config must not contain {k!r}")
    season = cfg["season"]
    if not isinstance(season, int):
        errs.append("season must be an integer year")
    sl = cfg["sleeper"]
    lid = str(sl.get("league_id") or "")
    if not lid or PLACEHOLDER in lid or not lid.isdigit():
        errs.append("sleeper.league_id must be the real numeric Sleeper league id")
    elif lid in lp_config.LEAGUES_BY_ID:
        errs.append("sleeper.league_id belongs to a League Page league (Disco/Surfeit); Worst Ball must use its own")
    if str(sl.get("season")) != str(season):
        errs.append("sleeper.season must equal season")
    if not isinstance(sl.get("total_rosters"), int) or not 4 <= sl["total_rosters"] <= 32:
        errs.append("sleeper.total_rosters must be an integer team count")
    try:
        rs = rules.load_ruleset(cfg["ruleset"])
    except (OSError, ValueError, KeyError) as e:
        errs.append(f"ruleset {cfg['ruleset']!r} does not load: {e}")
        rs = None
    appr = cfg["ruleset_approval"] or {}
    if not appr.get("approved_by") or not appr.get("approved_at"):
        errs.append("ruleset_approval needs approved_by and approved_at: the Commissioner has not approved a ruleset")
    if rs is not None and appr.get("ruleset_fingerprint") != rs.fingerprint:
        errs.append(f"ruleset_approval.ruleset_fingerprint must equal the ruleset's fingerprint {rs.fingerprint}")
    if cfg["profile"] not in PROFILES:
        errs.append(f"profile must be one of {PROFILES}")
    elig = cfg["slot_eligibility"]
    if not cfg["lineup"]:
        errs.append("lineup must have at least one slot")
    for slot in cfg["lineup"]:
        if slot not in elig:
            errs.append(f"lineup slot {slot} has no eligibility rule")
        elif not elig[slot] or set(elig[slot]) - set(POSITIONS):
            errs.append(f"slot {slot} eligibility {elig[slot]} must name positions from {POSITIONS}")
    roster = cfg["roster"]
    if not isinstance(roster.get("bench"), int) or roster["bench"] < 0:
        errs.append("roster.bench must be a non-negative integer")
    if not isinstance(roster.get("max_per_position"), dict):
        errs.append("roster.max_per_position must be stated (use {} for no caps)")
    if cfg["lock_policy"] != "snapshot":
        errs.append("lock_policy must be 'snapshot': an official lock is observed, never reconstructed unattended")
    if cfg["lineup_objective"] not in lu.OBJECTIVES:
        errs.append(f"lineup_objective must be one of {lu.OBJECTIVES}")
    elif cfg["lineup_objective"] != lu.POINTS_FIRST:
        errs.append("lineup_objective filled_first is not monotone (a healthy player can cost points); use points_first")
    v = cfg["vacancy"]
    if v.get("policy") not in VACANCY_POLICIES:
        errs.append(f"vacancy.policy must be one of {VACANCY_POLICIES}")
    elif v["policy"] in ("C", "D", "G") and not _positive(v.get("margin")):
        errs.append("vacancy policy C/D needs a positive margin (an empty slot must score below every real start)")
    elif v["policy"] == "A" and not _negative(v.get("penalty")):
        errs.append("vacancy policy A needs a negative penalty")
    elif v["policy"] == "B":
        needed = {p for s in cfg["lineup"] for p in elig.get(s, [])}
        if not isinstance(v.get("penalties"), dict) or needed - set(v["penalties"]):
            errs.append(f"vacancy policy B needs a penalty for every position: {sorted(needed)}")
    if not isinstance(cfg["settlement_hours"], int) or cfg["settlement_hours"] < 24:
        errs.append("settlement_hours must be an integer of at least 24")
    reg = cfg["regular_season_weeks"]
    if not reg or reg != list(range(1, len(reg) + 1)):
        errs.append("regular_season_weeks must be 1..N with no gaps")
    if not isinstance(cfg["median_game"], bool):
        errs.append("median_game must be true or false")
    po = cfg["playoffs"]
    teams, weeks = po.get("teams"), po.get("weeks") or []
    if not isinstance(teams, int) or teams < 2:
        errs.append("playoffs.teams must be an integer of at least 2")
    else:
        if isinstance(sl.get("total_rosters"), int) and teams > sl["total_rosters"]:
            errs.append("playoffs.teams exceeds the number of teams")
        if len(weeks) != _rounds(teams):
            errs.append(f"{teams} playoff teams need {_rounds(teams)} playoff weeks, got {len(weeks)}")
    if weeks and weeks != list(range(weeks[0], weeks[0] + len(weeks))):
        errs.append("playoff weeks must be consecutive and in order")
    if reg and weeks and min(weeks) <= max(reg):
        errs.append("playoff weeks must come after the regular season")
    if weeks and max(weeks) > 18:
        errs.append("playoff weeks must be NFL regular-season weeks (<= 18)")
    return errs


def _positive(x) -> bool:
    try:
        return Decimal(str(x)) > 0
    except (InvalidOperation, ValueError):
        return False


def _negative(x) -> bool:
    try:
        return Decimal(str(x)) < 0
    except (InvalidOperation, ValueError):
        return False


def _has_key(obj, key: str) -> bool:
    if isinstance(obj, dict):
        return any(k == key or _has_key(v, key) for k, v in obj.items())
    if isinstance(obj, list):
        return any(_has_key(x, key) for x in obj)
    return False
