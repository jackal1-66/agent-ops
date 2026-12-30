#!/usr/bin/env bash
# Local Kubernetes cluster with three nodes: ./scripts/cluster.sh create|delete|delete-registry|status
#
# Needs kind and kubectl, and Docker (see scripts/vm.sh if containers need root on your computer).
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$root/scripts/env.sh"
name=agent-ops
registry=agent-ops-registry
# The digest belongs to kind 0.33.0; other versions of kind need another one (see its release notes).
registry_image=registry:3
export NODE_IMAGE=kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5

create() {
  local cpus memory
  read -r cpus memory < <(docker info --format '{{.NCPU}} {{.MemTotal}}')
  # Every node gets half of the computer. The control plane has little work of its own.
  export RESERVED_CPU=$((cpus / 2)) RESERVED_MEMORY=$((memory / 1048576 / 2))
  sed -e "s|\${NODE_IMAGE}|$NODE_IMAGE|" -e "s|\${RESERVED_CPU}|$RESERVED_CPU|" \
    -e "s|\${RESERVED_MEMORY}|$RESERVED_MEMORY|" "$root/deploy/kind.yaml" |
    kind create cluster --config - --wait 120s
  connect_registry
  kubectl get nodes
}

# A private registry beside the cluster, on 127.0.0.1:5001 of the computer that runs Docker. The
# nodes pull from it, so that every layer is copied once and only if it changed. It survives
# "delete", because the images with the models are large.
connect_registry() {
  docker inspect "$registry" >/dev/null 2>&1 ||
    docker run -d --restart=always --name "$registry" -p 127.0.0.1:5001:5000 "$registry_image" >/dev/null
  docker network connect kind "$registry" 2>/dev/null || true
  # Inside a node, "localhost" is the node itself: tell containerd where the registry is.
  local node folder=/etc/containerd/certs.d/localhost:5001
  for node in $(kind get nodes --name "$name"); do
    docker exec "$node" mkdir -p "$folder"
    echo "[host.\"http://$registry:5000\"]" | docker exec -i "$node" cp /dev/stdin "$folder/hosts.toml"
  done
}

case ${1:-} in
  create) create ;;
  delete) kind delete cluster --name "$name" ;;
  delete-registry) docker rm -f -v "$registry" ;;
  status) kubectl get nodes -o wide ;;
  *) echo "usage: $0 create|delete|delete-registry|status" >&2; exit 2 ;;
esac
