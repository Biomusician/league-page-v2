"""One definition per fact.

Each of these facts was defined in two to four modules, the copies
drifting in type (set here, tuple there) and occasionally in content. Each
has one owner now; everything else imports it. The AST walk at the bottom
is what keeps a copy from coming back.
"""
from __future__ import annotations

import ast
import pathlib
import re

from leaguepage import (coherence, command_brief, config, ctp_theme, desk, desk_editor,
                        draft_value, history, issue_builder, matchup_interest,
                        matchup_packet, matchup_view, prose, publish, pubqa, receipts,
                        sleeper, story_signals, transaction_analysis)
from leaguepage.storage import Storage

ROOT = pathlib.Path(receipts.__file__).parent


def test_the_week_key_has_one_parser():
    assert desk._week_of is config.week_of
    assert desk_editor._week_of is config.week_of
    assert command_brief._week_of is config.week_of
    assert ctp_theme.week_of is config.week_of
    assert config.week_of("week-02") == 2 and config.week_of("week-14") == 14
    assert config.week_of("draft") is None
    assert config.week_of("week-00") is None, "week 0 is not a week"
    assert config.week_of("week-٠٢") is None, "non-ASCII digits are not a week"
    assert config.week_of("week--2") is None
    assert config.week_key(2) == "week-02" and config.week_of(config.week_key(9)) == 9


def test_sleeper_owns_the_injury_vocabulary():
    for mod in (coherence, transaction_analysis, story_signals):
        assert mod.OUT_STATUSES is sleeper.OUT_STATUSES, mod.__name__
    assert "Questionable" in sleeper.RISK_STATUSES and "Questionable" not in sleeper.OUT_STATUSES


def test_the_draft_board_owns_special_teams():
    assert story_signals.SPECIAL_TEAMS is draft_value.SPECIAL_TEAMS
    assert receipts.SPECIAL_TEAMS is draft_value.SPECIAL_TEAMS
    # The Brief reads it (its scorecard drops K/DST rooms), so it imports
    # the one definition; c8afc99 deleted its own copy believing it unread
    # and every Brief page 500ed on the NameError.
    assert command_brief.SPECIAL_TEAMS is draft_value.SPECIAL_TEAMS


def test_prose_owns_the_markers_and_the_comment_rule():
    assert publish.ROUGH_DRAFT_MARKER is prose.ROUGH_DRAFT_MARKER
    assert matchup_packet.ROUGH_DRAFT_MARKER is prose.ROUGH_DRAFT_MARKER
    assert publish.BLOCKED_MARKERS is prose.BLOCKED_MARKERS
    assert issue_builder.BLOCKED_MARKERS is prose.BLOCKED_MARKERS
    assert pubqa.BLOCKED_MARKERS is prose.BLOCKED_MARKERS
    assert publish.strip_editorial_comments is prose.strip_editorial_comments
    assert prose.strip_editorial_comments("a <!-- usage: x -->b") == "a b"


def test_the_prominence_ladder_has_one_owner():
    assert matchup_view.PROMINENCE_LEVELS is matchup_interest.PROMINENCE_LEVELS
    src = (ROOT / "desk.py").read_text(encoding="utf-8")
    assert '("FEATURE", "MAJOR", "STANDARD", "CAPSULE")' not in src


def test_the_two_shown_logs_share_one_implementation_and_keep_their_keys(tmp_path):
    with Storage(tmp_path / "t.sqlite3") as s:
        receipts.record_shown(s, "disco", "2026", "take:1", 3)
        history.record_shown(s, "disco", "2026", "abc", 4)
        assert receipts.shown_weeks(s, "disco", "2026") == {"take:1": [3]}
        assert history.shown_weeks(s, "disco", "2026") == {"abc": [4]}
        assert s.get_meta("receipts_shown:disco:2026") and s.get_meta("history_shown:disco:2026")


OWNERS = {
    "OUT_STATUSES": "sleeper.py",
    "RISK_STATUSES": "sleeper.py",
    "SPECIAL_TEAMS": "draft_value.py",
    "ROUGH_DRAFT_MARKER": "prose.py",
    "BLOCKED_MARKERS": "prose.py",
    "HTML_COMMENT_RE": "prose.py",
    "_HTML_COMMENT_RE": None,
    "PROMINENCE_LEVELS": "matchup_interest.py",
    "week_of": "config.py",
    "_week_of": None,
    "_shown_key": "history.py",
}


def test_no_module_defines_a_fact_it_does_not_own():
    """A second definition is a `Name = ...` or `def name(` at module
    level in a file that is not the owner. Imports and aliases are fine."""
    offenders = []
    for f in sorted(ROOT.glob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in tree.body:
            names = []
            if isinstance(node, ast.Assign):
                names = [t.id for t in node.targets if isinstance(t, ast.Name)]
                # an alias of the owner's object is not a definition
                if isinstance(node.value, ast.Name):
                    continue
            elif isinstance(node, ast.FunctionDef):
                names = [node.name]
            for name in names:
                if name in OWNERS and OWNERS[name] != f.name:
                    offenders.append(f"{f.name}: {name}")
    assert offenders == [], offenders


def test_the_guarded_week_parse_is_not_copied_inline():
    pattern = re.compile(r'removeprefix\("week-"\)\)\s*if\s+\w+\.startswith\("week-"\)\s+else\s+None')
    copies = [f.name for f in ROOT.glob("*.py")
              if pattern.search(f.read_text(encoding="utf-8")) and f.name != "config.py"]
    assert copies == [], copies
