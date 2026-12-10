#!/usr/bin/env bash
set -euo pipefail
# Run only against this job's disposable, loopback-only fixture.
password=$(openssl rand -hex 24)
sudo -u postgres psql -X -v ON_ERROR_STOP=1 -d hiring_fixture <<SQL
alter role service_role login bypassrls password '$password';
grant usage on schema public to service_role;
grant select,insert,update on all tables in schema public to service_role;
SQL
docker run --rm -d --name hiring-rest --network host \
  -e PGRST_SERVER_HOST=127.0.0.1 -e PGRST_SERVER_PORT=3838 \
  -e PGRST_DB_URI="postgres://service_role:$password@127.0.0.1:5432/hiring_fixture" \
  -e PGRST_DB_ANON_ROLE=service_role postgrest/postgrest:v12.2.3
trap 'docker stop hiring-rest >/dev/null' EXIT
curl --retry 12 --retry-connrefused --retry-delay 1 -fsS -o /dev/null http://127.0.0.1:3838/competitors?limit=0
for phase in initial repeat change; do
  python -m tests.persistence "$phase"
done
if [[ "${LOCAL_LIVE_SAMPLE:-false}" == true ]]; then
  failed=0
  for phase in initial repeat; do
    python -m tests.live_persistence "$phase" || failed=1
  done
  exit "$failed"
fi
