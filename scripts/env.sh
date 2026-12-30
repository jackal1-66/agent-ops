# Paths and settings that the scripts of the cluster share. Use: . scripts/env.sh
# Changes nothing outside this shell. Without scripts/vm.sh, the local Docker is used.
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
tools=${AGENT_OPS_TOOLS_DIR:-$(realpath "${AGENT_OPS_STORAGE_DIR:-$root/data}")/stage2}
run=${XDG_RUNTIME_DIR:-$tools/run}/agent-ops
mkdir -p "$run" && chmod 700 "$run"
[[ -d $tools/bin ]] && export PATH="$tools/bin:$PATH"
export KUBECONFIG="$run/kubeconfig"
# Only if the virtual machine has been set up here.
if [[ -e $tools/vm/disk.qcow2 || -e $tools/vm/id_ed25519 ]]; then
  export DOCKER_HOST="unix://$run/docker.sock"
fi
if [[ -d $tools/bin/cli-plugins ]]; then
  export DOCKER_CONFIG="$tools/docker-config"
  mkdir -p "$DOCKER_CONFIG" && ln -sfn "$tools/bin/cli-plugins" "$DOCKER_CONFIG/cli-plugins"
fi
