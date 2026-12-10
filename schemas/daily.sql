begin;
-- Fail before DDL if the legacy projections or conflict targets do not match.
do $guard$
declare spec record; missing text;
begin
 for spec in select * from (values
  ('hiring_jobs', 'id,organization_id,competitor_id,source_type,external_job_id,title,canonical_url,company_name,company_verified,description,location,posted_text,posted_at,employment_type,first_seen_at,last_seen_at,last_changed_at,is_active,content_hash,raw_data,department,job_category,city,country,source_url,source_portal', 'competitor_id,source_type,external_job_id'),
  ('career_jobs', 'id,career_source_id,organization_id,company_table,company_id,company_refs,company_name,company_domain,source_type,external_job_id,title,canonical_url,description,location,posted_at,employment_type,work_arrangement,department,seniority,first_seen_at,last_seen_at,last_changed_at,is_active,content_hash,raw_data', 'career_source_id,external_job_id'),
  ('competitors', 'id,organization_id,slug,name,domain,careers_url,website,is_tracked,status', null),
  ('career_sources', 'id,organization_id,company_id,company_table,source_type,source_url,company_domain,company_refs,company_name,homepage_url,discovery_url,status,next_refresh_at,metadata,last_checked_at,updated_at', 'organization_id,company_domain,source_type,source_url')
 ) as requirements(tbl,cols,keys) loop
  select string_agg(col, ',') into missing
  from unnest(string_to_array(spec.cols, ',')) as u(col)
  where not exists (select from information_schema.columns c
    where c.table_schema='public' and c.table_name=spec.tbl and c.column_name=col);
  if missing is not null then raise exception 'Missing %.%',spec.tbl,missing; end if;
  if spec.keys is not null and not exists (
   select 1 from pg_index i
   where i.indrelid=to_regclass('public.'||spec.tbl)
     and i.indisunique and i.indisvalid and i.indimmediate
     and i.indpred is null and i.indexprs is null
     and (select array_agg(a.attname::text order by a.attname)
          from unnest(i.indkey) with ordinality k(num,pos)
          join pg_attribute a on a.attrelid=i.indrelid and a.attnum=k.num
          where k.pos<=i.indnkeyatts)
         = array(select x from unnest(string_to_array(spec.keys,',')) x order by x)
  ) then raise exception 'Missing unique index %.%',spec.tbl,spec.keys; end if;
 end loop;
 if not exists (select from information_schema.columns where table_schema='public'
    and table_name='competitors' and column_name='id' and data_type='uuid')
 then raise exception 'Expected competitors.id uuid'; end if;
end $guard$;
-- Apply after the existing RivalMap tables. Never expose configuration to browser clients.
alter table public.competitors add column if not exists crawl_options jsonb default '{}';
create table if not exists public.crawl_versions (
  competitor_id uuid not null references public.competitors(id),
  external_job_id text not null, fingerprint text not null,
  processed_at timestamptz not null default now(),
  primary key(competitor_id,external_job_id)
);
create table if not exists public.crawl_history (
  run_id uuid primary key, competitor_id uuid not null references public.competitors(id),
  started_at timestamptz default now(), finished_at timestamptz,
  status text not null, stats jsonb default '{}'
);
alter table public.crawl_versions enable row level security;
alter table public.crawl_history enable row level security;
revoke all on public.crawl_versions, public.crawl_history from anon, authenticated;
grant select, insert, update on public.crawl_versions, public.crawl_history to service_role;

