# CipherPeek base image: Python 3.12 + capture/network tools + the cipherpeek package.
# One image for client, exit and observer (and the test origin), each with its own command.
# Build context: the repo root (see .dockerignore, an allowlist: certs/ and data/ never enter it).
FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive

# Preseed the debconf prompts that would otherwise block a non-interactive install:
# tshark asks whether non-root users may capture, iperf3 asks whether to start a daemon.
RUN echo "wireshark-common wireshark-common/install-setuid boolean false" | debconf-set-selections \
 && echo "iperf3 iperf3/start_daemon boolean false" | debconf-set-selections \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      tshark tcpdump ethtool iproute2 iperf3 procps curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# uv pinned to the host version; it installs exactly what uv.lock says, into /app/.venv.
COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1

WORKDIR /app
# Dependencies first (cached until uv.lock changes), then the project itself.
# nvidia-nccl-cu13 (~200 MB) is xgboost's GPU multi-node library: useless on this CPU-only image.
ARG UV_SYNC="uv sync --frozen --no-dev --no-install-package nvidia-nccl-cu13"
COPY pyproject.toml uv.lock README.md .python-version ./
RUN $UV_SYNC --no-install-project
COPY src ./src
COPY configs ./configs
COPY scripts/net ./scripts/net
RUN $UV_SYNC && cipherpeek version

CMD ["sleep", "infinity"]
