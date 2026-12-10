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
from .adapters.board import cards, canonical, enrich, portal_config
from .adapters.routes import ROUTES, route, verified_cards, detail_config, SCOPES
from .registry import SITES, normalize_site_key
from .adapters.dedicated import dedicated_rows
from .storage import normalize_job
from .structured import structure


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


def board_keys(company):
    key = normalize_site_key(company["slug"])
    opts = company.get("crawl_options") or {}
    if key == "applus" and not opts.get("url"):
        return ("applus", "applus_na", "applus_idiada")
    return (key,)


def config_for(company, board=None):
    key = board or normalize_site_key(company["slug"])
    base = SITES.get(key, {})
    opts = company.get("crawl_options") or {}
    special = key in ("sgs", "bureau_veritas") and not opts.get("url")
    url = opts.get("url") or (base.get("start_url") if special else None)
    if key in ROUTES and not special and not url:
        url, links, more = route(key)
        opts = {"links": links, "next": more, **opts}
    url = url or company.get("careers_url") or base.get("start_url")
    canonical(url or "")
    return {**base, "scope": SCOPES.get(key, "configured_board"),
            "reviewed_route": key in ROUTES and not opts.get("url"),
            "key": key, "company": company["name"], "start_url": url,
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
    # Keep encoded lists of long canonical URLs below proxy request-line limits.
    if len(query) > 5500 and len(candidates) > 1:
        pairs = list(candidates.items())
        mid = len(pairs) // 2
        return {**bootstrap(client, cid, source, dict(pairs[:mid])),
                **bootstrap(client, cid, source, dict(pairs[mid:]))}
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


def process(client, company, cfg, rows, detail, stats, *, checkpoint_batches=False):
    cid = company["id"]
    rows = list(rows)  # finish pagination and verify counts before touching Supabase
    if not rows:
        raise RuntimeError("No verified listings")
    source = db._get_or_create_career_source(client, cfg, company)
    known = {r["external_job_id"]: r["fingerprint"] for r in pages(
        client, f"crawl_versions?competitor_id=eq.{cid}&select=external_job_id,fingerprint&order=external_job_id")}
    seen = set()
    pending = []
    consecutive_failures = 0

    def commit(batch):
        if batch:
            retry(client.request, "POST", "rpc/commit_job_batch", {"batch": batch})
            stats["written"] += len(batch)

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
                structure(row, cfg)
                now = db._iso()
                args = (row, {}, cfg["key"], cfg, company)
                h = db._make_job_payload(*args, now)
                c = db._make_career_job(*args, source, now)
                for payload, scope in ((h, cid), (c, source["id"])):
                    payload["id"] = db._stable_uuid(scope, identity)
                    payload["last_changed_at"] = now
                batch.append({"h": h, "c": c, "fingerprint": fingerprint})
                consecutive_failures = 0
            except Exception as exc:
                stats["failed"] += 1
                consecutive_failures += 1
                print("Rejected listing", type(exc).__name__)
                if checkpoint_batches and consecutive_failures >= 5:
                    commit(batch)
                    raise RuntimeError("Five consecutive invalid details") from exc
        if checkpoint_batches:
            commit(batch)
        else:
            pending.extend(batch)
    if not seen or stats["failed"]:
        raise RuntimeError("Empty or partial crawl")
    for batch in db._chunks(pending, 40):
        commit(batch)


def crawl(client, company, stats, board=None, *, processor=None):
    cfg = config_for(company, board)
    key = cfg["key"]
    if cfg["adapter"] != "board":
        collected = dedicated_rows(key, stats)
        if stats.get("method") == "smartrecruiters":
            cfg["scope"] = "public_smartrecruiters"
            # Preserve the database source identity while recording the actual discovery path.
            cfg["discovery_url"] = route("sgs")[0]
        elif key == "bureau_veritas":
            cfg["discovery_url"] = route(key)[0]
        rows = [normalize_job(r, company["name"], cfg["start_url"]) for r in collected]
        if key == "bureau_veritas":
            # A Phenom teaser is a change signal, never the full job description.
            for row in rows:
                row["revision"] = row.pop("description_raw", None)
                row["attributes"] = {"job_seq_no": row.get("attributes", {}).get("jobSeqNo")}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, channel=os.getenv("CRAWL_CHANNEL"))
        context = browser.new_context()
        page = context.new_page()
        if cfg["adapter"] == "board":
            if cfg.get("reviewed_route"):
                rows = verified_cards(context.new_page(), key, stats)
            elif not cfg.get("links") or not (cfg.get("terminal") or cfg.get("total")):
                raise RuntimeError("Board requires verified selectors and terminal evidence")
            else:
                rows = cards(context.new_page(), cfg)
        def detail(row):
            enrich(page, row, detail_config(key, cfg))
            if len(row.get("description_raw", "").strip()) < 100:
                raise ValueError("Insufficient job description")

        (processor or process)(client, company, cfg, rows, detail, stats, checkpoint_batches=True)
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
    for company, board in ((c, b) for c in companies for b in board_keys(c)):
        run = str(uuid.uuid4())
        stats = dict(board=board, seen=0, skipped=0, written=0, failed=0)
        status = "failed"
        try:
            client.insert_one("crawl_history", dict(run_id=run, competitor_id=company["id"], status="running"))
            started = time.monotonic()
            crawl(client, company, stats, board)
            stats["seconds"] = round(time.monotonic() - started, 2)
            status = "scoped" if stats.get("coverage") == "scoped" else "complete"
            label = company["slug"] if len(board_keys(company)) == 1 else board
            results[label] = stats
        except Exception as exc:
            stats["error"] = type(exc).__name__
            if stats["written"]:
                status = "partial"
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