create or replace function public.commit_job_batch(batch jsonb) returns void
language plpgsql security invoker set search_path = public, pg_temp as $$
declare item jsonb;
begin
 for item in select value from jsonb_array_elements(batch) loop
  if not exists (
    select from public.competitors co join public.career_sources src
      on src.company_id=co.id and src.organization_id=co.organization_id
    where co.id=(item->'h'->>'competitor_id')::uuid
      and co.id=(item->'c'->>'company_id')::uuid
      and src.id=(item->'c'->>'career_source_id')::uuid
      and src.company_table='competitors' and item->'c'->>'company_table'='competitors'
      and src.source_type::text=item->'c'->>'source_type'
      and src.source_url=item->'h'->>'source_url'
      and co.organization_id::text=item->'h'->>'organization_id'
      and co.organization_id::text=item->'c'->>'organization_id'
      and item->'h'->>'source_type'='career_site'
      and item->'h'->>'external_job_id'=item->'c'->>'external_job_id'
      and item->'h'->>'canonical_url'=item->'c'->>'canonical_url'
  ) then raise exception 'Invalid job attribution'; end if;
  insert into public.hiring_jobs as old (id, organization_id, competitor_id, source_type, external_job_id, title, canonical_url, company_name, company_verified, description, location, posted_text, posted_at, employment_type, first_seen_at, last_seen_at, last_changed_at, is_active, content_hash, raw_data, department, job_category, city, country, source_url, source_portal)
  select id, organization_id, competitor_id, source_type, external_job_id, title, canonical_url, company_name, company_verified, description, location, posted_text, posted_at, employment_type, first_seen_at, last_seen_at, last_changed_at, is_active, content_hash, raw_data, department, job_category, city, country, source_url, source_portal from jsonb_populate_record(null::public.hiring_jobs, item->'h')
  on conflict (competitor_id,source_type,external_job_id) do update set
    title = excluded.title,
    canonical_url = excluded.canonical_url,
    company_name = excluded.company_name,
    company_verified = excluded.company_verified,
    description = coalesce(excluded.description, old.description),
    location = coalesce(excluded.location, old.location),
    posted_text = excluded.posted_text,
    posted_at = coalesce(excluded.posted_at, old.posted_at),
    employment_type = coalesce(excluded.employment_type, old.employment_type),
    last_seen_at = excluded.last_seen_at,
    last_changed_at = excluded.last_changed_at,
    is_active = excluded.is_active,
    content_hash = excluded.content_hash,
    raw_data = excluded.raw_data,
    department = coalesce(excluded.department, old.department),
    job_category = excluded.job_category,
    city = coalesce(excluded.city, old.city),
    country = coalesce(excluded.country, old.country),
    source_url = excluded.source_url,
    source_portal = excluded.source_portal
    where old.organization_id=excluded.organization_id;
  if not found then raise exception 'Hiring owner mismatch'; end if;
  insert into public.career_jobs as old (id, career_source_id, organization_id, company_table, company_id, company_refs, company_name, company_domain, source_type, external_job_id, title, canonical_url, description, location, posted_at, employment_type, work_arrangement, department, seniority, first_seen_at, last_seen_at, last_changed_at, is_active, content_hash, raw_data)
  select id, career_source_id, organization_id, company_table, company_id, company_refs, company_name, company_domain, source_type, external_job_id, title, canonical_url, description, location, posted_at, employment_type, work_arrangement, department, seniority, first_seen_at, last_seen_at, last_changed_at, is_active, content_hash, raw_data from jsonb_populate_record(null::public.career_jobs, item->'c')
  on conflict (career_source_id,external_job_id) do update set
    company_refs = excluded.company_refs,
    company_name = excluded.company_name,
    company_domain = excluded.company_domain,
    title = excluded.title,
    canonical_url = excluded.canonical_url,
    description = coalesce(excluded.description, old.description),
    location = coalesce(excluded.location, old.location),
    posted_at = coalesce(excluded.posted_at, old.posted_at),
    employment_type = coalesce(excluded.employment_type, old.employment_type),
    work_arrangement = excluded.work_arrangement,
    department = coalesce(excluded.department, old.department),
    seniority = excluded.seniority,
    last_seen_at = excluded.last_seen_at,
    last_changed_at = excluded.last_changed_at,
    is_active = excluded.is_active,
    content_hash = excluded.content_hash,
    raw_data = excluded.raw_data
    where old.organization_id=excluded.organization_id and old.company_id=excluded.company_id
      and old.company_table=excluded.company_table and old.source_type=excluded.source_type;
  if not found then raise exception 'Career owner mismatch'; end if;
  insert into public.crawl_versions(competitor_id,external_job_id,fingerprint)
  values ((item->'h'->>'competitor_id')::uuid,item->'h'->>'external_job_id',item->>'fingerprint')
  on conflict (competitor_id,external_job_id) do update
  set fingerprint=excluded.fingerprint, processed_at=now();
 end loop;
end $$;
revoke execute on function public.commit_job_batch(jsonb) from public, anon, authenticated;
grant execute on function public.commit_job_batch(jsonb) to service_role;
commit;
