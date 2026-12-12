# CipherPeek base image: Python 3.12 + the capture/network tools used by client, exit and observer.
# Phase 0 holds tools only; later phases add the cipherpeek package on top.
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

CMD ["sleep", "infinity"]
