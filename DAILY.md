# Production schedule

RivalMap daily hiring (.github/workflows/hiring.yml) runs at 00:17 UTC daily. Manual dispatch also writes. Workflow edits only run tests and read-only configuration checks. Disable this workflow in Actions to stop production ingestion.

The scheduled module selects is_tracked companies with tracked, recently-added or active status. It checks hiring_jobs by organization, competitor and career_site before detail visits. It skips existing IDs or normalized URLs even after edits. Listing pages still need discovery. The runner uses career_jobs.company_id and hiring_jobs.competitor_id. It inserts career records first and can reuse them after an interrupted hiring insert. The writes are separate requests. No migration, updates to completed jobs or closures are required. Inspect RESULT lines for errors, deferred jobs and scoped coverage. Three workers share one runner. Each board has five minutes for new details after discovery. Deferred jobs are eligible on subsequent days. A failing board leaves the overall run red.

## Separate staging pipeline

The notes below describe the migration-backed daily.py path and its validation workflow. Do not schedule that path alongside scheduled.py.

Base 2309758 contains no Actions workflow, tests, DDL, recordings or production logs. GitHub returned zero schedule, push and manual runs for that commit. The local recorder, file history and sync command are useful for diagnosis but an ephemeral runner loses them. Legacy sync reads historical observations, upserts unchanged rows and generates snapshots. Do not schedule both paths.

| Source | Baseline | Daily strategy and remaining check |
|---|---|---|
| SGS | Six accordion departments | Check all six sections or report the SmartRecruiters fallback as scoped |
| Bureau Veritas | Phenom payloads | Traverse unfiltered offsets and reconcile unique requisitions. Use teasers for revision detection only |
| DEKRA | Search URL | Check jobTitle-link and numbered pagination |
| TÜV SÜD | Filtered pageNumber URL | Validate rendered links and forward control |
| DNV | Business unit query | Verify all filters and pagination |
| TÜV Rheinland | Locale landing page | Confirm canonical board and language |
| Intertek | Landing page | Confirm external ATS and employer boundary |
| Applus+ | Landing page | Track corporate, North America and IDIADA separately |
| Kiwa | Careers portal | Verify card links and pagination |
| Cotecna | Media site | Verify board redirect |
| MISTRAS Group | Company page | Verify external board |

Additional candidates use configurable SuccessFactors, Lever, Greenhouse, Workday, Oracle or custom DOM profiles. Require an advertised count selector (total) or a verified end marker (terminal) before accepting a run. Set scroll true for infinite scroll. Custom boards also require links. See [live evidence](LIVE.md) for board-specific results. The Intertek site linked directly to Oracle CX_2001. Reviewed routes live in jobs_crawler/adapters/routes.py. Use crawl_options.url with custom selectors for an explicit override. Only the configured active rows define the production cohort.

## Recovery and scope

Run python -m jobs_crawler.daily only against a reviewed database. Discovery must finish before detail processing begins. Each batch of up to 40 accepted jobs commits with its fingerprints. A later detail failure leaves completed batches intact and records partial if anything was written. Five consecutive detail failures stop that source. The next pass compares listings again and retries missing records. Never infer closure from absence.

Applus+ fans out from one tracked row unless crawl_options.url specifies a single override. Each board has its own history and source. Cotecna, North America and IDIADA require two identical URL sets with terminal evidence. These produce scoped results. The SGS fallback uses a stable footer and has no independent total. Scoped runs cannot certify full employer coverage. Do not sum regions as unique global vacancies.

## Deployment gates

1. Inspect staging competitors and job tables against schemas/daily.sql. Confirm UUID keys, existing conflict constraints and service role access. Apply the additive migration in staging. The function assumes the columns used by the legacy uploader. Never put secrets in crawl_options. Restrict configuration writes to trusted administrators and isolate runner egress from private networks.
2. Verify active flags. Require status active, is_tracked true and crawl_options.enabled omitted or true. Supply name, slug, organization_id, domain and careers_url. For example crawl_options can be {"enabled":true,"url":"https://example.org/openings","links":"a.vacancy","next":"button.next","total":"#result-count"}. Use an employer-specific board. SGS and BV retain registry source identities. The actual discovery URL is recorded separately. Other slugs need no code for supported public boards. Custom portals may need new adapters.
3. Scheduling for this staging path is disabled. The branch push check runs on edits to daily.yml on the review branch. Public browser probes require the live_probe dispatch option or an explicitly labeled [live-probe] review push for the targeted subset. No production credentials are passed to validation. It uses preinstalled headless Chrome. For local checks run python -m unittest discover -s tests -v and CRAWL_CHANNEL=chrome python -m tests.smoke with Chrome installed.
4. The staging environment requires STAGING_PROJECT_REF as a GitHub variable and STAGING_SUPABASE_URL and STAGING_SUPABASE_SERVICE_ROLE_KEY as separate secrets. The repository SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY refer to production and must never be used for staging. Use a dedicated staging project. The known legacy default project is blocked. Run only the guard block through end $guard$ in the staging SQL Editor first, followed by rollback. Review the database types, policies and foreign keys separately. After review and migration, run python -m jobs_crawler.staging with these variables or select staging in manual dispatch once the workflow is available on the default branch. The runner restricts writes to one SGS and Bureau Veritas pair in one organization, executes two passes and checks stable IDs, timestamps, job hashes and skip counts. A legitimate new vacancy between passes fails the strict comparison and requires review.
5. Compare coverage with each employer's published totals and inspect sampled rows in both tables. Confirm the second run skips unchanged records, a changed card triggers one update, first_seen_at is preserved, and a failed transaction leaves no checkpoint. Add and deactivate a staging company. Inspect crawl_history stats and stale running rows after interruption. Failed sources turn the workflow red. Disable the workflow to stop ingestion.

## Limits

Listing pages are revisited to detect changes and reordered results. Only listing-visible revisions trigger detail refresh. Generic keys use canonical URLs, so changed paths can create duplicates. History tracks runs and current fingerprints, without automatic closure or historical job snapshots. Legacy seed matching relies on shared external IDs. Empty boards require review. Authenticated sites require operator renewal. Unrecognized next controls can truncate results. Confirm selectors before rollout. Monitor long sources against the shared time limit. Playwright and Actions remain the only orchestration dependencies. Adding a second scheduler or crawler framework would not establish portal coverage.

Local evidence covers simulated storage, registry routing, unchanged and changed cards, retry after failure, legacy seeding, JSON-LD traversal and dynamic registration. Local Chromium installation returned 403. [Actions run 48258259405](https://github.com/Divyanshmandhotra/jobs/actions/runs/48258259405) passed nine tests and headless Chrome fixtures for numbered navigation, load more, DOM and JSON-LD extraction and truncated results. Both repository secrets were present. [Production metadata check](https://github.com/Divyanshmandhotra/jobs/actions/runs/48259029669) verified 74 selected columns via GET with limit=0. The later read-only browser probes are documented separately. No production database writes were tested. Run schemas/inspect_production.sql for read-only catalog inspection.
