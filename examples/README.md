# Example workflow

1. Run the SGS learning session and demonstrate the exact filter/show-more/listing flow.
2. Run the Bureau Veritas learning session and select all departments that should be included before applying the search.
3. Inspect the saved playbooks and state snapshots under recordings/.
4. Replay with --headed and inspect output/<site>/last_run_report.json.
5. Once replay is repeatable, run headless.

The first run should be treated as a selector-discovery and data-quality exercise. A successful browser run does not guarantee that every job card or every JD field has been identified; inspect the saved state snapshots and compare counts.
