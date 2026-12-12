"""Reviewed listing routes. Scopes differ, particularly corporate and regional boards."""
from ..registry import SITES

ROUTES = {
    "dekra": ("", "a.jobTitle-link", ".pagination a[title*='Next'], .pagination li.active + li a, a[rel=next]"),
    "tuv_sud": ("", "a.jobCardTitle", "button[aria-label='Go to next page']"),
    "dnv": ("", "a[href*='/job-search/']", "a.c-pagination__link[aria-label*='next' i],a.c-pagination__link:text-is('{page}')"),
    "tuv_rheinland": ("https://jobs.tuv.com/en", "li a[href*='/job/'],li a[href*='/jobs/'],li a[href*='/offer/'],li a[href*='/stellenangebot/']", "button:has-text('Load more'),a:has-text('Load more')"),
    "kiwa": ("", "a.link-list-item__link", "button:has-text('Load more')"),
    "cotecna": ("", "a.card-job-anchor", ""),
    "applus_idiada": ("https://careers.smartrecruiters.com/ApplusIDIADA1", "a[href*='jobs.smartrecruiters.com/ApplusIDIADA1/']", "scroll"),
    "applus_na": ("https://careers-applusna.icims.com/jobs/search?ss=1&in_iframe=1", "a.iCIMS_Anchor[href*='/jobs/'],.iCIMS_JobsTable a[href*='/jobs/']", "a[title*='Next']"),
    "applus": ("https://applus.wd3.myworkdayjobs.com/applus_careers", "a[data-automation-id=jobTitle]", "button[aria-label='Next'],button[data-uxi-widget-type=nextButton]"),
    "intertek": ("https://hcog.fa.em2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_2001/jobs", "a[href*='/job/']", "button:has-text('Load More'),a[rel=next]"),
    "mistrasgroup": ("https://recruiting.ultipro.com/MIS1008/JobBoard/0e453acf-d578-055d-9df2-f788e73fadcf/", "a[href*='opportunitydetail' i],a[href*='opportunityid=' i]", "button:has-text('Show more'),a:has-text('Load more'),button:has-text('Load more'),a:has-text('Show more'),button:has-text('View more')"),
    "bureau_veritas": ("https://jobs.bureauveritas.com/gb/en/search-results", "a[href*='/job/']", "[aria-label*='next' i],a[rel=next]"),
    "sgs": ("https://careers.smartrecruiters.com/SGS", "a[href*='jobs.smartrecruiters.com/SGS/']", "button:has-text('Show more'),a:has-text('Show more')"),
}


def route(key):
    url, links, more = ROUTES[key]
    return url or SITES[key]["start_url"], links, more


# Counts are extracted from the results panel text, never from global page numbers.
TOTAL = {
    "dekra": r"Results\s+[\d,]+\s*[-–]\s*[\d,]+\s+of\s+([\d,]+)",
    "dnv": r"([\d,]+) jobs found",
    "tuv_sud": r"of ([\d,]+) results",
    "tuv_rheinland": r"Load more\s*\(\d+ of ([\d,]+)",
    "intertek": r"([\d,]+) open jobs",
    "kiwa": r"Showing \d+ of ([\d,]+)",
    "bureau_veritas": r"([\d,]+) jobs\b",
    "mistrasgroup": r"(?:of |showing )([\d,]+) (?:opportunities|jobs)",
    "applus": r"([\d,]+) jobs found",
    "applus_na": r"of ([\d,]+) (?:jobs|results)",
}

EXTRACT = r"""(links,key) => links.map(a=>{
 const c=a.closest('tr,article,li,.job-card,.job-list-item,.ais-Hits-item,.iCIMS_JobListingRow') || a.parentElement?.parentElement || a;
 const headings={tuv_rheinland:'p.text-primary',dnv:'h3',intertek:'.job-tile__title,.job-list-item__title,h2,h3,[data-qa=jobTitle]',sgs:'h4',applus_idiada:'h4',applus_na:'h3'};
 let ukg = '';
 if(key==='mistrasgroup'){
   let node=a;
   for(let i=0;i<9&&node;i++,node=node.parentElement||node.getRootNode()?.host){
     const text=node.querySelector('h1,h2,h3,h4,[role=heading]')?.innerText?.trim() || node.innerText?.trim();
     if(text && text.length<1200 && !/^(view job|apply|view details|open in new window)$/i.test(text)){
       ukg=text.split('\n').map(x=>x.trim()).find(x=>x.length>4&&!/^(view job|view details|apply|posted|locations|requisition|open in)/i.test(x))||'';
       if(ukg)break;
     }
   }
 }
 const title=ukg || (key==='tuv_rheinland'||key==='sgs'||key==='applus_idiada'?a:c).querySelector(headings[key]||'.unused-heading')?.innerText
   || a.innerText || a.getAttribute('aria-label') || a.textContent || (key==='intertek'?c.innerText:'');
 return {job_url:a.href,title:title?.trim().split('\n')[0],
 location:c.querySelector('.location,.jobLocation,[itemprop=addressLocality],[data-testid=jobCardLocation],.job-tile__location')?.innerText || (key==='dnv'?c.querySelector('dd')?.innerText:null),
 posted_date:c.querySelector('time')?.dateTime,revision:c.getAttribute('data-updated-at')};
})"""


