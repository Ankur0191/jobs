"""Local storage helpers for playbooks, snapshots, jobs, and reports."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def safe_key(value: str) -> str:
    key = re.sub(r"[^a-zA-Z0-9_-]+", "_", value.strip().lower()).strip("_")
    if not key:
        raise ValueError("A non-empty site key is required.")
    return key


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    temporary.replace(path)


def append_jsonl(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    rows.append(item)
            except json.JSONDecodeError:
                continue
    return rows


def rewrite_jsonl(path: Path, rows: list[dict]) -> None:
    """Atomically rewrite a JSONL file, preserving one current row per key."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    temporary.replace(path)


def job_id_from_url(url: str) -> str | None:
    parsed = urlparse(url or "")
    query = parsed.query
    match = re.search(
        r"(?:job|req|requisition|position)[/_-]?([A-Za-z0-9-]{4,})",
        parsed.path + "?" + query,
        re.IGNORECASE,
    )
    return match.group(1) if match else None


def normalize_job(job: dict, company: str, source_url: str) -> dict:
    title = (job.get("title") or "").strip()
    url = (job.get("url") or "").strip()
    card_text = (job.get("card_text") or "").strip()

    location = (job.get("location") or "").strip() or None
    location_match = re.search(
        r"(?:location|job location)\s*[:|-]\s*([^\n|]{2,100})",
        card_text,
        re.IGNORECASE,
    )
    if location_match and not location:
        location = location_match.group(1).strip()

    employment_type = (job.get("employment_type") or "").strip() or None
    employment_match = re.search(
        r"\b(full[\s-]?time|part[\s-]?time|contract|temporary|intern(?:ship)?|casual|permanent)\b",
        card_text,
        re.IGNORECASE,
    )
    if employment_match and not employment_type:
        employment_type = employment_match.group(1)

    return {
        "company": company,
        "job_id": job.get("job_id") or job_id_from_url(url),
        "title": title or None,
        "category": (job.get("category") or "").strip() or None,
        "department": (job.get("department") or job.get("source_department") or "").strip() or None,
        "business_unit": (job.get("business_unit") or "").strip() or None,
        "location": location,
        "country": (job.get("country") or "").strip() or None,
        "employment_type": employment_type,
        "posted_date": job.get("posted_date") or None,
        "closing_date": job.get("closing_date") or None,
        "job_url": url or None,
        "source_url": source_url,
        "description_raw": job.get("description_raw") or None,
        "attributes": job.get("attributes") or {},
        "raw_card_text": card_text[:3500],
        "first_seen_at": utc_now(),
        "last_seen_at": utc_now(),
    }


