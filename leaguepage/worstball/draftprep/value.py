"""Ruleset -> expected points; league format -> replacement level and VALUE.

Expected points per game played are exact under the engine's linear scoring:
ppg = sum(coefficient x expected stat) over the ruleset's CHARTED rules, the
derived stats computed the way the engine computes them (ProjPlayer.stat).

VALUE is built to be read on the same scale as the realised VALUE of
valuation.season_value, so the backtest can compare the two directly:

  replacement R   draft-style per position: rank regulars (expected games at
                  least half the season) by ppg, fill every team's dedicated
                  starters, then each FLEX slot greedily with the best
                  remaining eligible player, R = mean ppg of the next 3 at the
                  position (valuation.REPLACEMENT_DEPTH)
  VALUE           (games / season_games) x (ppg - R), per scheduled week; a
                  missed week is worth 0 because you start the replacement
  value_sd        the position's season-level ppg SD (weights "uncertainty")
                  x the same games share

Expected games (expected_games): the projection's games (gp) times the
player's shrunk history availability when both exist. The projection's gp
carries what is known in advance (a suspension, a rookie's role), while
availability is the injury risk a healthy-looking starter still carries;
Rotowire season rows give healthy starters the full schedule, so the product
applies the injury discount once. With only one of them, that one; with
neither, the full season (flagged by the blend).
"""
from __future__ import annotations

import statistics

from leaguepage.worstball.draftprep.model import POSITIONS, ProjPlayer, ValuedPlayer
from leaguepage.worstball.valuation import REPLACEMENT_DEPTH

PROFILE = "CHARTED"
# NFL regular-season games per team (17 since 2021). The caller can override
# per season: VALUE divides by the games a team plays, as season_value does.
SEASON_GAMES = 17


def expected_ppg(player: ProjPlayer, ruleset, profile: str = PROFILE) -> float:
    """Expected Worst Ball points per game played (exact: scoring is linear)."""
    return sum(float(r.coefficient) * player.stat(r.stat) for r in ruleset.rules_for(player.entity(), profile))


def expected_games(proj_games: float | None, availability: float | None,
                   season_games: int = SEASON_GAMES) -> tuple[float, str]:
    """(expected games played, how it was chosen); see the module doc."""
    if proj_games is not None and proj_games > 0:
        g = min(float(proj_games), float(season_games))
        if availability is not None:
            return g * availability, "projection gp x history availability"
        return g, "projection gp only (no availability history)"
    if availability is not None:
        return season_games * availability, "history availability x full season (no projected gp)"
    return float(season_games), "full season assumed (no projected gp, no history)"


def _teams(config: dict) -> int:
    n = config.get("teams") or (config.get("sleeper") or {}).get("total_rosters")
    if not n:
        raise ValueError("league config names no team count (teams or sleeper.total_rosters)")
    return int(n)


def league_slots(config: dict) -> dict:
    """Starters across the league per slot group: a single-position slot counts
    under its position (the DST slot under DEF), a multi-position slot under its
    own name, e.g. {"QB": 12, "RB": 24, "WR": 24, "TE": 12, "FLEX": 12, "K": 12, "DEF": 12}."""
    n = _teams(config)
    elig = config["slot_eligibility"]
    out: dict = {}
    for slot in config["lineup"]:
        e = elig[slot]
        name = e[0] if len(e) == 1 else slot
        out[name] = out.get(name, 0) + n
    return out


def flex_slots(config: dict) -> dict:
    """Multi-position slot -> the positions it accepts, e.g. {"FLEX": ("RB", "WR", "TE")}."""
    elig = config["slot_eligibility"]
    return {slot: tuple(elig[slot]) for slot in dict.fromkeys(config["lineup"]) if len(elig[slot]) > 1}


def replacement(rows: list[tuple[ProjPlayer, float]], config: dict, season_games: int = SEASON_GAMES) -> dict:
    """pos -> replacement ppg. rows: (player, expected ppg). See the module doc.

    A position with fewer players than starters takes the worst starter's ppg;
    a position no slot accepts takes its best player's ppg (nobody there has
    VALUE); a position with nobody at all gets 0."""
    slots = league_slots(config)
    flex = flex_slots(config)
    eligible_anywhere = set(slots) | {p for e in flex.values() for p in e}
    order = sorted(rows, key=lambda r: (-r[1], r[0].key))
    started: dict = {}
    rem: dict = {}
    for pos in POSITIONS:
        at_pos = [r for r in order if r[0].pos == pos]
        regs = [r for r in at_pos if r[0].games >= season_games / 2] or at_pos
        n = slots.get(pos, 0)
        started[pos], rem[pos] = regs[:n], regs[n:]
    # narrowest multi-position slot first, so a wide slot cannot starve it
    for slot, eligible in sorted(flex.items(), key=lambda kv: (len(kv[1]), kv[0])):
        pool = sorted((r for p in eligible for r in rem.get(p, [])), key=lambda r: (-r[1], r[0].key))
        for r in pool[:slots[slot]]:
            rem[r[0].pos].remove(r)
            started[r[0].pos].append(r)
    out = {}
    for pos in POSITIONS:
        if pos not in eligible_anywhere:
            at_pos = [r[1] for r in rows if r[0].pos == pos]
            out[pos] = max(at_pos) if at_pos else 0.0
        elif rem[pos]:
            out[pos] = statistics.fmean(r[1] for r in rem[pos][:REPLACEMENT_DEPTH])
        elif started[pos]:
            out[pos] = min(r[1] for r in started[pos])
        else:
            out[pos] = 0.0
    return out


def value_players(players: list[ProjPlayer], ruleset, config: dict, weights: dict | None = None, *,
                  season_games: int = SEASON_GAMES, profile: str = PROFILE,
                  ppg_sd: dict | None = None) -> list[ValuedPlayer]:
    """Blended players -> ValuedPlayers sorted by VALUE with rank and pos_rank set.
    ppg_sd (pos -> SD) overrides the weights file's "uncertainty" block."""
    sd = dict((weights or {}).get("uncertainty", {}))
    sd.update(ppg_sd or {})
    scored = [(p, expected_ppg(p, ruleset, profile)) for p in players]
    repl = replacement(scored, config, season_games)
    out = []
    for p, ppg in scored:
        share = p.games / season_games
        r = repl.get(p.pos, 0.0)
        s = float(sd.get(p.pos, 0.0))
        out.append(ValuedPlayer(player=p, ppg=ppg, ppg_sd=s, total=ppg * p.games, replacement=r,
                                value=share * (ppg - r), value_sd=s * share))
    out.sort(key=lambda v: (-v.value, v.player.name, v.player.key))
    seen: dict = {}
    for i, v in enumerate(out, 1):
        v.rank = i
        seen[v.player.pos] = seen.get(v.player.pos, 0) + 1
        v.pos_rank = seen[v.player.pos]
    return out


def value_board(players: list[ProjPlayer], ruleset, league: dict, *, ppg_sd: dict | None = None,
                weights: dict | None = None, season_games: int = SEASON_GAMES) -> list[ValuedPlayer]:
    """value_players under the name and argument order backtest.default_build_board calls."""
    return value_players(players, ruleset, league, weights, season_games=season_games, ppg_sd=ppg_sd)
