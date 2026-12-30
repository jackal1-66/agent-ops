#!/usr/bin/env bash
# Download the tools for the cluster into the storage folder, with checked checksums: no root, and
# nothing outside of <storage>/stage2/bin. k6 is only needed for scripts/operations.py.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
mkdir -p "${AGENT_OPS_TOOLS_DIR:-${AGENT_OPS_STORAGE_DIR:-$root/data}/stage2}/bin"
. "$root/scripts/env.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fetch() { # name, address, SHA-256
  curl -fsSL --retry 3 -o "$work/$1" "$2"
  echo "$3  $work/$1" | sha256sum --check --quiet
}
fetch kind https://github.com/kubernetes-sigs/kind/releases/download/v0.33.0/kind-linux-amd64 aee6151561422756b764a4ae28e7f44cda5af5a9eead3cc9985112b1de8d8e0d &
fetch kubectl https://dl.k8s.io/release/v1.38.0/bin/linux/amd64/kubectl 1926169e7cc6b4db41157ea544fb523ef2bf610602d2685839e5628fea9c6cdd &
fetch helm.tgz https://get.helm.sh/helm-v4.3.3-linux-amd64.tar.gz 6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656 &
fetch terraform.zip https://releases.hashicorp.com/terraform/1.17.3/terraform_1.17.3_linux_amd64.zip c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510 &
fetch k6.tgz https://github.com/grafana/k6/releases/download/v2.4.0/k6-v2.4.0-linux-amd64.tar.gz 5a5ecf23529ccf93135bc7e5b0c1cd5126ecf5f2672e22eed1556a0ab74abb87 &
for job in $(jobs -p); do wait "$job"; done
tar xzf "$work/helm.tgz" -C "$work" --strip-components=1 linux-amd64/helm
tar xzf "$work/k6.tgz" -C "$work" --strip-components=1
python3 -m zipfile -e "$work/terraform.zip" "$work"
for tool in kind kubectl helm terraform k6; do install -m 755 "$work/$tool" "$tools/bin/$tool"; done
echo "kind, kubectl, helm, terraform and k6 are in $tools/bin"
