"""Build title-frequency and geography summaries from workforce JSONL data."""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


def _text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _title_key(value: Any) -> str:
    # Case/whitespace/Unicode normalization only; no fuzzy role merging.
    return unicodedata.normalize("NFKC", _text(value)).casefold()


def _country(location: Any) -> str:
    value = _text(location)
    country = _text(value.rsplit(",", 1)[-1]) if "," in value else ""
    return country or "Unknown"


def _job_key(row: dict, index: int = 0) -> str:
    return _text(row.get("job_url")) or _text(row.get("job_id")) or f"row:{index}"


def _read_jsonl(path: Path) -> tuple[list[dict], int]:
    rows: list[dict] = []
    malformed = 0
    if not path.exists():
        return rows, malformed
    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
                if isinstance(value, dict):
                    rows.append(value)
                else:
                    malformed += 1
            except json.JSONDecodeError:
                malformed += 1
    return rows, malformed


def _dedupe_jobs(rows: list[dict]) -> tuple[list[dict], int]:
    by_key: dict[str, dict] = {}
    duplicates = 0
    for index, row in enumerate(rows):
        key = _job_key(row, index)
        if key not in by_key:
            by_key[key] = dict(row)
            continue
        duplicates += 1
        # Keep the first populated value, but fill gaps from later snapshots.
        for field, value in row.items():
            if value not in (None, "", [], {}) and by_key[key].get(field) in (None, "", [], {}):
                by_key[key][field] = value
    return list(by_key.values()), duplicates


def _unique_count(rows: list[dict]) -> int:
    return len({_job_key(row, index) for index, row in enumerate(rows)})


def _list_values(rows: list[dict], field: str) -> list[str]:
    return sorted({_text(row.get(field)) for row in rows if _text(row.get(field))})


def _country_values(rows: list[dict]) -> list[str]:
    return sorted({_country(row.get("location")) for row in rows})


def _display_title(rows: list[dict]) -> str:
    titles = [_text(row.get("title")) for row in rows if _text(row.get("title"))]
    return Counter(titles).most_common(1)[0][0] if titles else "Unknown title"


def _top_titles(rows: list[dict], limit: int = 8) -> str:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if _text(row.get("title")):
            grouped[_title_key(row["title"])].append(row)
    ranked = sorted(
        grouped.values(),
        key=lambda group: (-_unique_count(group), _display_title(group).casefold()),
    )
    return "; ".join(
        f"{_display_title(group)} ({_unique_count(group)})"
        for group in ranked[:limit]
    )


