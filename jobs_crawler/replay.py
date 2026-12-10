"""Playbook replay, listing pagination, and job-detail collection."""

from __future__ import annotations

import re
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from .extractor import extract_job_detail, extract_page
from .adapters.sgs import DEPARTMENTS, expand_department_until_exhausted, extract_department_jobs
from .adapters.bureau_veritas import crawl_bureau_veritas
from .registry import get_site
from .storage import SiteStorage, read_json, utc_now, write_json


def _is_job_detail_url(url: str) -> bool:
    path = urlparse(url).path.lower()
    query = urlparse(url).query.lower()
    if re.search(r"/job/", path):
        return True
    if re.search(r"/jobs/[a-z0-9_-]{5,}(?:/|$)", path):
        return True
    host = (urlparse(url).hostname or "").lower()
    if host.endswith("jobs.smartrecruiters.com") and len([part for part in path.split("/") if part]) >= 2:
        return True
    return any(token in query for token in ("jobid=", "job_id=", "requisitionid=", "positionid="))


def _same_company_domain(url: str, start_url: str, site: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    start_host = (urlparse(start_url).hostname or "").lower()
    if not host or not start_host:
        return False
    if host == start_host:
        return True
    suffixes = {
        "sgs": ("sgs.com", "jobs.smartrecruiters.com", "careers.smartrecruiters.com"),
        "bureau_veritas": ("bureauveritas.com",),
    }
    allowed = suffixes.get(site, ())
    return any(host == suffix or host.endswith("." + suffix) for suffix in allowed)


def _locator_for_target(page: Any, target: dict):
    css = target.get("css")
    if css:
        try:
            locator = page.locator(css).first
            if locator.count() and locator.is_visible():
                return locator
        except Exception:
            pass

    role = target.get("role")
    name = (target.get("name") or target.get("text") or "").strip()
    if role and name:
        try:
            locator = page.get_by_role(role, name=name, exact=True).first
            if locator.count() and locator.is_visible():
                return locator
        except Exception:
            pass

    text = (target.get("text") or target.get("name") or "").strip()
    if text:
        try:
            locator = page.get_by_text(text, exact=True).first
            if locator.count() and locator.is_visible():
                return locator
        except Exception:
            pass

    href = target.get("href")
    if href:
        try:
            locator = page.locator("a[href]").filter(has_text=text).first if text else page.locator("a[href]").first
            count = page.locator("a[href]").count()
            for index in range(min(count, 200)):
                candidate = page.locator("a[href]").nth(index)
                if candidate.get_attribute("href") == href and candidate.is_visible():
                    return candidate
        except Exception:
            pass
    return None


def _replay_action(page: Any, action: dict, start_url: str, site: str) -> tuple[bool, str]:
    kind = action.get("kind")
    target = action.get("target") or {}

    if kind == "spa_navigation":
        url = action.get("url") or ""
        if url and not _is_job_detail_url(url) and _same_company_domain(url, start_url, site):
            if page.url != url:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
            return True, "SPA navigation"
        return True, "ignored non-listing SPA navigation"

    if kind == "scroll":
        delta_y = target.get("delta_y")
        delta_x = target.get("delta_x")
        css = target.get("css") or ""
        if delta_y is not None or delta_x is not None:
            movement = {"left": float(delta_x or 0), "top": float(delta_y or 0)}
            if target.get("is_document") or not css:
                page.evaluate("(delta) => window.scrollBy(delta.left, delta.top)", movement)
            else:
                try:
                    locator = page.locator(css).first
                    if locator.count():
                        locator.evaluate("(el, delta) => el.scrollBy(delta.left, delta.top)", movement)
                    else:
                        page.evaluate("(delta) => window.scrollBy(delta.left, delta.top)", movement)
                except Exception:
                    page.evaluate("(delta) => window.scrollBy(delta.left, delta.top)", movement)
            return True, "scroll displacement replayed"

        # Backward compatibility for playbooks recorded before delta capture.
        top = int(target.get("scroll_top") or 0)
        left = int(target.get("scroll_left") or 0)
        if target.get("is_document") or not css:
            page.evaluate("(pos) => window.scrollTo(pos.left, pos.top)", {"left": left, "top": top})
        else:
            try:
                locator = page.locator(css).first
                if locator.count():
                    locator.evaluate("(el, pos) => el.scrollTo(pos.left, pos.top)", {"left": left, "top": top})
                else:
                    page.evaluate("(pos) => window.scrollTo(pos.left, pos.top)", {"left": left, "top": top})
            except Exception:
                page.evaluate("(pos) => window.scrollTo(pos.left, pos.top)", {"left": left, "top": top})
        return True, "legacy absolute scroll restored"

    if kind not in ("click", "change"):
        return True, "event not replayed"

    if target.get("sensitive_value_omitted"):
        return False, "sensitive form value was not recorded"

    href = target.get("href") or ""
    if target.get("is_job_link") or (href and _is_job_detail_url(href)):
        return True, "skipped demonstration job click; detail pages are collected separately"

    if href and not href.startswith(("http://", "https://", "/")):
        return False, "unsupported link target"

    if href.startswith(("http://", "https://")) and not _same_company_domain(href, start_url, site):
        return True, "skipped external-domain click"

    locator = _locator_for_target(page, target)
    if locator is None:
        return False, "could not resolve recorded selector"

    try:
        tag = (target.get("tag") or "").lower()
        input_type = (target.get("type") or "").lower()
        if kind == "change":
            value = target.get("value")
            if tag == "select" and value is not None:
                locator.select_option(value=str(value), timeout=6000)
            elif input_type in ("checkbox", "radio"):
                checked = bool(target.get("checked"))
                if checked:
                    locator.check(timeout=6000)
                else:
                    locator.uncheck(timeout=6000)
            elif tag in ("input", "textarea") and value is not None:
                locator.fill(str(value), timeout=6000)
            else:
                locator.click(timeout=6000)
        else:
            locator.click(timeout=8000)
        return True, "action executed"
    except PlaywrightTimeoutError:
        return False, "timed out waiting for recorded control"
    except Exception as exc:
        return False, str(exc)[:300]


def _page_number(url: str) -> int | None:
    query = parse_qs(urlparse(url).query)
    # Bureau Veritas / Phenom pagination uses an offset query parameter:
    # ?from=10&s=1, ?from=20&s=1, etc. Treat the offset as the page cursor.
    for key in ("page", "pageNumber", "page_number", "p", "from", "start"):
        values = query.get(key)
        if values:
            try:
                return int(values[0])
            except (TypeError, ValueError):
                pass
    return None


def _next_page_url(snapshot: dict, current_url: str) -> str | None:
    candidates = snapshot.get("pagination") or []
    for item in candidates:
        if item.get("is_next") and item.get("href") and item["href"] != current_url:
            return item["href"]

    current_number = _page_number(current_url)
    numbered = []
    for item in candidates:
        href = item.get("href") or ""
        number = _page_number(href)
        if number is not None and (current_number is None or number > current_number):
            numbered.append((number, href))
    if numbered:
        numbered.sort(key=lambda pair: pair[0])
        return numbered[0][1]
    return None


def _capture(page: Any, storage: SiteStorage, site: str, company: str, mode: str) -> dict:
    snapshot = extract_page(page)
    snapshot["site"] = site
    snapshot["company"] = company
    snapshot["recording_mode"] = mode
    snapshot["captured_at"] = utc_now()
    storage.save_snapshot(snapshot)
    return snapshot


def _collect_detail(
    page: Any, url: str, storage: SiteStorage, company: str, listing_job: dict | None = None
) -> dict:
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(900)
    detail = extract_job_detail(page)
    detail["company"] = company
    detail["source_url"] = url
    detail.setdefault("captured_at", utc_now())
    listing_job = listing_job or {}
    detail["category"] = listing_job.get("category")
    detail["location"] = listing_job.get("location")
    detail["employment_type"] = listing_job.get("employment_type")
    storage.save_job_detail(detail, company, listing_job=listing_job)
    return detail


def _track_categories(snapshot: dict, bucket: dict[str, dict]) -> None:
    for item in snapshot.get("categories") or []:
        name = (item.get("name") or item.get("label") or "").strip()
        if name:
            bucket[name.casefold()] = {
                "name": name,
                "count": item.get("count"),
                "href": item.get("href") or "",
            }


def _category_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").casefold())


def replay_site(
    site: str,
    start_url: str,
    on_listings=None,
    headless: bool = False,
    max_pages: int = 100,
    max_details: int = 500,
    skip_details: bool = False,
    slow_mo: int = 0,
) -> Path:
    config = get_site(site)
    company = config["company"]
    storage = SiteStorage(site)
    playbook = read_json(storage.playbook_path) or {}
    if not playbook and config.get("playbook_required", True):
        raise FileNotFoundError(
            f"No playbook found for {site}. Run: python -m jobs_crawler learn --site {site}"
        )

    actions = playbook.get("actions") or []
    report = {
        "site": site,
        "company": company,
        "start_url": start_url,
        "started_at": utc_now(),
        "mode": "headless" if headless else "headed",
        "actions_total": len(actions),
        "actions_succeeded": 0,
        "action_failures": [],
        "listing_pages": [],
        "jobs_discovered": 0,
        "detail_attempted": 0,
        "detail_saved": 0,
        "detail_failures": [],
        "warnings": [],
        "sgs_department_expansions": [],
        "categories_detected": [],
        "expected_categories": [item["name"] for item in config.get("reference_categories", [])],
        "missing_expected_categories": [],
        "reference_category_count_total": config.get("reference_count_total"),
        "detected_category_count_total": None,
    }
    detected_categories: dict[str, dict] = {}

    user_data_dir = Path.cwd() / "browser-data" / site
    user_data_dir.mkdir(parents=True, exist_ok=True)
    artifacts_dir = Path.cwd() / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    trace_path = artifacts_dir / f"{site}_replay_trace.zip"

    all_jobs: dict[str, dict] = {}
    visited_pages: set[str] = set()
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(user_data_dir),
            headless=headless,
            channel=os.getenv("CRAWL_CHANNEL"),
            slow_mo=max(0, int(slow_mo)),
            no_viewport=True,
            args=["--start-maximized"],
        )
        if not headless and site != "bureau_veritas":
            context.tracing.start(screenshots=True, snapshots=True, sources=True)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            page.goto(start_url, wait_until="commit" if site == "bureau_veritas" else "domcontentloaded", timeout=90000)
            if site != "bureau_veritas":
                page.wait_for_timeout(1300)
            if site == "sgs":
                # Do not run the broad page extractor at startup: SGS jobs are
                # extracted from each department article in incremental batches.
                storage.save_incremental_job_batch(
                    [],
                    page.url,
                    phase="sgs_run_started",
                )
            elif site != "bureau_veritas":
                initial_snapshot = _capture(page, storage, site, company, "replay")
                _track_categories(initial_snapshot, detected_categories)

            if site == "bureau_veritas":
                # Phenom exposes one dedicated category URL per facet.
                # The adapter crawls each category route independently and
                # merges results by requisition ID; no checkbox clicks are used.
                report["recorded_actions_ignored"] = len(actions)
                report["actions_total"] = 0
                bv_result = crawl_bureau_veritas(
                    page=page,
                    start_url=start_url,
                    storage=storage,
                    company=company,
                    expected_categories=[item["name"] for item in config.get("reference_categories", [])],
                    max_pages=max(1, int(max_pages)),
                )
                all_jobs.update(bv_result["jobs"])
                report["bureau_veritas_collection"] = {
                    key: value for key, value in bv_result.items() if key != "jobs"
                }
                report["detail_saved"] = int(bv_result.get("detail_saved") or 0)
                # DDO-supplied descriptions are already saved. Only missing
                # descriptions are opened individually in the fallback pass.
                report["detail_attempted"] = report["detail_saved"]
                for item in bv_result.get("categories", []):
                    detected_categories[item["name"].casefold()] = item
                report["listing_pages"].append({
                    "url": page.url,
                    "jobs_on_page": len(all_jobs),
                    "pages_crawled": bv_result["pages"],
                    "total_hits": bv_result["total_hits"],
                    "collection_mode": "phenom_category_url_map",
                })
                if not bv_result.get("complete"):
                    raise RuntimeError("Bureau Veritas collector did not verify a complete result set.")
            elif site == "sgs":
                # The learning session contains human scroll positions and
                # incidental clicks. Do not replay those. The supplied SGS URL
                # already carries its filter query; enumerate the known
                # department accordions and fully expand each one deterministically.
                report["recorded_actions_ignored"] = len(actions)
                report["actions_total"] = len(DEPARTMENTS)
                for index, department in enumerate(DEPARTMENTS, start=1):
                    try:
                        before_department = len(all_jobs)
                        def save_sgs_checkpoint(
                            phase: str, click_number: int, state: dict,
                            article: Any, start_index: int
                        ) -> None:
                            # The adapter passes the index where the newly
                            # appended batch starts. Extract only that batch in
                            # one browser-side evaluation.
                            department_jobs = extract_department_jobs(
                                article,
                                department,
                                start_index=start_index,
                            )
                            new_jobs = []
                            for job in department_jobs:
                                job["source_department"] = department
                                job_url = job.get("url")
                                if job_url and job_url not in all_jobs:
                                    all_jobs[job_url] = job
                                    new_jobs.append(job)

                            saved = storage.save_incremental_job_batch(
                                new_jobs,
                                page.url,
                                phase=f"{department}:{phase}:{click_number}",
                            )
                            print(
                                f"[SGS] {department} | {phase} #{click_number} | "
                                f"{len(new_jobs)} new cards extracted | "
                                f"{saved} saved | {len(all_jobs)} unique jobs total"
                            )

                        expansion = expand_department_until_exhausted(
                            page,
                            department,
                            on_progress=save_sgs_checkpoint,
                        )
                        expansion["unique_collected"] = len(all_jobs) - before_department
                        if expansion["unique_collected"] != expansion["expected_job_cards"]:
                            expansion.update(exhausted=False, stop_reason="unique_count_mismatch")
                        report["sgs_department_expansions"].append(expansion)

                        if expansion["exhausted"]:
                            report["actions_succeeded"] += 1
                        else:
                            report["action_failures"].append({
                                "index": index,
                                "kind": "expand_department",
                                "target": {"name": department},
                                "reason": expansion["stop_reason"],
                            })
                            report["warnings"].append(
                                f"{department} may be incomplete: {expansion['stop_reason']}; "
                                f"remaining visible Show more controls={expansion['remaining_visible_show_more']}"
                            )
                        print(
                            f"[SGS] {department}: {expansion['show_more_clicks']} Show more clicks "
                            f"({expansion['stop_reason']}); remaining visible="
                            f"{expansion['remaining_visible_show_more']}; "
                            f"elapsed={expansion['elapsed_seconds']}s"
                        )
                    except Exception as exc:
                        report["action_failures"].append({
                            "index": index,
                            "kind": "expand_department",
                            "target": {"name": department},
                            "reason": str(exc)[:300],
                        })
                        print(f"[SGS] {department}: ERROR {str(exc)[:220]}")
            else:
                # Non-SGS sites continue using the recorded workflow until
                # their own explicit, safe site adapters are implemented.
                skipped_pagination_actions = 0
                for index, action in enumerate(actions, start=1):
                    target = action.get("target") or {}
                    href = target.get("href") or ""
                    target_name = (target.get("name") or target.get("text") or "").strip()
                    query = parse_qs(urlparse(href).query) if href else {}
                    is_recorded_page_click = (
                        action.get("kind") == "click"
                        and bool(query.get("from"))
                        and (
                            re.fullmatch(r"(?:Page\s*)?\d+", target_name, flags=re.IGNORECASE)
                            or target.get("role") == "button"
                        )
                    )
                    if is_recorded_page_click:
                        # Do not replay the pages the user clicked during learning.
                        # Start at the first filtered results page and let the
                        # crawler traverse every page sequentially itself.
                        skipped_pagination_actions += 1
                        report["actions_succeeded"] += 1
                        continue

                    ok, message = _replay_action(page, action, start_url, site)
                    if ok:
                        report["actions_succeeded"] += 1
                    else:
                        report["action_failures"].append({
                            "index": index,
                            "kind": action.get("kind"),
                            "target": action.get("target"),
                            "reason": message,
                        })
                    try:
                        page.wait_for_timeout(450)
                        action_snapshot = _capture(page, storage, site, company, "replay")
                        _track_categories(action_snapshot, detected_categories)
                    except Exception as exc:
                        report["warnings"].append(f"Snapshot after action {index}: {str(exc)[:200]}")
                    if index % 25 == 0:
                        print(f"[replay] {index}/{len(actions)} actions processed")
                report["recorded_pagination_clicks_skipped"] = skipped_pagination_actions
                if skipped_pagination_actions:
                    print(
                        f"[replay] Skipped {skipped_pagination_actions} recorded page-number clicks; "
                        "automatic pagination will crawl from the first results page."
                    )

            # Preserve the last observed non-detail URL if the recorded sequence
            # happened to navigate directly to a detail page.
            if _is_job_detail_url(page.url):
                candidates = [
                    url for url in (playbook.get("visited_urls") or [])
                    if _same_company_domain(url, start_url, site) and not _is_job_detail_url(url)
                ]
                if candidates:
                    try:
                        page.goto(candidates[-1], wait_until="domcontentloaded", timeout=60000)
                        page.wait_for_timeout(900)
                    except Exception as exc:
                        report["warnings"].append(f"Could not restore listing URL: {str(exc)[:200]}")

            if site == "bureau_veritas":
                # Listings and descriptions were already captured directly
                # from Phenom's complete DDO payload.
                pass
            elif site == "sgs":
                # SGS uses per-department progressive loading ("Show more"),
                # not numbered result pagination. All job cards have already
                # been collected from each accordion checkpoint.
                report["listing_pages"].append({
                    "url": page.url,
                    "jobs_on_page": len(all_jobs),
                    "collection_mode": "six_department_accordions_with_show_more",
                })
            else:
                # Other career portals may use numbered pagination.
                for page_index in range(max(1, int(max_pages))):
                    current_url = page.url
                    if current_url in visited_pages:
                        report["warnings"].append("Pagination stopped because a page URL repeated.")
                        break
                    visited_pages.add(current_url)
                    snapshot = _capture(page, storage, site, company, "listing_crawl")
                    _track_categories(snapshot, detected_categories)
                    report["listing_pages"].append({
                        "url": current_url,
                        "jobs_on_page": len(snapshot.get("jobs") or []),
                        "categories_on_page": len(snapshot.get("categories") or []),
                    })
                    for job in snapshot.get("jobs") or []:
                        if job.get("url"):
                            all_jobs[job["url"]] = job

                    next_url = _next_page_url(snapshot, current_url)
                    if not next_url:
                        break
                    if not _same_company_domain(next_url, start_url, site):
                        report["warnings"].append("Pagination link left the company's approved domain; stopped.")
                        break
                    try:
                        page.goto(next_url, wait_until="domcontentloaded", timeout=60000)
                        page.wait_for_timeout(1000)
                    except Exception as exc:
                        report["warnings"].append(f"Pagination navigation failed: {str(exc)[:250]}")
                        break
                    if page_index == max_pages - 1:
                        report["warnings"].append(f"Reached max_pages limit ({max_pages}).")

            report["jobs_discovered"] = len(all_jobs)
            if on_listings and not report["action_failures"]:
                on_listings(list(all_jobs.values()))
            storage.save_jobs(list(all_jobs.values()), page.url)

            if not skip_details:
                job_items = [
                    (url, job) for url, job in all_jobs.items()
                    if _same_company_domain(url, start_url, site) and _is_job_detail_url(url)
                    and (site != "bureau_veritas" or not job.get("description_raw"))
                ]
                job_items = job_items[: max(0, int(max_details))]
                for detail_index, (job_url, listing_job) in enumerate(job_items, start=1):
                    report["detail_attempted"] += 1
                    try:
                        detail = _collect_detail(page, job_url, storage, company, listing_job=listing_job)
                        if detail.get("description_text") or detail.get("body_text"):
                            report["detail_saved"] += 1
                        else:
                            report["detail_failures"].append({
                                "url": job_url,
                                "reason": "Page opened but no substantial visible description was detected.",
                            })
                    except Exception as exc:
                        report["detail_failures"].append({
                            "url": job_url,
                            "reason": str(exc)[:300],
                        })
                    if detail_index % 25 == 0:
                        print(f"[details] {detail_index}/{len(job_items)} visited")
                    page.wait_for_timeout(500)

            if not headless and site != "bureau_veritas":
                try:
                    context.tracing.stop(path=str(trace_path))
                except Exception as exc:
                    report["warnings"].append(f"Trace save warning: {str(exc)[:200]}")
        finally:
            # A crashed/closed Chromium target can make close() raise
            # TargetClosedError and mask the exception that caused the crawl
            # to stop. Treat cleanup as best-effort so the real failure is
            # preserved in the terminal traceback.
            try:
                context.close()
            except Exception as close_exc:
                report["warnings"].append(
                    f"Browser context cleanup warning: {type(close_exc).__name__}: "
                    f"{str(close_exc)[:250]}"
                )

    report["categories_detected"] = sorted(detected_categories.values(), key=lambda item: item["name"].casefold())
    report["detected_category_count_total"] = sum(
        int(item.get("count") or 0) for item in detected_categories.values()
    )
    expected_keys = {_category_key(name) for name in report["expected_categories"]}
    detected_keys = {_category_key(item["name"]) for item in detected_categories.values()}
    report["missing_expected_categories"] = [
        name for name in report["expected_categories"] if _category_key(name) not in detected_keys
    ]
    report["completed_at"] = utc_now()
    report["action_failure_count"] = len(report["action_failures"])
    report["detail_failure_count"] = len(report["detail_failures"])
    report["trace_file"] = str(trace_path)
    report_path = storage.save_report(report)

    print()
    print(f"Replay complete: {company}")
    print(f"Actions: {report['actions_succeeded']}/{report['actions_total']} successful")
    print(f"Listing pages: {len(report['listing_pages'])}")
    print(f"Unique job links discovered: {report['jobs_discovered']}")
    print(f"Job detail pages saved: {report['detail_saved']}/{report['detail_attempted']}")
    for item in report["sgs_department_expansions"]:
        print(
            f"  SGS {item['department']}: {item['show_more_clicks']} Show more clicks; "
            f"{item['stop_reason']}; remaining visible={item['remaining_visible_show_more']}; "
            f"elapsed={item['elapsed_seconds']}s"
        )
    print(f"Report: {report_path}")
    print(f"Jobs: {storage.jobs_path}")
    print(f"Job details: {storage.details_path}")
    return report_path
