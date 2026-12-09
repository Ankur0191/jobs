"""Public job boards. Only admit detail pages with JobPosting evidence."""
import json
import time
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

LINKS = """a[href*='/job/'],a[href*='/jobs/'],a[href*='/vacancies/'],
a[href*='/job-detail/'],a[href*='gh_jid='],a.posting-title,a.jobTitle-link,
a[href*='jobs.lever.co/'],a[href*='jobs.ashbyhq.com/']"""
NEXT = """a[rel=next], [aria-label="Next page" i],button:text-is("Load more"),
button:text-is("Show more jobs"),a:text-is("Next"),button:text-is("Next")"""
BOARD = """a:text-is("Search jobs"),a:text-is("View jobs"),a:text-is("Open positions"),
a:text-is("Current vacancies"),a:text-is("Explore jobs"),a:text-is("Job search")"""


def canonical(url):
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username or u.port not in (443, None):
        raise ValueError("Expected a public HTTPS job URL")
    query = sorted((k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
                   if not k.lower().startswith("utm_") and k.lower() not in {"gclid", "fbclid"})
    return urlunsplit(("https", u.hostname, u.path, urlencode(query), u.fragment if "/" in u.fragment else ""))


def visit(page, url):
    canonical(url)
    for attempt in range(3):
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=35000)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
            continue
        if response and response.ok:
            canonical(page.url)
            if page.locator('input[type=password]:visible').count():
                raise RuntimeError("Session renewal required")
            return
        status = response.status if response else 0
        if status not in (0, 408, 429, 500, 502, 503, 504) or attempt == 2:
            raise RuntimeError(f"Navigation HTTP {status}")
        delay = response.headers.get("retry-after", "") if response else ""
        if delay and (not delay.isdigit() or int(delay) > 60):
            raise RuntimeError("Source deferred retry")
        time.sleep(int(delay or 2 ** (attempt + 1)))


def cards(page, config):
    selector = config.get("links") or LINKS
    visit(page, config["start_url"])
    seen = set()
    for index in range(100):
        links = page.locator(selector)
        try:
            links.first.wait_for(state="attached", timeout=8000)
        except Exception:
            if index or not page.locator(BOARD).count():
                raise RuntimeError("No job links found")
            visit(page, page.locator(BOARD).first.evaluate("a=>a.href"))
            links.first.wait_for(state="attached", timeout=10000)
        rows = links.evaluate_all("""links => links.map(a => {
            const c = a.closest('tr,article,li,.posting,.job-card') || a;
            return {job_url:a.href, title:a.innerText || a.textContent,
                    location:c.querySelector('.location,.jobLocation,[itemprop=addressLocality]')?.textContent,
                    posted_date:c.querySelector('time')?.dateTime,
                    revision:c.getAttribute('data-updated-at')};
        })""")
        urls = {r["job_url"] for r in rows}
        if not urls - seen:
            raise RuntimeError("Pagination stalled")
        yield from (r for r in rows if r["job_url"] not in seen)
        seen.update(urls)
        control = page.locator(config.get("next") or NEXT).first
        if not control.is_visible() or not control.is_enabled():
            return
        control.click(timeout=10000)
        page.wait_for_function("([s,old])=>Array.from(document.querySelectorAll(s)).some(a=>!old.includes(a.href))",
                               arg=[selector, list(urls)], timeout=15000)
    raise RuntimeError("Page limit reached")


def postings(node):
    if isinstance(node, list):
        for item in node:
            yield from postings(item)
    elif isinstance(node, dict):
        if node.get("@type") == "JobPosting":
            yield node
        for child in node.values():
            yield from postings(child)


def enrich(page, row):
    visit(page, row["job_url"])
    scripts = page.locator('script[type="application/ld+json"]')
    scripts.first.wait_for(state="attached", timeout=7000)
    jobs = []
    for script in scripts.all_text_contents():
        try:
            jobs.extend(postings(json.loads(script)))
        except json.JSONDecodeError:
            continue
    if len(jobs) != 1 or not jobs[0].get("description") or not jobs[0].get("title"):
        raise ValueError("Missing or ambiguous JobPosting")
    job = jobs[0]
    locations = job.get("jobLocation") or []
    cities = []
    for place in locations if isinstance(locations, list) else [locations]:
        address = place.get("address") or {}
        if isinstance(address, dict):
            cities.append(", ".join(v for k in ("addressLocality", "addressRegion", "addressCountry")
                                    if isinstance(v := address.get(k), str)))
    kind = job.get("employmentType")
    row.update(title=job["title"], description_raw=job["description"],
               location=" | ".join(filter(None, cities)) or row.get("location"),
               posted_date=job.get("datePosted") or row.get("posted_date"),
               employment_type=", ".join(kind) if isinstance(kind, list) else kind,
               department=job.get("industry") if isinstance(job.get("industry"), str) else None)
