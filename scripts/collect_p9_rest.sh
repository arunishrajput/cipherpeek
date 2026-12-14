#!/usr/bin/env bash
# Phase 9: the rest of the Mode 2 collection after the primary point, unattended, in order:
#   1. secondary point K2-P4-D500-q0.9 (m2-8a00befa), reduced: 3 rounds x 4 visits, monitored only
#   2. secondary point K6-P4-D500-q1   (m2-3425320e), reduced: 3 rounds x 4 visits, monitored only
#   3. the interleaved overhead run (task 9.5b): m0 / m1-62992b9a / m2-794bb4c0, 3 rounds x 3 visits
# Each step is resumable (re-run this script; finished slots are skipped). A step that ends with
# exit 2 (slots exhausted / a site blocked) does not stop the next one; its log says so.
#
#   caffeinate -i ./scripts/collect_p9_rest.sh > logs/collect-p9-rest.log 2>&1
#
# Nothing else may use the tunnel meanwhile (no make up, make test-int, live tests or judge visits).
set -u
cd "$(dirname "$0")/.."
ENV_TAG=${ENV_TAG:-home-wifi}
for tag in m2-8a00befa m2-3425320e; do
  echo "=== $tag (reduced: 3 rounds x 4 visits) ==="
  ./scripts/collect_resilient.sh --env "$ENV_TAG" --mode-tag "$tag" --rounds 3 --visits 4 \
    --unmonitored-visits 0
  echo "=== $tag exited $? ==="
done
echo "=== overhead (m0, m1-62992b9a, m2-794bb4c0; 3 rounds x 3 visits per mode) ==="
# The same retry rule as collect_resilient.sh: 0 = done, 2 = needs a human, else retry.
for attempt in 1 2 3 4 5; do
  uv run cipherpeek collect overhead --env "$ENV_TAG" --modes m0,m1-62992b9a,m2-794bb4c0 \
    --rounds 3 --visits 3
  rc=$?
  if [ "$rc" -eq 0 ] || [ "$rc" -eq 2 ]; then break; fi
  echo "overhead exited $rc (attempt $attempt/5); retrying in 60s" >&2
  sleep 60
done
echo "=== overhead exited $rc ==="
echo "=== P9 collection finished ==="
