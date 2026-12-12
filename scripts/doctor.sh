#!/usr/bin/env bash
# CipherPeek toolchain doctor: prints a PASS/FAIL table and exits non-zero on any FAIL.
# Thresholds can be overridden through the environment (defaults follow docs/SETUP.md §3A).
set -u

MIN_DOCKER_CPUS="${MIN_DOCKER_CPUS:-6}"
# Docker Desktop reports slightly less than the configured memory (the VM kernel keeps some),
# so an "8 GB" setting shows up as ~7.6 GiB in `docker info`.
MIN_DOCKER_MEM_GIB="${MIN_DOCKER_MEM_GIB:-7.5}"
MIN_FREE_DISK_GB="${MIN_FREE_DISK_GB:-20}"
PYTHON_VERSION="${PYTHON_VERSION:-3.12}"

fails=0
row() { # status, check, detail
  printf '%-5s  %-28s %s\n' "$1" "$2" "$3"
  [ "$1" = "FAIL" ] && fails=$((fails + 1))
  return 0
}
have() { command -v "$1" >/dev/null 2>&1; }

printf '%-5s  %-28s %s\n' "STAT" "CHECK" "DETAIL"
printf '%-5s  %-28s %s\n' "----" "-----" "------"

if have git; then row PASS "git" "$(git --version | awk '{print $3}')"; else row FAIL "git" "not installed"; fi

if have gh && gh auth status >/dev/null 2>&1; then
  row PASS "gh auth" "$(gh --version | head -1 | awk '{print $3}'), logged in"
else
  row FAIL "gh auth" "gh missing or not logged in (docs/SETUP.md §3C)"
fi

if have uv; then row PASS "uv" "$(uv --version | awk '{print $2}')"; else row FAIL "uv" "not installed"; fi

if have uv && py="$(uv python find "$PYTHON_VERSION" 2>/dev/null)"; then
  row PASS "python $PYTHON_VERSION (uv)" "$("$py" --version 2>&1 | awk '{print $2}')"
else
  row FAIL "python $PYTHON_VERSION (uv)" "run: uv python install $PYTHON_VERSION"
fi

docker_ok=0
if have docker && docker info >/dev/null 2>&1; then
  docker_ok=1
  row PASS "docker daemon" "engine $(docker info --format '{{.ServerVersion}}')"
else
  row FAIL "docker daemon" "not running (docs/SETUP.md §3A)"
fi

if have docker && cv="$(docker compose version --short 2>/dev/null)" && [ "${cv%%.*}" -ge 2 ] 2>/dev/null; then
  row PASS "docker compose v2" "$cv"
else
  row FAIL "docker compose v2" "missing or older than v2"
fi

if [ "$docker_ok" = 1 ]; then
  cpus="$(docker info --format '{{.NCPU}}')"
  mem_bytes="$(docker info --format '{{.MemTotal}}')"
  mem_gib="$(awk -v b="$mem_bytes" 'BEGIN{printf "%.1f", b/1073741824}')"
  if [ "$cpus" -ge "$MIN_DOCKER_CPUS" ]; then
    row PASS "docker CPUs" "$cpus (min $MIN_DOCKER_CPUS)"
  else
    row FAIL "docker CPUs" "$cpus (min $MIN_DOCKER_CPUS, docs/SETUP.md §3A)"
  fi
  if awk -v m="$mem_gib" -v t="$MIN_DOCKER_MEM_GIB" 'BEGIN{exit !(m>=t)}'; then
    row PASS "docker memory" "${mem_gib} GiB (min $MIN_DOCKER_MEM_GIB)"
  else
    row FAIL "docker memory" "${mem_gib} GiB (min $MIN_DOCKER_MEM_GIB, docs/SETUP.md §3A)"
  fi
else
  row FAIL "docker resources" "daemon not running"
fi

if have tshark; then
  row PASS "tshark" "$(tshark --version 2>/dev/null | head -1 | awk '{print $3}')"
else
  row FAIL "tshark" "not installed (brew install wireshark)"
fi

if have node && have npm; then
  row PASS "node / npm" "$(node --version) / $(npm --version)"
else
  row FAIL "node / npm" "not installed (brew install node)"
fi

free_gb="$(df -Pk . | awk 'NR==2{printf "%d", $4/1000000}')"
if [ "$free_gb" -ge "$MIN_FREE_DISK_GB" ]; then
  row PASS "free disk" "${free_gb} GB (min $MIN_FREE_DISK_GB)"
else
  row FAIL "free disk" "${free_gb} GB (min $MIN_FREE_DISK_GB)"
fi

echo
if [ "$fails" -eq 0 ]; then
  echo "doctor: all checks PASS"
else
  echo "doctor: $fails check(s) FAIL"
  exit 1
fi
