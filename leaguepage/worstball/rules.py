"""Immutable Worst Ball rulesets, loaded from config/worstball/*.json.

A ruleset is a list of rules, one per statistic, each with an exact decimal
coefficient, a reporting category and a data tier. A *profile* chooses which
tiers apply: CORE (official box-score and play-by-play stats), CHARTED (CORE
plus charted drops), EXPERIMENTAL (anything else under evaluation). A league
picks one ruleset version and one profile for a whole season.

The fingerprint is a SHA-256 of the ruleset's canonical JSON. Stored scores
record it, so a file edited in place under an unchanged version number is
caught instead of silently rescoring history.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from leaguepage.worstball import stats as st

RULES_DIR = Path(__file__).resolve().parents[2] / "config" / "worstball"

# opportunity_credit: credit for every opportunity, made or missed (a pass
# attempt, a target) -- tranche-2 rulesets only; v0.2/v0.3 never use it.
CATEGORIES = (
    "opportunity_credit",
    "inefficient_volume",
    "mistake_bonus",
    "competence_penalty",
    "touchdown_penalty",
    "baseline_adjustment",
)
CATEGORY_LABELS = {
    "opportunity_credit": "Volume credit",
    "inefficient_volume": "Inefficient volume",
    "mistake_bonus": "Mistake bonuses",
    "competence_penalty": "Competence penalties",
    "touchdown_penalty": "Touchdown penalties",
    "baseline_adjustment": "Baseline and adjustments",
}
TIERS = ("CORE", "CHARTED", "EXPERIMENTAL")
PROFILES = {
    "CORE": ("CORE",),
    "CHARTED": ("CORE", "CHARTED"),
    "EXPERIMENTAL": ("CORE", "CHARTED", "EXPERIMENTAL"),
}


class RulesetError(ValueError):
    pass


@dataclass(frozen=True)
class Rule:
    id: str
    stat: str
    entity: str
    label: str
    coefficient: Decimal
    category: str
    tier: str


@dataclass(frozen=True)
class Ruleset:
    ruleset_id: str
    version: str
    name: str
    status: str
    precision: int
    rules: tuple
    fingerprint: str
    # the exact canonical JSON the fingerprint hashes (notes included), so a
    # stored copy reproduces the fingerprint; not part of equality
    canonical: str = field(default="", compare=False, repr=False)

    @property
    def key(self) -> str:
        return f"{self.ruleset_id}-{self.version}"

    def rules_for(self, entity: str, profile: str) -> tuple:
        if profile not in PROFILES:
            raise RulesetError(f"unknown profile {profile!r}")
        tiers = PROFILES[profile]
        return tuple(r for r in self.rules if r.entity == entity and r.tier in tiers)

    def coefficient(self, rule_id: str) -> Decimal:
        for r in self.rules:
            if r.id == rule_id:
                return r.coefficient
        raise KeyError(rule_id)


def _canonical(data: dict) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def ruleset_from_dict(data: dict) -> Ruleset:
    """Validate and freeze. Raises RulesetError on anything ambiguous."""
    try:
        precision = int(data.get("precision", 2))
    except (TypeError, ValueError):
        raise RulesetError("precision must be an integer")
    if not 0 <= precision <= 4:
        raise RulesetError("precision must be 0-4")
    quantum = Decimal(1).scaleb(-precision)
    seen_ids: set[str] = set()
    seen_stats: set[tuple] = set()
    rules = []
    for raw in data.get("rules", []):
        rid = raw.get("id")
        if not rid or rid in seen_ids:
            raise RulesetError(f"missing or duplicate rule id {rid!r}")
        seen_ids.add(rid)
        entity = raw.get("entity")
        if entity not in st.ALL_STATS:
            raise RulesetError(f"{rid}: unknown entity {entity!r}")
        stat = raw.get("stat")
        if stat not in st.ALL_STATS[entity] and stat not in st.DERIVED:
            raise RulesetError(f"{rid}: unknown stat {stat!r}")
        # One rule per stat, so no event is ever counted twice by accident.
        if (entity, stat) in seen_stats:
            raise RulesetError(f"{rid}: stat {stat!r} already scored by another rule")
        seen_stats.add((entity, stat))
        if raw.get("category") not in CATEGORIES:
            raise RulesetError(f"{rid}: unknown category {raw.get('category')!r}")
        if raw.get("tier") not in TIERS:
            raise RulesetError(f"{rid}: unknown tier {raw.get('tier')!r}")
        coef_text = raw.get("coefficient")
        if not isinstance(coef_text, str):
            # Strings only: a float like 0.07 is already inexact by the time
            # json hands it over.
            raise RulesetError(f"{rid}: coefficient must be a decimal string")
        try:
            coef = Decimal(coef_text)
        except InvalidOperation:
            raise RulesetError(f"{rid}: bad coefficient {coef_text!r}")
        if not coef.is_finite() or coef.quantize(quantum) != coef:
            raise RulesetError(f"{rid}: coefficient {coef_text} needs more than {precision} decimal places")
        rules.append(Rule(rid, stat, entity, raw.get("label") or rid, coef, raw["category"], raw["tier"]))
    if not rules:
        raise RulesetError("ruleset has no rules")
    return Ruleset(
        ruleset_id=str(data.get("ruleset_id") or ""),
        version=str(data.get("version") or ""),
        name=str(data.get("name") or ""),
        status=str(data.get("status") or "PROPOSED"),
        precision=precision,
        rules=tuple(rules),
        fingerprint=hashlib.sha256(_canonical(data).encode("utf-8")).hexdigest(),
        canonical=_canonical(data),
    )


def load_ruleset(path_or_name: str | Path) -> Ruleset:
    """Load by path, or by bare name from config/worstball (e.g. 'balanced_v0.2')."""
    path = Path(path_or_name)
    # "balanced_v0.2" has a suffix of ".2", so test for .json, not any suffix
    if path.suffix != ".json":
        path = RULES_DIR / f"{path_or_name}.json"
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    rs = ruleset_from_dict(data)
    if not rs.ruleset_id or not rs.version:
        raise RulesetError(f"{path.name}: ruleset_id and version are required")
    return rs


def with_coefficients(base: Ruleset, changes: dict[str, str], *, ruleset_id: str, version: str,
                      name: str = "") -> Ruleset:
    """A new experimental ruleset from `base` with some coefficients changed.

    Never mutates `base`; the result carries its own id, version and
    fingerprint, so it can't be mistaken for the official file.
    """
    unknown = set(changes) - {r.id for r in base.rules}
    if unknown:
        raise RulesetError(f"unknown rule ids: {sorted(unknown)}")
    data = to_dict(base)
    data.update(ruleset_id=ruleset_id, version=version, name=name or f"{ruleset_id} {version}",
                status="EXPERIMENTAL")
    for rule in data["rules"]:
        if rule["id"] in changes:
            rule["coefficient"] = str(changes[rule["id"]])
    return ruleset_from_dict(data)


def to_dict(rs: Ruleset) -> dict:
    return {
        "ruleset_id": rs.ruleset_id, "version": rs.version, "name": rs.name,
        "status": rs.status, "precision": rs.precision,
        "rules": [
            {"id": r.id, "stat": r.stat, "entity": r.entity, "label": r.label,
             "coefficient": str(r.coefficient), "category": r.category, "tier": r.tier}
            for r in rs.rules
        ],
    }
