"""Exercise the real REST client on disposable local PostgreSQL, never on Supabase."""
import sys
from jobs_crawler import daily
from jobs_crawler.supabase_sync import SupabaseRest


def main(phase):
    db = SupabaseRest("http://127.0.0.1:3838", "sb_secret_local_fixture")
    db.base_url = "http://127.0.0.1:3838/"
    if phase == "initial":
        org = db.get("organizations?select=id&limit=1")[0]["id"]
        db.insert_one("competitors", dict(organization_id=org, slug="fresh-board",
                      name="Local fixture", domain="fresh.invalid", careers_url="https://fresh.invalid/jobs",
                      status="active", is_tracked=True))
    companies = [c for c in daily.active(db) if c["slug"] == "fresh-board"]
    assert len(companies) == 1
    co = companies[0]
    cfg = daily.config_for(co)
    calls = []

    def detail(row):
        calls.append(row["job_url"])
        row["description_raw"] = "Synthetic fixture job. " * 12

    def snapshot():
        result = {}
        for table, owner in [("hiring_jobs","competitor_id"), ("career_jobs","company_id")]:
            result[table] = db.get(f"{table}?{owner}=eq.{co['id']}&order=external_job_id&select=id,first_seen_at,title,external_job_id,last_changed_at")
        return result

    rows = [dict(title="Engineer", job_url=f"https://fresh.invalid/job/{n}?utm_source={phase}") for n in range(45)]
    if phase == "change":
        rows[42]["title"] = "Senior Engineer"
    before = snapshot()
    stats = dict(seen=0, skipped=0, written=0, failed=0)
    daily.process(db, co, cfg, rows + [rows[0]], detail, stats)
    expected = {"initial":45, "repeat":0, "change":1}[phase]
    assert len(calls) == expected and stats == dict(seen=45, skipped=45-expected, written=expected, failed=0), stats
    after = snapshot()
    for table, items in after.items():
        assert len(items) == 45
        if phase != "initial":
            assert len(before[table]) == 45
            for old, new in zip(before[table], items):
                assert old["id"] == new["id"] and old["first_seen_at"] == new["first_seen_at"]
                if phase == "change" and new["external_job_id"].endswith("/42"):
                    assert new["title"] == "Senior Engineer"
                else:
                    assert old == new
    assert len(db.get(f"crawl_versions?competitor_id=eq.{co['id']}")) == 45
    print("PASS: local REST", phase, stats, "detail calls", len(calls))


if __name__ == "__main__":
    main(sys.argv[1])
