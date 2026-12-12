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
                   if not k.lower().startswith("utm_") and k.lower() not in {"gclid", "fbclid", "gh_src", "trk", "referrer", "trackingid"})
    if u.hostname == "applus.wd3.myworkdayjobs.com" and "/job/" in u.path:
        query = [(k, v) for k, v in query if k.lower() != "locations"]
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


# Each supported portal has its own listing, continuation and detail contract.
PORTALS = {
    "successfactors": ("a.jobTitle-link, a.jobTitle", "li.paginationNext:not(.disabled) a, a[rel=next]", ".jobdescription, [itemprop=description]"),
    "lever": ("a.posting-title", "a[rel=next]", ".section-wrapper .section-page, .posting-page .content"),
    "greenhouse": (".opening a, .job-post a, a[href*='/jobs/']", "button[aria-label='Next page'],a[rel=next]", "#content, .job__description"),
    "workday": ("a[data-automation-id=jobTitle]", "button[data-uxi-widget-type=nextButton],button[aria-label='Next']", "[data-automation-id=jobPostingDescription]"),
    "oracle": ("a.job-list-item__link, a[href*='/job/']", "button:has-text('Load More'),a[rel=next]", ".job-details__description, [itemprop=description]"),
    "custom": (None, NEXT, None),
}


def portal_config(url, opts):
    host = urlsplit(url).hostname
    name = opts.get("portal")
    if not name:
        for suffix, portal in (("careers.dekra.com", "successfactors"), ("lever.co", "lever"),
                               ("greenhouse.io", "greenhouse"), ("myworkdayjobs.com", "workday"),
                               ("oraclecloud.com", "oracle")):
            if host == suffix or host.endswith("." + suffix):
                name = portal
                break
    name = name or "custom"
    links, more, description = PORTALS[name]
    return dict(portal=name, links=opts.get("links") or links, next=opts.get("next") or more,
                description=opts.get("description") or description, total=opts.get("total"),
                terminal=opts.get("terminal"), scroll=opts.get("scroll", False))


def cards(page, config):
    selector = config.get("links") or LINKS
    visit(page, config["start_url"])
    seen = set()
    expected = None
    if config.get("total"):
        import re
        label = page.locator(config["total"]).first.inner_text(timeout=10000)
        counts = re.findall(r"[0-9][0-9,]*", label)
        if not counts:
            raise RuntimeError("Missing advertised count")
        expected = int(counts[-1].replace(",", ""))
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
            control = page.locator("nav, .pagination").get_by_text(str(index + 2), exact=True).first
        if control.is_visible() and control.is_enabled():
            control.click(timeout=10000)
        elif expected is not None and len(seen) == expected:
            return
        elif expected is None and config.get("terminal") and page.locator(config["terminal"]).first.is_visible():
            return
        elif config.get("scroll"):
            links.last.scroll_into_view_if_needed()
            page.evaluate("window.scrollTo(0,document.body.scrollHeight)")
        else:
            raise RuntimeError(f"Unverified end of board: {len(seen)} of {expected}")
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


def ukg_description(page):
    """UKG projects the heading through a web component. Read the adjacent body."""
    import re
    heading = page.get_by_text(re.compile(r"^Description$", re.I)).first
    heading.wait_for(state="visible", timeout=12000)
    for _ in range(8):
        text = heading.evaluate(r"""start=>{
          let el=start;
          for(let i=0;i<8 && el && el!==document.body;i++,el=el.parentElement||el.getRootNode()?.host){
            const body=(el.innerText||'').trim();
            if(body.length>250 && /^description\s/i.test(body))return body;
            const next=el.nextElementSibling?.innerText?.trim();
            if(next?.length>250)return next;
          }
          return '';
        }""")
        # UKG can publish a speculative employment application as an opportunity.
        # Exclude only the explicit generic title with application boilerplate.
        if ("By submitting & signing" in text and
                "terms and conditions of employment" in text and
                page.get_by_text("Employment Application", exact=True).count()):
            raise ValueError("Generic employment application")
        if re.search(r"responsibilit|qualificat|experience|requirements|duties|training|skills|education|responsabilités|compétences|certification|technicians?|inspection|shift availability", text, re.I):
            return text
        page.wait_for_timeout(500)
    raise ValueError("No substantive UKG description")


