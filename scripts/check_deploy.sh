#!/usr/bin/env bash
# Checks of the charts and the Terraform files that need no cluster.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$root/scripts/env.sh"
cd "$root"
for values in values.yaml values-ci.yaml; do
  helm lint --quiet deploy/charts/agent-ops -f "deploy/charts/agent-ops/$values" --set image.tag=test
  helm template agent-ops deploy/charts/agent-ops -f "deploy/charts/agent-ops/$values" --set image.tag=test >/dev/null
done
helm lint --quiet deploy/charts/database
terraform fmt -check -recursive deploy/terraform
TF_DATA_DIR=$(mktemp -d)
export TF_DATA_DIR
trap 'rm -rf "$TF_DATA_DIR"' EXIT
terraform -chdir=deploy/terraform init -backend=false -input=false >/dev/null
terraform -chdir=deploy/terraform validate
for script in scripts/*.sh; do bash -n "$script"; done
echo "charts, Terraform files and scripts are well-formed"
