"""Draft-prep tiers: groups of players whose expected VALUE is honestly different.

Week-to-week Worst Ball value is close to a lottery at RB/WR/TE, so a rank
alone overstates what the model knows. A tier here is a run of players that
optimal 1-D k-means (Ckmeans, Wang and Song 2011) puts together, with the
number of tiers chosen by BIC and then pruned so that two neighbouring tiers
are never closer than MIN_SEPARATION combined player standard deviations
(0.5, validated by backtest tier monotonicity). A tier break therefore
means "a typical player here is honestly better", not "the next decimal".

Tier 1 is the best. Players past the depth get the last tier + 1, because
nobody needs to be told apart down there.
"""
from __future__ import annotations

import math

from leaguepage.worstball.draftprep.model import POSITIONS, ValuedPlayer

DEPTH_POSITION = {"QB": 36, "RB": 60, "WR": 72, "TE": 30, "K": 20, "DEF": 20}
MAX_K_OVERALL = 15
MAX_K_POSITION = 10
# In combined player SDs between neighbouring tier means. The separation uses
# per-player SDs, so 1.0 demanded a tier-mean gap larger than the whole
# top-60 VALUE spread at RB/WR: every position was one tier. Chosen from
# backtest.tier_sensitivity over 2023-2026 (held-out SDs, overall + position
# tiers pooled): violations / testable adjacent pairs were 0.25 -> 12/63,
# 0.5 -> 4/38, 0.75 -> 2/30, 1.0 -> 2/28. 0.5 buys 10 more real breaks for 2
# more violations; below it monotonicity falls apart. Re-check after a refit.
MIN_SEPARATION = 0.5


# --- Ckmeans ------------------------------------------------------------------

def _unique_weighted(values: list[float]) -> tuple[list[float], list[int]]:
    xs: list[float] = []
    ws: list[int] = []
    for v in sorted(values):
        if xs and v == xs[-1]:
            ws[-1] += 1
        else:
            xs.append(v)
            ws.append(1)
    return xs, ws


def _ckmeans_table(xs: list[float], ws: list[int], k: int) -> tuple[list, list]:
    """DP tables for splitting sorted distinct values xs (multiplicities ws)
    into 1..k contiguous groups. Row m of each table is the same whatever the
    final k, so one table serves every k up to its size.
    Equal values are collapsed first so ties can never straddle a tier break."""
    n = len(xs)
    # prefix sums give any segment's weighted SSE in O(1)
    pw, px, pxx = [0.0], [0.0], [0.0]
    for x, w in zip(xs, ws):
        pw.append(pw[-1] + w)
        px.append(px[-1] + w * x)
        pxx.append(pxx[-1] + w * x * x)

    def ssq(j: int, i: int) -> float:   # segment xs[j..i] inclusive
        w = pw[i + 1] - pw[j]
        s = px[i + 1] - px[j]
        return max(0.0, (pxx[i + 1] - pxx[j]) - s * s / w)

    inf = float("inf")
    cost = [[inf] * n for _ in range(k)]
    back = [[0] * n for _ in range(k)]
    for i in range(n):
        cost[0][i] = ssq(0, i)
    for m in range(1, k):
        for i in range(m, n):
            best, arg = inf, m
            for j in range(m, i + 1):      # j = first index of the last group
                c = cost[m - 1][j - 1] + ssq(j, i)
                if c < best:
                    best, arg = c, j
            cost[m][i], back[m][i] = best, arg
    return cost, back


def _labels_from_table(values: list[float], xs: list[float], back: list, k: int) -> list[int]:
    n = len(xs)
    starts = [0] * k
    i = n - 1
    for m in range(k - 1, 0, -1):
        starts[m] = back[m][i]
        i = starts[m] - 1
    label_of: dict = {}
    g = 0
    for idx, x in enumerate(xs):
        while g + 1 < k and idx >= starts[g + 1]:
            g += 1
        label_of[x] = g
    return [label_of[v] for v in values]


def ckmeans(values: list[float], k: int) -> list[int]:
    """Exact optimal 1-D k-means by dynamic programming. Returns one cluster
    label per input value, in input order; label 0 holds the smallest values.
    k is clamped to the number of distinct values (and to at least 1)."""
    if not values:
        return []
    values = [float(v) for v in values]
    xs, ws = _unique_weighted(values)
    k = max(1, min(int(k), len(xs)))
    _, back = _ckmeans_table(xs, ws, k)
    return _labels_from_table(values, xs, back, k)


def sse(values: list[float], labels: list[int]) -> float:
    """Within-cluster sum of squared deviations (used by tests and BIC)."""
    groups: dict = {}
    for v, g in zip(values, labels):
        groups.setdefault(g, []).append(v)
    total = 0.0
    for vs in groups.values():
        m = sum(vs) / len(vs)
        total += sum((v - m) ** 2 for v in vs)
    return total


# --- choosing the number of tiers ---------------------------------------------

def _groups_from_labels(values: list[float], sds: list[float], labels: list[int]) -> list[dict]:
    """Ascending-by-value groups with their mean and RMS member SD."""
    by: dict = {}
    for v, s, g in zip(values, sds, labels):
        by.setdefault(g, []).append((v, s))
    out = []
    for g in sorted(by):
        members = by[g]
        out.append({"labels": {g}, "n": len(members),
                    "sum": sum(v for v, _ in members),
                    "ss": sum(s * s for _, s in members)})
    return out


def _mean(g: dict) -> float:
    return g["sum"] / g["n"]


