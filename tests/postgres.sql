-- Disposable CI database only. Synthetic defaults stand in for undisclosed expressions.
create role anon;
create role authenticated;
create role service_role;
create table organizations(id uuid primary key);
create table competitors (
  added_at date NULL,
  careers_url text NULL,
  core_business text[] NULL DEFAULT '{}',
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  description text NULL,
  domain text NOT NULL,
  employees text NULL,
  employees_raw integer NULL,
  external_id text NULL,
  growth text NULL,
  growth_raw numeric NULL,
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  is_primary boolean NULL DEFAULT true,
  is_tracked boolean NULL DEFAULT true,
  key_markets text[] NULL DEFAULT '{}',
  logo_storage_path text NULL,
  logo_updated_at timestamp with time zone NULL,
  logo_url text NULL,
  name text NOT NULL,
  organization_id uuid NOT NULL,
  revenue text NULL,
  revenue_raw numeric NULL,
  scraping_urls jsonb NULL DEFAULT '{}',
  slug text NOT NULL,
  status text NULL DEFAULT 'active',
  updated_at timestamp with time zone NOT NULL DEFAULT now(),
  website text NULL,
  FOREIGN KEY (organization_id) REFERENCES organizations(id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX competitors_org_external_id_key ON public.competitors USING btree (organization_id, external_id) WHERE (external_id IS NOT NULL);
CREATE UNIQUE INDEX competitors_org_id_id_rag_uq ON public.competitors USING btree (organization_id, id);
CREATE UNIQUE INDEX competitors_organization_id_slug_key ON public.competitors USING btree (organization_id, slug);
CREATE UNIQUE INDEX competitors_pkey ON public.competitors USING btree (id);
create table career_sources (
  company_domain text NOT NULL,
  company_id uuid NOT NULL,
  company_name text NOT NULL,
  company_refs jsonb NOT NULL DEFAULT '{}',
  company_table text NOT NULL,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  discovery_url text NULL,
  homepage_url text NOT NULL,
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  last_checked_at timestamp with time zone NULL,
  last_error_message text NULL,
  last_http_status integer NULL,
  last_job_count integer NOT NULL DEFAULT 0,
  last_successful_crawl_at timestamp with time zone NULL,
  metadata jsonb NOT NULL DEFAULT '{}',
  next_refresh_at timestamp with time zone NOT NULL DEFAULT now(),
  organization_id uuid NOT NULL,
  source_type text NOT NULL,
  source_url text NOT NULL,
  status text NOT NULL DEFAULT 'active',
  updated_at timestamp with time zone NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX career_sources_natural_key ON public.career_sources USING btree (organization_id, company_domain, source_type, source_url);
CREATE UNIQUE INDEX career_sources_pkey ON public.career_sources USING btree (id);
create table hiring_jobs (
  applicant_count integer NULL,
  canonical_url text NULL,
  city text NULL,
  company_name text NULL,
  company_verified boolean NULL,
  competitor_id uuid NOT NULL,
  content_hash text NULL,
  country text NULL,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  department text NULL,
  description text NULL,
  employment_type text NULL,
  external_job_id text NOT NULL,
  first_seen_at timestamp with time zone NOT NULL DEFAULT now(),
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  is_active boolean NOT NULL DEFAULT true,
  job_category text NULL,
  last_changed_at timestamp with time zone NULL,
  last_seen_at timestamp with time zone NOT NULL DEFAULT now(),
  location text NULL,
  organization_id uuid NOT NULL,
  posted_at timestamp with time zone NULL,
  posted_text text NULL,
  raw_data jsonb NOT NULL DEFAULT '{}',
  source_portal text NULL,
  source_type text NOT NULL DEFAULT 'active',
  source_url text NULL,
  title text NOT NULL,
  updated_at timestamp with time zone NOT NULL DEFAULT now(),
  work_arrangement text NULL,
  FOREIGN KEY (competitor_id) REFERENCES competitors(id),
  FOREIGN KEY (organization_id) REFERENCES organizations(id)
);
CREATE UNIQUE INDEX hiring_jobs_external_identity_key ON public.hiring_jobs USING btree (competitor_id, source_type, external_job_id);
CREATE UNIQUE INDEX hiring_jobs_pkey ON public.hiring_jobs USING btree (id);
create table career_jobs (
  canonical_url text NULL,
  career_source_id uuid NOT NULL,
  company_domain text NOT NULL,
  company_id uuid NOT NULL,
  company_name text NOT NULL,
  company_refs jsonb NOT NULL DEFAULT '{}',
  company_table text NOT NULL,
  content_hash text NULL,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  department text NULL,
  description text NULL,
  employment_type text NULL,
  external_job_id text NOT NULL,
  first_seen_at timestamp with time zone NOT NULL DEFAULT now(),
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  is_active boolean NOT NULL DEFAULT true,
  last_changed_at timestamp with time zone NULL,
  last_seen_at timestamp with time zone NOT NULL DEFAULT now(),
  location text NULL,
  organization_id uuid NOT NULL,
  posted_at timestamp with time zone NULL,
  raw_data jsonb NOT NULL DEFAULT '{}',
  seniority text NULL,
  source_type text NOT NULL,
  title text NOT NULL,
  updated_at timestamp with time zone NOT NULL DEFAULT now(),
  work_arrangement text NULL,
  FOREIGN KEY (career_source_id) REFERENCES career_sources(id) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX career_jobs_pkey ON public.career_jobs USING btree (id);
CREATE UNIQUE INDEX career_jobs_source_external_key ON public.career_jobs USING btree (career_source_id, external_job_id);
\ir ../schemas/daily.sql
\ir ../schemas/daily.sql
do $test$
declare
 org uuid := gen_random_uuid(); other_org uuid := gen_random_uuid();
 cid uuid := gen_random_uuid(); src uuid := gen_random_uuid();
 h jsonb; c jsonb; payload jsonb;
begin
 insert into organizations values (org),(other_org);
 insert into competitors(id,organization_id,name,domain,slug)
 values(cid,org,'Fixture','fixture.invalid','fixture');
 insert into career_sources(id,organization_id,company_table,company_id,company_name,company_domain,homepage_url,source_url,source_type)
 values(src,org,'competitors',cid,'Fixture','fixture.invalid','https://fixture.invalid','https://fixture.invalid/jobs','website');
 h := jsonb_build_object('id',gen_random_uuid(),'organization_id',org,'competitor_id',cid,
 'source_type','career_site','source_url','https://fixture.invalid/jobs','canonical_url','https://fixture.invalid/job/42',
 'external_job_id','42','title','Engineer','first_seen_at','2026-01-01T00:00:00Z',
 'last_seen_at',now(),'is_active',true,'raw_data','{}'::jsonb);
 c := h || jsonb_build_object('id',gen_random_uuid(),'career_source_id',src,'company_id',cid,
 'company_table','competitors','company_name','Fixture','company_domain','fixture.invalid',
 'company_refs','[]'::jsonb,'source_type','website');
 payload := jsonb_build_object('h',h,'c',c,'fingerprint','v1');
 perform commit_job_batch(jsonb_build_array(payload));
 h := h || jsonb_build_object('title','Senior Engineer','first_seen_at',now());
 c := c || jsonb_build_object('title','Senior Engineer','first_seen_at',now());
 payload := jsonb_build_object('h',h,'c',c,'fingerprint','v2');
 perform commit_job_batch(jsonb_build_array(payload));
 if (select count(*) from hiring_jobs)<>1 or (select count(*) from career_jobs)<>1
 or (select count(*) from crawl_versions where fingerprint='v2')<>1
 or exists(select from hiring_jobs where first_seen_at<>'2026-01-01T00:00:00Z' or title<>'Senior Engineer')
 or exists(select from career_jobs where first_seen_at<>'2026-01-01T00:00:00Z' or title<>'Senior Engineer')
 then raise exception 'Upsert failed'; end if;
 update career_jobs set company_id=gen_random_uuid();
 begin
  perform commit_job_batch(jsonb_build_array(jsonb_set(payload,'{h,title}','"Wrong"')));
  raise exception 'Accepted wrong career owner';
 exception when raise_exception then
  if sqlerrm <> 'Career owner mismatch' then raise; end if;
 end;
 if exists(select from hiring_jobs where title='Wrong') then raise exception 'Partial write'; end if;
 update hiring_jobs set organization_id=other_org;
 begin
  perform commit_job_batch(jsonb_build_array(payload));
  raise exception 'Accepted wrong hiring owner';
 exception when raise_exception then
  if sqlerrm <> 'Hiring owner mismatch' then raise; end if;
 end;
 raise notice 'PASS: migration replay, dual upsert, first_seen_at, owner rejection and rollback';
end $test$;
