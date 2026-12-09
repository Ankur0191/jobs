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
        "a": '<div class="jobdescription">Design systems</div>',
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
            assert [r["description_raw"] for r in rows] == ["Design systems", "Run experiments"]
        print("PASS:", portal, len(rows))
    browser.close()
