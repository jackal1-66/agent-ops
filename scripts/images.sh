#!/usr/bin/env bash
# Build the images and push them to the registry beside the cluster (see scripts/cluster.sh):
#   ./scripts/images.sh          the service and the images with the model files
#   ./scripts/images.sh --ci     the service and the fake model server
#
# That registry is on this computer only. Nothing is published.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$root/scripts/env.sh"
cd "$root"
models=$tools/models
registry=localhost:5001

# image name | file | address with a fixed revision | SHA-256. The tag is the start of the checksum.
model_table() {
  local hf=https://huggingface.co
  echo "bge-m3|bge-m3-FP16.gguf|$hf/gpustack/bge-m3-GGUF/resolve/2d48f1737679ad900d5c26c5aad5410e9c70fdca|daec91ffb5dd0c27411bd71f29932917c49cf529a641d0168496c3a501e3062c"
  echo "bge-reranker-v2-m3|bge-reranker-v2-m3-FP16.gguf|$hf/gpustack/bge-reranker-v2-m3-GGUF/resolve/3093af03b1a635e67b084b1d8c03c5f5e020fd05|5df93be121c09c43432102ad2b9569d369ccb85c209ca7583e8ccd28f0e41b88"
  echo "qwen3-4b|Qwen3-4B-Q4_K_M.gguf|$hf/Qwen/Qwen3-4B-GGUF/resolve/bc640142c66e1fdd12af0bd68f40445458f3869b|7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5"
}

exists() { docker manifest inspect --insecure "$registry/$1" >/dev/null 2>&1; }
build() {
  docker buildx build --quiet --provenance=false --load -t "$registry/$1" "${@:2}" >/dev/null
  docker push --quiet "$registry/$1"
}

model_image() {
  local name=$1 file=$2 url=$3 sum=$4
  local image=agent-ops-model-$name:${sum:0:12}
  exists "$image" && return
  mkdir -p "$models/$name"
  [[ -e $models/$file ]] || curl -fL --retry 3 -o "$models/$file" "$url/$file"
  echo "$sum  $models/$file" | sha256sum --check --quiet
  ln -f "$models/$file" "$models/$name/model.gguf"
  build "$image" -f deploy/images/model.Dockerfile "$models/$name"
}

tag=$(./scripts/tag.sh)
build "agent-ops-api:$tag" -f deploy/images/api.Dockerfile .
if [[ ${1:-} == --ci ]]; then
  build "agent-ops-fake-models:$tag" -f deploy/images/fake-models.Dockerfile .
else
  while IFS='|' read -r name file url sum; do
    model_image "$name" "$file" "$url" "$sum" </dev/null
  done < <(model_table)
fi
