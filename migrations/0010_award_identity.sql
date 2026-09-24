-- 0010: an award remembers which roster it went to.
--
-- `winner` is what he typed: a team name, a slug, a player, free text. The
-- team page matched that text against today's slug or name, so a rename
-- moved an award from one page to another. The roster the text named is
-- now fixed at decision time, while the name typed and the names in force
-- are the same names. NULL when it named none (a player, free text) or more
-- than one (a shared name); those rows still match by text, as before.

alter table award_decisions add column if not exists winner_roster_id integer;
