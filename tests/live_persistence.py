"""Bounded live listings into localhost only. Separate process for each pass."""
import os
import sys
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from jobs_crawler import daily
from jobs_crawler.adapters.board import enrich, portal_config
from jobs_crawler.adapters.routes import detail_config, discover, route
from jobs_crawler.supabase_sync import SupabaseRest


def sample(browser, db, key, phase):
    url = route(key)[0]
    if phase == "initial":
        org = db.get("organizations?select=id&limit=1")[0]["id"]
        db.insert_one("competitors", dict(organization_id=org, slug=key, name=key,
                      domain=urlsplit(url).hostname, careers_url=url, status="active", is_tracked=True))
    co, = [c for c in daily.active(db) if c["slug"] == key]
    cfg = dict(daily.config_for(co), start_url=url)
    context = browser.new_context(locale="en-US", service_workers="block")
    context.route("**/*", lambda r: r.continue_() if r.request.url.startswith("https://") else r.abort())
    try:
        report = {}
        wanted = {r["external_job_id"] for r in db.get(
            f"crawl_versions?competitor_id=eq.{co['id']}&select=external_job_id")}
        if phase == "repeat" and len(wanted) != 2:
            raise RuntimeError("Missing first-pass checkpoints")
        cards = {}
        for row in discover(context.new_page(), key, report, limit=5 if wanted else 1):
            cards[row["job_url"]] = row
            if wanted and wanted <= cards.keys():
                break
        if wanted:
            print("OVERLAP", key, "first two", len(wanted.intersection(list(cards)[:2])),
                  "matched", len(wanted.intersection(cards)), "searched", len(cards), flush=True)
            selected = [cards[url] for url in sorted(wanted) if url in cards]
        else:
            selected = list(cards.values())[:2]
        if len(selected) != 2:
            raise RuntimeError("Original sample missing within search window")
        detail_page = context.new_page()
        lengths = []

        def fetch(row):
            enrich(detail_page, row, detail_config(key, portal_config(url, {})))
            lengths.append(len(row["description_raw"].strip()))
            if lengths[-1] < 100:
                raise ValueError("Description too short")

        stats = dict(seen=0, skipped=0, written=0, failed=0)
        daily.process(db, co, cfg, selected, fetch, stats)
        print("SAMPLE", key, phase, stats, "detail lengths", lengths, flush=True)
        assert stats["written"] == len(lengths) == (2 if phase == "initial" else 0)
        assert stats["skipped"] == (0 if phase == "initial" else 2)
        for table, field in (("hiring_jobs","competitor_id"),("career_jobs","company_id")):
            stored = db.get(f"{table}?{field}=eq.{co['id']}&select=external_job_id,description")
            assert {s["external_job_id"] for s in stored} == {r["job_url"] for r in selected}
            assert all(len(s["description"]) >= 100 for s in stored)
    finally:
        context.close()


if __name__ == "__main__":
    db = SupabaseRest("http://127.0.0.1:3838", "sb_secret_local_fixture")
    db.base_url = "http://127.0.0.1:3838/"
    failed = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("CRAWL_CHANNEL"), headless=True)
        for key in ("sgs", "bureau_veritas", "mistrasgroup", "cotecna", "applus_na"):
            try:
                sample(browser, db, key, sys.argv[1])
            except Exception as exc:
                print("SAMPLE FAILED", key, type(exc).__name__, str(exc).splitlines()[:1], flush=True)
                failed.append(key)
        browser.close()
    if failed:
        raise SystemExit("Sample validation failed: " + ", ".join(failed))
