"""Fast, deterministic Bureau Veritas (Phenom) collector.

The portal embeds its paginated result payload in phApp.ddo.eagerLoadRefineSearch.
Use that structured payload instead of clicking category checkboxes or scraping
only the currently rendered cards.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from typing import Any

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

SITE_KEY = "bureau_veritas"
COMPANY_NAME = "Bureau Veritas"
CATEGORY_PAGE = "https://jobs.bureauveritas.com/gb/en/c/audit-certification-jobs"
DDO_WAIT_MS = 20000


def _slug(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9]+", "-", (value or "").strip()).strip("-")
    return value or "job"


def _page_url(base_url: str, offset: int, categories: list[str]) -> str:
    parts = urlsplit(base_url)
    selected = {"category": categories}
    query = urlencode({
        "from": str(offset),
        "s": "1",
        "selected_fields": json.dumps(selected, ensure_ascii=False, separators=(",", ":")),
    })
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def _read_page_payload(page: Any) -> dict:
    return page.evaluate("""() => {
      const app = window.phApp;
      const ddo = app && app.ddo && app.ddo.eagerLoadRefineSearch;
      const data = ddo && ddo.data;
      const jobs = data && Array.isArray(data.jobs) ? data.jobs : null;
      const inputs = Array.from(document.querySelectorAll(
        'input[data-ph-at-id="facet-checkbox"][data-ph-at-facetkey="facet-category"]'
      ));
      const categories = inputs.map((el) => ({
        name: (el.getAttribute('data-ph-at-text') || '').trim(),
        count: Number(el.getAttribute('data-ph-at-count') || 0),
        checked: !!el.checked
      })).filter(x => x.name);
      return {
        status: ddo && ddo.status,
        hits: Number(ddo && ddo.hits || (jobs && jobs.length) || 0),
        totalHits: Number(ddo && ddo.totalHits || 0),
        jobs,
        categories,
        pageFrom: app && app.sessionParams ? String(app.sessionParams.from || '0') : null
      };
    }""")


def _category_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").casefold())


def _category_match_key(value: str) -> str:
    # The URL map omits the word "and" in several keys while the visible facet
    # names include it (for example, "Legal and Compliance").
    without_and = re.sub(r"\band\b", " ", value or "", flags=re.IGNORECASE)
    return _category_key(without_and)


def _category_routes(page: Any, categories: list[str]) -> dict[str, str]:
    # siteConfig is a separate eager-loaded DDO from eagerLoadRefineSearch.
    # Wait for its category map explicitly instead of racing the two payloads.
    page.wait_for_function(
        """() => {
          const app = window.phApp;
          const config = app && app.ddo && app.ddo.siteConfig;
          const data = config && config.data;
          const map = (data && data.categoryUrlMap) ||
                      (config && config.categoryUrlMap) ||
                      (app && app.categoryUrlMap);
          return !!(map && Object.keys(map).length);
        }""",
        timeout=DDO_WAIT_MS,
    )
    rows = page.evaluate("""() => {
      // In the captured Phenom source this map is nested under
      // phApp.ddo.siteConfig.data, not directly on phApp.
      const app = window.phApp;
      const siteConfig = app && app.ddo && app.ddo.siteConfig;
      const data = siteConfig && siteConfig.data;
      const map = (data && data.categoryUrlMap) ||
                  (siteConfig && siteConfig.categoryUrlMap) ||
                  (app && app.categoryUrlMap) || {};
      return Object.entries(map).map(([key, path]) => ({
        key: key.replace(/^BVYBVZGB_/, ''),
        path: String(path || '')
      })).filter(item => item.path);
    }""")
    lookup: dict[str, str] = {}
    for row in rows or []:
        lookup.setdefault(_category_match_key(row.get("key", "")), row.get("path", ""))

    routes: dict[str, str] = {}
    missing: list[str] = []
    for name in categories:
        path = lookup.get(_category_match_key(name))
        if path:
            routes[name] = path
        else:
            missing.append(name)
    if missing:
        raise RuntimeError(
            "The Phenom categoryUrlMap has no dedicated route for these live facets: "
            f"{missing}. Available map keys: {[row.get('key') for row in rows or []]}"
        )
    return routes


def _category_page_url(base_url: str, relative_path: str, offset: int) -> str:
    parts = urlsplit(base_url)
    locale_root = parts.path.split("/c/", 1)[0].rstrip("/") + "/"
    root = f"{parts.scheme}://{parts.netloc}{locale_root}"
    path = root + relative_path.lstrip("/")
    if offset <= 0:
        return path
    return path + "?" + urlencode({"from": str(offset), "s": "1"})


def _job_url(job: dict) -> str:
    explicit = job.get("jobUrl") or job.get("url")
    if explicit:
        if str(explicit).startswith("http"):
            return str(explicit)
        return "https://jobs.bureauveritas.com" + (str(explicit) if str(explicit).startswith("/") else "/" + str(explicit))
    job_id = str(job.get("jobId") or job.get("reqId") or "").strip()
    if not job_id:
        return ""
    return f"https://jobs.bureauveritas.com/gb/en/job/{job_id}/{_slug(str(job.get('title') or 'job'))}"


def _normalize(job: dict) -> tuple[dict, dict]:
    parser = job.get("ml_job_parser") or {}
    description = (
        parser.get("descriptionTeaser_ats")
        or parser.get("descriptionTeaser_keyword")
        or parser.get("descriptionTeaser_first200")
        or job.get("descriptionTeaser")
        or ""
    )
    url = _job_url(job)
    locations = job.get("multi_location") or []
    location = job.get("location") or job.get("cityStateCountry") or job.get("cityState") or (
        locations[0] if locations else ""
    )
    category = job.get("category") or ", ".join(job.get("multi_category") or [])
    job_id = str(job.get("jobId") or job.get("reqId") or "")
    listing = {
        "title": job.get("title") or "",
        "url": url,
        "job_id": job_id,
        "job_seq_no": job.get("jobSeqNo"),
        "location": location,
        "country": job.get("country") or "",
        "category": category,
        "employment_type": job.get("workingPattern") or job.get("type") or "",
        "posted_date": job.get("postedDate") or "",
        "description_raw": description,
        "card_text": " | ".join(str(x) for x in [
            job.get("title"), location, category, job.get("workingPattern"),
            job.get("postedDate"), job.get("educationLevel"), job.get("descriptionTeaser")
        ] if x),
        "attributes": job,
    }
    detail = {
        "url": url,
        "title": job.get("title") or "",
        "page_title": job.get("title") or "",
        "description_text": description,
        "body_text": description,
        "headings": [],
        "metadata": {
            "job_id": job_id,
            "job_seq_no": job.get("jobSeqNo"),
            "location": location,
            "country": job.get("country"),
            "category": category,
            "employment_type": job.get("workingPattern"),
            "posted_date": job.get("postedDate"),
            "education_level": job.get("educationLevel"),
            "city": job.get("city"),
            "state": job.get("state"),
            "department": job.get("department"),
            "skills": job.get("ml_skills") or [],
        },
    }
    return listing, detail


def crawl_bureau_veritas(
    page: Any,
    start_url: str,
    storage: Any,
    company: str,
    expected_categories: list[str] | None = None,
    max_pages: int = 10000,
) -> dict:
    """Collect all Bureau Veritas vacancies by crawling each Phenom category route.

    This deliberately avoids interacting with custom checkbox controls. The
    captured source exposes a stable categoryUrlMap, so each category can be
    crawled independently and the resulting jobs merged by requisition ID.
    """
    expected_categories = expected_categories or []
    base_url = CATEGORY_PAGE
    page.goto(base_url, wait_until="commit", timeout=60000)
    page.wait_for_function(
        "() => !!(window.phApp && window.phApp.ddo && window.phApp.ddo.eagerLoadRefineSearch && window.phApp.ddo.eagerLoadRefineSearch.data && Array.isArray(window.phApp.ddo.eagerLoadRefineSearch.data.jobs))",
        timeout=DDO_WAIT_MS,
    )
    page.wait_for_function(
        """() => document.querySelectorAll(
          'input[data-ph-at-id="facet-checkbox"][data-ph-at-facetkey="facet-category"]'
        ).length > 0""",
        timeout=DDO_WAIT_MS,
    )

    initial = _read_page_payload(page)
    categories = list(dict.fromkeys(
        item["name"] for item in initial.get("categories", [])
        if item.get("name") and int(item.get("count") or 0) > 0
    ))
    if not categories:
        raise RuntimeError("No positive-count Bureau Veritas category facets were detected.")

    category_counts = {
        item["name"]: int(item.get("count") or 0)
        for item in initial.get("categories", []) if item.get("name")
    }
    category_paths = _category_routes(page, categories)

    # Check that the live portal facets and the project registry have not
    # silently diverged. The live portal remains authoritative for execution.
    live_keys = {_category_match_key(name) for name in categories}
    missing_expected = [
        name for name in expected_categories if _category_match_key(name) not in live_keys
    ]

    all_jobs: dict[str, dict] = {}
    observed_categories: set[str] = set()
    category_results: list[dict] = []
    total_hits_sum = 0
    total_pages = 0
    detail_saved = 0
    detail_missing = 0
    page_ceiling = max(1, int(max_pages))

    for category_index, category in enumerate(categories, start=1):
        route = category_paths[category]
        category_url = _category_page_url(base_url, route, 0)
        expected_facet_count = category_counts.get(category, 0)
        category_offset = 0
        category_total: int | None = None
        category_records = 0
        category_pages = 0
        category_ids: set[str] = set()
        category_match_records = 0
        empty_retries = 0

        while True:
            if category_pages >= page_ceiling:
                raise RuntimeError(
                    f"Reached max_pages={page_ceiling} while collecting category "
                    f"{category!r}; offset={category_offset}, totalHits={category_total}."
                )

            url = _category_page_url(base_url, route, category_offset)
            previous_first_id = None
            if category_offset > 0:
                previous_first_id = page.evaluate("""() => {
                  const jobs = window.phApp && window.phApp.ddo &&
                    window.phApp.ddo.eagerLoadRefineSearch &&
                    window.phApp.ddo.eagerLoadRefineSearch.data &&
                    window.phApp.ddo.eagerLoadRefineSearch.data.jobs;
                  const first = Array.isArray(jobs) ? jobs[0] : null;
                  return first ? String(first.jobId || first.reqId || first.jobSeqNo || '') : null;
                }""")
            navigation_attempts = 0
            last_navigation_error = None
            while navigation_attempts < 3:
                navigation_attempts += 1
                try:
                    page.goto(url, wait_until="commit", timeout=60000)
                    page.wait_for_function(
                        """(arg) => {
                          const currentUrl = new URL(window.location.href);
                          const requested = currentUrl.searchParams.get('from') || '0';
                          const ddo = window.phApp && window.phApp.ddo &&
                            window.phApp.ddo.eagerLoadRefineSearch;
                          const jobs = ddo && ddo.data && ddo.data.jobs;
                          if (String(requested) !== String(arg.offset) ||
                              !currentUrl.pathname.endsWith('/' + arg.path) ||
                              !(ddo && ddo.status === 200 && Array.isArray(jobs))) return false;
                          // Validate totalHits on the category's first page.
                          // On later pages Phenom can update jobs/sessionParams
                          // before totalHits, which may temporarily remain from
                          // the previously visited category. Do not block a
                          // fresh page on that independently stale field.
                          if (Number(arg.offset) === 0 &&
                              Number(ddo.totalHits || 0) !== Number(arg.expectedTotal)) return false;
                          // Never accept a transient empty DDO response as a
                          // completed page. For offset pages, also reject the
                          // previous page's stale first record.
                          if (jobs.length === 0) return false;
                          if (arg.offset === 0) return true;
                          const first = jobs[0];
                          const firstId = String(first.jobId || first.reqId || first.jobSeqNo || '');
                          return firstId !== arg.previous;
                        }""",
                        arg={
                            "offset": category_offset,
                            "previous": previous_first_id,
                            "path": route,
                            "expectedTotal": expected_facet_count if category_total is None else category_total,
                        },
                        timeout=DDO_WAIT_MS,
                    )
                    last_navigation_error = None
                    break
                except PlaywrightTimeoutError as exc:
                    last_navigation_error = exc
                    if navigation_attempts < 3:
                        print(
                            f"[Bureau Veritas] retrying {category} offset "
                            f"{category_offset} after empty/stale DDO "
                            f"({navigation_attempts}/3)"
                        )
                        page.wait_for_timeout(700 * navigation_attempts)

            if last_navigation_error is not None:
                diagnostic = page.evaluate("""() => {
                  const ddo = window.phApp && window.phApp.ddo &&
                    window.phApp.ddo.eagerLoadRefineSearch;
                  const jobs = ddo && ddo.data && ddo.data.jobs;
                  const first = Array.isArray(jobs) && jobs.length ? jobs[0] : null;
                  return {
                    url: window.location.href,
                    status: ddo && ddo.status,
                    totalHits: ddo && ddo.totalHits,
                    jobsLength: Array.isArray(jobs) ? jobs.length : null,
                    firstJobId: first ? String(first.jobId || first.reqId || first.jobSeqNo || '') : null,
                    sessionFrom: window.phApp && window.phApp.sessionParams
                      ? String(window.phApp.sessionParams.from || '0') : null
                  };
                }""")
                raise RuntimeError(
                    f"Phenom pagination did not return a fresh non-empty page for "
                    f"{category!r} at offset {category_offset} after "
                    f"{navigation_attempts} attempts. Previous first job ID="
                    f"{previous_first_id!r}; last state={diagnostic!r}"
                ) from last_navigation_error

            payload = _read_page_payload(page)
            jobs = payload.get("jobs") or []
            if category_total is None:
                category_total = int(payload.get("totalHits") or 0)
                total_hits_sum += category_total
                if category_total <= 0:
                    raise RuntimeError(
                        f"Category route {category!r} returned totalHits=0, "
                        f"although its facet count is {expected_facet_count}."
                    )
                print(
                    f"[Bureau Veritas] category {category_index}/{len(categories)} "
                    f"{category} | facet count {expected_facet_count} | "
                    f"route reports {category_total}"
                )

            category_pages += 1
            total_pages += 1

            if not jobs and category_offset < category_total and empty_retries < 3:
                empty_retries += 1
                page.wait_for_timeout(350 * empty_retries)
                continue
            if not jobs:
                if category_offset < category_total:
                    raise RuntimeError(
                        f"Empty page for category {category!r} at offset "
                        f"{category_offset}, while totalHits={category_total}."
                    )
                break

            empty_retries = 0
            category_records += len(jobs)
            new_batch: list[dict] = []
            observation_batch: list[dict] = []

            for raw in jobs:
                raw_categories = [raw.get("category")] + list(raw.get("multi_category") or [])
                raw_category_keys = {
                    _category_match_key(str(name)) for name in raw_categories if name
                }
                observed_categories.update(raw_category_keys)
                if _category_match_key(category) in raw_category_keys:
                    category_match_records += 1
                listing, detail = _normalize(raw)
                job_id = str(listing.get("job_id") or "").strip()
                key = job_id or listing.get("url")
                if not key:
                    continue
                if job_id:
                    category_ids.add(job_id)

                if key not in all_jobs:
                    all_jobs[key] = listing
                    new_batch.append(listing)
                    if listing.get("url"):
                        saved = storage.save_job_detail(detail, company, listing_job=listing)
                        if detail["description_text"]:
                            if saved:
                                detail_saved += 1
                        else:
                            detail_missing += 1
                else:
                    # Keep the most informative record if the same requisition
                    # is present in multiple category routes.
                    existing = all_jobs[key]
                    if not existing.get("description_raw") and listing.get("description_raw"):
                        all_jobs[key] = listing

                if listing.get("url"):
                    observation_batch.append({"url": listing["url"], **listing})

            if new_batch:
                storage.save_jobs(new_batch, page.url)
            if observation_batch:
                storage.save_job_observations(
                    observation_batch,
                    page.url,
                    datetime.now(timezone.utc).isoformat(),
                )

            print(
                f"[Bureau Veritas] {category} | page {category_pages} "
                f"| offset {category_offset} | {len(jobs)} records "
                f"| {len(all_jobs)} global unique jobs / {category_total} in category"
            )
            category_offset += len(jobs)
            if category_offset >= category_total:
                break

        if category_records < category_total:
            raise RuntimeError(
                f"Incomplete category crawl for {category!r}: received "
                f"{category_records}/{category_total} records across {category_pages} pages."
            )
        if category_records > category_total:
            print(
                f"[Bureau Veritas] WARNING: {category} returned "
                f"{category_records} records although Phenom reported "
                f"{category_total}; retaining all returned records. "
                f"Unique job IDs in this category: {len(category_ids)}; "
                f"category-matched records: {category_match_records}."
            )
        if category_match_records == 0:
            raise RuntimeError(
                f"Category route {route!r} returned {category_records} records, but none "
                f"contained the expected category {category!r} in category/multi_category."
            )

        category_results.append({
            "name": category,
            "count": expected_facet_count,
            "facet_count": expected_facet_count,
            "route": route,
            "total_hits": category_total,
            "reported_total_hits": category_total,
            "records_collected": category_records,
            "reported_count_delta": category_records - category_total,
            "count_matches_reported_total": category_records == category_total,
            "unique_job_ids": len(category_ids),
            "category_match_records": category_match_records,
            "facet_count_matches_total_hits": expected_facet_count == category_total,
            "pages": category_pages,
            "complete": category_records == category_total == len(category_ids),
        })

    missing_categories = [
        item["name"] for item in category_results
        if item["facet_count"] > 0 and item["records_collected"] <= 0
    ]
    if missing_categories or missing_expected:
        raise RuntimeError(
            "Bureau Veritas category coverage verification failed. "
            f"No records for categories: {missing_categories}; "
            f"expected facets missing from live page: {missing_expected}."
        )

    return {
        "jobs": all_jobs,
        "pages": total_pages,
        "total_hits": total_hits_sum,
        "total_records_collected": sum(item["records_collected"] for item in category_results),
        "unique_jobs": len(all_jobs),
        "count_discrepancies": [
            {
                "name": item["name"],
                "reported_total_hits": item["reported_total_hits"],
                "records_collected": item["records_collected"],
                "delta": item["reported_count_delta"],
                "unique_job_ids": item["unique_job_ids"],
                "category_match_records": item["category_match_records"],
            }
            for item in category_results if not item["count_matches_reported_total"]
        ],
        "categories": category_results,
        "detail_saved": detail_saved,
        "detail_missing": detail_missing,
        "category_coverage": {
            "selected_categories": len(categories),
            "categories_with_jobs": sum(1 for item in category_results if item["records_collected"] > 0),
            "missing_categories": missing_categories,
            "missing_expected_categories": missing_expected,
        },
        "category_selection_mode": "direct Phenom categoryUrlMap routes; no checkbox interaction",
        "complete": bool(category_results) and all(item["complete"] for item in category_results),
    }
