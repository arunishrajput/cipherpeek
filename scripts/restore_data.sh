#!/usr/bin/env bash
# Restore every dataset `make eval` reads from its GitHub release (configs/results.yaml ->
# clean_room.releases): download into data/archives/, then `cipherpeek data unpack` (verifies each
# archive's sha256, never overwrites a different file, merges index lines). Re-running is a no-op.
# Needs `gh auth login` with access to the repository.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/archives
releases=$(uv run python -c '
from cipherpeek.common.config import load_yaml
print(" ".join(load_yaml("results")["clean_room"]["releases"]))')
for tag in $releases; do
  echo "== $tag"
  gh release download "$tag" -D data/archives --skip-existing
done
for archive in data/archives/*.tar.zst; do
  uv run cipherpeek data unpack "$archive"
done
echo "== restored: $(wc -l < data/index.jsonl) index lines"
