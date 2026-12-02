"""Worst Ball: a separate fantasy game mode that rewards inefficient volume and mistakes.

Isolated from Disco Chat and The Surfeit. Nothing in here reads or writes the
conventional leagues' scoring, standings, editorial state or published issues;
the one read path into League Page data is `worstball.league_source`, which
opens `data/league.sqlite3` read-only. See docs/worstball/SPEC.md.
"""
