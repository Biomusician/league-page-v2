"""The shared shapes of the Worst Ball draft-prep pipeline.

Pipeline (one module per layer, each with offline tests):

    sources.py      fetch + snapshot (the only module that touches the network)
    projections.py  expert projections -> ProjPlayer (per-game expected stats)
    history.py      nflverse history -> shrunk per-player rate priors, availability
    blend.py        projection volume x blended efficiency -> a complete stat line
    value.py        ruleset -> expected points; league format -> replacement, VALUE
    tiers.py        value -> tiers (overall and within position)
    board.py        HTML + CSV board with provenance
    backtest.py     rebuild past preseason boards, compare with realised VALUE,
                    fit the blend weights (config/worstball/draftprep/weights.json)

Every expected stat is a per-game mean in the engine's own stat names
(leaguepage.worstball.stats.PLAYER_STATS / DST_STATS), so a ruleset scores a
projection exactly the way it scores a real line: Worst Ball scoring is
linear, so expected points = sum(coefficient x expected stat). The two
derived stats are computed the same way the engine derives them.

Private research. Nothing here is a league fact or a published projection
(ROADMAP #31); the board is the Commissioner's own drafting aid.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from leaguepage.worstball import stats as st

POSITIONS = ("QB", "RB", "WR", "TE", "K", "DEF")

# where a stat's expected value came from (ProjPlayer.sources)
SRC_SLEEPER_SEASON = "sleeper-season"      # Sleeper/Rotowire season projection / projected games
SRC_SLEEPER_WEEK = "sleeper-week"          # a weekly projection (backtest proxy for preseason)
SRC_HISTORY = "history"                    # the player's own shrunk history
SRC_POSITION = "position-mean"             # position prior only (no usable history)
SRC_BLEND = "blend"                        # projection and history combined
SRC_DERIVED = "derived"                    # computed from other expected stats


@dataclass
class ProjPlayer:
    key: str                      # GSIS id for players, nflverse team abbreviation for DST
    pos: str                      # one of POSITIONS
    name: str
    team: str                     # NFL team (nflverse abbreviation)
    games: float                  # expected games played over the regular season
    per_game: dict = field(default_factory=dict)   # engine stat -> expected per game played
    sources: dict = field(default_factory=dict)    # engine stat -> SRC_* constant
    sleeper_id: str | None = None
    adp: float | None = None      # Sleeper half-PPR ADP when available
    ecr: int | None = None        # FantasyPros half-PPR expert consensus rank when available
    flags: list = field(default_factory=list)      # plain-words warnings for the board

    def entity(self) -> str:
        return st.DST if self.pos == "DEF" else st.PLAYER

    def stat(self, name: str) -> float:
        """Expected per-game value, deriving the two derived stats like the engine."""
        if name in st.DERIVED:
            a, b, _ = st.DERIVED[name]
            return self.stat(a) - self.stat(b)
        return float(self.per_game.get(name, 0.0))


@dataclass
class ValuedPlayer:
    player: ProjPlayer
    ppg: float                    # expected Worst Ball points per game played
    ppg_sd: float                 # uncertainty of ppg (season level, from the backtest residuals)
    total: float                  # ppg x games
    replacement: float            # replacement level per game at his best eligible slot group
    value: float                  # VALUE: (games / season_games) x (ppg - replacement), per scheduled week
    value_sd: float
    rank: int = 0                 # overall rank by value
    pos_rank: int = 0
    tier: int = 0                 # overall tier
    pos_tier: int = 0             # tier within position
