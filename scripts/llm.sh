#!/usr/bin/env bash
# Local language model server (llama.cpp): ./scripts/llm.sh start|stop|status
#
# The key that clients must send is in <storage>/run/llm-key; put it into .env as AGENT_OPS_LLM_API_KEY.
#
# LLAMA_SERVER  path of llama-server       LLM_MODEL  path of the GGUF file
# LLM_PORT      default 58080              LLM_GPU    HIP device number, default 1, or cpu
# LLM_THREADS   default 8, enough if a GPU does the work
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
storage=$(realpath "${AGENT_OPS_STORAGE_DIR:-$root/data}")
port=${LLM_PORT:-58080}
pid_file=$storage/run/llm-$port.pid
log=$storage/logs/llm-$port.log

running() { [[ -s $pid_file ]] && kill -0 "$(<"$pid_file")" 2>/dev/null; }

start() {
  running && { echo "already running, PID $(<"$pid_file")"; exit 0; }
  : "${LLAMA_SERVER:=$storage/downloads/llama-build/bin/llama-server}"
  : "${LLM_MODEL:=$(find -L "$storage/cache/hf" -name 'Qwen3-14B-Q4_K_M.gguf' -print -quit)}"
  mkdir -p "$storage/run" "$storage/logs"
  # Other users of the machine can reach 127.0.0.1 too, so the server asks for a key.
  local key_file=$storage/run/llm-key
  if [[ ! -s $key_file ]]; then
    (umask 077 && od -An -N24 -tx1 /dev/urandom | tr -d ' \n' >"$key_file")
  fi
  export LD_LIBRARY_PATH=${ROCM_PATH:-/opt/rocm}/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
  local device=${LLM_GPU:-1} layers=99
  [[ $device == cpu ]] && device=-1 layers=0
  # Two parallel requests with 8192 tokens each.
  HIP_VISIBLE_DEVICES=$device nohup "$LLAMA_SERVER" --model "$LLM_MODEL" \
    --host 127.0.0.1 --port "$port" --n-gpu-layers "$layers" --ctx-size 16384 --parallel 2 \
    --threads "${LLM_THREADS:-8}" --api-key-file "$key_file" >"$log" 2>&1 </dev/null &
  echo $! >"$pid_file"
  for _ in $(seq 180); do
    curl -sf "http://127.0.0.1:$port/health" >/dev/null && { echo "ready, PID $(<"$pid_file")"; exit 0; }
    running || break
    sleep 1
  done
  echo "did not start, see $log" >&2
  exit 1
}

case ${1:-} in
  start) start ;;
  stop) running && kill "$(<"$pid_file")" && rm "$pid_file" ;;
  status) running && echo "running, PID $(<"$pid_file")" || { echo "not running"; exit 1; } ;;
  *) echo "usage: $0 start|stop|status" >&2; exit 2 ;;
esac
