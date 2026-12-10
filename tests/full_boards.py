"""Read-only discovery. A scoped result never certifies full corporate coverage."""
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from jobs_crawler.adapters.dedicated import dedicated_rows


def check(key):
    start = monotonic()
    stats = {}
    try:
        rows = dedicated_rows(key, stats)
        ids = {r["job_id"] for r in rows if r.get("job_id") and r.get("url") and r.get("title")}
        if not ids or len(ids) != len(rows):
            raise ValueError("Missing IDs or titles")
        print("DISCOVERY", key, stats, flush=True)
        return stats.get("coverage") == "count_matched"
    except Exception as exc:
        print("FAILED DISCOVERY", key, stats, type(exc).__name__, str(exc)[:400], flush=True)
        return False
    finally:
        print("ELAPSED", key, round(monotonic()-start, 1), flush=True)


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(check, ["sgs", "bureau_veritas"]))
    if not all(results):
        raise SystemExit("Full corporate coverage unverified. See per-board results.")
