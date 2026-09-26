"""Head-to-head win probability for one fantasy week: P(A outscores B).

Pure functions only. Nothing here reads a database or the network; the
caller assembles two team dicts and a context of season constants (see
`h2h_inputs`), and gets back the probability with every intermediate it
was built from, so a number can always be recomputed from the constants
it was computed with.

THE MODEL (h2h-normal-shrink-0.1)

Each team's score this week is treated as normal with an expected value m
and a variance V. The difference of two independent normals is normal, so

    P(A > B) = Phi( (m_A - m_B) / sqrt(V_A + V_B) )

The expected score blends two evidence layers with a shrinkage weight that
depends on how many completed weeks the team has:

    m = w_n * (ybar_adj - beta * L_obs)  +  (1 - w_n) * (a + beta * x_avail)

    ybar_adj  the team's observed mean, with the league's per-week mean
              removed and the league's overall mean put back (a common
              week effect cancels in a head-to-head, so it is not evidence)
    x_avail   preseason lineup value of the CURRENT roster with every
              unavailable player (Out/IR/Doubtful/PUP/Sus/NA, or on bye)
              removed and the lineup refilled: team_analytics' own
              max(0, 250 - reference rank) proxy summed over the lineup
    L_obs     the lineup value the observed weeks were built with and this
              week lacks: for each now-unavailable player, his marginal
              lineup value times the share of completed weeks he started
    beta      points of weekly score per unit of lineup value, fitted on
              this season's starter-weeks (reference rank vs points scored)
    a         league level: overall observed mean minus beta times the
              league's mean lineup value (cancels in every difference)
    w_n       n * tau2 / (n * tau2 + sigma2), the random-effects posterior
              weight on n observed weeks; tau2 is the between-team variance
              of true means AROUND THE PRIOR LINE, sigma2 the within-team
              week-to-week variance after week effects are removed.

The variance of one team's score is its game-to-game noise plus how
uncertain the estimate of its mean still is:

    V = sigma_team2 + 1 / (1/tau2 + n/sigma2)

with sigma_team2 a degrees-of-freedom-weighted blend of the pooled sigma2
and the team's own de-weeked sample variance, so a single team's two
scores cannot invent a personal variance.

All three constants (beta, sigma2, tau2) are fitted by `derive_constants`
and `fit_player_beta` from observed data and travel in the context.

WHAT IT IS NOT. It is not calibrated: two weeks of one season cannot
validate a forecast, and the first backtest (22 games, constants fitted
in-sample) scored a Brier of 0.261 against 0.250 for a coin flip. So the
stage is PRIVATE: the only surface is the Commissioner's own forecast
ledger (`scripts/h2h_forecast.py`, a gitignored file under data/). No
authoring packet, research brief or page carries the number, and the
Common Tactical Picture header's odds slot stays empty (docs/DECISIONS.md,
2026-09-17 and 2026-09-26) until the ledger beats a coin flip on enough
games. `STAGE` says which it is, and nothing public reads this module.
"""
from __future__ import annotations

import math
import statistics

MODEL_VERSION = "h2h-normal-shrink-0.1"

# Where the number may be shown. PRIVATE means the Commissioner's own
# research and nothing a reader sees; PUBLIC would let the CTP header
# carry `|| 56:44`. Changing this is a documented decision, not an edit.
STAGE_PRIVATE = "private-uncalibrated"
STAGE_PUBLIC = "public"
STAGE = STAGE_PRIVATE

# The heading needs two whole-number shares of 100. A share of 0 or 100
# would print a sample as a certainty, so the display is clamped here and
# the raw probability travels beside it.
DISPLAY_FLOOR = 1
DISPLAY_CEIL = 99

# The prior is a claim about the lineup; a lineup mostly off the reference
# board is not a lineup the board can rate. Below this share of rated
# starters on EITHER side the prior is dropped for BOTH (so the league
# level still cancels) and the game runs on observed scoring alone, which
# needs this many weeks on each side; with fewer the model abstains.
# Stated assumption, not fitted.
MIN_PRIOR_COVERAGE = 0.5
MIN_WEEKS_WITHOUT_PRIOR = 3

