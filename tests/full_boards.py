"""Read-only collection check for the two dedicated adapters, without Supabase."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from jobs_crawler.registry import SGS_DISCOVERY_URL, BUREAU_VERITAS_URL
from jobs_crawler.replay import replay_site


def check(item):
    key, url = item
    start = time.monotonic()
    rows = []
    try:
        path = replay_site(key, url, headless=True, skip_details=True, on_listings=rows.extend)
        report = json.loads(path.read_text(encoding="utf-8"))
        summary = report.get("bureau_veritas_collection", {})
        expected = (sum(x.get("expected_job_cards") or 0 for x in report["sgs_department_expansions"])
                    if key == "sgs" else summary["total_hits"])
        ids = {r["job_id"] for r in rows if r.get("job_id") and r.get("url") and r.get("title")}
        print("FULL", key, "unique", len(ids), "rows", len(rows), "advertised", expected,
              "embedded descriptions", sum(bool(r.get("description_raw")) for r in rows), flush=True)
        return bool(ids) and len(ids) == len(rows) and (len(ids) == expected if key == "sgs" else summary["complete"])
    except Exception as exc:
        print("FULL FAILED", key, type(exc).__name__, str(exc)[:500], flush=True)
        return False
    finally:
        print("ELAPSED", key, round(time.monotonic() - start, 1), flush=True)


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(check, [("sgs", SGS_DISCOVERY_URL), ("bureau_veritas", BUREAU_VERITAS_URL)]))
    if not all(results):
        raise SystemExit("Incomplete dedicated board coverage")
