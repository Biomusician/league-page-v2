-- 0011: the Commissioner may feature an included story on the front page.
--
-- `featured` is explicit intent, recorded with the include decision and
-- cleared by any other decision. The front page reads it only to choose
-- among items its own ranking already allows to lead; it cannot lift a
-- stale or minor item. Integer rather than boolean so a SQLite 0/1 travels
-- through the import unchanged, like the other flags this table carries.

alter table story_decisions add column if not exists featured integer not null default 0;
