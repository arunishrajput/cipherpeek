#!/usr/bin/env bash
# Phase 0 MTU/offload feasibility spike (docs/BUILD_PLAN.md task 0.8, ADR-003).
#
# Two containers (a, b) on an internal MTU-1500 Docker bridge. For each offload condition it runs
# iperf3 b->a and a->b while tshark on a's interface records frame.len, tcp.len and the TCP source
# port (used only to tell the two directions apart). Only per-packet length numbers leave the
# container: no pcaps are written and the temporary CSVs are deleted on exit.
#
# Output: results/spike/mtu_offload.json and results/spike/README.md
# Env: SPIKE_IPERF_SECONDS (default 5), SPIKE_EXTRA_OFFLOADS=1 adds a third condition that also
#      disables sg / tx-checksumming / rx-gro-hw (the BUILD_PLAN fallback).
set -euo pipefail

cd "$(dirname "$0")/.."

COMPOSE=(docker compose -f deploy/spike/compose.yaml)
IFACE="eth0"
PORT="5201"
DURATION="${SPIKE_IPERF_SECONDS:-5}"
TSHARK_FLUSH_POLLS=360   # x 0.5 s: up to 3 minutes for tshark to drain its backlog
OUT_DIR="results/spike"
WORK="$(mktemp -d)"

cleanup() {
  "${COMPOSE[@]}" down --timeout 2 >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

log() { printf '[spike] %s\n' "$*"; }
in_a() { "${COMPOSE[@]}" exec -T a "$@"; }
in_b() { "${COMPOSE[@]}" exec -T b "$@"; }

log "building cipherpeek/base:dev"
docker build -q -t cipherpeek/base:dev -f deploy/docker/base.Dockerfile deploy/docker >/dev/null

log "starting containers"
"${COMPOSE[@]}" up -d --wait >/dev/null 2>&1
in_a iperf3 -s -D

{
  echo "docker_engine=$(docker info --format '{{.ServerVersion}}')"
  echo "kernel=$(in_a uname -r)"
  echo "mtu_a=$(in_a cat /sys/class/net/$IFACE/mtu)"
  echo "mtu_b=$(in_b cat /sys/class/net/$IFACE/mtu)"
  echo "iperf_seconds=$DURATION"
  echo "iface=$IFACE"
} >"$WORK/env.txt"

conditions=(offloads_default offloads_off)
[ "${SPIKE_EXTRA_OFFLOADS:-0}" = 1 ] && conditions+=(offloads_off_extra)

for cond in "${conditions[@]}"; do
  case "$cond" in
    offloads_off)
      for c in a b; do "${COMPOSE[@]}" exec -T "$c" ethtool -K "$IFACE" tso off gso off gro off; done ;;
    offloads_off_extra)
      for c in a b; do
        "${COMPOSE[@]}" exec -T "$c" ethtool -K "$IFACE" sg off tx off rx-gro-hw off 2>/dev/null || true
      done ;;
  esac
  for c in a b; do "${COMPOSE[@]}" exec -T "$c" ethtool -k "$IFACE" >"$WORK/$cond.ethtool.$c.txt"; done

  for run in b_to_a a_to_b; do
    reverse=""
    [ "$run" = a_to_b ] && reverse="-R"   # -R: server (a) sends, client (b) receives
    log "$cond / $run: capturing on a:$IFACE during a ${DURATION}s iperf3 run"

    "${COMPOSE[@]}" exec -d a sh -c \
      "tshark -i $IFACE -n -l -s 96 -f 'tcp port $PORT' -T fields -E separator=, \
         -e frame.len -e tcp.len -e tcp.srcport >/tmp/cap.csv 2>/tmp/tshark.err"
    for _ in $(seq 1 50); do
      in_a grep -q "Capturing on" /tmp/tshark.err 2>/dev/null && break
      sleep 0.2
    done

    in_b iperf3 -c a -p "$PORT" -t "$DURATION" $reverse -J >"$WORK/$cond.$run.iperf.json"

    # tshark keeps dissecting its backlog after SIGINT; wait for its final summary line so the
    # CSV is complete before copying it out.
    in_a pkill -INT -x tshark || true
    for _ in $(seq 1 "$TSHARK_FLUSH_POLLS"); do
      in_a grep -q "packets\? captured" /tmp/tshark.err 2>/dev/null && break
      sleep 0.5
    done
    in_a grep -q "packets\? captured" /tmp/tshark.err || { log "tshark did not finish"; exit 1; }

    "${COMPOSE[@]}" cp a:/tmp/cap.csv "$WORK/$cond.$run.csv" >/dev/null 2>&1
    "${COMPOSE[@]}" cp a:/tmp/tshark.err "$WORK/$cond.$run.tshark.txt" >/dev/null 2>&1
    # tshark's live capture also leaves a temporary pcapng in /tmp: delete it too.
    in_a sh -c 'rm -f /tmp/cap.csv /tmp/tshark.err /tmp/wireshark_*.pcapng'
  done
done

log "writing $OUT_DIR"
mkdir -p "$OUT_DIR"
uv run python scripts/spike_mtu_report.py "$WORK" "$OUT_DIR" "$PORT" "${conditions[@]}"
