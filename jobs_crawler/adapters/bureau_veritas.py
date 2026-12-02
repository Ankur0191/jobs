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


def _select_all_categories(page: Any) -> tuple[list[str], str]:
    """Select every category through the real UI so Phenom updates its state."""
    facet_selector = (
        'input[data-ph-at-id="facet-checkbox"]'
        '[data-ph-at-facetkey="facet-category"]'
    )
    page.wait_for_function(
        """() => Array.from(document.querySelectorAll(
          'input[data-ph-at-id="facet-checkbox"][data-ph-at-facetkey="facet-category"]'
        )).some(box => {
          const label = box.closest('label');
          return !!(label && label.getClientRects().length &&
            getComputedStyle(label).visibility !== 'hidden' &&
            getComputedStyle(label).display !== 'none');
        })""",
        timeout=DDO_WAIT_MS,
    )

    # Clear any category inherited from the category landing page. Find the
    # visible custom control: the portal may render hidden duplicate widgets.
    clear_all = page.locator('[data-ph-at-id="clear-all-facet-tags-link"]')
    clear_clicked = False
    for clear_index in range(clear_all.count()):
        candidate = clear_all.nth(clear_index)
        if candidate.is_visible():
            candidate.click(timeout=DDO_WAIT_MS)
            clear_clicked = True
            break
    if clear_clicked:
        page.wait_for_function(
            """() => {
              const boxes = Array.from(document.querySelectorAll(
                'input[data-ph-at-id="facet-checkbox"][data-ph-at-facetkey="facet-category"]'
              ));
              const tags = Array.from(document.querySelectorAll(
                '[data-ph-at-id="tag-category-link"]'
              ));
              return boxes.length > 0 && boxes.every(box => !box.checked) && tags.length === 0;
            }""",
            timeout=DDO_WAIT_MS,
        )

    names = page.locator(facet_selector).evaluate_all(
        "(els) => els.map(el => (el.getAttribute('data-ph-at-text') || '').trim()).filter(Boolean)"
    )
    names = list(dict.fromkeys(names))
    if not names:
        raise RuntimeError("Bureau Veritas category checkboxes were not rendered.")

    for name in names:
        selector = (
            facet_selector
            + "[data-ph-at-text="
            + json.dumps(name, ensure_ascii=False)
            + "]"
        )
        # Resolve the *visible* copy of this category. Phenom may render
        # multiple responsive copies of the same facet; the first input can be
        # display:none even though a visible desktop label exists.
        click_result = page.evaluate("""(name) => {
          const boxes = Array.from(document.querySelectorAll(
            'input[data-ph-at-id="facet-checkbox"][data-ph-at-facetkey="facet-category"]'
          )).filter(el => (el.getAttribute('data-ph-at-text') || '').trim() === name);
          const box = boxes.find(el => {
            const label = el.closest('label');
            if (!label || !label.getClientRects().length) return false;
            const style = getComputedStyle(label);
            return style.visibility !== 'hidden' && style.display !== 'none';
          });
          if (!box) return {ok:false, reason:'no visible label'};
          if (!box.checked) {
            const label = box.closest('label');
            label.scrollIntoView({block:'center', inline:'nearest'});
            label.click();
          }
          return {ok:true, checked:box.checked};
        }""", name)
        if not click_result or not click_result.get("ok"):
            raise RuntimeError(
                f"Could not find a visible Bureau Veritas category label for {name!r}: "
                f"{click_result!r}"
            )
        page.wait_for_function(
            """(name) => {
              const boxes = Array.from(document.querySelectorAll(
                'input[data-ph-at-id="facet-checkbox"][data-ph-at-facetkey="facet-category"]'
              ));
              const box = boxes.find(el => (el.getAttribute('data-ph-at-text') || '').trim() === name);
              const tags = Array.from(document.querySelectorAll(
                '[data-ph-at-id="tag-category-link"]'
              ));
              return !!(box && box.checked && tags.some(tag => tag.getAttribute('data-ph-at-text') === name));
            }""",
            arg=name,
            timeout=DDO_WAIT_MS,
        )

    state = page.evaluate("""() => {
      const raw = window.phApp && window.phApp.sessionParams &&
        window.phApp.sessionParams.selected_fields;
      if (!raw) return null;
      try { return JSON.parse(decodeURIComponent(raw)); }
      catch (_) { try { return JSON.parse(raw); } catch (_) { return null; } }
    }""")
    selected = (state or {}).get("category") or []
    selected_keys = {_category_key(str(value)) for value in selected}
    missing = [name for name in names if _category_key(name) not in selected_keys]
    if missing:
        raise RuntimeError(
            "The Phenom UI showed categories as selected but sessionParams did not "
            f"contain them. Missing: {missing}; selected_fields={state!r}"
        )
    return names, json.dumps({"category": selected}, ensure_ascii=False, separators=(",", ":"))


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
    """Collect all category-selected results from Phenom's embedded DDO payload."""
    expected_categories = expected_categories or []
    # Learning playbooks contain accidental category toggles. Never replay them.
    base_url = CATEGORY_PAGE
    page.goto(base_url, wait_until="commit", timeout=60000)
    page.wait_for_function(
        "() => !!(window.phApp && window.phApp.ddo && window.phApp.ddo.eagerLoadRefineSearch && window.phApp.ddo.eagerLoadRefineSearch.data && Array.isArray(window.phApp.ddo.eagerLoadRefineSearch.data.jobs))",
        timeout=DDO_WAIT_MS,
    )
    # The DDO payload and the Aurelia facet widget hydrate independently.
    # A successful DDO response does not mean the checkbox DOM is ready yet.
    page.wait_for_function(
        """() => document.querySelectorAll(
          'input[data-ph-at-id="facet-checkbox"][data-ph-at-facetkey="facet-category"]'
        ).length > 0""",
        timeout=DDO_WAIT_MS,
    )
    initial = _read_page_payload(page)
    live_categories = [item["name"] for item in initial.get("categories", []) if item.get("name")]
    if not live_categories:
        raise RuntimeError(
            "Bureau Veritas category checkbox controls appeared but their "
            "data-ph-at-text attributes were empty; refusing a zero-job success."
        )

    # Do not synthesize selected_fields and hope the server accepts it. The
    # Phenom page has an Aurelia-bound checkbox model; select each real facet
    # in headless Chromium and then reuse the exact state produced by the UI.
    categories, selected_fields_json = _select_all_categories(page)
    category_counts = {item["name"]: item.get("count", 0) for item in initial.get("categories", [])}
    all_jobs: dict[str, dict] = {}
    total_hits = 0
    offset = 0
    pages = 0
    empty_retries = 0
    detail_saved = 0
    detail_missing = 0
    observed_categories: set[str] = set()

    # For this source, max_pages is a safety ceiling only. The caller's
    # generic default (100) is too low for a full global vacancy inventory.
    page_ceiling = max(100000, int(max_pages))
    while pages < page_ceiling:
        url = _page_url(base_url, offset, categories)
        # Replace the helper's JSON with the exact category selection produced
        # by the page's own checkbox handlers.
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        query["selected_fields"] = selected_fields_json
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))
        previous_first_id = None
        if page.url != url:
            previous_first_id = page.evaluate("""() => {
              const jobs = window.phApp && window.phApp.ddo &&
                window.phApp.ddo.eagerLoadRefineSearch &&
                window.phApp.ddo.eagerLoadRefineSearch.data &&
                window.phApp.ddo.eagerLoadRefineSearch.data.jobs;
              const first = Array.isArray(jobs) ? jobs[0] : null;
              return first ? String(first.jobId || first.reqId || first.jobSeqNo || '') : null;
            }""")
            page.goto(url, wait_until="commit", timeout=60000)
        # Phenom's sessionParams.from is not consistently refreshed by a
        # direct query-string navigation. Wait for the requested URL offset
        # AND a changed first-record ID so a stale DDO payload cannot pass.
        page.wait_for_function(
            "(arg) => {"
            " const expected = arg.expected;"
            " const previous = arg.previous;"
            " const requested = new URL(window.location.href).searchParams.get('from') || '0';"
            " const ddo = window.phApp && window.phApp.ddo && window.phApp.ddo.eagerLoadRefineSearch;"
            " const jobs = ddo && ddo.data && ddo.data.jobs;"
            " const first = Array.isArray(jobs) && jobs.length ? jobs[0] : null;"
            " const firstId = first ? String(first.jobId || first.reqId || first.jobSeqNo || '') : null;"
            " return String(requested) === String(expected) && !!(ddo && ddo.status === 200 && Array.isArray(jobs))"
            " && (expected === 0 || firstId !== previous);"
            "}",
            arg={"expected": offset, "previous": previous_first_id},
            timeout=DDO_WAIT_MS,
        )
        payload = _read_page_payload(page)
        jobs = payload.get("jobs") or []
        total_hits = int(payload.get("totalHits") or total_hits)
        pages += 1
        if pages == 1 and total_hits <= 0:
            raise RuntimeError(
                "Phenom returned totalHits=0 after selecting all category facets; "
                "check selected_fields URL handling before accepting this run."
            )

        if not jobs and offset < total_hits and empty_retries < 3:
            empty_retries += 1
            page.wait_for_timeout(400 * empty_retries)
            continue
        if not jobs:
            if offset < total_hits:
                raise RuntimeError(
                    f"Empty DDO page at offset {offset} while totalHits={total_hits}; "
                    "stopped rather than silently claiming completeness."
                )
            break
        empty_retries = 0

        batch = []
        for raw in jobs:
            raw_categories = [raw.get("category")] + list(raw.get("multi_category") or [])
            observed_categories.update(
                _category_key(name) for name in raw_categories if name
            )
            listing, detail = _normalize(raw)
            key = listing.get("job_id") or listing.get("url")
            if not key:
                continue
            all_jobs[key] = listing
            if listing.get("url"):
                storage.save_job_detail(detail, company, listing_job=listing)
                if detail["description_text"]:
                    detail_saved += 1
                else:
                    detail_missing += 1
            batch.append(listing)

        storage.save_jobs(batch, page.url)
        storage.save_job_observations(
            [{"url": row["url"], **row} for row in batch if row.get("url")],
            page.url,
            datetime.now(timezone.utc).isoformat(),
        )
        print(
            f"[Bureau Veritas] page {pages} | offset {offset} | "
            f"{len(jobs)} records | {len(all_jobs)} unique / {total_hits} reported"
        )
        offset += len(jobs)
        if offset >= total_hits:
            break

    if total_hits and len(all_jobs) < total_hits:
        raise RuntimeError(
            f"Incomplete Bureau Veritas crawl: collected {len(all_jobs)} unique jobs "
            f"but Phenom reported {total_hits}. Pages={pages}, next offset={offset}."
        )

    missing_categories = [
        name for name in categories
        if int(category_counts.get(name) or 0) > 0
        and _category_key(name) not in observed_categories
    ]
    if missing_categories:
        raise RuntimeError(
            "The all-category filter did not produce jobs from every positive-count facet. "
            f"Missing categories: {missing_categories}. The run is not marked complete."
        )

    return {
        "jobs": all_jobs,
        "pages": pages,
        "total_hits": total_hits,
        "categories": [{"name": name, "count": category_counts.get(name)} for name in categories],
        "detail_saved": detail_saved,
        "detail_missing": detail_missing,
        "category_coverage": {
            "selected_categories": len(categories),
            "categories_with_jobs": len(observed_categories),
            "missing_categories": missing_categories,
        },
        "category_selection_mode": "all live category checkboxes selected in headless browser; exact Phenom selected_fields reused",
        "complete": bool(total_hits == len(all_jobs)),
    }