class SiteStorage:
    def __init__(self, site: str, root: Path | None = None):
        self.site = safe_key(site)
        self.root = (root or Path.cwd()).resolve()
        self.recording_dir = self.root / "recordings" / self.site
        self.states_dir = self.recording_dir / "states"
        self.output_dir = self.root / "output" / self.site
        self.jobs_path = self.output_dir / "jobs.jsonl"
        self.details_path = self.output_dir / "job_details.jsonl"
        self.snapshots_path = self.output_dir / "snapshots.jsonl"
        self.observations_path = self.output_dir / "job_observations.jsonl"
        self._jobs_by_url = {
            row.get("job_url"): row
            for row in load_jsonl(self.jobs_path)
            if row.get("job_url")
        }
        self._seen_jobs = set(self._jobs_by_url)
        self._details_by_url = {
            row.get("job_url"): row
            for row in load_jsonl(self.details_path)
            if row.get("job_url")
        }
        self._seen_details = set(self._details_by_url)
        self._observed_this_run: set[str] = set()

    @property
    def playbook_path(self) -> Path:
        return self.recording_dir / "playbook.json"

    def save_snapshot(self, snapshot: dict) -> Path:
        self.states_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        state_path = self.states_dir / f"state_{stamp}.json"
        write_json(state_path, snapshot)
        compact = {
            "captured_at": snapshot.get("captured_at") or utc_now(),
            "url": snapshot.get("url"),
            "title": snapshot.get("title"),
            "job_count": len(snapshot.get("jobs") or []),
            "category_count": len(snapshot.get("categories") or []),
            "pagination_count": len(snapshot.get("pagination") or []),
            "state_file": str(state_path.relative_to(self.root)),
        }
        append_jsonl(self.snapshots_path, compact)
        self.save_job_observations(
            snapshot.get("jobs") or [],
            snapshot.get("url") or "",
            snapshot.get("captured_at") or utc_now(),
        )
        self.save_jobs(snapshot.get("jobs") or [], snapshot.get("url") or "")
        return state_path

    def save_jobs(self, jobs: list[dict], source_url: str) -> int:
        """Append new jobs; rewrite the file only when an old row is enriched."""
        added = 0
        new_rows: list[dict] = []
        existing_rows_changed = False
        company = self.company_name()
        enrich_fields = (
            "job_id", "title", "category", "department", "business_unit",
            "location", "country", "employment_type", "posted_date",
            "closing_date", "raw_card_text",
        )
        for job in jobs:
            normalized = normalize_job(job, company, source_url)
            job_url = normalized.get("job_url")
            if not job_url:
                continue

            existing = self._jobs_by_url.get(job_url)
            if existing is None:
                self._jobs_by_url[job_url] = normalized
                self._seen_jobs.add(job_url)
                new_rows.append(normalized)
                added += 1
                continue

            merged = dict(existing)
            row_changed = False
            for field in enrich_fields:
                new_value = normalized.get(field)
                if new_value not in (None, "") and merged.get(field) != new_value:
                    merged[field] = new_value
                    row_changed = True
            if row_changed:
                merged["last_seen_at"] = utc_now()
                self._jobs_by_url[job_url] = merged
                existing_rows_changed = True

        # Append normal new batches rather than rewriting the entire accumulated
        # jobs file after every Show more click.
        if new_rows:
            self.jobs_path.parent.mkdir(parents=True, exist_ok=True)
            with self.jobs_path.open("a", encoding="utf-8") as handle:
                for row in new_rows:
                    handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

        # Rare case: an already-known row gains newly discovered attributes.
        if existing_rows_changed:
            rewrite_jsonl(self.jobs_path, list(self._jobs_by_url.values()))
        return added

    def save_job_observations(self, jobs: list[dict], source_url: str, observed_at: str) -> int:
        """Append a dated sighting so later runs can measure hiring changes."""
        added = 0
        company = self.company_name()
        for job in jobs:
            job_url = (job.get("url") or "").strip()
            if not job_url or job_url in self._observed_this_run:
                continue
            self._observed_this_run.add(job_url)
            append_jsonl(self.observations_path, {
                "company": company,
                "job_id": job.get("job_id"),
                "title": job.get("title"),
                "category": job.get("category"),
                "department": job.get("department") or job.get("source_department"),
                "location": job.get("location"),
                "employment_type": job.get("employment_type"),
                "job_url": job_url,
                "source_url": source_url,
                "observed_at": observed_at,
                "raw_card_text": (job.get("card_text") or "")[:3500],
            })
            added += 1
        return added

    def save_incremental_job_batch(
        self,
        jobs: list[dict],
        source_url: str,
        phase: str,
    ) -> int:
        """Persist only newly revealed cards and one observation per job per run."""
        observed_at = utc_now()
        added = self.save_jobs(jobs, source_url)
        observed = self.save_job_observations(jobs, source_url, observed_at)
        append_jsonl(self.snapshots_path, {
            "captured_at": observed_at,
            "url": source_url,
            "title": f"SGS incremental batch: {phase}",
            "job_count": len(jobs),
            "new_jobs_saved": added,
            "observations_saved": observed,
            "phase": phase,
        })
        return added

    def save_job_detail(self, detail: dict, company: str, listing_job: dict | None = None) -> bool:
        listing_job = listing_job or {}
        job_url = detail.get("url")
        if not job_url:
            return False
        payload = {
            "company": company,
            "job_url": job_url,
            "title": detail.get("title") or detail.get("page_title") or listing_job.get("title"),
            "category": listing_job.get("category") or detail.get("category"),
            "location": listing_job.get("location") or detail.get("location"),
            "employment_type": listing_job.get("employment_type") or detail.get("employment_type"),
            "description_raw": detail.get("description_text") or detail.get("body_text") or "",
            "headings": detail.get("headings") or [],
            "metadata": detail.get("metadata") or {},
            "captured_at": detail.get("captured_at") or utc_now(),
        }

        existing = self._details_by_url.get(job_url)
        if existing is None:
            self._details_by_url[job_url] = payload
            self._seen_details.add(job_url)
            append_jsonl(self.details_path, payload)
            return True

        merged = dict(existing)
        changed = False
        for field, value in payload.items():
            if value not in (None, "", [], {}) and merged.get(field) != value:
                merged[field] = value
                changed = True
        if changed:
            self._details_by_url[job_url] = merged
            rewrite_jsonl(self.details_path, list(self._details_by_url.values()))
        return changed

    def company_name(self) -> str:
        from .registry import get_site

        return get_site(self.site)["company"]

    def save_report(self, report: dict) -> Path:
        path = self.output_dir / "last_run_report.json"
        write_json(path, report)
        return path
