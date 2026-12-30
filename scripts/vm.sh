#!/usr/bin/env bash
# A small virtual machine with Docker, for computers where containers do not work without root:
#   ./scripts/vm.sh start|stop|status|ssh|delete
#
# Not needed where `docker info` works. It needs read and write access to /dev/kvm, but no root.
# After "start", the Docker server of the machine is reachable through $DOCKER_HOST (see env.sh),
# and the ports of the cluster are on 127.0.0.1, as if everything ran here.
#
# QEMU_DIR  folder with the unpacked QEMU packages    VM_IMAGE  Ubuntu 24.04 cloud image (qcow2)
# VM_CPUS, VM_MEMORY, VM_DISK                          default 40, 72G and 200G (grows with use)
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$root/scripts/env.sh"
vm=$tools/vm
qemu=${QEMU_DIR:-$tools/qemu}
image=${VM_IMAGE:-$vm/ubuntu-24.04-minimal-cloudimg-amd64.img}
disk=$vm/disk.qcow2
key=$vm/id_ed25519
pid_file=$vm/qemu.pid
control=$run/ssh-control
ssh_port=52222
# The registry, the API server of the cluster and the ingress (see cluster.sh and deploy/kind.yaml).
ports=(5001 56443 58088)

ssh_options=(-i "$key" -p "$ssh_port" -o UserKnownHostsFile="$vm/known_hosts"
  -o StrictHostKeyChecking=accept-new -o LogLevel=ERROR -o ConnectTimeout=5)
in_vm() { ssh "${ssh_options[@]}" -o ControlPath=none ops@127.0.0.1 "$@"; }

running() { [[ -s $pid_file ]] && kill -0 "$(<"$pid_file")" 2>/dev/null; }
connected() { ssh -S "$control" -O check ops@127.0.0.1 2>/dev/null; }

run_qemu() { LD_LIBRARY_PATH=$qemu/usr/lib64 "$qemu/usr/$1" "${@:2}"; }

create_disk() {
  [[ -s $key ]] || ssh-keygen -q -t ed25519 -N '' -C agent-ops-vm -f "$key"
  run_qemu bin/qemu-img create -q -f qcow2 -b "$image" -F qcow2 "$disk" "${VM_DISK:-200G}"
  # cloud-init reads these two files at the first start.
  mkdir -p "$vm/seed"
  echo "instance-id: agent-ops-$(date +%s)" >"$vm/seed/meta-data"
  cat >"$vm/seed/user-data" <<YAML
#cloud-config
hostname: agent-ops-vm
users:
  - name: ops
    groups: [docker]
    shell: /bin/bash
    sudo: "ALL=(ALL) NOPASSWD:ALL"
    ssh_authorized_keys: ["$(<"$key.pub")"]
packages: [docker.io]
write_files:
  # Every node of the cluster watches many files; the defaults are too low for three nodes.
  - path: /etc/sysctl.d/90-kind.conf
    content: |
      fs.inotify.max_user_instances = 1024
      fs.inotify.max_user_watches = 1048576
runcmd:
  - [sysctl, --system]
YAML
  : >"$vm/seed/vendor-data"
}

connect() {
  local forwards=(-L "$run/docker.sock:/var/run/docker.sock") port
  for port in "${ports[@]}"; do forwards+=(-L "127.0.0.1:$port:127.0.0.1:$port"); done
  rm -f "$run/docker.sock"
  ssh "${ssh_options[@]}" -M -S "$control" -f -N -o ExitOnForwardFailure=yes \
    -o ServerAliveInterval=15 "${forwards[@]}" ops@127.0.0.1
}

start() {
  mkdir -p "$vm"
  if ! running; then
    [[ -r /dev/kvm && -w /dev/kvm ]] || { echo "no access to /dev/kvm" >&2; exit 1; }
    local first_start=() seed_pid=
    if [[ ! -e $disk ]]; then
      create_disk
      # 10.0.2.2 is this computer, seen from the machine. The files contain no secret.
      python3 -m http.server --bind 127.0.0.1 --directory "$vm/seed" 58099 >"$vm/seed.log" 2>&1 &
      seed_pid=$!
      first_start=(-smbios "type=1,serial=ds=nocloud;s=http://10.0.2.2:58099/")
    fi
    run_qemu libexec/qemu-kvm -L "$qemu/usr/share/qemu-kvm" -L "$qemu/usr/share/seabios" \
      -L "$qemu/usr/share/seavgabios" -L "$qemu/usr/share/ipxe" \
      -machine q35,accel=kvm -cpu host -smp "${VM_CPUS:-40}" -m "${VM_MEMORY:-72G}" \
      -drive "file=$disk,if=virtio,format=qcow2,discard=unmap,cache=none,aio=threads" \
      -netdev "user,id=net,hostfwd=tcp:127.0.0.1:$ssh_port-:22" -device virtio-net-pci,netdev=net,romfile= \
      -display none -serial "file:$vm/console.log" -daemonize -pidfile "$pid_file" "${first_start[@]}"
    for _ in $(seq 120); do
      in_vm 'cloud-init status --wait >/dev/null; docker info >/dev/null' 2>/dev/null && break
      running || { echo "stopped at once, see $vm/console.log" >&2; exit 1; }
      sleep 1
    done
    [[ -z $seed_pid ]] || kill "$seed_pid"
  fi
  connected || connect
  # env.sh sets this only if the machine existed before.
  export DOCKER_HOST=unix://$run/docker.sock
  docker info --format 'Docker {{.ServerVersion}}, {{.NCPU}} CPUs, {{.MemTotal}} bytes of memory'
}

stop() {
  connected && ssh -S "$control" -O exit ops@127.0.0.1 2>/dev/null
  running || { echo "not running"; return; }
  in_vm sudo poweroff || true
  for _ in $(seq 60); do running || { rm -f "$pid_file"; echo "stopped"; return; }; sleep 1; done
  echo "still running, PID $(<"$pid_file")" >&2
  exit 1
}

case ${1:-} in
  start) start ;;
  stop) stop ;;
  status) running && echo "running, PID $(<"$pid_file")" || { echo "not running"; exit 1; } ;;
  ssh) in_vm "${@:2}" ;;
  delete) stop; rm -rf "$disk" "$vm/seed" "$vm/known_hosts"; echo "disk deleted" ;;
  *) echo "usage: $0 start|stop|status|ssh|delete" >&2; exit 2 ;;
esac
