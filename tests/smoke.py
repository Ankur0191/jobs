"""Real headless Chrome, deterministic browser traffic, no credentials."""
import os
from playwright.sync_api import sync_playwright
from jobs_crawler.adapters.board import cards, enrich, portal_config


def respond(route):
    path = route.request.url.split("/")[-1]
    fixtures = {
        "one": """<div id="count">Jobs 1 of 2</div><table><tr><td>
          <a class="jobTitle-link" href="/job/a">Engineer</a></td></tr></table>
          <nav><a href="/two">2</a></nav>""",
        "two": '<a class="jobTitle-link" href="/job/b">Scientist</a>',
        "a": '<div class="jobdescription">Design systems and maintain the quality management platform. Review engineering specifications and support testing.</div>',
        "b": """<script type="application/ld+json">
          {"@type":"JobPosting","title":"Scientist","description":"Run experiments"}
          </script>""",
        "load": """<span id="count">2 jobs</span><a data-automation-id="jobTitle" href="/job/a">A</a>
          <button aria-label="Next" onclick="this.insertAdjacentHTML('beforebegin',
          '&lt;a data-automation-id=jobTitle href=/job/b&gt;B&lt;/a&gt;');this.remove()">More</button>""",
        "broken": '<div id="count">2 jobs</div><a class="jobTitle-link" href="/job/a">A</a>',
    }
    route.fulfill(content_type="text/html", body=fixtures.get(path, ""))


with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True, channel=os.getenv("CRAWL_CHANNEL"))
    context = browser.new_context()
    context.route("**/*", respond)
    page = context.new_page()
    for path, portal in [("one", "successfactors"), ("load", "workday"), ("broken", "successfactors")]:
        url = "https://fixture.invalid/" + path
        cfg = dict(start_url=url, **portal_config(url, {"portal": portal, "total": "#count"}))
        try:
            rows = list(cards(page, cfg))
        except RuntimeError as exc:
            if path != "broken" or "Unverified end" not in str(exc):
                raise
            print("PASS: truncated board rejected")
            continue
        assert path != "broken" and len(rows) == 2
        if path == "one":
            for row in rows:
                enrich(page, row, cfg)
            assert [r["description_raw"] for r in rows] == ["Design systems and maintain the quality management platform. Review engineering specifications and support testing.", "Run experiments"]
        print("PASS:", portal, len(rows))
    browser.close()

# Regression cases observed on the live boards, reduced to structural fixtures.
from jobs_crawler.adapters.routes import EXTRACT, route

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True, channel=os.getenv("CRAWL_CHANNEL"))
    page = browser.new_page()
    for key, markup, title in [
        ("dnv", '<div><h3>Storage Consultant</h3><div><a href="https://jobs.dnv.com/job-search/test/123">View job</a></div></div>', "Storage Consultant"),
        ("tuv_rheinland", '<li><a href="https://jobs.tuv.com/en/job/test/45"><p>Munich | Engineering</p><p class="text-primary">Quality Engineer</p></a></li>', "Quality Engineer"),
        ("intertek", '<li><a href="https://example.org/job/42"></a><h2>Project Geologist</h2></li>', "Project Geologist"),
        ("cotecna", '<div><a class="card-job-anchor" href="https://example.org/vacancy">Manager Field Operations<br>Function: Operations</a></div>', "Manager Field Operations"),
    ]:
        page.set_content(markup)
        rows = page.locator(route(key)[1]).evaluate_all(EXTRACT, key)
        assert len(rows) == 1 and rows[0]["title"] == title, (key, rows)
    browser.close()
