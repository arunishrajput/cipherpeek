#!/usr/bin/env bash
# Turn off TSO/GSO/GRO on the interface that carries the tunnel subnet (ADR-003, P0 spike).
# Without this, captures on the Docker bridge show 64 KB "super-frames" instead of real
# MTU-sized packets (results/spike/mtu_offload.json). Fails loudly if it can't be done, because a
# tunnel with offloads on would produce meaningless packet sizes.
#
# Usage: disable_offloads.sh [subnet]    (default: $TUNNEL_SUBNET, e.g. 10.77.0.0/24)
# Needs: iproute2, ethtool, CAP_NET_ADMIN.
set -euo pipefail

subnet="${1:-${TUNNEL_SUBNET:-}}"
if [ -z "$subnet" ]; then
  echo "disable_offloads: pass the tunnel subnet or set TUNNEL_SUBNET" >&2
  exit 2
fi

# "10.77.0.0/24 dev eth1 proto kernel scope link src 10.77.0.10" -> eth1
iface="$(ip -4 route show to exact "$subnet" \
  | awk '{for (i = 1; i < NF; i++) if ($i == "dev") { print $(i + 1); exit }}')"
if [ -z "$iface" ]; then
  echo "disable_offloads: no interface has a route for $subnet" >&2
  exit 1
fi

ethtool -K "$iface" tso off gso off gro off

features="$(ethtool -k "$iface")"
for feature in tcp-segmentation-offload generic-segmentation-offload generic-receive-offload; do
  line="$(grep "^$feature:" <<<"$features" || true)"
  case "$line" in
    *": off"*) ;;
    *) echo "disable_offloads: $iface still reports '$line'" >&2; exit 1 ;;
  esac
done
echo "disable_offloads: $iface ($subnet): tso, gso, gro off"
