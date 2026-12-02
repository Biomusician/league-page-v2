"""The brief's section-30 golden fixture: nine starters totalling 80.22, a bench,
an opponent, and a stat correction that changes the FLEX choice.

Players are invented (no real names: the privacy audit matches manager aliases).
"""
from __future__ import annotations

from leaguepage.worstball import eligibility as el
from leaguepage.worstball import stats as st
from leaguepage.worstball.weekly import PlayerWeek  # noqa: F401  (re-exported for tests)

PLAYED = el.Participation(el.PLAYED, "fixture", 50)
INACTIVE = el.Participation(el.INACTIVE, "gameday inactive")
NO_OPP = el.Participation(el.ACTIVE_NO_OPPORTUNITY, "12 snaps, no scoring opportunity", 12)
BYE = el.Participation(el.BYE, "his NFL team had no game this week")

SLOTS = ("QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "K", "DST")
ELIG = {"QB": ("QB",), "RB": ("RB",), "WR": ("WR",), "TE": ("TE",), "FLEX": ("RB", "WR", "TE"),
        "K": ("K",), "DST": ("DEF",)}


def p(sid, name, pos, values=None, part=PLAYED, team="AAA", entity=st.PLAYER):
    line = None if values is None else st.make_line(entity, sid if entity == st.DST else f"00-{sid}", values,
                                                    week=5, game_id=f"2026_05_{team}", team=team, opponent="ZZZ",
                                                    name=name, position=pos)
    return PlayerWeek(sid, name, (pos,), team, line, part)


QB_LINE = dict(pass_attempts=38, pass_completions=17, pass_yards=190, pass_tds=1, pass_interceptions=3,
               sacks_taken=5, fumbles=1, fumbles_lost=1)                                       # 24.40


def team_a(bench_rb=dict(rush_attempts=10, rush_yards=27)):
    players = [
        p("1001", "Quint Harrow", "QB", QB_LINE),
        p("1002", "Rory Vale", "RB", dict(rush_attempts=20, rush_yards=40, fumbles=1)),          # 11.00
        p("1003", "Bram Tull", "RB", dict(rush_attempts=20, rush_yards=45)),                    # 8.00
        p("1004", "Wes Orrin", "WR", dict(targets=9, receptions=3, rec_yards=21, drops=2)),     # 9.28
        p("1005", "Wade Penn", "WR", dict(targets=8, receptions=5, rec_yards=60, rec_tds=1)),   # -8.70
        p("1006", "Teo Marsh", "TE", dict(targets=10, receptions=4, rec_yards=18)),             # 5.24
        p("1007", "Fenn Rook", "RB", dict(rush_attempts=12, rush_yards=24)),                    # 5.40
        p("1008", "Kip Lowry", "K", dict(fg_missed_0_29=1, fg_missed_40_49=1, xp_missed=1,
                                         fg_made=1, xp_made=1)),                                # 11.00
        p("AAA", "AAA D/ST", "DEF", dict(points_allowed=31, net_yards_allowed=420, def_sacks=1),
          entity=st.DST),                                                                      # 14.60
        # bench
        p("1010", "Quill Barr", "QB", dict(pass_attempts=30, pass_completions=22, pass_yards=280,
                                           pass_tds=3)),                                       # -20.90
        p("1011", "Ross Kell", "RB", bench_rb),                                                 # 3.10 (6.20 corrected)
        p("1012", "Tad Wyle", "TE", dict(targets=5, receptions=4, rec_yards=50)),              # -3.25
        p("1013", "Wil Ashby", "WR", None, INACTIVE),
        p("1014", "Wen Corr", "WR", dict(), NO_OPP),
        p("1015", "Kai Dunmore", "K", None, BYE),
    ]
    return {x.sleeper_id: x for x in players}


def team_b():
    players = [
        p("2001", "Otto Fane", "QB", dict(pass_attempts=38, pass_completions=17, pass_yards=190, pass_tds=1,
                                          pass_interceptions=3, sacks_taken=5), team="BBB"),       # 20.40
        p("2002", "Rand Hale", "RB", dict(rush_attempts=20, rush_yards=40), team="BBB"),           # 9.00
        p("2003", "Rex Moll", "RB", dict(rush_attempts=20, rush_yards=40), team="BBB"),            # 9.00
        p("2004", "Wynn Pike", "WR", dict(targets=9, receptions=3, rec_yards=21), team="BBB"),     # 5.28
        p("2005", "Ward Lusk", "WR", dict(targets=9, receptions=3, rec_yards=21), team="BBB"),     # 5.28
        p("2006", "Tam Rhee", "TE", dict(targets=10, receptions=4, rec_yards=18), team="BBB"),     # 5.24
        p("2007", "Flint Oake", "RB", dict(rush_attempts=2, rush_yards=4), team="BBB"),            # 0.90
        p("2008", "Kern Abel", "K", dict(fg_missed_0_29=1, fg_missed_40_49=1, xp_missed=1, fg_made=1,
                                         xp_made=1), team="BBB"),                                 # 11.00
        p("BBB", "BBB D/ST", "DEF", dict(points_allowed=31, net_yards_allowed=420, def_sacks=1), team="BBB",
          entity=st.DST),                                                                         # 14.60
    ]
    return {x.sleeper_id: x for x in players}


CORRECTED_BENCH_RB = dict(rush_attempts=12, rush_yards=20)   # 6.20: now beats the 5.40 FLEX
