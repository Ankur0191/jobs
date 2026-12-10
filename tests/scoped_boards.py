"""Reconcile count-less public boards without persisting any vacancies."""
import os
from concurrent.futures import ThreadPoolExecutor
from playwright.sync_api import sync_playwright
from jobs_crawler.adapters.board import enrich
from jobs_crawler.adapters.routes import detail_config, verified_cards
from jobs_crawler.daily import config_for, prepare
from jobs_crawler.structured import structure


def check(key):
    slug = "cotecna" if key == "cotecna" else "applus"
    cfg = config_for({"slug":slug, "name":slug}, key)
    stats = {}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, channel=os.getenv("CRAWL_CHANNEL"))
            context = browser.new_context(locale="en-US")
            rows = verified_cards(context.new_page(), key, stats)
            item, _ = prepare(rows[0])
            enrich(context.new_page(), item, detail_config(key, cfg))
            structure(item, cfg)
            assert len(item["description_raw"]) >= 100 and item["attributes"]["board"] == key
            print("SCOPED", key, len(rows), stats, "sample characters", len(item["description_raw"]), flush=True)
            browser.close()
            return True
    except Exception as exc:
        print("SCOPED FAILED", key, stats, type(exc).__name__, str(exc)[:180], flush=True)
        return False


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(check, ["applus_na", "applus_idiada", "cotecna"]))
    if not all(results):
        raise SystemExit("Scoped validation failed")
