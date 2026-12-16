#!/usr/bin/env bash
# Apply every migration to an empty database, then run the SQL tests.
# Usage: PGHOST=... PGPORT=... PGUSER=... scripts/db-test.sh
set -euo pipefail
DB="${TEST_DB:-imperium_test}"
psql -v ON_ERROR_STOP=1 -q -d postgres -c "drop database if exists $DB" -c "create database $DB"
for f in supabase/migrations/*.sql; do
  psql -v ON_ERROR_STOP=1 -q -d "$DB" -f "$f" || { echo "FAILED: $f"; exit 1; }
done
echo "migrations applied: $(ls supabase/migrations/*.sql | wc -l)"
for t in supabase/tests/*.sql; do
  psql -v ON_ERROR_STOP=1 -q -d "$DB" -f "$t" || { echo "FAILED: $t"; exit 1; }
  echo "passed: $t"
done
