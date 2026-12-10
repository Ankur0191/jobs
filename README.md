# RivalMap Workforce Intelligence Crawler

See [daily discovery and rollout](DAILY.md) for the scheduled pipeline. The commands below cover the local recorder and legacy upload path.

A local Playwright-based recorder and replay crawler for competitor career portals. The first supported sites are SGS and Bureau Veritas.

## What it does

1. **Learn:** opens a persistent, headed Chromium profile so you can navigate the career site yourself. It records meaningful clicks, filter changes, text inputs, scrolling, SPA navigation, relevant network requests, and page snapshots.
2. **Save:** writes a site-specific playbook, event log, network log, and DOM-derived observations under `recordings/<site>/`.
3. **Replay:** replays the saved interaction sequence in Chromium (always headed), captures job listings and follows pagination.
4. **Enrich:** optionally visits discovered job-detail URLs and stores the full visible description text for later attribute extraction.

The recorder captures interaction evidence. It does not magically infer every loop from one click; for Bureau Veritas, demonstrate selecting all the required departments and applying the filter during the learning session. The exact interaction sequence is saved for replay. We can generalize repeated category selection into a site-specific loop after inspecting the first recording.

**SGS special handling:** the replay engine does not replay the clicks or pixel scroll positions from your demonstration. It ignores the recorded incidental clicks, enumerates the six configured department accordions, and clicks each department’s `Show more` control repeatedly until it disappears or two consecutive clicks reveal no additional DOM content. Each department expansion is saved in the run report. A safety cap of 300 clicks per department prevents a stuck infinite loop; a cap or no-growth stop is reported as potentially incomplete.

**SGS job-card fields:** the extractor reads the SmartRecruiters card `h4` as the job title, the card’s first `p` as its portal category/industry, the `dl` element whose class contains `location` as location, and the non-location metadata `dl` as employment type. For example, the sample card becomes title `MFL Lead Technician- Tank Inspection`, category `Industries & Environment (I&E)`, location `Doha, Qatar`, and employment type `Full-time`. The same listing fields are copied into the saved job-detail record.

**SGS accordion handling:** the adapter uses the supplied page-source structure directly: `article[class*="AccordionItemComponent_accordion-item"]`, its child `button[class*="AccordionItemComponent_accordion-item__button"]`, its child `h3[class*="AccordionItemComponent_accordion-item__headline"]`, and the content panel `div[class*="AccordionItemComponent_accordion-item__content"]`. It waits for all six accordions to hydrate, clicks the header button if the article/content do not have the `--is-active` class, and verifies both become active. Within that content panel it finds `button[aria-label="Show more"]` (also checking the generated `AccordionContentResults` class), clicks it, waits for the number of SmartRecruiters cards to increase, and saves the cards before the next click. It repeats until the Show more button disappears. Cards are extracted only from the current department article, never from collapsed or other department panels. The run report records whether the accordion opened, click count, initial/final card counts, remaining button and stop reason.

**Scroll recording:** new learning sessions record signed `delta_y` / `delta_x` displacement from the last captured position, including direction (up/down/left/right), rather than relying only on an absolute `scrollTop`. Replay applies those deltas for sites that use recorded scrolling. SGS uses locator-based scrolling instead, so the old demonstration scrolls are ignored.

**SGS performance:** each Show more checkpoint extracts only the newly appended cards with one browser-side DOM evaluation. A MutationObserver waits for card growth instead of repeatedly polling the entire accordion from Python. Incremental job batches are appended to `jobs.jsonl`; historical sightings are written once per job per run; the SGS flow does not save a full-page snapshot after every batch. The report includes elapsed time per department.

## Requirements

- Python 3.10+
- Chromium installed through Playwright
- Windows, macOS, or Linux

## Windows quick start (PowerShell)

```powershell
git clone https://github.com/Divyanshmandhotra/jobs.git
cd jobs

py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m playwright install chromium

# First: teach the crawler how SGS works
python -m jobs_crawler learn --site sgs

# Then: teach it Bureau Veritas (select the departments you want included,
# apply/show results, and optionally open one job to inspect the detail page)
python -m jobs_crawler learn --site bureau_veritas

# Replay a learned site in a visible browser while validating selectors
python -m jobs_crawler replay --site sgs --headed

# Run visibly after the playbook has been validated
python -m jobs_crawler replay --site sgs --headed

# Replay Bureau Veritas and collect up to 500 job detail pages
python -m jobs_crawler replay --site bureau_veritas --headed --max-details 500
```

The learning command opens the configured career URL. While Chromium is open, use the website normally. When finished, return to the terminal and press Enter. The browser profile is persistent in `browser-data/<site>/`, so ordinary consent choices and session state can persist locally between runs.

If PowerShell blocks virtual-environment activation, run:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

## Linux / macOS

```bash
git clone https://github.com/Divyanshmandhotra/jobs.git
cd jobs
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m playwright install chromium

python -m jobs_crawler learn --site sgs
python -m jobs_crawler learn --site bureau_veritas
python -m jobs_crawler replay --site sgs --headed
python -m jobs_crawler replay --site bureau_veritas --headed --max-details 500
```

## Commands

| Command | Purpose |
|---|---|
| `learn --site <site>` | Start a headed interactive learning session |
| `replay --site <site>` | Replay the site's saved actions, capture listings and paginate |
| `status` | Show which playbooks exist and the last learning session |
| `list-sites` | List supported site keys and configured starting URLs |

