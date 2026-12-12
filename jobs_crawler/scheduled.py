"""Insert-only production runner using existing RivalMap projections as checkpoints."""
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from . import daily, supabase_sync as db
from .adapters.board import canonical
from .structured import structure


def tracked(client):
    for company in daily.pages(client, "competitors?select=*&is_tracked=eq.true&order=id"):
        if (company.get("is_tracked") is True
                and company.get("status") in ("tracked", "recently-added", "active")
                and (company.get("crawl_options") or {}).get("enabled", True) is True
                and company.get("active", True) is True and company.get("is_active", True) is True):
            yield company


def keys(row):
    result = set()
    identity = row.get("external_job_id") or row.get("job_id")
    if identity:
        result.add(("id", str(identity)))
    url = row.get("canonical_url") or row.get("job_url")
    if url:
        try:
            result.add(("url", canonical(url).rstrip("/")))
        except ValueError:
            pass
    return result


def index(client, query):
    result = {}
    for record in daily.pages(client, query + "&select=id,external_job_id,canonical_url&order=id"):
        for key in keys(record):
            result[key] = record["id"]
    return result


def insert(client, table, conflict, rows):
    if rows:
        daily.retry(lambda: client.request("POST", table + "?on_conflict=" + conflict, rows,
                    prefer="resolution=ignore-duplicates,return=minimal"))


def missing_description(cfg, row):
    if cfg["key"] != "tuv_rheinland":
        return False
    from .structured import Text
    parser = Text()
    parser.feed(str(row.get("description_raw") or ""))
    parser.close()
    return " ".join(" ".join(parser.parts).split()).upper() in {"NA", "N/A"}


def ingest(client, company, cfg, rows, detail, stats, **kwargs):
    rows = list(rows)
    if not rows:
        raise ValueError("Empty discovery")
    cid = company["id"]
    org = "organization_id=eq." + db._q(company["organization_id"])
    stats["phase"] = "read_checkpoints"
    hiring = "hiring_jobs?" + org + "&competitor_id=eq." + db._q(cid) + "&source_type=eq.career_site"
    career = "career_jobs?" + org + "&company_table=eq.competitors&company_id=eq." + db._q(cid)
    known = set(index(client, hiring))
    previous = index(client, career)
    source = None
    pending = []
    # Extra backfill time only for boards with a large unsaved queue.
    backlog = sum(not known.intersection(keys(row)) for row in rows)
    stats["detail_budget_seconds"] = min(600, max(300, backlog * 3))
    deadline = time.monotonic() + stats["detail_budget_seconds"]
    errors = 0
    stats.update(seen=len(rows), skipped=0, written=0, failed=0, deferred=0)

    def flush():
        # Write career first. If hiring fails, reuse the stored description next pass.
        if not pending:
            return
        stats["phase"] = "career_insert"
        insert(client, "career_jobs", "career_source_id,external_job_id",
               [c for h, c in pending if c])
        stats["phase"] = "hiring_insert"
        insert(client, "hiring_jobs", "competitor_id,source_type,external_job_id",
               [h for h, c in pending])
        stats["written"] += len(pending)
        if source.get("status") == "empty":
            stats["phase"] = "verify_recovery"
            sid = db._q(source["id"])
            if client.get(career + "&career_source_id=eq." + sid + "&select=id&limit=1"):
                client.patch("career_sources?id=eq." + sid + "&" + org +
                             "&company_table=eq.competitors&company_id=eq." + db._q(cid) +
                             "&status=eq.empty", {"status":"active", "last_checked_at":db._iso()})
                source["status"] = "active"
        pending.clear()
        stats["phase"] = "details"

    for raw in rows:
        row, _ = daily.prepare(raw)
        ids = keys(row)
        if known.intersection(ids):
            stats["skipped"] += 1
            continue
        if errors >= 5 or time.monotonic() >= deadline:
            stats["deferred"] += 1
            continue
        existing = {previous[k] for k in ids if k in previous}
        if len(existing) > 1:
            raise ValueError("Ambiguous job identity")
        if source is None:
            stats["phase"] = "source_lookup"
            source = db._get_or_create_career_source(client, cfg, company, recover_empty=True)
            stats["phase"] = "details"
        if existing:
            old, = daily.retry(client.get, career + "&id=eq." + db._q(existing.pop())
                               + "&select=description,first_seen_at,external_job_id")
            row.update(description_raw=old["description"], first_seen_at=old["first_seen_at"],
                       job_id=old["external_job_id"] or row["job_id"])
            if keys(row) & known:
                stats["skipped"] += 1
                continue
            restored = True
        else:
            restored = False
        try:
            if not restored:
                detail(row)
            structure(row, cfg)
            if len(row["description_raw"]) < 100:
                raise ValueError("Short description")
            now = db._iso()
            args = row, {}, cfg["key"], cfg, company
            h = db._make_job_payload(*args, now)
            c = None if restored else db._make_career_job(*args, source, now)
            h["id"] = db._stable_uuid(cid, row["job_id"])
            if c:
                c["id"] = db._stable_uuid(source["id"], row["job_id"])
        except Exception as exc:
            if (isinstance(exc, ValueError) and cfg["key"] == "mistrasgroup"
                    and str(exc) == "Generic employment application"):
                stats["excluded"] = stats.get("excluded", 0) + 1
                continue
            if isinstance(exc, ValueError) and missing_description(cfg, row):
                stats["unavailable"] = stats.get("unavailable", 0) + 1
                continue
            errors += 1
            stats["failed"] += 1
            reasons = stats.setdefault("rejections", {})
            reason = type(exc).__name__
            if isinstance(exc, ValueError) and str(exc) in {
                "Short description", "Insufficient job description", "Ambiguous JobPosting",
                "No substantive UKG description", "Description is missing or too short for ingestion",
                "Missing title or description", "Expected a public HTTPS job URL",
            }:
                reason = str(exc)
            reasons[reason] = reasons.get(reason, 0) + 1
            continue
        errors = 0
        known.update(ids | keys(row))
        pending.append((h, c))
        if len(pending) == 20:
            flush()
    flush()
    stats["phase"] = "finished"


