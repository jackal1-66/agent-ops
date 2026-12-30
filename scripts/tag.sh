#!/usr/bin/env bash
# The tag of the images: the git commit. With changes that are not committed, their checksum too, so
# that two different images never have the same name.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
inputs=(pyproject.toml constraints.txt src eval deploy/images tests/fake_model_server.py)
tag=$(git rev-parse --short=12 HEAD)
if [[ -n $(git status --porcelain -- "${inputs[@]}") ]]; then
  changes=$(git ls-files -z --cached --others --exclude-standard -- "${inputs[@]}" | xargs -0 sha256sum 2>/dev/null | sha256sum)
  tag+=-dirty-${changes:0:8}
fi
echo "$tag"
