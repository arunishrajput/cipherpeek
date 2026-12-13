#!/usr/bin/env bash
# Task 5.6 (ADR-011): headed (demo) vs headless (collection) browser parity, in ONE session.
#
# Rounds alternate between the headed demo browser and the headless collection browser in a
# counterbalanced order (H L L H H L for 3 pairs), so a difference between the two shows the
# browser mode, not drift since the m0 collection (both halves see the same network and sites).
# Every monitored site gets 1 visit per round; lines are kind=parity, mode tag parity-m0, and
# record the browser mode (`headless`). They are never part of a training selection.
#
#   caffeinate -i ./scripts/collect_parity.sh > logs/collect-parity.log 2>&1
#
# Resumable: re-run the same command (each round skips slots that already have an OK trace).
# Nothing else may use the tunnel meanwhile (no other browser on :1080, no make test-int).
set -euo pipefail
ENV_TAG=${ENV_TAG:-home-wifi}
PATTERN=${PATTERN:-HLLHHL}
cd "$(dirname "$0")/.."
for ((i = 0; i < ${#PATTERN}; i++)); do
  round=$((i + 1))
  if [[ ${PATTERN:i:1} == H ]]; then mode=--headed; else mode=--no-headed; fi
  echo "=== parity round $round ($mode) ==="
  uv run cipherpeek collect run --env "$ENV_TAG" --mode-tag parity-m0 --kind parity "$mode" \
    --first-round "$round" --rounds 1 --visits 1 --unmonitored-visits 0
done
echo "=== parity collection finished ==="
