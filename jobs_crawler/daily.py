"""Single scheduled entry point. Config and completion state live in Postgres."""
import hashlib
import json
import os
import time
import uuid
from itertools import islice
from urllib.error import HTTPError, URLError

from playwright.sync_api import sync_playwright

from . import supabase_sync as db
from .adapters.board import cards, canonical, enrich, visit, portal_config
from .adapters.routes import ROUTES, route, verified_cards, detail_config
from .registry import SITES, SGS_DISCOVERY_URL, SGS_URL, normalize_site_key
from .replay import replay_site
from .storage import normalize_job


def retry(fn, *args):
    for attempt in range(3):
        try:
            return fn(*args)
        except (RuntimeError, TimeoutError, OSError) as exc:
            cause = exc.__cause__ or exc
            if attempt == 2 or not isinstance(cause, (URLError, OSError)):
                raise
            if isinstance(cause, HTTPError) and cause.code not in (408, 429, 500, 502, 503, 504):
                raise
            time.sleep(2 ** attempt)


def pages(client, query):
    offset = 0
    while True:
        rows = retry(client.get, f"{query}&limit=500&offset={offset}")
        if not rows:
            return
        yield from rows
        offset += len(rows)


def active(client):
    for company in pages(client, "competitors?select=id,organization_id,slug,name,domain,website,careers_url,status,is_tracked,crawl_options&order=id"):
        options = company.get("crawl_options") or {}
        if company.get("is_tracked", True) is not True or options.get("enabled", True) is not True:
            continue
        if any(company.get(k, True) is not True for k in ("active", "is_active")):
            continue
        if company.get("status", "active") != "active":
            continue
        if not any(k in company for k in ("active", "is_active", "status")) and not options.get("enabled"):
            continue
        yield company


def config_for(company):
    key = normalize_site_key(company["slug"])
    base = SITES.get(key, {})
    opts = company.get("crawl_options") or {}
    special = key in ("sgs", "bureau_veritas")
    url = opts.get("url") or (base.get("start_url") if special else None)
    if key in ROUTES and not special and not url:
        url, links, more = route(key)
        opts = {"links": links, "next": more, **opts}
    url = url or company.get("careers_url") or base.get("start_url")
    canonical(url or "")
    return {**base, "reviewed_route": key in ROUTES and not (company.get("crawl_options") or {}).get("url"), "key": key, "company": company["name"], "start_url": url,
            "adapter": key if special else "board", "portal": base.get("portal", "website"),
            **({} if special else portal_config(url, opts))}


def prepare(raw):
    row = {k: " ".join(v.split()) if isinstance(v, str) else v for k, v in raw.items()}
    row["job_url"] = canonical(row["job_url"])
    if not row.get("title"):
        raise ValueError("Missing listing title")
    row["job_id"] = str(row.get("job_id") or row["job_url"])
    keys = ("title", "job_url", "department", "category", "business_unit", "location",
            "country", "posted_date", "closing_date", "employment_type", "revision", "description_raw")
    content = json.dumps([row.get(k) for k in keys], sort_keys=True)
    return row, hashlib.sha256(content.encode()).hexdigest()


def bootstrap(client, cid, source, candidates):
    """Seed only complete matches in both legacy projections, including after interruption."""
    if not candidates:
        return {}
    ids = ",".join('"' + key.replace(chr(92), chr(92)*2).replace('"', chr(92)+'"') + '"'
                   for key in candidates)
    query = ("&external_job_id=in.(" + db._q(ids) + ")&description=not.is.null"
             "&select=external_job_id,title,canonical_url,location,department,employment_type,content_hash")
    hiring = retry(client.get, f"hiring_jobs?competitor_id=eq.{cid}&source_type=eq.career_site" + query)
    if not hiring:
        return {}
    career = retry(client.get, "career_jobs?career_source_id=eq." + source["id"] + query)
    def matches(records):
        result = set()
        for old in records:
            key = old["external_job_id"]
            row, _ = candidates[key]
            if canonical(old["canonical_url"]) != row["job_url"] or row.get("revision"):
                continue
            if row.get("description_raw") and old["content_hash"] != db._content_hash(row):
                continue
            if all(not row.get(k) or row[k] == old.get(k)
                   for k in ("title", "location", "department", "employment_type")):
                result.add(key)
        return result
    seed = {key: candidates[key][1] for key in matches(hiring) & matches(career)}
    if seed:
        retry(client.upsert_batch, "crawl_versions",
              [dict(competitor_id=cid, external_job_id=k, fingerprint=v) for k, v in seed.items()],
              "competitor_id,external_job_id")
    return seed