def dismiss(page):
    for selector in ("#CybotCookiebotDialogBodyButtonDecline", "#onetrust-reject-all-handler",
                     "#cookie-reject", "button:text-is('Reject All')", "button:text-is('Only necessary')",
                     "button:text-is('Reject all cookies')", "button:text-is('Deny')",
                     "button:text-is('Decline')", "button:text-is('Required Cookies Only')"):
        button = page.locator(selector).first
        if button.is_visible():
            try:
                button.click(timeout=1800)
            except Exception:
                continue
            return


def retry_interval(value):
    """Honor Retry-After seconds and HTTP dates. Leave long delays for the next run."""
    from email.utils import parsedate_to_datetime
    from math import ceil
    from time import time
    if not value:
        return 15
    try:
        if value.isdigit():
            return int(value)
        return max(0, ceil(parsedate_to_datetime(value).timestamp() - time()))
    except (ValueError, TypeError, OverflowError):
        return None


def discover(page, key, report, limit=100):
    import re
    from urllib.parse import parse_qsl, urlencode, urlsplit
    from .board import canonical
    url, selector, more = route(key)
    response = page.goto(url, wait_until="domcontentloaded", timeout=24000)
    if response and response.status == 429:
        delay = retry_interval(response.headers.get("retry-after"))
        print("Rate limited", key, "retry delay in seconds", delay, flush=True)
        if delay is not None and delay <= 60:
            page.wait_for_timeout(max(1, delay) * 1000)
            response = page.goto(url, wait_until="domcontentloaded", timeout=24000)
    report["http"] = response.status if response else 0
    if not response or not response.ok:
        raise RuntimeError("Board HTTP " + str(report["http"]))
    if key == "applus_na":
        page.wait_for_timeout(2300)
        for frame in page.frames:
            if frame != page.main_frame and "icims.com/jobs/" in frame.url:
                page = frame
                break
    links = page.locator(selector)
    links.first.wait_for(state="attached", timeout=14000)
    page.wait_for_timeout(1300)
    dismiss(page)
    if key in ("tuv_sud", "mistrasgroup"):
        page.wait_for_timeout(2300)
        links.first.wait_for(state="attached", timeout=10000)
    body = page.locator("body").inner_text()
    match = re.search(TOTAL[key], body, flags=re.I) if key in TOTAL else None
    expected = int(match[1].replace(",", "")) if match else None
    report.update(expected=expected, pages=[], complete=False)
    seen = set()
    for index in range(limit):
        if key == "tuv_sud":
            page.wait_for_function("s=>document.querySelector(s)?.innerText.trim().length>1", arg=selector, timeout=12000)
        if key == "dekra":
            # The server advertises the current page range even while cards hydrate.
            # Wait until every advertised card has a title before advancing.
            page.wait_for_function(r"""selector => {
              const m=document.body.innerText.match(/Results\s+([\d,]+)\s*[-–]\s*([\d,]+)\s+of\s+([\d,]+)/i);
              if (!m) return false;
              const count=Number(m[2].replaceAll(',',''))-Number(m[1].replaceAll(',',''))+1;
              const cards=[...document.querySelectorAll(selector)].filter(a=>a.innerText.trim());
              return new Set(cards.map(a=>a.href)).size>=count;
            }""", arg=selector, timeout=12000)
        raw = links.evaluate_all(EXTRACT, key)
        old_hrefs = [r["job_url"] for r in raw]
        new = {}
        for row in raw:
            if not row["title"] or row["title"].lower() in ("view job","apply","job title","view details"):
                continue
            row["job_url"] = canonical(row["job_url"])
            if row["job_url"] not in seen:
                new[row["job_url"]] = row
        if not new:
            raise RuntimeError("No fresh titled cards")
        seen.update(new)
        report["pages"].append(len(new))
        yield from new.values()
        if expected is not None and len(seen) >= expected:
            report["complete"] = len(seen) == expected
            return
        if not more:
            if key == "cotecna" and page.get_by_role("combobox", name="All Locations").count():
                report["terminal"] = "all_locations"
            return
        if index+1 == limit:
            return
        page.wait_for_timeout(650)
        if key == "applus_idiada":
            # The live status counts cards loaded so far, not total vacancies.
            # A stable footer ends the probe but never authorizes a full sync.
            footer = page.get_by_role("link", name="Go back to top", exact=True)
            footer.press("End", timeout=4000)
            for _ in range(16):
                page.wait_for_timeout(500)
                if links.count() > len(raw):
                    break
            else:
                report["terminal"] = "stable_footer_no_advertised_total"
                return
            continue
        if key == "tuv_sud":
            u = urlsplit(url)
            params = dict(parse_qsl(u.query))
            params["pageNumber"] = str(index+1)
            response = page.goto(u._replace(query=urlencode(params)).geturl(), wait_until="domcontentloaded", timeout=20000)
            if not response or not response.ok:
                raise RuntimeError("Page navigation failed")
        else:
            control = page.locator(more.format(page=index+2)).first
            if key == "mistrasgroup" and not control.is_visible():
                control = page.get_by_role("button", name=re.compile(r"next|load more|show more|view more", re.I)).first
            if control.is_visible() and control.is_enabled():
                dismiss(page)
                control.click(timeout=4000)
            elif key in ("intertek", "mistrasgroup", "sgs"):
                links.last.scroll_into_view_if_needed(timeout=3000)
                page.evaluate("scrollTo(0,document.body.scrollHeight)")
            else:
                if key == "applus_na" and not page.locator("a[rel=next], a[aria-label*='Next' i], a[title*='Next' i]").count():
                    report["terminal"] = "regional_board_end"
                return
        if key == "mistrasgroup":
            for _ in range(15):
                page.wait_for_timeout(450)
                if set(links.evaluate_all("els=>els.map(a=>a.href)")) - set(old_hrefs):
                    break
            continue
        page.wait_for_function("([s,old])=>[...document.querySelectorAll(s)].some(a=>!old.includes(a.href))",
                               arg=[selector,old_hrefs], timeout=8500)
        page.wait_for_timeout(500)


