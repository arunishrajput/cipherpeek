#!/usr/bin/env bash
# Fallback ladder, rungs B and C without internet (task 11.2): turns the Mac's Wi-Fi OFF, shows
# that the live preflight fails at egress, runs rung B (Docker replay) and rung C (host-only
# replay, Docker stopped), then turns Wi-Fi back ON and restarts the stack. Needs the console
# running (`make console`) and the act playlists (`make playlists`). Run it only with the user's OK:
# it disconnects this Mac for a few minutes.
#
# Usage: scripts/ladder_offline.sh [wifi-device]     (default en0)
set -uo pipefail
dev="${1:-en0}"
cd "$(dirname "$0")/.."
log="logs/ladder-offline-$(date -u +%Y%m%dT%H%M%SZ).log"
mkdir -p logs
exec > >(tee "$log") 2>&1

wifi_on() {
  networksetup -setairportpower "$dev" on
  for _ in $(seq 1 60); do
    curl -s -m 3 -o /dev/null https://example.com/ && { echo "== internet back"; return 0; }
    sleep 2
  done
  echo "== WARNING: no internet 2 min after Wi-Fi on"
}
host_pid=""
cleanup() {
  [ -n "$host_pid" ] && kill "$host_pid" 2>/dev/null
  pkill -f "cipherpeek observer serve --source replay" 2>/dev/null
  echo "== restoring Wi-Fi"
  wifi_on
}
trap cleanup EXIT

echo "== $(date -u +%FT%TZ) Wi-Fi OFF ($dev)"
networksetup -setairportpower "$dev" off
sleep 3
if curl -s -m 5 -o /dev/null https://example.com/; then
  echo "== ABORT: still online (another uplink?); this test needs no internet"; exit 2
fi
echo "== confirmed: no internet"

echo; echo "== live preflight offline (expected: FAIL at egress, loads skipped)"
make preflight; echo "rc=$?"

echo; echo "== make up while offline (informational: a build needs the registry)"
make up >/dev/null 2>&1; echo "make up rc=$?"

echo; echo "== RUNG B: Docker replay without internet"
make down >/dev/null 2>&1
make up-offline 2>&1 | tail -3; echo "make up-offline rc=${PIPESTATUS[0]}"
make preflight PROFILE=replay; echo "rung B preflight rc=$?"

echo; echo "== RUNG C: host-only replay, Docker stopped"
make down >/dev/null 2>&1
uv run cipherpeek observer serve --source replay --playlist data/playlists/act1.json \
  > logs/replay-host-offline.log 2>&1 &
host_pid=$!
sleep 10
make preflight PROFILE=host; echo "rung C preflight rc=$?"
kill "$host_pid"; host_pid=""
sleep 2

echo; echo "== back online"
trap - EXIT
cleanup
make up 2>&1 | tail -2
echo "== done; full log $log"