# One word beside the two numbers, from the favourite's share, for the
# private ledger line only. Fixed bands chosen here, not fitted.
WORDS = ((55, "even"), (64, "edge"), (79, "favourite"), (100, "heavy"))


def phi(z: float) -> float:
    """Standard normal CDF."""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def shrink_weight(n: int, tau2: float, sigma2: float) -> float:
    """Weight on n observed weeks against the prior: n*tau2/(n*tau2+sigma2)."""
    if n <= 0 or tau2 <= 0:
        return 0.0
    return n * tau2 / (n * tau2 + sigma2)


def mean_uncertainty(n: int, tau2: float, sigma2: float, *,
                     prior: bool = True) -> float:
    """Posterior variance of a team's true mean after n observed weeks.
    Without a prior the mean rests on the n weeks alone: sigma2 / n."""
    if not prior:
        return sigma2 / n if n > 0 else 0.0
    if tau2 <= 0:
        return 0.0
    if n <= 0:
        return tau2
    return 1.0 / (1.0 / tau2 + n / sigma2)


def team_variance(residuals: list[float], sigma2_pool: float, df_pool: int) -> float:
    """Blend the pooled weekly variance with the team's own, by degrees of
    freedom. With one week of history the team's own variance has zero df
    and contributes nothing; by week 8 it carries 7 of (df_pool + 7)."""
    n = len(residuals)
    if n < 2 or df_pool <= 0:
        return sigma2_pool
    s2 = statistics.variance(residuals)
    return (df_pool * sigma2_pool + (n - 1) * s2) / (df_pool + n - 1)


def round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


def word_for(display: tuple[int, int]) -> str:
    """The one word beside `56:44`: even, edge, favourite or heavy."""
    top = max(display)
    for ceiling, word in WORDS:
        if top <= ceiling:
            return word
    return WORDS[-1][1]


def _side_estimate(team: dict, ctx: dict) -> dict:
    scores = [float(s) for s in (team.get("observed_scores") or [])]
    week_means = [float(m) for m in (team.get("week_means") or [])]
    n = len(scores)
    if week_means and len(week_means) != n:
        raise ValueError("week_means must align with observed_scores")
    grand = float(ctx.get("league_mean") or 0.0)
    if week_means:
        residuals = [s - m for s, m in zip(scores, week_means)]
        ybar_adj = (sum(residuals) / n + grand) if n else None
    else:
        residuals = [s - grand for s in scores]
        ybar_adj = (sum(scores) / n) if n else None

    beta = float(ctx["beta"])
    sigma2 = float(ctx["sigma2"])
    tau2 = float(ctx["tau2"])
    df_pool = int(ctx.get("df_pool") or 0)
    a = float(ctx.get("prior_intercept") or 0.0)

    x_avail = team.get("prior_value_available")
    x_full = team.get("prior_value_full", x_avail)
    l_obs = float(team.get("observed_lineup_loss") or 0.0)

    prior_mean = (a + beta * float(x_avail)) if x_avail is not None else None
    w = shrink_weight(n, tau2, sigma2) if prior_mean is not None else (1.0 if n else 0.0)
    obs_term = (ybar_adj - beta * l_obs) if ybar_adj is not None else None

    if obs_term is None and prior_mean is None:
        expected = None
    elif prior_mean is None:
        expected = obs_term
    elif obs_term is None:
        expected = prior_mean
    else:
        expected = w * obs_term + (1.0 - w) * prior_mean

    game_var = team_variance(residuals, sigma2, df_pool)
    # A caller may hand in a variance override (a test, or a future
    # per-team model); it replaces the game-to-game term only.
    if team.get("variance_override") is not None:
        game_var = float(team["variance_override"])
    mean_var = mean_uncertainty(n, tau2, sigma2, prior=prior_mean is not None)
    var = game_var + mean_var
    return {
        "id": team.get("id"), "name": team.get("name"),
        "n_observed": n, "observed_mean_adj": ybar_adj,
        "observed_lineup_loss": l_obs,
        "prior_value_available": x_avail, "prior_value_full": x_full,
        "prior_coverage": team.get("prior_coverage"),
        "prior_mean": prior_mean, "weight_observed": w,
        "expected": expected, "game_variance": game_var,
        "mean_uncertainty": mean_var,
        "variance": var,
    }


