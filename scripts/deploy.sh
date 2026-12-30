#!/usr/bin/env bash
# Install or update everything in the cluster with Terraform:
#   ./scripts/deploy.sh plan|apply|destroy [--ci] [more arguments for terraform]
#
# Secrets come from .env, which git ignores. Missing ones are created there, at random.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$root/scripts/env.sh"
cd "$root"
action=${1:?"usage: $0 plan|apply|destroy [--ci]"}
shift
if [[ ${1:-} == --ci ]]; then
  export TF_VAR_ci=true
  shift
fi

random() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }
ensure_secret() {
  grep -q "^$1=." .env || echo "$1=$(random)" >>.env
}
(umask 077 && touch .env)
for name in DB_PASSWORD MODEL_KEY BACKUP_ACCESS_KEY BACKUP_SECRET_KEY GRAFANA_PASSWORD; do
  ensure_secret "AGENT_OPS_K8S_$name"
done
# Only the lines for the cluster. .env also has the settings of the service outside of it.
secrets=$(grep '^AGENT_OPS_K8S_' .env)
value() { sed -n "s/^AGENT_OPS_K8S_$1=//p" <<<"$secrets"; }
TF_VAR_secrets=$(printf '{"db_password":"%s","model_key":"%s","backup_access_key":"%s","backup_secret_key":"%s","grafana_admin_password":"%s"}' \
  "$(value DB_PASSWORD)" "$(value MODEL_KEY)" "$(value BACKUP_ACCESS_KEY)" "$(value BACKUP_SECRET_KEY)" "$(value GRAFANA_PASSWORD)")
export TF_VAR_secrets
# Terraform does not store the secrets, so it cannot see that they changed. This number tells it:
# the first 32 bits of a checksum, which do not help to guess 192 random bits.
TF_VAR_secrets_revision=$((16#$(sha256sum <<<"$secrets" | cut -c1-8)))
export TF_VAR_secrets_revision
TF_VAR_image_tag=${AGENT_OPS_IMAGE_TAG:-$(./scripts/tag.sh)}
export TF_VAR_image_tag TF_VAR_kubeconfig=$KUBECONFIG

export TF_DATA_DIR=$tools/terraform/data
mkdir -p "$tools/terraform"
terraform -chdir=deploy/terraform init -input=false -backend-config="path=$tools/terraform/terraform.tfstate" >"$tools/terraform/init.log" ||
  { cat "$tools/terraform/init.log" >&2; exit 1; }
[[ $action == plan ]] || set -- -auto-approve "$@"
terraform -chdir=deploy/terraform "$action" -input=false "$@"