SCOPES = {
    "applus": "corporate_workday",
    "applus_na": "north_america_icims",
    "applus_idiada": "idiada_smartrecruiters",
    "cotecna": "corporate_website_only",
}


def verified_cards(page, key, stats=None):
    # A changing or duplicate page can invalidate a snapshot. Retry DEKRA
    # from the first page once, and never combine incomplete result sets.
    from playwright.sync_api import TimeoutError as BrowserTimeout
    for attempt in range(2 if key == "dekra" else 1):
        report = {}
        try:
            rows = list(discover(page, key, report))
            if key != "dekra" or report.get("complete"):
                break
            raise RuntimeError(f"Unverified {key} results: {len(rows)} of {report.get('expected')}")
        except (RuntimeError, BrowserTimeout) as exc:
            if stats is not None:
                stats.update(discovery_pages=len(report.get("pages", [])),
                             expected=report.get("expected"),
                             discovery_http=report.get("http"))
            if key != "dekra" or attempt or report.get("http") in (401, 403, 429):
                raise
            print("Retrying DEKRA snapshot", report, type(exc).__name__, flush=True)
            page.wait_for_timeout(2500)
    if stats is not None:
        stats.update(expected=report.get("expected"), pages=len(report["pages"]),
                     coverage="count_matched" if report["complete"] else "unverified")
    if report["complete"]:
        return rows
    # No independent total. Require a known terminal control and the same URL
    # set after a fresh navigation. Never use this evidence to close old jobs.
    if rows and key in SCOPES and report.get("terminal") and report["expected"] is None:
        repeat = {}
        again = list(discover(page, key, repeat))
        if (repeat.get("terminal") == report["terminal"] and repeat["expected"] is None
                and {r["job_url"] for r in rows} == {r["job_url"] for r in again}):
            if stats is not None:
                stats.update(coverage="scoped", terminal=report["terminal"])
            return rows
    raise RuntimeError(f"Unverified {key} results: {len(rows)} of {report.get('expected')}")


DETAILS = {
    "sgs": "[itemprop=description],#st-jobDescription,.job-description",
    "cotecna": ".main-carrer-detail-section .content-wysiwig-wrap, .main-carrer-detail-section",
    "kiwa": "main article, main .rich-text, main .text-block, .vacancy-detail, .vacancy-description, [class*=vacancy-detail]",
    "mistrasgroup": "#opportunity-description, [data-automation=opportunity-description], #description, .col-md-18.sc-ukg-card",
    "tuv_sud": "[itemprop=description], .jobdescription, [data-testid=jobDescription]",
}


def detail_config(key, config):
    if key in DETAILS and not config.get("description"):
        return {**config, "description": DETAILS[key]}
    return config