def _constants(ctx: dict) -> dict:
    return {k: ctx.get(k) for k in ("beta", "sigma2", "tau2", "df_pool",
                                    "league_mean", "prior_intercept",
                                    "constants_source")}


def abstain(reason: str, ctx: dict, sides: dict | None = None) -> dict:
    return {"model_version": MODEL_VERSION, "stage": STAGE, "status": "abstain",
            "reason": reason, "p_a": None, "p_b": None, "display": None,
            "word": None, "z": None, "sides": sides or {},
            "constants": _constants(ctx)}


def _check_side(est: dict) -> str | None:
    who = est["name"] or est["id"]
    if est["expected"] is None:
        return f"{who}: no observed weeks and no rated lineup"
    if est["variance"] <= 0:
        return f"{who}: non-positive variance"
    return None


def win_probability(team_a: dict, team_b: dict, context: dict) -> dict:
    """P(team_a outscores team_b) with every intermediate.

    team dict keys:
      id, name
      observed_scores          completed-week scores, chronological
      week_means               the league's mean score in each of those weeks
      prior_value_available    lineup value with unavailable players removed
      prior_value_full         lineup value with everyone (for the record)
      prior_coverage           share of the available lineup with a reference rank
      observed_lineup_loss     lineup value the observed weeks had and this week lacks
      variance_override        optional: replaces the game-to-game variance
    context keys: beta, sigma2, tau2, df_pool, league_mean, prior_intercept,
      constants_source (free text provenance)

    Swapping the teams returns exactly 1 - p and the complementary display:
    the computation is done in a canonical order and mirrored, so nothing
    depends on which team the caller wrote first.
    """
    for key in ("beta", "sigma2", "tau2"):
        if context.get(key) is None:
            return abstain(f"context is missing {key}", context)
    if float(context["sigma2"]) <= 0:
        return abstain("sigma2 must be positive", context)

    est_a = _side_estimate(team_a, context)
    est_b = _side_estimate(team_b, context)
    basis = "blend"
    # A lineup mostly off the board makes that side's prior a guess, and a
    # guess on one side against a rating on the other lets the league level
    # decide the game. Both sides drop the prior and run on what they
    # scored, or the model abstains when that is too little.
    thin = [e for e in (est_a, est_b)
            if e.get("prior_coverage") is not None
            and e["prior_coverage"] < MIN_PRIOR_COVERAGE]
    if thin:
        short = [e for e in (est_a, est_b) if e["n_observed"] < MIN_WEEKS_WITHOUT_PRIOR]
        if short:
            e = thin[0]
            return abstain(
                f"{e['name'] or e['id']}: only {e['prior_coverage']:.0%} of the lineup is "
                f"on the reference board, and {short[0]['n_observed']} observed weeks "
                f"are too few to run the game on scoring alone",
                context, {"a": est_a, "b": est_b})
        est_a = _side_estimate(dict(team_a, prior_value_available=None), context)
        est_b = _side_estimate(dict(team_b, prior_value_available=None), context)
        basis = "observed-only"
    sides = {"a": est_a, "b": est_b}
    for est in (est_a, est_b):
        why = _check_side(est)
        if why:
            return abstain(why, context, sides)
    # The league level `a` cancels only when both sides carry the prior.
    # One side on the prior line and the other on its bare observed mean
    # would let the intercept decide the game, so that pairing abstains.
    if (est_a["prior_mean"] is None) != (est_b["prior_mean"] is None):
        missing = est_a if est_a["prior_mean"] is None else est_b
        return abstain(f"{missing['name'] or missing['id']}: no rated lineup while the "
                        "other side has one; the league level would decide the game",
                        context, sides)

    # canonical order: the smaller id string is computed first
    ka, kb = str(team_a.get("id")), str(team_b.get("id"))
    first, second = (est_a, est_b) if ka <= kb else (est_b, est_a)
    z_first = ((first["expected"] - second["expected"])
               / math.sqrt(first["variance"] + second["variance"]))
    p_first = phi(z_first)
    disp_first = min(DISPLAY_CEIL, max(DISPLAY_FLOOR, round_half_up(100.0 * p_first)))
    if first is est_a:
        p_a, p_b, z = p_first, 1.0 - p_first, z_first
        disp = (disp_first, 100 - disp_first)
    else:
        p_a, p_b, z = 1.0 - p_first, p_first, -z_first
        disp = (100 - disp_first, disp_first)
    return {
        "model_version": MODEL_VERSION, "stage": STAGE, "status": "ok", "reason": None,
        "basis": basis,
        "p_a": p_a, "p_b": p_b, "display": disp, "word": word_for(disp), "z": z,
        "expected_margin": est_a["expected"] - est_b["expected"],
        "margin_sd": math.sqrt(est_a["variance"] + est_b["variance"]),
        "sides": sides, "constants": _constants(context),
    }


