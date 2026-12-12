#!/usr/bin/env bash
# Entrypoint for the client and exit containers: make packet sizes on tunnelnet realistic
# (offloads off), then exec the real command so it receives signals directly (tini is PID 1).
set -euo pipefail
"$(dirname "$0")/disable_offloads.sh" "${TUNNEL_SUBNET:?TUNNEL_SUBNET must be set}"
exec "$@"
