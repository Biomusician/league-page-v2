"""One read-only view of a week's games, for every public surface that shows them.

Roles, stated once:

* The published issue's Common Tactical Picture is the editorial record:
  his previews as they shipped, immutable, one heading per game. It is the
  authority on what he wrote, and nothing here alters it.
* ``/matchups/`` is the working board for the current week: one card per
  game, where the game stands (records going in, then the score once the
  week is complete), his published preview when the issue has shipped and
  a computed Scout View when it has not, with the history, stakes and
  receipts around it.
* The front page's board and a team page's "next" row are the same cards,
  compressed, or seen from one roster's side.

All of them read this. A game is identified by `matchup_identity.matchup_key`
-- the two roster ids, which do not move. The anchor a page links with and
the slug the Desk keeps research under are display strings and are never
the join: the team page used to find a reader's opponent by splitting the
card's "A vs B" label and matching the other half against every public
name, which is the join this module exists to remove. Nothing here is
persisted; it is computed from the synced week, the Desk's intent rows and
the published snapshot, and goes away with the build.
"""
from __future__ import annotations

from dataclasses import dataclass

from leaguepage import matchup_identity
from leaguepage.matchup_interest import PROMINENCE_LEVELS
from leaguepage.publish import BLOCKED_MARKERS


@dataclass(frozen=True)
class Side:
    roster_id: int
    name: str              # the public name, callsign and all
    slug: str | None       # the team-page slug, or None when the site has none
    record: str            # "1-0", going into this week
    points: float | None   # this week's points, when any have been scored

    @property
    def bare_name(self) -> str:
        """The name as his prose uses it: the board's label carries the
        manager in parentheses and a preview does not."""
        return self.name.split("(")[0].strip()


@dataclass
class MatchupView:
    key: str                   # week:lo:hi
    week: int
    sides: tuple[Side, Side]
    packet_slug: str           # the Desk's research directory; display, never identity
    tags: list[str]
    prominence: str
    published: dict | None     # {"heading", "body"} out of the snapshot, or None
    scored: dict               # the compute_week entry: matchup, story_memory, state
    final: bool                # the week is complete, so the score is the line

    # ---- identity questions, answered by roster id

    @property
    def roster_ids(self) -> list[int]:
        return [s.roster_id for s in self.sides]

    def side_of(self, roster_id: int) -> Side | None:
        return next((s for s in self.sides if s.roster_id == int(roster_id)), None)

    def opponent_of(self, roster_id: int) -> Side | None:
        mine = self.side_of(roster_id)
        if mine is None:
            return None
        return next(s for s in self.sides if s is not mine)

    # ---- display

    @property
    def anchor(self) -> str:
        """Where a page links to this game. Built from the team-page slugs,
        the same ones the rest of the site uses, so it changes when a team
        is renamed -- which is why it is not the key."""
        return "-vs-".join(s.slug or f"roster-{s.roster_id}" for s in self.sides)

    @property
    def names(self) -> str:
        return " vs ".join(s.name for s in self.sides)

    @property
    def records(self) -> str:
        return " vs ".join(s.record for s in self.sides)

    @property
    def score(self) -> str | None:
        a, b = self.sides
        if a.points is None or not (a.points or b.points):
            return None
        return f"{a.points:g} – {b.points or 0:g}"

    @property
    def approved_text(self) -> str | None:
        """His published preview, when there is one and it is publishable."""
        text = (self.published or {}).get("body") or ""
        if not text or any(b in text for b in BLOCKED_MARKERS):
            return None
        return text

    def as_card(self, *, render_md) -> dict:
        """The dict the public templates read. Same keys as the board always
        had, plus the identity the templates never needed but the build now
        joins on."""
        text = self.approved_text
        return {
            "key": self.key,
            "roster_ids": self.roster_ids,
            "packet_slug": self.packet_slug,
            "anchor": self.anchor,
            "names": self.names,
            "records": self.records,
            "score": self.score,
            "final": bool(self.score) and self.final,
            "tags": list(self.tags),
            "prominence": self.prominence,
            "preview_html": render_md(text) if text else None,
            # His own opening sentence, selected and never rewritten, so the
            # card says something about this game instead of naming the two
            # teams twice.
            "excerpt": (matchup_identity.excerpt_of(
                text, names=tuple(s.bare_name for s in self.sides)) if text else None),
            # The disclosure the issue page makes about this same prose. The
            # excerpt strips the banner, so the mark travels with it.
            "prov": matchup_identity.provenance_of(text) if text else None,
        }


def _record(team: dict) -> str:
    rec = team.get("record") or {}
    return f"{rec.get('wins', 0)}-{rec.get('losses', 0)}"


def build_matchup_views(computed: dict | None, week: int, *, names: dict[int, dict],
                        slugs: dict[int, str], previews: dict[str, dict],
                        final: bool) -> list[MatchupView]:
    """Every game of the week, in editorial prominence order.

    `computed` is `matchup_packet.compute_week`'s output; `names` the
    resolved public names; `previews` is `matchup_identity.previews_from_snapshot`'s
    map, keyed the same way this is. Pure: no storage, no files.
    """
    if not computed:
        return []
    views: list[MatchupView] = []
    for sm in computed.get("scored") or []:
        m = sm["matchup"]
        key = matchup_identity.key_of_matchup(week, m)
        if not key:
            continue
        sides = tuple(
            Side(roster_id=int(t["roster_id"]),
                 name=(names.get(t["roster_id"]) or {}).get("name") or f"Roster {t['roster_id']}",
                 slug=slugs.get(t["roster_id"]),
                 record=_record(t),
                 points=t.get("points"))
            for t in m["teams"])
        views.append(MatchupView(
            key=key, week=int(week), sides=sides,
            packet_slug=m.get("matchup_slug") or key,
            tags=list(sm.get("tags") or []),
            prominence=((sm.get("state") or {}).get("prominence_override")
                        or sm.get("recommended_prominence") or "STANDARD"),
            published=previews.get(key),
            scored=sm, final=bool(final)))
    views.sort(key=lambda v: PROMINENCE_LEVELS.index(v.prominence)
               if v.prominence in PROMINENCE_LEVELS else len(PROMINENCE_LEVELS))
    return views


def view_for_roster(views: list[MatchupView], roster_id: int) -> MatchupView | None:
    """The game this roster is in this week, by id."""
    return next((v for v in views if v.side_of(roster_id)), None)