def enrich(page, row, config=None):
    from playwright.sync_api import TimeoutError as BrowserTimeout
    try:
        _enrich(page, row, config)
    except BrowserTimeout:
        if urlsplit(row["job_url"]).hostname != "hcog.fa.em2.oraclecloud.com":
            raise
        # Retry a stalled Oracle SPA once in a fresh tab without stale application state.
        retry_page = page.context.new_page()
        try:
            _enrich(retry_page, row, config)
        finally:
            retry_page.close()


def _enrich(page, row, config=None):
    visit(page, row["job_url"])
    host = urlsplit(page.url).hostname
    if host == "recruiting.ultipro.com":
        row["description_raw"] = ukg_description(page)
        return
    if host == "careers-applusna.icims.com":
        page.wait_for_timeout(2000)
        page = next((frame for frame in page.frames if frame != page.main_frame
                     and urlsplit(frame.url).hostname == host and "/jobs/" in frame.url), page)
        config = {**(config or {}), "description": ".iCIMS_JobContent, .iCIMS_JobPage, .iCIMS_JobDescription"}
    scripts = page.locator('script[type="application/ld+json"]')
    config = config or {}
    fallback = config.get("description") or '[itemprop="description"],.job-description'
    if host == "hcog.fa.em2.oraclecloud.com":
        fallback = ".job-details__description, .job-description__content, [itemprop=description], .job-details__description-content"
        page.wait_for_function("""selector => [...document.querySelectorAll(selector)].some(
            el => (el.innerText || '').trim().length >= 100) ||
            [...document.querySelectorAll('script[type="application/ld+json"]')].some(
            el => el.textContent.includes('JobPosting') && el.textContent.includes('description'))""",
            arg=fallback, timeout=16000)
    page.locator('script[type="application/ld+json"],' + fallback).first.wait_for(state="attached", timeout=8000)
    jobs = []
    for script in scripts.all_text_contents():
        try:
            jobs.extend(postings(json.loads(script)))
        except json.JSONDecodeError:
            continue
    if len(jobs) > 1:
        raise ValueError("Ambiguous JobPosting")
    job = jobs[0] if jobs else {}
    if host == "jobs.tuvsud.com" and len(str(job.get("description") or "").strip()) < 100:
        # SuccessFactors renders empty slots before and after the actual description.
        handle = page.wait_for_function("""sel => {
            const parts = [...document.querySelectorAll(sel)]
                .filter(e => e.getClientRects().length)
                .map(e => (e.innerText || '').trim()).filter(Boolean);
            const content = [...new Set(parts)].filter(p => !parts.some(q => p !== q && q.includes(p))).join('\\n');
            return content.length >= 100 && content;
        }""", arg=fallback, timeout=8000)
        job["description"] = handle.json_value()
    if not str(job.get("description") or "").strip():
        description = page.locator(fallback).first.inner_text(timeout=8000).strip()
        if len(description) < 100 or description.lower() in {"description", "job description"}:
            raise ValueError("Description is missing or too short for ingestion")
        job["description"] = description
    job["title"] = job.get("title") or row["title"]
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
               department=row.get("department") or (job.get("department") if isinstance(job.get("department"), str) else None),
               category=row.get("category") or (job.get("occupationalCategory") if isinstance(job.get("occupationalCategory"), str) else None),
               closing_date=job.get("validThrough") or row.get("closing_date"),
               work_arrangement=job.get("jobLocationType") or row.get("work_arrangement"))
