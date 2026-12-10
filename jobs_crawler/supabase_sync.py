"""Upload a competitor's local career-site crawl into TICRivalmap Supabase.

The module uses only Python's standard library. It writes one current row per
requisition to hiring_jobs, one requisition snapshot per run, and every dated
sighting to hiring_job_observations. Stable IDs make repeat syncs idempotent.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from .registry import get_site, get_site_key
from .storage import load_jsonl


SOURCE_TYPE = "career_site"
DEFAULT_PROJECT_URL = "https://aryztdrywvkbqyjvjqqz.supabase.co"
JOB_BATCH_SIZE = 150
SNAPSHOT_BATCH_SIZE = 150
OBSERVATION_BATCH_SIZE = 150


def _load_dotenv(path: Path | None = None) -> None:
    """Load simple KEY=VALUE entries; never overwrite real environment values."""
    env_path = path or Path.cwd() / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None = None) -> str:
    return (value or _now()).isoformat()


def _parse_time(value: Any, fallback: str | None = None) -> str | None:
    if value in (None, ""):
        return fallback
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError):
        return fallback


def _stable_uuid(namespace: str, key: str) -> str:
    """Match the deterministic md5-to-UUID scheme used for the SGS backfill."""
    digest = hashlib.md5(f"rivalmap-workforce-{namespace}:{key}".encode("utf-8")).hexdigest()
    return str(uuid.UUID(digest))


def _job_id(site_key: str, external_id: str) -> str:
    # Must match the stable ID scheme used by the original SGS backfill.
    digest = hashlib.md5(f"rivalmap-workforce-job:{site_key}:{external_id}".encode("utf-8")).hexdigest()
    return str(uuid.UUID(digest))


def _job_identity(row: dict) -> str:
    value = str(row.get("job_id") or "").strip()
    if value:
        return value
    url = str(row.get("job_url") or row.get("url") or "").strip()
    if url:
        return url.rstrip("/").rsplit("/", 1)[-1]
    raise ValueError("A record has neither job_id nor job_url.")


def _location_parts(location: Any) -> tuple[str | None, str | None]:
    value = " ".join(str(location or "").split()).strip()
    if not value:
        return None, None
    if "," not in value:
        return None, value
    city, country = value.rsplit(",", 1)
    return city.strip() or None, country.strip() or None


def _content_hash(row: dict) -> str:
    # Match the MD5 concat_ws fingerprint used by the initial SGS backfills.
    fields = [
        row.get("title"),
        row.get("category"),
        row.get("department") or row.get("source_department"),
        row.get("location"),
        row.get("employment_type"),
    ]
    description = row.get("description_raw") or row.get("description")
    if description:
        fields.append(description)
    value = "|".join(str(item) for item in fields if item is not None)
    return hashlib.md5(value.encode("utf-8")).hexdigest()


def _chunks(rows: list[dict], size: int) -> Iterable[list[dict]]:
    for start in range(0, len(rows), size):
        yield rows[start:start + size]


def _dedupe_jobs(rows: list[dict]) -> list[dict]:
    by_identity: dict[str, dict] = {}
    for source in rows:
        row = dict(source)
        identity = _job_identity(row)
        if identity not in by_identity:
            by_identity[identity] = row
            continue
        current = by_identity[identity]
        for key, value in row.items():
            if value not in (None, "", [], {}) and current.get(key) in (None, "", [], {}):
                current[key] = value
    return list(by_identity.values())


class SupabaseRest:
    def __init__(self, project_url: str, secret_key: str, timeout: int = 75):
        self.base_url = project_url.rstrip("/") + "/rest/v1/"
        self.secret_key = secret_key
        self.timeout = timeout

    def request(
        self,
        method: str,
        resource: str,
        payload: Any = None,
        prefer: str | None = None,
        range_header: str | None = None,
    ) -> Any:
        url = urllib.parse.urljoin(self.base_url, resource)
        headers = {
            "apikey": self.secret_key,
            "Accept": "application/json",
        }
        # Modern sb_secret keys are opaque API keys, not JWTs. Supabase expects
        # them in apikey only; duplicating one into Authorization is rejected.
        # Legacy service_role keys are JWTs and remain valid in both headers.
        if not self.secret_key.startswith("sb_secret_"):
            headers["Authorization"] = f"Bearer {self.secret_key}"
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if prefer:
            headers["Prefer"] = prefer
        if range_header:
            headers["Range-Unit"] = "items"
            headers["Range"] = range_header

        request = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read()
                if not body:
                    return None
                text = body.decode("utf-8")
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    return text
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"Supabase {method.upper()} {resource} returned HTTP {exc.code}: {detail[:1500]}"
            ) from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Could not connect to Supabase: {exc}") from exc

    def get(self, resource: str) -> list[dict]:
        result = self.request("GET", resource)
        if result is None:
            return []
        if not isinstance(result, list):
            raise RuntimeError(f"Expected a JSON array from Supabase: {resource}")
        return result

    def insert_one(self, table: str, row: dict) -> dict:
        result = self.request("POST", table, row, prefer="return=representation")
        if isinstance(result, list) and result:
            return result[0]
        if isinstance(result, dict):
            return result
        raise RuntimeError(f"Supabase did not return the inserted row for {table}.")

    def upsert_batch(self, table: str, rows: list[dict], conflict: str) -> None:
        if not rows:
            return
        query = urllib.parse.urlencode({"on_conflict": conflict})
        self.request(
            "POST",
            f"{table}?{query}",
            rows,
            prefer="resolution=merge-duplicates,return=minimal",
        )

    def insert_ignore_batch(self, table: str, rows: list[dict]) -> None:
        if not rows:
            return
        self.request(
            "POST",
            table,
            rows,
            prefer="resolution=ignore-duplicates,return=minimal",
        )

    def patch(self, resource: str, row: dict) -> None:
        self.request("PATCH", resource, row, prefer="return=minimal")


def _client() -> SupabaseRest:
    _load_dotenv()
    project_url = (
        os.getenv("TICRIVALMAP_SUPABASE_URL")
        or os.getenv("SUPABASE_URL")
        or DEFAULT_PROJECT_URL
    )
    secret = (
        os.getenv("TICRIVALMAP_SUPABASE_SECRET_KEY")
        or os.getenv("TICRIVALMAP_SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("TICRIVALMAP_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_SECRET_KEY")
        or os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    )
    if not secret:
        raise RuntimeError(
            "Supabase upload is not configured. Add "
            "TICRIVALMAP_SUPABASE_SERVICE_ROLE_KEY to your local .env file using the "
            "TICRivalmap project's server-side service-role/secret key. "
            "Do not paste the key into chat or commit it."
        )
    return SupabaseRest(project_url, secret)


def _q(value: str) -> str:
    return urllib.parse.quote(str(value), safe="")


def _get_competitor(client: SupabaseRest, config: dict) -> dict:
    rows = client.get(
        "competitors?slug=eq." + _q(config["db_slug"])
        + "&select=id,name,slug,organization_id,domain,website,careers_url&limit=1"
    )
    if not rows:
        raise RuntimeError(
            f"Competitor '{config['company']}' (slug '{config['db_slug']}') "
            "does not exist in TICRivalmap public.competitors."
        )
    return rows[0]


def _get_or_create_target(
    client: SupabaseRest,
    config: dict,
    competitor: dict,
    job_count: int,
) -> dict:
    rows = client.get(
        "hiring_targets?competitor_id=eq." + _q(competitor["id"])
        + "&source_type=eq.career_site&select=id&limit=1"
    )
    if rows:
        target = rows[0]
        client.patch(
            "hiring_targets?id=eq." + _q(target["id"]),
            {
                "source_url": config["start_url"],
                "requested_quantity": max(1, job_count),
                "metadata": {
                    "site_key": config["key"],
                    "adapter": config.get("adapter"),
                    "source_portal": config.get("portal"),
                    "scope": "global_official_career_site",
                },
                "updated_at": _iso(),
            },
        )
        return target

    return client.insert_one("hiring_targets", {
        "organization_id": competitor["organization_id"],
        "competitor_id": competitor["id"],
        "source_type": SOURCE_TYPE,
        "location": "Global",
        "source_url": config["start_url"],
        "requested_quantity": max(1, job_count),
        "refresh_interval_hours": 24,
        "last_status": "never",
        "last_job_count": 0,
        "metadata": {
            "site_key": config["key"],
            "adapter": config.get("adapter"),
            "source_portal": config.get("portal"),
            "scope": "global_official_career_site",
        },
    })


def _career_source_type(config: dict) -> str:
    source_portal = str(config.get("portal") or "").lower()
    allowed = {"homepage", "website", "greenhouse", "lever", "ashby", "smartrecruiters"}
    return source_portal if source_portal in allowed else "website"


def _get_or_create_career_source(
    client: SupabaseRest,
    config: dict,
    competitor: dict,
    *, recover_empty=False,
) -> dict:
    source_type = _career_source_type(config)
    source_url = config["start_url"]
    rows = client.get(
        "career_sources?organization_id=eq." + _q(competitor["organization_id"])
        + "&company_table=eq.competitors&company_id=eq." + _q(competitor["id"])
        + "&company_domain=eq." + _q(competitor["domain"])
        + "&source_type=eq." + _q(source_type)
        + "&source_url=eq." + _q(source_url)
        + "&select=id,status,metadata&limit=1"
    )
    metadata = {
        "site_key": config["key"],
        "adapter": config.get("adapter"),
        "source_portal": config.get("portal"),
        "scope": config.get("scope", "global_official_career_site"),
    }
    if rows:
        source = rows[0]
        if recover_empty and source.get("status") == "empty":
            return source
        if source.get("status", "active") != "active":
            raise RuntimeError("Career source is not active")
        metadata = {**(source.get("metadata") or {}), **metadata}
        client.patch(
            "career_sources?id=eq." + _q(source["id"]),
            {
                "last_checked_at": _iso(),
                "next_refresh_at": _iso(_now() + timedelta(hours=24)),
                "metadata": metadata,
                "updated_at": _iso(),
            },
        )
        return source

    company_refs = [{"table": "competitors", "id": competitor["id"]}]
    return client.insert_one("career_sources", {
        "organization_id": competitor["organization_id"],
        "company_table": "competitors",
        "company_id": competitor["id"],
        "company_refs": company_refs,
        "company_name": competitor["name"],
        "company_domain": competitor["domain"],
        "homepage_url": competitor.get("website") or ("https://" + competitor["domain"]),
        "source_type": source_type,
        "source_url": source_url,
        "discovery_url": config.get("discovery_url", source_url),
        "status": "active",
        "next_refresh_at": _iso(_now() + timedelta(hours=24)),
        "metadata": metadata,
    })


def _career_content_hash(row: dict, description: str | None = None) -> str:
    fields = [
        row.get("title"),
        row.get("category"),
        row.get("department") or row.get("source_department"),
        row.get("location"),
        row.get("employment_type"),
    ]
    if description:
        fields.append(description)
    value = "|".join(str(item) for item in fields if item is not None)
    return hashlib.md5(value.encode("utf-8")).hexdigest()


def _make_career_job(
    row: dict,
    detail: dict,
    site_key: str,
    config: dict,
    competitor: dict,
    career_source: dict,
    now: str,
) -> dict:
    external_id = _job_identity(row)
    url = str(row.get("job_url") or row.get("url") or "").strip()
    if not url:
        raise ValueError(f"Job {external_id} has no URL.")
    department = row.get("department") or row.get("source_department")
    category = row.get("category")
    location = row.get("location")
    city, country = _location_parts(location)
    description = (
        detail.get("description_raw")
        or detail.get("description_text")
        or detail.get("body_text")
        or row.get("description_raw")
        or row.get("description")
    )
    raw_data = {
        "source_portal": config.get("portal"),
        "source_url": row.get("source_url") or config["start_url"],
        "category": category,
        "department": department,
        "business_unit": row.get("business_unit"),
        "city": city,
        "country": country,
        "attributes": row.get("attributes") or {},
        "raw_card_text": row.get("raw_card_text") or row.get("card_text"),
        "detail_headings": detail.get("headings") or [],
        "detail_metadata": detail.get("metadata") or {},
        "posted_date": row.get("posted_date"),
        "closing_date": row.get("closing_date"),
        "crawl_site_key": site_key,
    }
    return {
        "id": str(uuid.UUID(hashlib.md5(f"rivalmap-career-job:{site_key}:{external_id}".encode("utf-8")).hexdigest())),
        "career_source_id": career_source["id"],
        "organization_id": competitor["organization_id"],
        "company_table": "competitors",
        "company_id": competitor["id"],
        "company_refs": [{"table": "competitors", "id": competitor["id"]}],
        "company_name": competitor["name"],
        "company_domain": competitor["domain"],
        "source_type": _career_source_type(config),
        "external_job_id": external_id,
        "title": str(row.get("title") or "").strip(),
        "canonical_url": url,
        "description": description,
        "location": location,
        "posted_at": _parse_time(row.get("posted_date")),
        "employment_type": row.get("employment_type"),
        "work_arrangement": row.get("work_arrangement"),
        "department": department,
        "seniority": row.get("seniority"),
        "first_seen_at": _parse_time(row.get("first_seen_at"), now),
        "last_seen_at": _parse_time(row.get("last_seen_at"), now),
        "last_changed_at": None,
        "is_active": True,
        "content_hash": _career_content_hash(row, description),
        "raw_data": raw_data,
    }


def _make_career_snapshot(job: dict, run_id: str, change_type: str, now: str) -> dict:
    snapshot = {
        key: job.get(key)
        for key in (
            "title", "canonical_url", "description", "location", "posted_at",
            "employment_type", "work_arrangement", "department", "seniority",
            "content_hash", "raw_data",
        )
    }
    return {
        "id": _stable_uuid("career-snapshot", f"{run_id}:{job['external_job_id']}"),
        "career_source_id": job["career_source_id"],
        "organization_id": job["organization_id"],
        "company_table": "competitors",
        "company_id": job["company_id"],
        "external_job_id": job["external_job_id"],
        "observed_at": now,
        "change_type": change_type,
        "snapshot": snapshot,
    }


def _make_job_payload(
    row: dict,
    detail: dict,
    site_key: str,
    config: dict,
    competitor: dict,
    now: str,
) -> dict:
    external_id = _job_identity(row)
    url = str(row.get("job_url") or row.get("url") or "").strip()
    title = str(row.get("title") or "").strip()
    if not url or not title:
        raise ValueError(f"Job {external_id} is missing a URL or title.")

    location = row.get("location")
    city, country = _location_parts(location)
    first_seen = _parse_time(row.get("first_seen_at"), now)
    last_seen = _parse_time(row.get("last_seen_at"), first_seen or now)
    description = (
        detail.get("description_raw")
        or detail.get("description_text")
        or detail.get("body_text")
        or row.get("description_raw")
        or row.get("description")
    )
    department = row.get("department") or row.get("source_department")
    category = row.get("category")
    raw_data = {
        "source_portal": config.get("portal"),
        "source_url": row.get("source_url") or config["start_url"],
        "department": department,
        "category": category,
        "business_unit": row.get("business_unit"),
        "attributes": row.get("attributes") or {},
        "raw_card_text": row.get("raw_card_text") or row.get("card_text"),
        "detail_headings": detail.get("headings") or [],
        "detail_metadata": detail.get("metadata") or {},
        "crawl_site_key": site_key,
    }
    return {
        "id": _job_id(site_key, external_id),
        "organization_id": competitor["organization_id"],
        "competitor_id": competitor["id"],
        "source_type": SOURCE_TYPE,
        "external_job_id": external_id,
        "title": title,
        "canonical_url": url,
        "company_name": competitor["name"],
        "company_verified": True,
        "description": description,
        "location": location,
        "posted_text": str(row.get("posted_date")) if row.get("posted_date") else None,
        "posted_at": _parse_time(row.get("posted_date")),
        "employment_type": row.get("employment_type"),
        "first_seen_at": first_seen,
        "last_seen_at": last_seen,
        "last_changed_at": None,
        "is_active": True,
        "content_hash": _content_hash({**row, "description_raw": description}),
        "raw_data": raw_data,
        "department": department,
        "job_category": category,
        "city": city,
        "country": country,
        "source_url": row.get("source_url") or config["start_url"],
        "source_portal": config.get("portal"),
    }


def _make_snapshot(
    job: dict,
    run_id: str,
    run_target_id: str,
    target_id: str,
    change_type: str,
    now: str,
) -> dict:
    return {
        "id": _stable_uuid("snapshot", f"{run_id}:{job['external_job_id']}"),
        "organization_id": job["organization_id"],
        "competitor_id": job["competitor_id"],
        "target_id": target_id,
        "run_id": run_id,
        "run_target_id": run_target_id,
        "job_id": job["id"],
        "observed_at": now,
        "title": job["title"],
        "canonical_url": job["canonical_url"],
        "company_name": job["company_name"],
        "company_verified": True,
        "description": job.get("description"),
        "location": job.get("location"),
        "posted_text": job.get("posted_text"),
        "posted_at": job.get("posted_at"),
        "employment_type": job.get("employment_type"),
        "content_hash": job.get("content_hash"),
        "change_type": change_type,
        "raw_data": job.get("raw_data") or {},
        "department": job.get("department"),
        "job_category": job.get("job_category"),
        "city": job.get("city"),
        "country": job.get("country"),
        "source_url": job.get("source_url"),
        "source_portal": job.get("source_portal"),
    }


def _observation_key(line_number: int, external_id: str, observed_at: Any) -> tuple[int, str, str]:
    return (line_number, external_id, _parse_time(observed_at) or "")


def _existing_observation_keys(client: SupabaseRest, competitor_id: str) -> set[tuple[int, str, str]]:
    """Read previously uploaded sightings so syncing the same JSONL is idempotent."""
    keys: set[tuple[int, str, str]] = set()
    resource = (
        "hiring_job_observations?competitor_id=eq." + _q(competitor_id)
        + "&source_type=eq." + SOURCE_TYPE
        + "&select=external_job_id,observed_at,raw_data"
        + "&order=id.asc"
    )
    offset = 0
    while True:
        page = client.request("GET", resource, range_header=f"{offset}-{offset + 999}") or []
        for row in page:
            raw = row.get("raw_data") or {}
            try:
                line_number = int(raw.get("source_line"))
            except (TypeError, ValueError):
                continue
            external_id = str(row.get("external_job_id") or "")
            if external_id:
                keys.add(_observation_key(line_number, external_id, row.get("observed_at")))
        if len(page) < 1000:
            break
        offset += 1000
    return keys


def _make_observation(
    row: dict,
    line_number: int,
    site_key: str,
    run_id: str,
    run_target_id: str,
    target_id: str,
    competitor: dict,
    config: dict,
    now: str,
) -> dict:
    external_id = _job_identity(row)
    url = str(row.get("job_url") or row.get("url") or "").strip() or None
    location = row.get("location")
    city, country = _location_parts(location)
    observed_at = _parse_time(row.get("observed_at"), now) or now
    raw_source = f"{line_number}:{external_id}:{observed_at}"
    return {
        "id": _stable_uuid("observation", f"{site_key}:{raw_source}"),
        "organization_id": competitor["organization_id"],
        "competitor_id": competitor["id"],
        "target_id": target_id,
        "run_id": run_id,
        "run_target_id": run_target_id,
        "job_id": _job_id(site_key, external_id),
        "source_type": SOURCE_TYPE,
        "source_portal": config.get("portal") or "unknown",
        "external_job_id": external_id,
        "observed_at": observed_at,
        "title": row.get("title") or "Unknown title",
        "canonical_url": url,
        "location": location,
        "city": city,
        "country": country,
        "department": row.get("department") or row.get("source_department"),
        "job_category": row.get("category"),
        "employment_type": row.get("employment_type"),
        "source_url": row.get("source_url") or config["start_url"],
        "raw_data": {
            "raw_card_text": row.get("raw_card_text") or row.get("card_text"),
            "source_line": line_number,
            "crawl_site_key": site_key,
        },
    }


def sync_site(site: str, root: Path | None = None) -> dict:
    """Idempotently sync one competitor's current jobs and observation history."""
    site_key = get_site_key(site)
    config = dict(get_site(site_key))
    config["key"] = site_key
    project_root = (root or Path.cwd()).resolve()
    output_dir = project_root / "output" / site_key
    jobs_path = output_dir / "jobs.jsonl"
    observations_path = output_dir / "job_observations.jsonl"
    details_path = output_dir / "job_details.jsonl"

    if not jobs_path.exists():
        raise FileNotFoundError(f"Missing crawl output: {jobs_path}. Run the crawler first.")
    raw_jobs = load_jsonl(jobs_path)
    if not raw_jobs:
        raise RuntimeError(f"No jobs found in {jobs_path}. Nothing was uploaded.")

    jobs = _dedupe_jobs(raw_jobs)
    observations = load_jsonl(observations_path) if observations_path.exists() else []
    details_by_url = {
        str(row.get("job_url")): row
        for row in load_jsonl(details_path)
        if row.get("job_url")
    }

    client = _client()
    competitor = _get_competitor(client, config)
    target = _get_or_create_target(client, config, competitor, len(jobs))
    target_id = target["id"]
    career_source = _get_or_create_career_source(client, config, competitor)

    now = _iso()
    run_id = f"hir_career_{site_key}_{_now().strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:8]}"
    run_target_id = str(uuid.uuid4())
    client.insert_one("hiring_runs", {
        "run_id": run_id,
        "organization_id": competitor["organization_id"],
        "status": "running",
        "total_targets": 1,
        "completed_targets": 0,
        "successful_targets": 0,
        "empty_targets": 0,
        "failed_targets": 0,
        "started_at": now,
        "metadata": {
            "source_type": SOURCE_TYPE,
            "competitor_slug": config["db_slug"],
            "source_portal": config.get("portal"),
            "site_key": site_key,
            "local_jobs_file": str(jobs_path),
            "local_observations_file": str(observations_path),
        },
    })
    client.insert_one("hiring_run_targets", {
        "id": run_target_id,
        "run_id": run_id,
        "target_id": target_id,
        "sequence_no": 1,
        "requested_quantity": max(1, len(jobs)),
        "status": "running",
        "started_at": now,
        "found_count": 0,
        "new_jobs_count": 0,
        "updated_jobs_count": 0,
        "unchanged_jobs_count": 0,
        "scrape_attempted": True,
        "metadata": {"sync_mode": "local_jsonl", "source_type": SOURCE_TYPE},
    })

    career_run_id = f"career_{site_key}_{_now().strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:8]}"
    client.insert_one("career_runs", {
        "run_id": career_run_id,
        "database_key": "tic",
        "status": "running",
        "started_at": now,
        "total_companies": 1,
        "completed_companies": 0,
        "successful_companies": 0,
        "failed_companies": 0,
        "sources_discovered": 1,
        "jobs_found": 0,
        "new_jobs": 0,
        "changed_jobs": 0,
        "closed_jobs": 0,
        "metadata": {
            "site_key": site_key,
            "company_name": competitor["name"],
            "career_source_id": career_source["id"],
            "source_type": _career_source_type(config),
            "source_portal": config.get("portal"),
            "sync_mode": "local_jsonl",
        },
    })

    try:
        existing_by_id: dict[str, dict] = {}
        offset = 0
        base_resource = (
            "hiring_jobs?competitor_id=eq." + _q(competitor["id"])
            + "&source_type=eq." + SOURCE_TYPE
            + "&select=external_job_id,content_hash"
            + "&order=external_job_id.asc"
        )
        while True:
            page = client.request(
                "GET",
                base_resource,
                range_header=f"{offset}-{offset + 999}",
            ) or []
            for row in page:
                if row.get("external_job_id"):
                    existing_by_id[str(row["external_job_id"])] = row
            if len(page) < 1000:
                break
            offset += 1000

        job_payloads = []
        changes: dict[str, str] = {}
        for row in jobs:
            external_id = _job_identity(row)
            url = str(row.get("job_url") or row.get("url") or "").strip()
            detail = details_by_url.get(url, {})
            payload = _make_job_payload(row, detail, site_key, config, competitor, now)
            previous = existing_by_id.get(external_id)
            if previous is None:
                change = "new"
            elif previous.get("content_hash") != payload.get("content_hash"):
                change = "changed"
            else:
                change = "unchanged"
            changes[external_id] = change
            job_payloads.append(payload)

        for batch in _chunks(job_payloads, JOB_BATCH_SIZE):
            client.upsert_batch(
                "hiring_jobs",
                batch,
                "competitor_id,source_type,external_job_id",
            )

        # UI-facing Hiring dashboard: career_sources + career_jobs.
        career_existing: dict[str, dict] = {}
        career_offset = 0
        career_resource = (
            "career_jobs?career_source_id=eq." + _q(career_source["id"])
            + "&select=external_job_id,content_hash,last_changed_at"
            + "&order=external_job_id.asc"
        )
        while True:
            page = client.request(
                "GET", career_resource,
                range_header=f"{career_offset}-{career_offset + 999}",
            ) or []
            for row in page:
                if row.get("external_job_id"):
                    career_existing[str(row["external_job_id"])] = row
            if len(page) < 1000:
                break
            career_offset += 1000

        career_payloads = []
        career_changes: dict[str, str] = {}
        for row in jobs:
            external_id = _job_identity(row)
            url = str(row.get("job_url") or row.get("url") or "").strip()
            detail = details_by_url.get(url, {})
            payload = _make_career_job(
                row, detail, site_key, config, competitor, career_source, now
            )
            previous = career_existing.get(external_id)
            if previous is None:
                change = "new"
            elif previous.get("content_hash") != payload.get("content_hash"):
                change = "changed"
                payload["last_changed_at"] = now
            else:
                change = "unchanged"
                payload["last_changed_at"] = previous.get("last_changed_at")
            career_changes[external_id] = change
            career_payloads.append(payload)

        for batch in _chunks(career_payloads, JOB_BATCH_SIZE):
            client.upsert_batch(
                "career_jobs",
                batch,
                "career_source_id,external_job_id",
            )

        career_snapshot_payloads = [
            _make_career_snapshot(
                payload, career_run_id, career_changes[payload["external_job_id"]], now
            )
            for payload in career_payloads
            if career_changes[payload["external_job_id"]] in ("new", "changed")
        ]
        for batch in _chunks(career_snapshot_payloads, SNAPSHOT_BATCH_SIZE):
            client.insert_ignore_batch("career_job_snapshots", batch)

        snapshot_payloads = [
            _make_snapshot(
                payload,
                run_id,
                run_target_id,
                target_id,
                changes[payload["external_job_id"]],
                now,
            )
            for payload in job_payloads
        ]
        for batch in _chunks(snapshot_payloads, SNAPSHOT_BATCH_SIZE):
            client.upsert_batch(
                "hiring_job_snapshots",
                batch,
                "run_target_id,job_id",
            )

        existing_observations = _existing_observation_keys(client, competitor["id"])
        observation_payloads = []
        for index, row in enumerate(observations, start=1):
            external_id = _job_identity(row)
            observed_at = _parse_time(row.get("observed_at"), now) or now
            if _observation_key(index, external_id, observed_at) in existing_observations:
                continue
            observation_payloads.append(
                _make_observation(
                    row, index, site_key, run_id, run_target_id,
                    target_id, competitor, config, now,
                )
            )
        for batch in _chunks(observation_payloads, OBSERVATION_BATCH_SIZE):
            client.upsert_batch(
                "hiring_job_observations",
                batch,
                "id",
            )

        new_count = sum(1 for value in changes.values() if value == "new")
        changed_count = sum(1 for value in changes.values() if value == "changed")
        unchanged_count = sum(1 for value in changes.values() if value == "unchanged")
        finished = _iso()

        client.patch(
            "hiring_run_targets?id=eq." + _q(run_target_id),
            {
                "status": "completed",
                "finished_at": finished,
                "found_count": len(job_payloads),
                "new_jobs_count": new_count,
                "updated_jobs_count": changed_count,
                "unchanged_jobs_count": unchanged_count,
                "error_message": None,
                "metadata": {
                    "observations_in_local_file": len(observation_payloads),
                    "change_counts": {
                        "new": new_count,
                        "changed": changed_count,
                        "unchanged": unchanged_count,
                    },
                },
            },
        )
        client.patch(
            "hiring_runs?run_id=eq." + _q(run_id),
            {
                "status": "completed",
                "completed_targets": 1,
                "successful_targets": 1,
                "empty_targets": 0 if job_payloads else 1,
                "failed_targets": 0,
                "finished_at": finished,
            },
        )
        client.patch(
            "hiring_targets?id=eq." + _q(target_id),
            {
                "last_attempt_at": now,
                "last_successful_crawl_at": finished,
                "next_refresh_at": _iso(_now() + timedelta(hours=24)),
                "last_status": "completed" if job_payloads else "empty",
                "last_job_count": len(job_payloads),
                "last_error_message": None,
                "updated_at": finished,
            },
        )

        career_new = sum(1 for value in career_changes.values() if value == "new")
        career_changed = sum(1 for value in career_changes.values() if value == "changed")
        career_unchanged = sum(1 for value in career_changes.values() if value == "unchanged")
        client.patch(
            "career_runs?run_id=eq." + _q(career_run_id),
            {
                "status": "completed",
                "finished_at": finished,
                "completed_companies": 1,
                "successful_companies": 1,
                "failed_companies": 0,
                "sources_discovered": 1,
                "jobs_found": len(career_payloads),
                "new_jobs": career_new,
                "changed_jobs": career_changed,
                "closed_jobs": 0,
            },
        )
        client.patch(
            "career_sources?id=eq." + _q(career_source["id"]),
            {
                "status": "active",
                "last_checked_at": finished,
                "last_successful_crawl_at": finished,
                "next_refresh_at": _iso(_now() + timedelta(hours=24)),
                "last_job_count": len(career_payloads),
                "last_error_message": None,
                "updated_at": finished,
            },
        )
    except Exception as exc:
        finished = _iso()
        message = str(exc)[:1500]
        try:
            client.patch(
                "hiring_run_targets?id=eq." + _q(run_target_id),
                {"status": "partial", "finished_at": finished, "error_message": message},
            )
            client.patch(
                "hiring_runs?run_id=eq." + _q(run_id),
                {"status": "partial", "finished_at": finished, "error_message": message},
            )
            client.patch(
                "hiring_targets?id=eq." + _q(target_id),
                {"last_attempt_at": now, "last_status": "partial", "last_error_message": message},
            )
            client.patch(
                "career_runs?run_id=eq." + _q(career_run_id),
                {"status": "partial", "finished_at": finished, "error_message": message},
            )
            client.patch(
                "career_sources?id=eq." + _q(career_source["id"]),
                {"status": "failed", "last_error_message": message, "last_checked_at": finished},
            )
        except Exception:
            pass
        raise

    result = {
        "site": site_key,
        "company": competitor["name"],
        "run_id": run_id,
        "target_id": target_id,
        "unique_jobs_uploaded": len(job_payloads),
        "new_jobs": new_count,
        "changed_jobs": changed_count,
        "unchanged_jobs": unchanged_count,
        "observation_rows_synced": len(observation_payloads),
        "ui_career_jobs_upserted": len(career_payloads),
        "ui_career_snapshots_written": len(career_snapshot_payloads),
        "ui_career_new": career_new,
        "ui_career_changed": career_changed,
        "ui_career_unchanged": career_unchanged,
        "career_source_id": career_source["id"],
        "career_run_id": career_run_id,
        "supabase_project": client.base_url.rsplit("/rest/v1/", 1)[0],
    }
    print("Workforce data synced successfully.")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result
