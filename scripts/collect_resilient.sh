#!/usr/bin/env bash
# Run `cipherpeek collect run` unattended for hours (Phase 3 task 3.9 and later collections).
#
# `collect run` resumes from data/index.jsonl, so re-running it never repeats finished slots. It
# stops with an error only when the stack stayed unhealthy past visit.infra_wait_max_s; this
# wrapper then waits and re-runs it, up to CPK_RETRIES times (default 5). Exit code 0 (all done)
# and 2 (some slots exhausted their attempts or a site was blocked: needs a human) end the loop.
#
#   caffeinate -i ./scripts/collect_resilient.sh --mode-tag m0 --rounds 5 --visits 6 \
#       --unmonitored-visits 2 --env home-wifi > logs/collect-m0.log 2>&1
set -u
retries="${CPK_RETRIES:-5}"
pause="${CPK_RETRY_PAUSE_S:-60}"
for attempt in $(seq 1 "$retries"); do
  uv run cipherpeek collect run "$@"
  rc=$?
  if [ "$rc" -eq 0 ] || [ "$rc" -eq 2 ]; then
    exit "$rc"
  fi
  echo "collect_resilient: collect run exited $rc (attempt $attempt/$retries); retrying in ${pause}s" >&2
  sleep "$pause"
done
echo "collect_resilient: giving up after $retries attempts" >&2
exit 1
