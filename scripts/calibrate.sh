#!/usr/bin/env bash
# Venue calibration (task 11.4, `make calibrate ENV=<venue>`): collect a small set per demo mode
# on this network (sizes in configs/calibration.yaml), then evaluate on its held-out round and
# register the calibrated models (`cipherpeek calibrate fit`). Resumable: re-run the same command
# and finished slots are skipped. Nothing else may use the tunnel meanwhile (no judge visits,
# no preflight, no make up).
#
#   caffeinate -i ./scripts/calibrate.sh <env> [--collect-only] > logs/calibrate-<env>.log 2>&1
set -u
cd "$(dirname "$0")/.."
env_tag="${1:?usage: scripts/calibrate.sh <env> [--collect-only]}"
shift
read -r rounds visits unmon modes < <(uv run python -c '
from cipherpeek.common.config import load_yaml
c = load_yaml("calibration")["collect"]
print(c["rounds"], c["visits"], c["unmonitored_visits"], " ".join(c["modes"]))')
echo "=== calibration collection on '$env_tag': $modes; $rounds rounds x $visits visits (+$unmon background) ==="
for tag in $modes; do
  echo "=== $tag start $(date -u +%FT%TZ) ==="
  ./scripts/collect_resilient.sh --env "$env_tag" --mode-tag "$tag" --rounds "$rounds" \
    --visits "$visits" --unmonitored-visits "$unmon"
  echo "=== $tag exited $? at $(date -u +%FT%TZ) ==="
done
curl -s -XPUT 127.0.0.1:7001/mode -H 'content-type: application/json' -d '{"mode":0}' >/dev/null
echo "=== tunnel back to Mode 0 ==="
if [ "${1:-}" = "--collect-only" ]; then exit 0; fi
uv run cipherpeek calibrate fit --env "$env_tag"
