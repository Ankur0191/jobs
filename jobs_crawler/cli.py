"""Command-line interface for the workforce crawler."""

from __future__ import annotations

import argparse
from pathlib import Path

from .recorder import InteractiveRecorder
from .registry import SITES, get_site
from .replay import replay_site
from .storage import read_json


def _site_key(value: str) -> str:
    key = value.strip().lower().replace("-", "_").replace(" ", "_")
    get_site(key)
    return key


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jobs-crawler",
        description="Learn and replay competitor career-site workflows with Playwright.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    learn = subparsers.add_parser("learn", help="Open headed Chromium and record your website workflow.")
    learn.add_argument("--site", required=True, type=_site_key, choices=sorted(SITES))
    learn.add_argument("--url", help="Override the configured career-site start URL.")
    learn.add_argument("--slow-mo", type=int, default=0, help="Slow down browser actions by this many milliseconds.")

    replay = subparsers.add_parser("replay", help="Replay a saved playbook and collect listings/JDs.")
    replay.add_argument("--site", required=True, type=_site_key, choices=sorted(SITES))
    replay.add_argument("--url", help="Override the configured start URL.")
    browser_mode = replay.add_mutually_exclusive_group()
    browser_mode.add_argument("--headless", action="store_true", help="Run without showing the browser (default).")
    browser_mode.add_argument("--headed", action="store_true", help="Show Chromium while replaying.")
    replay.add_argument("--max-pages", type=int, default=100, help="Maximum listing pages to traverse.")
    replay.add_argument("--max-details", type=int, default=500, help="Maximum individual job pages to visit.")
    replay.add_argument("--skip-details", action="store_true", help="Only collect listing cards; do not open JDs.")
    replay.add_argument("--slow-mo", type=int, default=0, help="Slow down replay actions by this many milliseconds.")

    report = subparsers.add_parser(
        "report",
        help="Summarize repeated job titles and vacancy counts by country/location.",
    )
    report.add_argument("--site", required=True, type=_site_key, choices=sorted(SITES))
    report.add_argument("--out-dir", help="Optional output directory (default: output/<site>/reports).")

    subparsers.add_parser("status", help="Show available site playbooks and local collection counts.")
    subparsers.add_parser("list-sites", help="Show supported competitors and starting URLs.")
    return parser


def command_status() -> None:
    print("RivalMap Workforce Intelligence Crawler")
    print()
    for site, config in SITES.items():
        playbook_path = Path.cwd() / "recordings" / site / "playbook.json"
        playbook = read_json(playbook_path, {})
        jobs_path = Path.cwd() / "output" / site / "jobs.jsonl"
        details_path = Path.cwd() / "output" / site / "job_details.jsonl"
        observations_path = Path.cwd() / "output" / site / "job_observations.jsonl"
        job_count = sum(1 for line in jobs_path.open(encoding="utf-8") if line.strip()) if jobs_path.exists() else 0
        detail_count = sum(1 for line in details_path.open(encoding="utf-8") if line.strip()) if details_path.exists() else 0
        observation_count = sum(1 for line in observations_path.open(encoding="utf-8") if line.strip()) if observations_path.exists() else 0
        print(f"{config['company']} ({site})")
        print(f"  Playbook: {'ready' if playbook else 'not learned'}")
        if playbook:
            print(f"  Recorded actions: {len(playbook.get('actions') or [])}")
            print(f"  Captured states: {playbook.get('snapshot_count', 0)}")
            print(f"  Last saved: {playbook.get('created_at', 'unknown')}")
        print(f"  Stored unique jobs: {job_count}")
        print(f"  Stored job details: {detail_count}")
        print(f"  Job sightings: {observation_count}")
        print(f"  Start URL: {config['start_url']}")
        print()


def command_list_sites() -> None:
    for site, config in SITES.items():
        print(f"{site}: {config['company']}")
        print(f"  {config['start_url']}")
        print(f"  {config.get('notes', '')}")
        print()


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "list-sites":
        command_list_sites()
        return
    if args.command == "status":
        command_status()
        return
    if args.command == "report":
        from .reporting import build_workforce_report

        output_dir = Path(args.out_dir).expanduser() if args.out_dir else None
        build_workforce_report(args.site, out_dir=output_dir)
        return

    config = get_site(args.site)
    start_url = args.url or config["start_url"]

    if args.command == "learn":
        recorder = InteractiveRecorder(
            site=args.site,
            start_url=start_url,
            slow_mo=args.slow_mo,
        )
        recorder.run()
        return

    if args.command == "replay":
        report_path = replay_site(
            site=args.site,
            start_url=start_url,
            headless=not args.headed,
            max_pages=max(1, args.max_pages),
            max_details=max(0, args.max_details),
            skip_details=args.skip_details,
            slow_mo=args.slow_mo,
        )
        print(f"Run report saved to: {report_path}")
        return

    parser.error(f"Unsupported command: {args.command}")


if __name__ == "__main__":
    main()
