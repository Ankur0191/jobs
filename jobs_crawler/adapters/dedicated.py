"""Full public listing checks for scheduled runs. Keep interactive replay separate."""
import os
import re
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, TimeoutError as BrowserTimeout
from . import bureau_veritas as bv
from .sgs import ARTICLE_SELECTOR
from .routes import route
from ..registry import SGS_DISCOVERY_URL


class ResultDrift(RuntimeError):
    """The portal returned a moving or inconsistent result set."""


def global_phenom(page, stats):
    try:
        return _phenom_pass(page, stats)
    except ResultDrift as exc:
        # Discard the entire inconsistent snapshot. Never union different runs.
        stats["discarded"] = str(exc)
        print("Retrying Phenom discovery", stats, flush=True)
        page.wait_for_timeout(3000)
        return _phenom_pass(page, stats)


def _phenom_pass(page, stats):
    """Use a single unfiltered result scope. An empty or duplicated page fails closed."""
    base = route("bureau_veritas")[0]
    offset, expected = 0, None
    found = {}
    for number in range(1, 501):
        url = f"{base}?from={offset}&s=1"
        for attempt in range(2):
            response = page.goto(url, wait_until="commit", timeout=35000)
            if not response or not response.ok:
                raise RuntimeError(f"Phenom page {number} HTTP {response.status if response else 0}")
            try:
                page.wait_for_function("()=>window.phApp?.ddo?.eagerLoadRefineSearch?.data?.jobs?.length>0",
                                       timeout=12000)
                data = bv._read_page_payload(page)
                if str(data["pageFrom"] or 0) == str(offset) and data["jobs"]:
                    break
            except BrowserTimeout:
                pass
            page.wait_for_timeout(1200)
        else:
            raise ResultDrift(f"Missing Phenom page at offset {offset}")
        if expected is None:
            expected = data["totalHits"]
            if not expected:
                raise RuntimeError("Missing Phenom total")
            stats.update(expected=expected, method="phenom_global")
        if data["totalHits"] != expected:
            raise ResultDrift(f"Total changed at {offset} from {expected} to {data['totalHits']}")
        for job in data["jobs"]:
            row, _ = bv._normalize(job)
            identity = row["job_id"]
            if not identity or not row["title"] or not row["url"]:
                raise ValueError("Invalid Phenom listing")
            if identity in found:
                raise ResultDrift(f"Phenom unique count mismatch at offset {offset}")
            found[identity] = row
        offset += len(data["jobs"])
        stats.update(pages=number, unique=len(found), received=offset)
        if number % 20 == 0:
            print("Phenom progress", stats, flush=True)
        if offset >= expected:
            if offset != expected or len(found) != expected:
                raise ResultDrift(f"Phenom unique count mismatch at {offset}")
            stats["coverage"] = "count_matched"
            return list(found.values())
        page.wait_for_timeout(250)
    raise RuntimeError("Phenom page limit")


def smartrecruiters(page, stats):
    url, selector, _ = route("sgs")
    response = page.goto(url, wait_until="domcontentloaded", timeout=35000)
    if not response or not response.ok:
        raise RuntimeError("SGS public board unavailable")
    links = page.locator(selector)
    links.first.wait_for(state="attached", timeout=15000)
    footer = page.get_by_role("link", name="Go back to top", exact=True)
    found = {}
    previous = 0
    for number in range(1, 601):
        raw = links.evaluate_all("""(links,start)=>links.slice(start).map(a=>({
          url:a.href, title:a.querySelector('h4')?.innerText?.trim(),
          department:a.querySelector('.job-desc span')?.innerText?.trim(),
          location:a.closest('.opening')?.querySelector('h3')?.innerText?.trim()
        }))""", previous)
        if not raw:
            raise RuntimeError("SGS cards disappeared")
        for row in raw:
            match = re.match(r"^/SGS/(\d+)(?:-|$)", urlsplit(row["url"]).path)
            if not match or not row["title"]:
                raise ValueError("Incomplete SGS card")
            row["job_id"] = match[1]
            found[row["job_id"]] = row
        previous += len(raw)
        stats.update(method="smartrecruiters", pages=number, unique=len(found), received=previous)
        if number % 50 == 0:
            print("SGS progress", stats, flush=True)
        if links.count() > previous:
            continue
        page.wait_for_timeout(350)
        footer.press("End", timeout=5000)
        try:
            links.nth(previous).wait_for(state="attached", timeout=7000)
        except BrowserTimeout:
            if not footer.is_visible() or links.count() != previous:
                raise RuntimeError("SGS unstable terminal page")
            # This board exposes a loaded count only. Do not certify global coverage.
            stats.update(coverage="scoped", terminal="stable_footer")
            return list(found.values())
    raise RuntimeError("SGS page limit")


def dedicated_rows(key, stats):
    from ..replay import replay_site
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, channel=os.getenv("CRAWL_CHANNEL"))
        page = browser.new_page(locale="en-US")
        try:
            if key == "bureau_veritas":
                return global_phenom(page, stats)
            if key != "sgs":
                raise ValueError("Unexpected dedicated board")
            response = page.goto(SGS_DISCOVERY_URL, wait_until="domcontentloaded", timeout=35000)
            available = bool(response and response.ok)
            if available:
                try:
                    page.locator(ARTICLE_SELECTOR).nth(5).wait_for(state="attached", timeout=12000)
                except BrowserTimeout:
                    available = False
            if not available:
                stats["corporate_http"] = response.status if response else 0
                return smartrecruiters(page, stats)
        finally:
            browser.close()
    rows = []
    replay_site(key, SGS_DISCOVERY_URL, headless=True, skip_details=True, on_listings=rows.extend)
    if not rows:
        raise RuntimeError("SGS corporate coverage failed")
    stats.update(method="sgs_departments", coverage="count_matched", unique=len(rows))
    return rows