def process(client, company, cfg, rows, detail, stats):
    cid = company["id"]
    rows = list(rows)  # finish pagination and verify counts before touching Supabase
    if not rows:
        raise RuntimeError("No verified listings")
    source = db._get_or_create_career_source(client, cfg, company)
    known = {r["external_job_id"]: r["fingerprint"] for r in pages(
        client, f"crawl_versions?competitor_id=eq.{cid}&select=external_job_id,fingerprint&order=external_job_id")}
    seen = set()
    pending = []
    stream = iter(rows)
    while chunk := list(islice(stream, 40)):
        batch = []
        candidates = {}
        for raw in chunk:
            try:
                row, fingerprint = prepare(raw)
                identity = row["job_id"]
                if identity in seen:
                    continue
                seen.add(identity)
                stats["seen"] += 1
                candidates[identity] = (row, fingerprint)
            except (ValueError, KeyError, TypeError):
                stats["failed"] += 1
        known.update(bootstrap(client, cid, source, {k: v for k, v in candidates.items() if k not in known}))
        for identity, (row, fingerprint) in candidates.items():
            try:
                if known.get(identity) == fingerprint:
                    stats["skipped"] += 1
                    continue
                if detail:
                    detail(row)
                if not str(row.get("title") or "").strip() or not str(row.get("description_raw") or "").strip():
                    raise ValueError("Incomplete job")
                now = db._iso()
                args = (row, {}, cfg["key"], cfg, company)
                h = db._make_job_payload(*args, now)
                c = db._make_career_job(*args, source, now)
                for payload, scope in ((h, cid), (c, source["id"])):
                    payload["id"] = db._stable_uuid(scope, identity)
                    payload["last_changed_at"] = now
                batch.append({"h": h, "c": c, "fingerprint": fingerprint})
            except Exception as exc:
                stats["failed"] += 1
                print("Rejected listing", type(exc).__name__)
        pending.extend(batch)
    if not seen or stats["failed"]:
        raise RuntimeError("Empty or partial crawl")
    for batch in db._chunks(pending, 40):
        retry(client.request, "POST", "rpc/commit_job_batch", {"batch": batch})
        stats["written"] += len(batch)


def crawl(client, company, stats):
    cfg = config_for(company)
    key = cfg["key"]
    if cfg["adapter"] != "board":
        collected = []
        navigation = SGS_DISCOVERY_URL if key == "sgs" and cfg["start_url"] == SGS_URL else cfg["start_url"]
        replay_site(key, navigation, headless=True, skip_details=True, on_listings=collected.extend)
        rows = [normalize_job(r, company["name"], cfg["start_url"]) for r in collected]
        if key == "bureau_veritas":
            return process(client, company, cfg, rows, None, stats)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, channel=os.getenv("CRAWL_CHANNEL"))
        context = browser.new_context()
        page = context.new_page()
        if key == "sgs":
            def detail(row):
                visit(page, row["job_url"])
                row["description_raw"] = page.locator(
                    '[itemprop="description"],#st-jobDescription,.job-description'
                ).first.inner_text(timeout=10000)
        else:
            if cfg.get("reviewed_route"):
                rows = verified_cards(context.new_page(), key)
            elif not cfg.get("links") or not (cfg.get("terminal") or cfg.get("total")):
                raise RuntimeError("Board requires verified selectors and terminal evidence")
            else:
                rows = cards(context.new_page(), cfg)
            def detail(row):
                enrich(page, row, detail_config(key, cfg))
        process(client, company, cfg, rows, detail, stats)
        browser.close()


def main():
    db._load_dotenv()
    if not (os.getenv("SUPABASE_URL") or os.getenv("TICRIVALMAP_SUPABASE_URL")):
        raise RuntimeError("Explicit Supabase URL required")
    client = db._client()
    run_sources(client, list(active(client)))


def run_sources(client, companies):
    results = {}
    failures = 0
    for company in companies:
        run = str(uuid.uuid4())
        stats = dict(seen=0, skipped=0, written=0, failed=0)
        status = "failed"
        try:
            client.insert_one("crawl_history", dict(run_id=run, competitor_id=company["id"], status="running"))
            crawl(client, company, stats)
            status = "complete"
            results[company["slug"]] = stats
        except Exception as exc:
            stats["error"] = type(exc).__name__
            failures += 1
        try:
            retry(client.patch, "crawl_history?run_id=eq." + run,
                  dict(status=status, stats=stats, finished_at=db._iso()))
        except Exception:
            failures += 1
        print(company["slug"], status, stats, flush=True)
    if failures or not companies:
        raise SystemExit(1)
    return results


if __name__ == "__main__":
    main()