Supported site keys: `sgs`, `bureau_veritas`.

Useful options:
- `--url <URL>`: override the configured start URL for a learning or replay run.
- `--headed`: show Chromium during replay; always visible.
- `--max-pages 100`: cap pagination traversal.
- `--max-details 500`: cap job-detail visits.
- `--skip-details`: collect listing cards without opening each individual job.
- `--slow-mo 250`: slow down replay actions (milliseconds).

## Repository output

```text
recordings/
  sgs/
    playbook.json
    events.jsonl
    network.jsonl
    states/
  bureau_veritas/
    ...
output/
  sgs/
    jobs.jsonl
    job_details.jsonl
    job_observations.jsonl
    snapshots.jsonl
  bureau_veritas/
    ...
browser-data/             # persistent local profiles; never commit these
```

The normalized job record keeps stable common fields and leaves company/JD-specific fields in `attributes`. For SGS, `department` is the accordion heading (for example, `Inspection and Field Testing`) while `category` is the first paragraph in the job card (for example, `Industries & Environment (I&E)`). Original card text and raw description text are retained so extraction rules can improve later. `job_observations.jsonl` appends dated sightings across page snapshots and runs; use it to distinguish newly observed, continuing, and no-longer-seen vacancies over time.

## Data-quality safeguards

- Stable job URLs are deduplicated.
- Pagination and detail visits have configurable limits.
- Replay writes a report containing executed actions, selector failures, pages visited, jobs found, and detail-page failures.
- Network requests are observed for debugging, but cookies, authorization headers, and request bodies are not exported.
- The crawler uses one browser context and sequential requests with a delay. It does not attempt to bypass logins, CAPTCHAs, access controls, or rate limits. Follow each site's terms and stop if the site blocks automated access.

## Important

This is the first working foundation. Website layouts change and some portals render listings inside embedded frames or fetch data through APIs. Inspect `recordings/<site>/states/` and the replay report after the first learning session. Use `--headed` until the playbook has been verified. Do not commit `browser-data/`, cookies, or private session material.

## Workforce reporting

After collecting jobs, generate title-frequency and geography summaries:

    python -m jobs_crawler report --site sgs

The report is written to output/sgs/reports/ (or output/<site>/reports/ for another supported site). It includes:

- job_title_summary.csv: how many unique requisitions exist for each job title, plus the countries and exact locations where they are advertised.
- job_title_region_summary.csv: each title split by country, with requisition count and city/location list.
- country_summary.csv: total requisitions, distinct titles and locations per country.
- location_summary.csv: requisitions grouped by the exact location string.
- department_summary.csv and category_summary.csv: hiring distribution by organizational department and job-card category.
- observation_frequency.csv: how often each job was seen by the crawler. This is a collection/debug metric, not the vacancy count.
- report_summary.md and report_summary.json: readable and machine-readable executive summaries.

Vacancy totals are deduplicated by job URL/job ID. Repeated titles with different requisition IDs remain separate vacancies. Title grouping normalizes case and whitespace but does not fuzzy-merge different job names. Country is derived from the final comma-separated part of the card location.



## Supabase workforce sync

The crawler uploads each competitor into the matching row in TICRivalmap's `public.competitors` registry. It uses the existing hiring model:

- `hiring_jobs`: one current row per vacancy, keyed by competitor + source + external job ID.
- `hiring_job_snapshots`: one row per vacancy per crawler run, with new/changed/unchanged classification.
- `hiring_job_observations`: append-only dated sightings, including repeated observations.
- `hiring_targets`, `hiring_runs`, and `hiring_run_targets`: configured source and run history.

### Configure credentials once

Copy `.env.example` to `.env` and add the TICRivalmap **server-side service-role/secret key**. Do not use a publishable/anon key for uploads and never commit `.env`.

```powershell
Copy-Item .env.example .env
notepad .env
```

### Commands

The first time on a machine, learn the competitor's listing flow in headed Chromium:

```powershell
python -m jobs_crawler learn --site sgs
python -m jobs_crawler learn --site bureau_veritas
```

Then run a full replay and Supabase sync with one command:

```powershell
python -m jobs_crawler run sgs
python -m jobs_crawler run bureau-veritas
python -m jobs_crawler run dekra
python -m jobs_crawler run tuv-sud
python -m jobs_crawler run dnv
```

Use the explicit sync command when the crawl has already run and the local `output/<site>/jobs.jsonl` files exist:

```powershell
python -m jobs_crawler sync sgs
python -m jobs_crawler sync bureau-veritas
```

Useful checks:

```powershell
python -m jobs_crawler list-sites
python -m jobs_crawler status
```

Generic recorder replay requires a saved playbook. SGS and Bureau Veritas run directly. For a new portal, use `learn --site <competitor>` first, inspect the saved recording, and validate it with `replay --site <competitor> --headed` before using `run`. Competitor aliases such as `bureau-veritas`, `Bureau Veritas`, and `bureau_veritas` resolve to the same registered site key.

The Supabase sync is idempotent for current jobs and observation rows. Re-running it updates current vacancy metadata, creates a new run snapshot, and inserts only observations not already present in Supabase. Uploads are tagged `source_type=career_site`; they do not overwrite LinkedIn-sourced records.