def collect(company):
    client = db._client()
    ok = True
    for board in daily.board_keys(company):
        stats = {"phase":"discovery"}
        try:
            daily.crawl(client, company, stats, board, processor=ingest)
            if stats.get("excluded"):
                print(f"::warning::{board} excluded {stats['excluded']} generic employment applications.")
            if stats.get("unavailable"):
                print(f"::warning::{board} has {stats['unavailable']} explicit NA descriptions. Withheld from storage.")
            if stats["deferred"]:
                print(f"::warning::{board} deferred {stats['deferred']} jobs to next pass")
            if stats["failed"]:
                ok = False
        except Exception as exc:
            stats["error"] = type(exc).__name__
            stats["http"] = getattr(exc.__cause__, "code", None)
            if str(exc).startswith("Board HTTP ") and str(exc).split()[-1].isdigit():
                stats["http"] = int(str(exc).split()[-1])
            if str(exc) == "Career source is not active":
                stats["reason"] = "source_disabled"
            ok = False
        print("RESULT", company["slug"], board, stats, flush=True)
    return ok


def main():
    if not os.getenv("SUPABASE_URL") or not os.getenv("SUPABASE_SERVICE_ROLE_KEY"):
        raise SystemExit("Missing production configuration")
    companies = list(tracked(db._client()))
    print("CONFIG", [c["slug"] for c in companies], flush=True)
    if not companies:
        raise SystemExit("No tracked companies")
    if sys.argv[1:] == ["--check"]:
        client = db._client()
        for co in companies:
            for board in daily.board_keys(co):
                daily.config_for(co, board)
            org = "organization_id=eq." + db._q(co["organization_id"])
            cid = db._q(co["id"])
            for query in ("hiring_jobs?" + org + "&competitor_id=eq." + cid + "&source_type=eq.career_site",
                          "career_jobs?" + org + "&company_table=eq.competitors&company_id=eq." + cid):
                sample = client.get(query + "&select=id,external_job_id,canonical_url&limit=1")
                print("CONFIG", co["slug"], query.split("?")[0], "prior rows", bool(sample))
        return
    if sys.argv[1:]:
        raise SystemExit("Unexpected arguments")
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(collect, companies))
    if not all(results):
        raise SystemExit("Failed discovery, details or persistence. Check RESULT lines.")


if __name__ == "__main__":
    main()
