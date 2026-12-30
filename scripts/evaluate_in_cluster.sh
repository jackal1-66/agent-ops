#!/usr/bin/env bash
# The evaluation of stage 1 against the deployed models: ./scripts/evaluate_in_cluster.sh RUNS [--ci]
#
# Runs in a pod, because only pods with the right labels reach the database and the models. The
# complete runs are copied to the folder RUNS. They contain quotes: do not publish them.
# --ci: with the fake models this only checks that the evaluation works; its scores mean nothing.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$root/scripts/env.sh"
runs=${1:?"usage: $0 RUNS [--ci]"}
timeout=8h
[[ ${2:-} != --ci ]] || timeout=5m
k() { kubectl -n agent-ops "$@"; }
image=$(k get deployment agent-ops-api -o 'jsonpath={.spec.template.spec.containers[0].image}')

k delete pod evaluate --ignore-not-found >/dev/null
k create -f - <<YAML
apiVersion: v1
kind: Pod
metadata:
  name: evaluate
  labels: {app.kubernetes.io/name: agent-ops, app.kubernetes.io/instance: agent-ops, app.kubernetes.io/component: evaluate}
spec:
  serviceAccountName: agent-ops
  automountServiceAccountToken: false
  restartPolicy: Never
  securityContext: {runAsNonRoot: true, runAsUser: 10001, runAsGroup: 10001, fsGroup: 10001, seccompProfile: {type: RuntimeDefault}}
  initContainers:
    - &step
      name: search
      image: $image
      args: [evaluate, search, --runs, /runs]
      envFrom: [{configMapRef: {name: agent-ops-config}}, {secretRef: {name: agent-ops}}]
      env: [{name: OTEL_EXPORTER_OTLP_ENDPOINT, value: ""}]
      resources: {requests: {cpu: 50m, memory: 128Mi}, limits: {cpu: "1", memory: 512Mi}}
      securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
      volumeMounts: [{name: runs, mountPath: /runs}]
    - <<: *step
      name: answers
      args: [evaluate, answers, --runs, /runs]
  # Waits until the results have been fetched.
  containers:
    - <<: *step
      name: done
      command: [sleep, "86400"]
      args: []
  volumes: [{name: runs, emptyDir: {}}]
YAML
if ! k wait pod evaluate --for=condition=Ready --timeout="$timeout"; then
  k logs evaluate --all-containers --tail 20 >&2
  exit 1
fi
mkdir -p "$runs"
for file in search.json answers.json; do k exec evaluate -c done -- cat "/runs/$file" >"$runs/$file"; done
k delete pod evaluate --wait=false
echo "runs in $runs; next: agent-ops evaluate report --runs $runs --results FOLDER"
