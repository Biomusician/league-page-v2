-- 0009: matchup_state is keyed on the two rosters that played, and owns its slug.
--
-- The key was `matchup_slug`, a display string built from the Sleeper team
-- name. A manager renaming his team on Sleeper moved the key out from under
-- the row: The Surfeit's week 1 held seven rows for five games, two of them
-- stranded with the angle the Commissioner chose and no draft, and a third
-- (`roster-2-vs-roster-5`, fifty revisions deep and published) lost to a
-- rename that made today's slug `roster-2-vs-reserve-stuff`, which had no
-- row, no directory and no draft. The two roster ids do not move.
--
-- The row now OWNS the slug: it is the name of the research directory and of
-- the `matchup:<slug>` prose key, minted the first time the game is written
-- about and never recomputed. `status` is dropped. Publication never advanced
-- it, the public board stopped reading it in `c4e904f`, two of its eight
-- values were never written, and everything the Desk needs -- is there a
-- draft, has an angle been chosen, does CTP's approval cover this text -- is
-- derivable from the draft and `covered_sha`.
--
-- Rows are not carried across here. Mapping a slug to a roster pair needs the
-- week's Sleeper rows and a dry run a person can read, so it is done locally
-- by scripts/rekey_matchup_state.py and the result reaches this table through
-- scripts/import_editorial_state.py. The cloud's rows were a mirror of the
-- local ones and nothing is cut over (docs/HANDOFF.md), so deleting the
-- un-keyed rows loses nothing that the re-import does not put back.
--
-- Idempotent, and safe against a database that already has 0001 and 0006.

alter table matchup_state add column if not exists roster_lo integer;
alter table matchup_state add column if not exists roster_hi integer;
alter table matchup_state add column if not exists slug text;

-- Un-keyed rows are the slug-keyed mirror; see above.
delete from matchup_state where roster_lo is null or roster_hi is null;

do $$
begin
  if exists (
    select 1 from pg_constraint
     where conrelid = 'matchup_state'::regclass and contype = 'p'
       and array_length(conkey, 1) = 4
  ) then
    alter table matchup_state drop constraint matchup_state_pkey;
  end if;
  if not exists (
    select 1 from pg_constraint
     where conrelid = 'matchup_state'::regclass and contype = 'p'
  ) then
    alter table matchup_state
      alter column roster_lo set not null,
      alter column roster_hi set not null,
      alter column slug set not null,
      add primary key (league_slug, season, week, roster_lo, roster_hi);
  end if;
end $$;

alter table matchup_state drop column if exists matchup_slug;
alter table matchup_state drop column if exists status;

do $$
begin
  if not exists (
    select 1 from pg_constraint
     where conrelid = 'matchup_state'::regclass and conname = 'matchup_state_pair_ck'
  ) then
    alter table matchup_state
      add constraint matchup_state_pair_ck check (roster_lo < roster_hi);
  end if;
end $$;

comment on column matchup_state.slug is
  'The research directory and prose-key name this game was written under. '
  'Minted once, on the first write about the game, and never recomputed: a '
  'rename on Sleeper changes what analyze_week would compute and changes '
  'nothing here.';
