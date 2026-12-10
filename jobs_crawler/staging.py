"""Explicit two-pass verification. No implicit project or credential fallback."""
import os
import re
from .daily import active, run_sources, pages
from .supabase_sync import SupabaseRest, DEFAULT_PROJECT_URL

TARGETS = {"sgs", "bureau-veritas"}


def staging_client():
    ref = os.environ["STAGING_PROJECT_REF"]
    url = os.environ["SUPABASE_URL"].rstrip("/")
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    if (not re.fullmatch("[a-z]{20}", ref) or url != f"https://{ref}.supabase.co"
            or url == DEFAULT_PROJECT_URL or not key):
        raise RuntimeError("Staging project mismatch")
    return SupabaseRest(url, key)


def snapshot(client, companies):
    result = {}
    for co in companies:
        cid = co["id"]
        for table, owner in (("hiring_jobs", "competitor_id"), ("career_jobs", "company_id")):
            filters = "source_type=eq.career_site" if table == "hiring_jobs" else "company_table=eq.competitors"
            query = (f"{table}?{owner}=eq.{cid}&{filters}&order=id"
                     "&select=id,external_job_id,organization_id,first_seen_at,content_hash")
            for row in pages(client, query):
                key = (cid, table, row["external_job_id"])
                if key in result or row["organization_id"] != co["organization_id"] or not row["first_seen_at"]:
                    raise RuntimeError("Duplicate identity or invalid ownership/timestamp")
                result[key] = (row["id"], row["first_seen_at"], row["content_hash"])
    return result


def verify(client):
    companies = [co for co in active(client) if co["slug"] in TARGETS]
    if len(companies) != 2 or {co["slug"] for co in companies} != TARGETS or len(
            {co["organization_id"] for co in companies}) != 1:
        raise RuntimeError("Expected exactly one staging pair in the same organization")
    if any((co.get("crawl_options") or {}).get("url") for co in companies):
        raise RuntimeError("Staging requires reviewed registry URLs")
    before = snapshot(client, companies)
    first = run_sources(client, companies)
    after = snapshot(client, companies)
    if any(after.get(k, ())[:2] != v[:2] for k, v in before.items()):
        raise RuntimeError("Existing identity or first_seen_at changed")
    for co in companies:
        for table in ("hiring_jobs", "career_jobs"):
            if sum(k[:2] == (co["id"], table) for k in after) < first[co["slug"]]["seen"]:
                raise RuntimeError("Projection count below discovery count")
    second = run_sources(client, companies)
    for slug in TARGETS:
        s = second[slug]
        if s["written"] or s["failed"] or not s["seen"] or s["skipped"] != s["seen"] or s["seen"] != first[slug]["seen"]:
            raise RuntimeError("Second pass differs. Review listing changes and fingerprints")
    if snapshot(client, companies) != after:
        raise RuntimeError("Stored jobs changed on second pass")
    print("PASS: both sources stable across two staging runs")


if __name__ == "__main__":
    verify(staging_client())