def describe(result: dict, name_a: str, name_b: str, *,
             median_game: bool = False) -> str:
    """One private line about a result, for the Commissioner's own ledger.

    The number is never alone: the stage travels with it, and an abstention
    says why. Nothing here is copy; the CTP contract forbids a percentage
    in a preview, and this module is not the place that changes that. On a
    league that also plays a median game the line says so: P(A > B) is
    half of that week's result."""
    if result.get("status") != "ok":
        return f"Model edge: abstains ({result.get('reason') or 'no reason given'})."
    a, b = result["display"]
    sa, sb = result["sides"]["a"], result["sides"]["b"]
    scope = "head-to-head only; the median game is not in this number. " if median_game else ""
    return (f"Model edge ({result['stage']}): {name_a} {a}:{b} {name_b}, "
            f"{result['word']}; expected {sa['expected']:.1f} to {sb['expected']:.1f}, "
            f"margin sd {result['margin_sd']:.1f}, "
            f"observed weight {sa['weight_observed']:.2f}. {scope}"
            f"{MODEL_VERSION}; not a projection, not calibrated, not for print.")


def chi2_interval(estimate: float, df: int, level: float = 0.95) -> tuple[float, float] | None:
    """An approximate confidence interval for a variance estimated on `df`
    degrees of freedom, using the Wilson-Hilferty normal approximation to
    the chi-square quantiles (no scipy). At df 20 the approximation is
    within a percent of the exact quantiles, which is all a reader of the
    ledger needs. For tau2, which is a variance minus a noise term, see
    `tau2_interval`."""
    if estimate is None or df <= 0:
        return None
    z = {0.95: 1.959964, 0.90: 1.644854}.get(level, 1.959964)

    def quantile(zq: float) -> float:
        return df * (1.0 - 2.0 / (9.0 * df) + zq * math.sqrt(2.0 / (9.0 * df))) ** 3

    hi_q, lo_q = quantile(z), quantile(-z)
    return (df * estimate / hi_q, df * estimate / lo_q)


def tau2_interval(var_between: float | None, df: int, noise: float | None,
                  level: float = 0.95) -> tuple[float, float] | None:
    """An interval for tau2 = var_between - noise, where var_between is
    the observed spread of team means around the prior line (a sample
    variance on `df` degrees of freedom) and noise = sigma2 / W is the part
    of it that week-to-week scoring alone would produce.

    The chi-square interval belongs to var_between, the quantity that was
    actually sampled; the noise term is subtracted from both ends and the
    result clamped at zero. It treats sigma2 as known, so the true interval
    is somewhat wider than this. Applying the chi-square interval to tau2
    itself, as the first version did, treated the difference as if it had
    been sampled directly."""
    iv = chi2_interval(var_between, df, level)
    if iv is None or noise is None:
        return None
    return (max(0.0, iv[0] - noise), max(0.0, iv[1] - noise))


# ------------------------------------------------------------ fitting