def _csv_write(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            cooked = {}
            for key, value in row.items():
                cooked[key] = "; ".join(str(item) for item in value) if isinstance(value, (list, tuple, set)) else value
            writer.writerow(cooked)


def _md_cell(value: Any) -> str:
    return _text(value).replace("|", "¦")


def build_workforce_report(
    site: str,
    root: Path | None = None,
    out_dir: Path | None = None,
) -> Path:
    """Create CSV/JSON/Markdown views of unique jobs by title, region and location."""
    project_root = (root or Path.cwd()).resolve()
    source_dir = project_root / "output" / site
    jobs_path = source_dir / "jobs.jsonl"
    observations_path = source_dir / "job_observations.jsonl"

    raw_jobs, malformed_jobs = _read_jsonl(jobs_path)
    if not raw_jobs:
        raise FileNotFoundError(f"No job records found at {jobs_path}. Run the scraper first.")
    jobs, duplicate_master_rows = _dedupe_jobs(raw_jobs)
    observation_rows, malformed_observations = _read_jsonl(observations_path)

    by_title: dict[str, list[dict]] = defaultdict(list)
    by_title_country: dict[tuple[str, str], list[dict]] = defaultdict(list)
    by_country: dict[str, list[dict]] = defaultdict(list)
    by_location: dict[tuple[str, str], list[dict]] = defaultdict(list)
    by_department: dict[str, list[dict]] = defaultdict(list)
    by_category: dict[str, list[dict]] = defaultdict(list)

    for row in jobs:
        title_key = _title_key(row.get("title")) or "unknown title"
        country = _country(row.get("location"))
        location = _text(row.get("location")) or "Unknown"
        by_title[title_key].append(row)
        by_title_country[(title_key, country)].append(row)
        by_country[country].append(row)
        by_location[(country, location)].append(row)
        by_department[_text(row.get("department")) or "Unclassified"].append(row)
        by_category[_text(row.get("category")) or "Unclassified"].append(row)

    title_summary = []
    for group in by_title.values():
        title_summary.append({
            "job_title": _display_title(group),
            "unique_requisitions": _unique_count(group),
            "country_count": len({_country(row.get("location")) for row in group}),
            "countries": _country_values(group),
            "location_count": len({_text(row.get("location")) or "Unknown" for row in group}),
            "locations": _list_values(group, "location"),
            "departments": _list_values(group, "department"),
            "categories": _list_values(group, "category"),
            "employment_types": _list_values(group, "employment_type"),
        })
    title_summary.sort(key=lambda row: (-row["unique_requisitions"], row["job_title"].casefold()))

    title_region_summary = []
    for (title_key, country), group in by_title_country.items():
        # Use the global title group's canonical display spelling so case-only
        # variants do not look like different jobs in different countries.
        canonical_title = _display_title(by_title[title_key])
        title_region_summary.append({
            "job_title": canonical_title,
            "country": country,
            "unique_requisitions": _unique_count(group),
            "location_count": len({_text(row.get("location")) or "Unknown" for row in group}),
            "locations": _list_values(group, "location"),
            "departments": _list_values(group, "department"),
            "categories": _list_values(group, "category"),
        })
    title_region_summary.sort(
        key=lambda row: (-row["unique_requisitions"], row["country"].casefold(), row["job_title"].casefold())
    )

    country_summary = []
    for country, group in by_country.items():
        country_summary.append({
            "country": country,
            "unique_requisitions": _unique_count(group),
            "distinct_job_titles": len({_title_key(row.get("title")) for row in group if _text(row.get("title"))}),
            "distinct_locations": len({_text(row.get("location")) for row in group if _text(row.get("location"))}),
            "departments": _list_values(group, "department"),
            "categories": _list_values(group, "category"),
            "top_job_titles": _top_titles(group),
        })
    country_summary.sort(key=lambda row: (-row["unique_requisitions"], row["country"].casefold()))

    location_summary = []
    for (country, location), group in by_location.items():
        location_summary.append({
            "country": country,
            "location": location,
            "unique_requisitions": _unique_count(group),
            "distinct_job_titles": len({_title_key(row.get("title")) for row in group if _text(row.get("title"))}),
            "job_titles": _list_values(group, "title"),
            "departments": _list_values(group, "department"),
            "categories": _list_values(group, "category"),
        })
    location_summary.sort(
        key=lambda row: (-row["unique_requisitions"], row["country"].casefold(), row["location"].casefold())
    )

    def dimension_summary(groups: dict[str, list[dict]], field: str) -> list[dict]:
        result = []
        for value, group in groups.items():
            result.append({
                field: value,
                "unique_requisitions": _unique_count(group),
                "country_count": len({_country(row.get("location")) for row in group}),
                "countries": _country_values(group),
                "top_job_titles": _top_titles(group),
            })
        result.sort(key=lambda row: (-row["unique_requisitions"], str(row[field]).casefold()))
        return result

    department_summary = dimension_summary(by_department, "department")
    category_summary = dimension_summary(
        {name: rows for name, rows in by_category.items() if name != "Unclassified"},
        "category",
    )

    # Count repeated crawler sightings separately from current vacancy counts.
    observations_by_key: dict[str, list[dict]] = defaultdict(list)
    for index, row in enumerate(observation_rows):
        observations_by_key[_job_key(row, index)].append(row)
    master_by_key = {_job_key(row): row for row in jobs}

    observation_frequency = []
    for key, sightings in observations_by_key.items():
        master = master_by_key.get(key, {})
        observed = sightings[0]
        merged = dict(observed)
        for field, value in master.items():
            if value not in (None, "", [], {}) and merged.get(field) in (None, "", [], {}):
                merged[field] = value
        observation_frequency.append({
            "job_title": _text(merged.get("title")) or "Unknown title",
            "job_id": _text(merged.get("job_id")),
            "country": _country(merged.get("location")),
            "location": _text(merged.get("location")) or "Unknown",
            "department": _text(merged.get("department")) or "Unclassified",
            "category": _text(merged.get("category")) or "Unclassified",
            "times_seen_in_observation_log": len(sightings),
            "job_url": _text(merged.get("job_url")),
        })
    observation_frequency.sort(
        key=lambda row: (
            -row["times_seen_in_observation_log"],
            row["country"].casefold(),
            row["job_title"].casefold(),
        )
    )

    repeated_observation_rows = max(0, len(observation_rows) - len(observations_by_key))
    repeated_observed_jobs = sum(
        1 for row in observation_frequency if row["times_seen_in_observation_log"] > 1
    )
    observation_frequency_distribution = Counter(
        row["times_seen_in_observation_log"] for row in observation_frequency
    )

    out = (out_dir or (source_dir / "reports")).resolve()
    out.mkdir(parents=True, exist_ok=True)

    _csv_write(out / "job_title_summary.csv", title_summary, [
        "job_title", "unique_requisitions", "country_count", "countries",
        "location_count", "locations", "departments", "categories", "employment_types",
    ])
    _csv_write(out / "job_title_region_summary.csv", title_region_summary, [
        "job_title", "country", "unique_requisitions", "location_count",
        "locations", "departments", "categories",
    ])
    _csv_write(out / "country_summary.csv", country_summary, [
        "country", "unique_requisitions", "distinct_job_titles", "distinct_locations",
        "departments", "categories", "top_job_titles",
    ])
    _csv_write(out / "location_summary.csv", location_summary, [
        "country", "location", "unique_requisitions", "distinct_job_titles",
        "job_titles", "departments", "categories",
    ])
    _csv_write(out / "department_summary.csv", department_summary, [
        "department", "unique_requisitions", "country_count", "countries", "top_job_titles",
    ])
    _csv_write(out / "category_summary.csv", category_summary, [
        "category", "unique_requisitions", "country_count", "countries", "top_job_titles",
    ])
    _csv_write(out / "observation_frequency.csv", observation_frequency, [
        "job_title", "job_id", "country", "location", "department", "category",
        "times_seen_in_observation_log", "job_url",
    ])

    counts = {
        "raw_job_rows": len(raw_jobs),
        "unique_requisitions": len(jobs),
        "duplicate_rows_in_master_file": duplicate_master_rows,
        "distinct_job_titles_case_whitespace_normalized": len(title_summary),
        "countries": len(country_summary),
        "locations": len(location_summary),
        "departments": len(department_summary),
        "categories": len(category_summary),
        "unclassified_category_requisitions": len(by_category.get("Unclassified", [])),
        "observation_log_rows": len(observation_rows),
        "unique_jobs_in_observation_log": len(observations_by_key),
        "extra_repeated_observation_rows": repeated_observation_rows,
        "jobs_seen_more_than_once_in_observation_log": repeated_observed_jobs,
        "observation_frequency_distribution": {
            str(count): number_of_jobs
            for count, number_of_jobs in sorted(observation_frequency_distribution.items())
        },
        "malformed_job_lines": malformed_jobs,
        "malformed_observation_lines": malformed_observations,
    }
    report = {
        "site": site,
        "source_files": {
            "jobs": str(jobs_path),
            "observations": str(observations_path) if observations_path.exists() else None,
        },
        "counts": counts,
        "top_titles": title_summary[:25],
        "top_countries": country_summary[:25],
        "notes": [
            "Vacancy counts use unique job URLs/job IDs from jobs.jsonl.",
            "Identical titles with different job IDs/URLs are separate requisitions.",
            "Title grouping normalizes Unicode compatibility, case, and whitespace only; it does not fuzzy-merge role names.",
            "Observation frequency is crawler sightings, not the number of actual vacancies.",
            "Country is parsed from the final comma-separated segment of listing location.",
        ],
    }
    (out / "report_summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    top_title_lines = [
        f"| {_md_cell(row['job_title'])} | {row['unique_requisitions']} | "
        f"{row['country_count']} | {', '.join(row['countries'][:8])} |"
        for row in title_summary[:20]
    ]
    top_country_lines = [
        f"| {_md_cell(row['country'])} | {row['unique_requisitions']} | "
        f"{row['distinct_job_titles']} | {row['distinct_locations']} |"
        for row in country_summary[:20]
    ]
    md = [
        f"# {site.replace('_', ' ').title()} Workforce Report",
        "",
        "## Overview",
        "",
        f"- Unique requisitions: **{len(jobs):,}**",
        f"- Distinct job titles (case/whitespace normalized): **{len(title_summary):,}**",
        f"- Countries: **{len(country_summary):,}**",
        f"- Locations: **{len(location_summary):,}**",
        f"- Department groups: **{len(department_summary):,}**",
        f"- Job categories: **{len(category_summary):,}**",
        f"- Listings without a category: **{len(by_category.get('Unclassified', [])):,}**",
        "",
        "## Most frequently advertised job titles",
        "",
        "| Job title | Unique requisitions | Countries | Country list (first 8) |",
        "|---|---:|---:|---|",
        *top_title_lines,
        "",
        "## Hiring by country",
        "",
        "| Country | Unique requisitions | Distinct job titles | Locations |",
        "|---|---:|---:|---:|",
        *top_country_lines,
        "",
        "## Interpretation",
        "",
        "- Each job URL/job ID is counted once in vacancy totals, even if seen in multiple crawler snapshots.",
        "- Repeated titles with different requisition IDs count as separate postings.",
        "- Observation frequency is reported separately and is not a vacancy count.",
        "- Title grouping is exact apart from Unicode compatibility, case, and whitespace normalization.",
        "",
        "## Generated files",
        "",
        "- job_title_summary.csv: title-level requisition count, countries, and locations.",
        "- job_title_region_summary.csv: each job title split by country, with requisition counts and locations.",
        "- country_summary.csv: postings, distinct titles, locations, departments, and categories by country.",
        "- location_summary.csv: requisition counts by exact city/location string.",
        "- department_summary.csv and category_summary.csv: workforce distribution by organization dimension.",
        "- observation_frequency.csv: how many times the crawler saw each posting in the observation log; not a vacancy count.",
        "- report_summary.json: machine-readable report and data-quality metrics.",
        "",
    ]
    (out / "report_summary.md").write_text("\n".join(md), encoding="utf-8")

    print(f"Workforce report generated: {out}")
    print(f"Unique requisitions: {len(jobs):,}")
    print(f"Distinct job titles: {len(title_summary):,}")
    print(f"Countries: {len(country_summary):,}")
    print(f"Locations: {len(location_summary):,}")
    print(f"Observation log rows: {len(observation_rows):,}")
    print(f"Repeated observation rows (not extra vacancies): {repeated_observation_rows:,}")
    print(f"Summary: {out / 'report_summary.md'}")
    return out
