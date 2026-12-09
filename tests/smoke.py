"""Exercise actual headed Chromium against a deterministic two-page board."""
from playwright.sync_api import sync_playwright
from jobs_crawler.adapters.board import cards, enrich


def respond(route):
    path = route.request.url.split("/")[-1]
    if path in ("one", "two"):
        html = f'<a href="/job/{path}1">Engineer</a>'
        if path == "one":
            html += '<a rel="next" href="/two">Next</a>'
    else:
        html = """<script type="application/ld+json">
        {"@type":"JobPosting","title":"Engineer","description":"Build systems"}
        </script>"""
    route.fulfill(content_type="text/html", body=html)


with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=False)
    context = browser.new_context()
    context.route("**/*", respond)
    rows = list(cards(context.new_page(), {"start_url": "https://fixture.invalid/one"}))
    assert len(rows) == 2
    page = context.new_page()
    for row in rows:
        enrich(page, row)
        assert row["description_raw"] == "Build systems"
    browser.close()