def fit_player_beta(pairs: list[tuple[float, float]]) -> dict:
    """OLS of starter points on lineup value: points = c + beta * value.

    `pairs` are (value, points) per starter-week. Returns beta, intercept,
    r2, n, and beta's standard error, so a caller can see how well the
    board's proxy predicted this season's scoring."""
    n = len(pairs)
    if n < 3:
        return {"beta": None, "intercept": None, "r2": None, "n": n, "se": None}
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    if sxx <= 0:
        return {"beta": None, "intercept": None, "r2": None, "n": n, "se": None}
    beta = sxy / sxx
    c = my - beta * mx
    ss_res = sum((y - (c + beta * x)) ** 2 for x, y in zip(xs, ys))
    ss_tot = sum((y - my) ** 2 for y in ys)
    se = math.sqrt(ss_res / (n - 2) / sxx) if n > 2 else None
    return {"beta": beta, "intercept": c, "n": n, "se": se,
            "r2": (1 - ss_res / ss_tot) if ss_tot > 0 else None}


def derive_constants(team_weeks: dict, prior_values: dict, beta: float) -> dict:
    """Season constants for one league from its completed weeks.

    team_weeks: {roster_id: {week: points}} over COMPLETED weeks.
    prior_values: {roster_id: lineup value} (the same proxy beta was fitted on).
    beta: points per unit of lineup value, from fit_player_beta.

    Returns sigma2 (within-team variance after removing team and week
    effects), df_sigma, tau2 (variance of true team means around the prior
    line, i.e. what the prior does NOT explain), df_tau, league_mean,
    week_means, prior_intercept, team_means_adj, and the team-level slope
    of observed means on prior value as a validation of beta.
    """
    rids = sorted(team_weeks)
    weeks = sorted({wk for rid in rids for wk in team_weeks[rid]})
    T, W = len(rids), len(weeks)
    if T < 2 or W < 1:
        return {"sigma2": None, "tau2": None, "reason": "need 2 teams and 1 week"}
    week_means = {wk: statistics.mean(team_weeks[rid][wk] for rid in rids
                                      if wk in team_weeks[rid]) for wk in weeks}
    grand = statistics.mean(v for rid in rids for v in team_weeks[rid].values())
    team_adj = {rid: statistics.mean(team_weeks[rid][wk] - week_means[wk]
                                     for wk in team_weeks[rid]) + grand
                for rid in rids}
    # within-team residuals after removing team and week effects
    res = [(team_weeks[rid][wk] - week_means[wk]) - (team_adj[rid] - grand)
           for rid in rids for wk in team_weeks[rid]]
    df_sigma = (T - 1) * (W - 1)
    sigma2 = (sum(r * r for r in res) / df_sigma) if df_sigma > 0 else None

    xs = {rid: float(prior_values.get(rid) or 0.0) for rid in rids}
    xbar = statistics.mean(xs.values())
    intercept = grand - beta * xbar
    prior_line = {rid: intercept + beta * xs[rid] for rid in rids}
    r = [team_adj[rid] - prior_line[rid] for rid in rids]
    var_r = statistics.variance(r) if T > 1 else 0.0
    # the team means carry sigma2/W of noise each; what is left is real spread
    noise = (sigma2 / W) if sigma2 is not None else None
    tau2 = (var_r - noise) if noise is not None else None
    team_fit = fit_player_beta([(xs[rid], team_adj[rid]) for rid in rids])
    raw_between = statistics.variance(team_adj.values()) if T > 1 else 0.0
    return {
        "sigma2": sigma2, "df_sigma": df_sigma,
        "sigma": math.sqrt(sigma2) if sigma2 else None,
        "tau2": tau2, "df_tau": T - 1,
        "var_between": var_r, "tau2_noise": noise,
        "raw_between_var": raw_between,
        "league_mean": grand, "week_means": week_means, "prior_intercept": intercept,
        "team_means_adj": team_adj, "prior_line": prior_line,
        "team_level_slope": team_fit, "beta_used": beta,
        "teams": T, "weeks": W,
    }


def pool_variance(parts: list[tuple[float | None, int]]) -> tuple[float | None, int]:
    """Degrees-of-freedom-weighted pool of (variance, df) estimates."""
    parts = [(v, d) for v, d in parts if v is not None and d > 0]
    df = sum(d for _, d in parts)
    if not df:
        return None, 0
    return sum(v * d for v, d in parts) / df, df
