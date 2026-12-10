-- Catalog metadata only. Run in Supabase SQL Editor. No application rows or credentials.
begin transaction read only;
with targets as (
  select oid, relname
  from pg_catalog.pg_class
  where relnamespace = 'public'::regnamespace
    and relname in ('competitors','career_sources','hiring_jobs','career_jobs')
), checks as (
  select t.relname as table_name, 'column' as kind, a.attname::text as object_name,
         format_type(a.atttypid, a.atttypmod) ||
           case when a.attnotnull then ' NOT NULL' else ' NULL' end ||
           case when a.atthasdef then ' DEFAULT PRESENT' else '' end as definition
  from targets t join pg_catalog.pg_attribute a on a.attrelid=t.oid
  where a.attnum>0 and not a.attisdropped
  union all
  select t.relname, 'unique index', i.indexrelid::regclass::text,
         pg_get_indexdef(i.indexrelid) ||
         case when i.indisvalid and i.indimmediate and i.indpred is null
              and i.indexprs is null then ' [eligible]' else ' [review]' end
  from targets t join pg_catalog.pg_index i on i.indrelid=t.oid
  where i.indisunique
  union all
  select t.relname, 'foreign key', c.conname::text, pg_get_constraintdef(c.oid)
  from targets t join pg_catalog.pg_constraint c on c.conrelid=t.oid
  where c.contype='f'
)
select * from checks order by table_name,kind,object_name;
rollback;