def _rms_sd(g: dict) -> float:
    return math.sqrt(g["ss"] / g["n"])


def _separation(a: dict, b: dict) -> float:
    """Distance between two tier means in combined SDs. The SD is the RMS of
    the members' own value SDs, not a standard error: the question a tier
    answers is "is a typical player here better than a typical player there",
    not "is the tier average known precisely"."""
    comb = math.sqrt(_rms_sd(a) ** 2 + _rms_sd(b) ** 2)
    d = abs(_mean(b) - _mean(a))
    return math.inf if comb == 0 else d / comb


def _merge_close(groups: list[dict], min_sep: float) -> list[dict]:
    # merge the least-separated neighbouring pair first, so one tight pair
    # does not drag an honest break along with it
    groups = [dict(g, labels=set(g["labels"])) for g in groups]
    while len(groups) > 1:
        seps = [_separation(groups[i], groups[i + 1]) for i in range(len(groups) - 1)]
        i = min(range(len(seps)), key=lambda t: seps[t])
        if seps[i] >= min_sep:
            break
        a, b = groups[i], groups[i + 1]
        groups[i:i + 2] = [{"labels": a["labels"] | b["labels"], "n": a["n"] + b["n"],
                            "sum": a["sum"] + b["sum"], "ss": a["ss"] + b["ss"]}]
    return groups


def _bic(values: list[float], labels: list[int], k: int) -> float:
    """Hard-assignment Gaussian BIC with one shared variance; 2k parameters
    (k means, k-1 weights, 1 variance). Lower is better."""
    n = len(values)
    mean = sum(values) / n
    total_var = sum((v - mean) ** 2 for v in values) / n
    # a floor keeps one-player tiers from earning an infinitely good fit
    var = max(sse(values, labels) / n, 1e-6 * total_var, 1e-12)
    return n * math.log(var) + 2 * k * math.log(n)


def tier_labels(values: list[float], sds: list[float], max_k: int,
                min_sep: float = MIN_SEPARATION) -> list[int]:
    """Tier per value (1 = highest), in input order. For every k up to max_k:
    Ckmeans, then merge neighbouring tiers closer than min_sep combined SDs,
    then score the merged tiering by BIC; the lowest BIC wins (ties -> fewer tiers)."""
    if not values:
        return []
    if len(sds) != len(values):
        raise ValueError("values and sds must be the same length")
    sds = [abs(float(s or 0.0)) for s in sds]
    values = [float(v) for v in values]
    best = None
    seen: set = set()
    xs, ws = _unique_weighted(values)
    kmax = max(1, min(int(max_k), len(xs)))
    _, back = _ckmeans_table(xs, ws, kmax)
    for k in range(1, kmax + 1):
        raw = _labels_from_table(values, xs, back, k)
        groups = _merge_close(_groups_from_labels(values, sds, raw), min_sep)
        relabel = {}
        for gi, g in enumerate(groups):
            for lab in g["labels"]:
                relabel[lab] = gi
        labels = [relabel[x] for x in raw]
        key = tuple(labels)
        if key in seen:
            continue
        seen.add(key)
        kk = len(groups)
        score = _bic(values, labels, kk)
        if best is None or score < best[0] - 1e-9:
            best = (score, kk, labels)
    _, kk, labels = best
    # ckmeans labels ascend with value; tiers count down from the top
    return [kk - g for g in labels]


def choose_k(values: list[float], sds: list[float], max_k: int,
             min_sep: float = MIN_SEPARATION) -> int:
    """Number of tiers: BIC-best over k <= max_k, never keeping two neighbouring
    tiers whose means are closer than MIN_SEPARATION combined SDs."""
    labels = tier_labels(values, sds, max_k, min_sep)
    return max(labels) if labels else 0


# --- applying tiers to the board ------------------------------------------------

def _order(vs: list[ValuedPlayer]) -> list[ValuedPlayer]:
    return sorted(vs, key=lambda v: (-v.value, v.player.name, v.player.key))


def _tier_slice(ordered: list[ValuedPlayer], depth: int, max_k: int, min_sep: float) -> list[int]:
    head = ordered[:depth]
    tiers = tier_labels([v.value for v in head], [v.value_sd for v in head], max_k, min_sep)
    below = (max(tiers) if tiers else 0) + 1
    return tiers + [below] * (len(ordered) - len(head))


def assign(valued: list[ValuedPlayer], depth_overall: int = 180,
           depth_position: dict | None = None, *, max_k_overall: int = MAX_K_OVERALL,
           max_k_position: int = MAX_K_POSITION, min_sep: float = MIN_SEPARATION) -> list[ValuedPlayer]:
    """Set rank, pos_rank, tier and pos_tier in place (and return the list in
    board order). Ranks break value ties by name then key, so the board is
    deterministic. A position missing from depth_position uses depth 20."""
    depth_position = DEPTH_POSITION if depth_position is None else depth_position
    ordered = _order(valued)
    for i, (v, t) in enumerate(zip(ordered, _tier_slice(ordered, depth_overall, max_k_overall, min_sep))):
        v.rank, v.tier = i + 1, t
    positions = list(POSITIONS) + sorted({v.player.pos for v in valued} - set(POSITIONS))
    for pos in positions:
        pv = [v for v in ordered if v.player.pos == pos]
        if not pv:
            continue
        depth = depth_position.get(pos, 20)
        for i, (v, t) in enumerate(zip(pv, _tier_slice(pv, depth, max_k_position, min_sep))):
            v.pos_rank, v.pos_tier = i + 1, t
    return ordered
