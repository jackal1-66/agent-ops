#!/usr/bin/env bash
# Prove that the backups can be restored: ./scripts/restore_test.sh
#
# Makes a backup, writes one more row afterwards, builds a second database only from the object
# store, and compares every table. The late row shows that the log since the backup is there too.
# The second database is deleted at the end; the first one is only read, except for that row.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$root/scripts/env.sh"
namespace=agent-ops
source=agent-ops-db
copy=$source-restored
result=$root/results/operations/restore.json
k() { kubectl -n "$namespace" "$@"; }
sql() { k exec "$1" -c postgres -- psql -XAt -v ON_ERROR_STOP=1 -d agent_ops -c "$2"; }
primary() { k get cluster "$1" -o 'jsonpath={.status.currentPrimary}'; }
# Number of rows and one checksum over all rows of every table.
fingerprint() {
  local pod=$1 table
  for table in schema_migrations documents sections chunks requests citations restore_test; do
    echo "$table $(sql "$pod" "SELECT count(*), md5(string_agg(md5(t::text), '' ORDER BY md5(t::text))) FROM $table AS t")"
  done
}
cleanup() {
  k delete cluster "$copy" --ignore-not-found --wait=false >/dev/null
  k delete backup "$source-restore-test" --ignore-not-found >/dev/null
  sql "$(primary "$source")" 'DROP TABLE IF EXISTS restore_test' >/dev/null
}
trap cleanup EXIT

pod=$(primary "$source")
sql "$pod" 'DROP TABLE IF EXISTS restore_test; CREATE TABLE restore_test (note text)' >/dev/null
echo "1. backup"
k delete backup "$source-restore-test" --ignore-not-found >/dev/null
k create -f - <<YAML >/dev/null
apiVersion: postgresql.cnpg.io/v1
kind: Backup
metadata: {name: $source-restore-test}
spec:
  cluster: {name: $source}
  method: plugin
  pluginConfiguration: {name: barman-cloud.cloudnative-pg.io}
YAML
# A backup of the standby ends when the primary has closed the current piece of its log. Without
# work that takes up to five minutes, so close it from here.
phase=""
for _ in {1..36}; do
  phase=$(k get backup "$source-restore-test" -o 'jsonpath={.status.phase}')
  [[ $phase != completed ]] || break
  k exec "$pod" -c postgres -- psql -XAtq -c 'SELECT pg_switch_wal()' >/dev/null
  sleep 5
done
[[ $phase == completed ]] || { echo "the backup did not finish: $phase" >&2; exit 1; }

echo "2. a row after the backup, which exists only in the write-ahead log"
sql "$pod" "INSERT INTO restore_test VALUES ('written after the backup')" >/dev/null
before=$(fingerprint "$pod")
# Closes the current piece of the log, so that it is copied now and not only when it is full.
k exec "$pod" -c postgres -- psql -XAtq -c 'SELECT pg_switch_wal()' >/dev/null
sleep 10

echo "3. a new database from the object store"
start=$SECONDS
k apply -f - <<YAML >/dev/null
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata: {name: $copy}
spec:
  instances: 1
  imageName: $(k get cluster "$source" -o 'jsonpath={.spec.imageName}')
  storage: {size: 2Gi}
  resources: $(k get cluster "$source" -o 'jsonpath={.spec.resources}')
  postgresql: {parameters: {max_connections: "60"}}
  bootstrap: {recovery: {source: origin}}
  externalClusters:
    - name: origin
      plugin:
        name: barman-cloud.cloudnative-pg.io
        parameters: {barmanObjectName: $source-backups, serverName: $source}
YAML
k wait cluster "$copy" --for=condition=Ready --timeout=300s >/dev/null
seconds=$((SECONDS - start))

echo "4. compare"
after=$(fingerprint "$(primary "$copy")")
diff <(echo "$before") <(echo "$after") && equal=true || equal=false
mkdir -p "$(dirname "$result")"
python3 - "$result" "$seconds" "$equal" "$before" <<'PY'
import datetime, json, sys
path, seconds, equal, tables = sys.argv[1:]
rows = {line.split()[0]: int(line.split()[1].split("|")[0]) for line in tables.splitlines()}
result = {
    "time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    "restore_seconds": int(seconds),
    "all_tables_equal": equal == "true",
    "rows": rows,
}
with open(path, "w", encoding="utf-8") as file:
    file.write(json.dumps(result, indent=1) + "\n")
print(json.dumps(result))
PY
[[ $equal == true ]]
