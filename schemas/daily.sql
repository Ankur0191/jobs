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
  insert into public.hiring_jobs as old (id, organization_id, competitor_id, source_type, external_job_id, title, canonical_url, company_name, company_verified, description, location, posted_text, posted_at, employment_type, first_seen_at, last_seen_at, last_changed_at, is_active, content_hash, raw_data, department, job_category, city, country, source_url, source_portal)
  select id, organization_id, competitor_id, source_type, external_job_id, title, canonical_url, company_name, company_verified, description, location, posted_text, posted_at, employment_type, first_seen_at, last_seen_at, last_changed_at, is_active, content_hash, raw_data, department, job_category, city, country, source_url, source_portal from jsonb_populate_record(null::public.hiring_jobs, item->'h')
  on conflict (competitor_id,source_type,external_job_id) do update set
    organization_id = excluded.organization_id,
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
    source_portal = excluded.source_portal;
  insert into public.career_jobs as old (id, career_source_id, organization_id, company_table, company_id, company_refs, company_name, company_domain, source_type, external_job_id, title, canonical_url, description, location, posted_at, employment_type, work_arrangement, department, seniority, first_seen_at, last_seen_at, last_changed_at, is_active, content_hash, raw_data)
  select id, career_source_id, organization_id, company_table, company_id, company_refs, company_name, company_domain, source_type, external_job_id, title, canonical_url, description, location, posted_at, employment_type, work_arrangement, department, seniority, first_seen_at, last_seen_at, last_changed_at, is_active, content_hash, raw_data from jsonb_populate_record(null::public.career_jobs, item->'c')
  on conflict (career_source_id,external_job_id) do update set
    organization_id = excluded.organization_id,
    company_table = excluded.company_table,
    company_id = excluded.company_id,
    company_refs = excluded.company_refs,
    company_name = excluded.company_name,
    company_domain = excluded.company_domain,
    source_type = excluded.source_type,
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
    raw_data = excluded.raw_data;
  insert into public.crawl_versions(competitor_id,external_job_id,fingerprint)
  values ((item->'h'->>'competitor_id')::uuid,item->'h'->>'external_job_id',item->>'fingerprint')
  on conflict (competitor_id,external_job_id) do update
  set fingerprint=excluded.fingerprint, processed_at=now();
 end loop;
end $$;
revoke execute on function public.commit_job_batch(jsonb) from public, anon, authenticated;
grant execute on function public.commit_job_batch(jsonb) to service_role;
