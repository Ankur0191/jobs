# Daily discovery • rollout review

Base 2309758 contains no Actions workflow, tests, DDL, recordings or production logs. GitHub returned zero schedule, push and manual runs for that commit. The local recorder, file history and sync command are useful for diagnosis but an ephemeral runner loses them. Legacy sync reads historical observations, upserts unchanged rows and generates snapshots. Do not schedule both paths.

| Source | Baseline | Daily strategy and remaining check |
|---|---|---|
| SGS | Six accordion departments | Preserve expansion, compare requisitions, check SmartRecruiters detail selectors |
| Bureau Veritas | Phenom payloads | Preserve category completeness checks, verify full descriptions versus teasers |
| DEKRA | Search URL | Check jobTitle-link and numbered pagination |
| TÜV SÜD | Filtered pageNumber URL | Validate rendered links and forward control |
| DNV | Business unit query | Verify all filters and pagination |
| TÜV Rheinland | Locale landing page | Confirm canonical board and language |
| Intertek | Landing page | Confirm external ATS and employer boundary |
| Applus+ | Landing page | Check regional coverage |
| Kiwa | Careers portal | Verify card links and pagination |
| Cotecna | Media site | Verify board redirect |
| MISTRAS Group | Company page | Verify external board |

Last nine use the same provisional public board adapter. No live coverage is established. Leave the unmapped Oracle URL unassigned. Only the configured active rows define the production cohort.

## Deployment gates

1. Inspect staging competitors and job tables against schemas/daily.sql. Confirm UUID keys, existing conflict constraints and service role access. Apply the additive migration in staging. The function assumes the columns used by the legacy uploader. Never put secrets in crawl_options. Restrict configuration writes to trusted administrators and isolate runner egress from private networks.
2. Verify active flags. Rows with active or is_active false, non-active status or crawl_options.enabled false are excluded. Without those columns set enabled true explicitly. Supply name, slug, organization_id, domain and careers_url. For example crawl_options can be {"enabled":true,"url":"https://example.org/openings","links":"a.vacancy","next":"button.next"}. Use an employer-specific board. SGS and BV default to their filtered registry URLs. Other slugs need no code for supported public boards. Custom portals may need new adapters.
3. Set Actions secrets SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY for staging. Manual dispatch defaults to fixture tests only. With live selected it writes data. Schedule on the default branch is 02:17 UTC daily. Do not merge until validated. For local checks run python -m unittest discover -s tests -v then python -m playwright install chromium --no-shell and xvfb-run -a python -m tests.smoke. Run xvfb-run -a python -m jobs_crawler.daily against staging twice.
4. Compare coverage with each employer's published totals and inspect sampled rows in both tables. Confirm the second run skips unchanged records, a changed card triggers one update, first_seen_at is preserved, and a failed transaction leaves no checkpoint. Add and deactivate a staging company. Inspect crawl_history stats and stale running rows after interruption. Failed sources turn the workflow red. Disable the workflow to stop ingestion.

## Limits

Listing pages are revisited to detect changes and reordered results. Only listing-visible revisions trigger detail refresh. Generic keys use canonical URLs, so changed paths can create duplicates. History tracks runs and current fingerprints, without automatic closure or historical job snapshots. Legacy seed matching relies on shared external IDs. Empty boards require review. Authenticated sites require operator renewal. Unrecognized next controls can truncate results. Confirm selectors before rollout. Monitor long sources against the shared time limit. Playwright and Actions remain the only orchestration dependencies. Adding a second scheduler or crawler framework would not establish portal coverage.

Local evidence covers simulated storage, registry routing, unchanged and changed cards, retry after failure, legacy seeding, JSON-LD traversal and dynamic registration. Chromium installation returned 403. No live browser or Supabase execution was verified.
