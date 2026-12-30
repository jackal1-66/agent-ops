#!/usr/bin/env bash
# Does the deployed service work, from outside, and are the doors closed? ./scripts/smoke_test.sh [--ci]
# With --ci the answer has to be the fixed one of the fake model.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$root/scripts/env.sh"
url=${AGENT_OPS_URL:-http://127.0.0.1:58088}
namespace=agent-ops
failed=0

report() { # name, "true" if good, details
  if [[ $2 == true ]]; then echo "ok    $1"; else echo "FAIL  $1: ${3:-}"; failed=1; fi
}
get() { curl -sS --max-time "${timeout:-30}" -H 'Host: agent-ops.localhost' "$@"; }
# Evaluates a Python expression on the JSON answer d; prints true or false.
json() { python3 -c "import json, sys; d = json.load(sys.stdin); print(str(bool($1)).lower())" 2>/dev/null || echo false; }

# Connects to an address from a pod of its own. Prints "open" or "closed".
probe() { # name, labels, host, port
  kubectl -n "$namespace" run "$1" --rm -i --quiet --restart=Never --labels="$2" \
    --image="$image" --overrides='{"spec":{"automountServiceAccountToken":false,"securityContext":{"runAsNonRoot":true,"runAsUser":10001,"seccompProfile":{"type":"RuntimeDefault"}},"containers":[{"name":"'"$1"'","image":"'"$image"'","command":["python","-c","import socket,sys\ntry:\n  socket.create_connection((sys.argv[1],int(sys.argv[2])),5); print(\"open\")\nexcept OSError as e: print(\"closed\")","'"$3"'","'"$4"'"],"securityContext":{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]}}}]}}' 2>&1
}

body=$(get "$url/health")
report "documents are loaded" "$(json 'd["chunks"] > 1000' <<<"$body")" "$body"

body=$(get "$url/search?mode=vector&limit=3&q=smart%20meter")
report "search finds passages" "$(json 'len(d) == 3' <<<"$body")" "$body"

question='{"question": "For how many days must a smart meter store the load profiles?"}'
body=$(timeout=600 get -H 'Content-Type: application/json' -d "$question" "$url/ask")
if [[ ${1:-} == --ci ]]; then
  report "answer of the fake model, with a checked citation" \
    "$(json 'd["answer"] == "This is the fixed answer of the fake model. [1]" and d["citations"]' <<<"$body")" "$body"
else
  report "answer or refusal of the real model" "$(json '"answered" in d and d["answer"]' <<<"$body")" "$body"
  echo "      $(python3 -c 'import json, sys; d = json.load(sys.stdin); print(d["answer"], "|", d["retrieval_ms"], "ms search,", d["generation_ms"], "ms writing")' <<<"$body")"
fi

status=$(get -o /dev/null -w '%{http_code}' "$url/metrics")
report "metrics are not visible from outside" "$([[ $status == 404 ]] && echo true)" "status $status"

image=$(kubectl -n "$namespace" get deployment agent-ops-api -o 'jsonpath={.spec.template.spec.containers[0].image}')
good='app.kubernetes.io/name=agent-ops,app.kubernetes.io/component=evaluate,app.kubernetes.io/instance=agent-ops'
probe probe-good "$good" agent-ops-db-rw 5432 >"$run/probe1" &
probe probe-bad 'app=stranger' agent-ops-db-rw 5432 >"$run/probe2" &
probe probe-model 'app=stranger' agent-ops-llm 8080 >"$run/probe3" &
wait
# The first one shows that the test itself works: "closed" alone could also mean a wrong address.
report "our own pods reach the database" "$([[ $(<"$run/probe1") == open ]] && echo true)" "$(<"$run/probe1")"
report "other pods do not reach the database" "$([[ $(<"$run/probe2") == closed ]] && echo true)" "$(<"$run/probe2")"
report "other pods do not reach the language model" "$([[ $(<"$run/probe3") == closed ]] && echo true)" "$(<"$run/probe3")"

can() { kubectl -n "$namespace" auth can-i "$@" 2>/dev/null || true; }
account=system:serviceaccount:$namespace:agent-ops
report "the service account may not read secrets" "$([[ $(can get secrets --as="$account") == no ]] && echo true)"
report "the service account may not list pods" "$([[ $(can list pods --as="$account") == no ]] && echo true)"
report "people on call may list pods" "$([[ $(can list pods --as=somebody --as-group=agent-ops-on-call) == yes ]] && echo true)"
report "people on call may not read secrets" "$([[ $(can get secrets --as=somebody --as-group=agent-ops-on-call) == no ]] && echo true)"

exit "$failed"
