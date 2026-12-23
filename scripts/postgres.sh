#!/usr/bin/env bash
# Private PostgreSQL server without containers or root: ./scripts/postgres.sh init|start|stop|status
#
# Needs initdb, pg_ctl and psql (with pgvector) in PG_BIN or on the PATH, for example from
#   micromamba create -n pg -c conda-forge 'postgresql=17' pgvector
# The server listens on 127.0.0.1 only and always asks for a password.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
storage=$(realpath "${AGENT_OPS_STORAGE_DIR:-$root/data}")
port=${AGENT_OPS_PG_PORT:-55432}
if [[ -z ${PG_BIN:-} && -x $storage/micromamba/envs/pg/bin/initdb ]]; then
  PG_BIN=$storage/micromamba/envs/pg/bin
fi
[[ -n ${PG_BIN:-} ]] && export PATH="$PG_BIN:$PATH"
cluster=$storage/postgres
sockets=$storage/run
log=$storage/logs/postgres.log

random_password() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }

start() {
  pg_ctl -D "$cluster" -l "$log" -w start \
    -o "-p $port -c listen_addresses=127.0.0.1 -c unix_socket_directories=$sockets"
}

init() {
  [[ -e $cluster ]] && { echo "$cluster exists already" >&2; exit 1; }
  [[ -e $root/.env ]] && { echo "$root/.env exists already" >&2; exit 1; }
  mkdir -p "$sockets" "$storage/logs"
  umask 077
  local admin owner reader
  admin=$(random_password) owner=$(random_password) reader=$(random_password)
  initdb -D "$cluster" -U postgres --auth=scram-sha-256 --encoding=UTF8 --locale=C.UTF-8 \
    --pwfile=<(echo "$admin") >"$storage/logs/initdb.log"
  # The machine is shared: stay far below what the other users need.
  cat >>"$cluster/postgresql.conf" <<CONF
shared_buffers = 512MB
maintenance_work_mem = 256MB
max_connections = 40
CONF
  start
  # The passwords go through standard input, so they never show up in the process list.
  PGPASSWORD=$admin psql -q -v ON_ERROR_STOP=1 -h 127.0.0.1 -p "$port" -U postgres <<SQL
CREATE ROLE agent_ops LOGIN PASSWORD '$owner';
CREATE ROLE agent_ops_reader LOGIN PASSWORD '$reader';
ALTER ROLE agent_ops_reader SET default_transaction_read_only = on;
ALTER ROLE agent_ops_reader SET statement_timeout = '30s';
CREATE DATABASE agent_ops OWNER agent_ops;
CREATE DATABASE agent_ops_test OWNER agent_ops;
\connect agent_ops
CREATE EXTENSION vector;
GRANT USAGE ON SCHEMA public TO agent_ops_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE agent_ops IN SCHEMA public GRANT SELECT ON TABLES TO agent_ops_reader;
\connect agent_ops_test
CREATE EXTENSION vector;
SQL
  cat >"$root/.env" <<ENV
AGENT_OPS_DATABASE_URL=postgresql://agent_ops:$owner@127.0.0.1:$port/agent_ops
AGENT_OPS_READER_URL=postgresql://agent_ops_reader:$reader@127.0.0.1:$port/agent_ops
AGENT_OPS_TEST_DATABASE_URL=postgresql://agent_ops:$owner@127.0.0.1:$port/agent_ops_test
AGENT_OPS_ADMIN_PASSWORD=$admin
AGENT_OPS_LLM_URL=http://127.0.0.1:58080
AGENT_OPS_LLM_MODEL=Qwen3-14B-Q4_K_M
AGENT_OPS_DEVICE=auto
ENV
  echo "ready on 127.0.0.1:$port, passwords in $root/.env"
}

case ${1:-} in
  init) init ;;
  start) start ;;
  stop) pg_ctl -D "$cluster" -m fast -w stop ;;
  status) pg_ctl -D "$cluster" status ;;
  *) echo "usage: $0 init|start|stop|status" >&2; exit 2 ;;
esac
