"""Leak check (task 3.7, FR-C6, DATASET.md §6): nothing leaves the browser except through the
tunnel's SOCKS proxy.

Runs the shared launcher with `--log-net-log` for an idle browser (no navigation) and for one
visit per site, parses each net-log and asserts:

  * every TCP connect goes to the SOCKS proxy (no direct sockets);
  * no QUIC session and no UDP datagram is ever sent (UDP `connect()` calls that only pick a route,
    such as Chromium's IPv6 reachability probe, are counted separately: they send nothing);
  * the host never runs a DNS lookup (no system/DNS resolver task, DNS transaction or DoH request);
  * the idle browser makes no request at all.

Requests are also tallied by Chromium traffic annotation (named by recomputing Chromium's hash of
the annotation id), which shows browser-initiated requests a flag should still disable.

Net-logs contain hostnames: they live in a temporary directory and are deleted after parsing. The
results file holds counts, annotation names and site labels only. `--show-hosts` prints non-page
request hosts and non-proxy addresses to the terminal for debugging; they are never written.
"""

import json
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError

from cipherpeek.collector.config import Site
from cipherpeek.collector.run import Session
from cipherpeek.collector.visit import nav_error_code
from cipherpeek.common.provenance import git_sha, utc_now, write_json

# Chromium traffic-annotation ids (net/traffic_annotation). The page's own loads, plus requests
# Chrome makes *for* the page to the page's own hosts (any real Chrome makes them too).
PAGE_ANNOTATIONS = (
    "blink_resource_loader",
    "navigation_url_loader",
    "favicon_loader",
    "open_search",
    "web_app_manifest",
    "blink_extension_resource_loader",
    "reporting",  # Reporting API / CSP reports to endpoints the page itself names (P3: 2 sites)
)
# Browser-initiated background services worth naming if they ever show up.
BACKGROUND_ANNOTATIONS = (
    "dns_over_https",
    "safe_browsing_v4_update",
    "safe_browsing_realtime_url_lookup",
    "network_time_component",
    "component_updater_utils",
    "cert_verifier_fetch",
    "preconnect",
    "optimization_guide_model",
    "variations_seed_request",
    "url_fetcher_downloader",
    "chrome_variations_service",
    "autofill_query",
    "gaia_auth_list_accounts",
    "omnibox_suggest",
    "certificate_transparency_log_fetcher",
)
DNS_EVENTS = ("HOST_RESOLVER_SYSTEM_TASK", "HOST_RESOLVER_DNS_TASK")
DNS_SOURCES = ("DNS_TRANSACTION", "DNS_OVER_HTTPS")
TCP_EVENTS = ("TCP_CONNECT_ATTEMPT", "TCP_CONNECT")
# Chromium 160 logs the SOCKS5 handshake as SOCKS5_CONNECT on the SOCKET source.
SOCKS_EVENTS = ("SOCKS5_CONNECT", "SOCKS_CONNECT")


def annotation_hash(unique_id: str) -> int:
    """Chromium's COMPUTE_NETWORK_TRAFFIC_ANNOTATION_ID_HASH (recursive_hash, mod 138003713)."""
    value = ord(unique_id[0])
    for ch in unique_id[1:]:
        value = (value * 31 + ord(ch)) % 138003713
    return value


ANNOTATION_NAMES = {annotation_hash(n): n for n in (*PAGE_ANNOTATIONS, *BACKGROUND_ANNOTATIONS)}


@dataclass
class NetlogCounts:
    tcp_connects_proxy: int = 0
    tcp_connects_other: int = 0
    socks_handshakes: int = 0  # distinct sockets that ran a SOCKS5 handshake
    quic_sessions: int = 0
    udp_datagrams_sent: int = 0
    udp_route_probes: int = 0
    host_dns_lookups: int = 0
    requests: Counter = field(default_factory=Counter)  # annotation name -> count
    debug_hosts: Counter = field(default_factory=Counter)  # NEVER written to results

    @property
    def requests_total(self) -> int:
        return sum(self.requests.values())

    @property
    def non_page_requests(self) -> dict[str, int]:
        return {k: v for k, v in self.requests.items() if k not in PAGE_ANNOTATIONS}

    def add(self, other: "NetlogCounts") -> None:
        for name in (
            "tcp_connects_proxy",
            "tcp_connects_other",
            "socks_handshakes",
            "quic_sessions",
            "udp_datagrams_sent",
            "udp_route_probes",
            "host_dns_lookups",
        ):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        self.requests.update(other.requests)
        self.debug_hosts.update(other.debug_hosts)

    def as_dict(self) -> dict[str, Any]:
        return {
            "tcp_connects_proxy": self.tcp_connects_proxy,
            "tcp_connects_other": self.tcp_connects_other,
            "socks_handshakes": self.socks_handshakes,
            "quic_sessions": self.quic_sessions,
            "udp_datagrams_sent": self.udp_datagrams_sent,
            "udp_route_probes": self.udp_route_probes,
            "host_dns_lookups": self.host_dns_lookups,
            "requests_total": self.requests_total,
            "requests_by_annotation": dict(sorted(self.requests.items())),
            "non_page_requests": dict(sorted(self.non_page_requests.items())),
        }


def load_netlog(path: Path) -> dict[str, Any]:
    """Parse a net-log file; repairs the missing trailer of a log cut short by a crash."""
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return json.loads(text.rstrip().rstrip(",") + "]}")


def parse_netlog(log: dict[str, Any], proxy: str) -> NetlogCounts:
    """Count connections and requests in a net-log. `proxy` is "host:port" of the SOCKS proxy."""
    consts = log["constants"]
    etype = {v: k for k, v in consts["logEventTypes"].items()}
    stype = {v: k for k, v in consts["logSourceType"].items()}
    c = NetlogCounts()
    quic: set[int] = set()
    socks: set[int] = set()
    dns_sources: set[int] = set()
    for e in log.get("events", []):
        ev = etype.get(e.get("type"), "")
        src = e.get("source", {})
        st = stype.get(src.get("type"), "")
        p = e.get("params") or {}
        if st == "QUIC_SESSION":
            quic.add(src.get("id"))
        if ev in SOCKS_EVENTS:
            socks.add(src.get("id"))
        if st in DNS_SOURCES:
            dns_sources.add(src.get("id"))
        if ev in DNS_EVENTS:
            c.host_dns_lookups += 1
        elif ev in TCP_EVENTS:
            addrs = [p["address"]] if "address" in p else list(p.get("address_list") or [])
            for a in addrs if ev == "TCP_CONNECT_ATTEMPT" else []:
                if a == proxy:
                    c.tcp_connects_proxy += 1
                else:
                    c.tcp_connects_other += 1
                    c.debug_hosts[f"tcp {a}"] += 1
        elif ev == "UDP_BYTES_SENT":
            c.udp_datagrams_sent += 1
        elif ev == "UDP_CONNECT" and "address" in p:
            c.udp_route_probes += 1
        elif ev == "REQUEST_ALIVE" and "traffic_annotation" in p:
            h = int(p["traffic_annotation"])
            name = ANNOTATION_NAMES.get(h, f"annotation#{h}")
            c.requests[name] += 1
            if name not in PAGE_ANNOTATIONS and p.get("url"):
                c.debug_hosts[f"{name} {urlsplit(p['url']).hostname}"] += 1
    c.socks_handshakes = len(socks)
    c.quic_sessions = len(quic)
    c.host_dns_lookups += len(dns_sources)
    return c


def violations(total: NetlogCounts, idle: NetlogCounts) -> list[str]:
    out = []
    for name in ("tcp_connects_other", "quic_sessions", "udp_datagrams_sent", "host_dns_lookups"):
        for label, counts in (("visits", total), ("idle", idle)):
            if getattr(counts, name):
                out.append(f"{label}: {name} = {getattr(counts, name)}")
    if idle.requests_total:
        out.append(f"idle browser made {idle.requests_total} requests")
    if total.socks_handshakes == 0 or total.tcp_connects_proxy == 0:
        out.append(
            "no SOCKS handshake or proxy connect seen: the visits did not exercise the tunnel, "
            "or the parser misreads this Chromium's net-log"
        )
    return out


def run_leakcheck(s: Session, sites: list[Site], out: Path, show_hosts: bool) -> dict[str, Any]:
    cfg = s.cfg.leakcheck
    proxy = urlsplit(s.cfg.endpoints.socks_proxy).netloc
    pre = s.launcher.preflight_result
    assert pre is not None
    per_site, total = [], NetlogCounts()
    with tempfile.TemporaryDirectory(prefix="cpk-netlog-") as tmp:

        def netlog_args(name: str) -> tuple[Path, list[str]]:
            path = Path(tmp) / f"{name}.netlog.json"
            return path, [f"--log-net-log={path}", f"--net-log-capture-mode={cfg.capture_mode}"]

        path, args = netlog_args("idle")
        with s.launcher.launch(args):
            time.sleep(cfg.idle_s)
        idle = parse_netlog(load_netlog(path), proxy)
        for site in sites:
            path, args = netlog_args(site.id)
            error = None
            with s.launcher.launch(args) as ctx:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                try:
                    page.goto(site.url, wait_until="load", timeout=s.cfg.visit.nav_timeout_s * 1e3)
                except PlaywrightError as exc:
                    error = nav_error_code(exc)
                time.sleep(cfg.dwell_s)
            counts = parse_netlog(load_netlog(path), proxy)
            total.add(counts)
            per_site.append({"site_id": site.id, "nav_error": error, **counts.as_dict()})
    if show_hosts:
        print("debug (not saved): non-page requests and non-proxy sockets")
        for k, v in sorted((idle.debug_hosts + total.debug_hosts).items()):
            print(f"  {v:4d}  {k}")
    bad = violations(total, idle)
    result = {
        "experiment": "phase3-leakcheck",
        "label": "LIVE",
        "created_at": utc_now(),
        "git_sha": git_sha(),
        "verdict": "PASS" if not bad else "FAIL",
        "violations": bad,
        "versions": {"chromium": pre.chromium_version, "collector_version": s.collector_version},
        "protocol": {
            "idle_browser_s": cfg.idle_s,
            "dwell_after_load_s": cfg.dwell_s,
            "net_log_capture_mode": cfg.capture_mode,
            "visits": len(sites),
            "netlogs": "temporary directory, deleted after parsing",
            "rules": [
                "every TCP connect goes to the SOCKS proxy",
                "no QUIC session, no UDP datagram sent",
                "no host DNS lookup (system/DNS task, DNS transaction, DoH)",
                "the idle browser makes no request",
            ],
            "udp_route_probes": "UDP connect() without datagrams (Chromium's IPv6 reachability "
            "probe): sends nothing, counted for transparency",
        },
        "preflight": pre.as_dict(),
        "visits_loaded": sum(1 for x in per_site if x["nav_error"] is None),
        "idle": idle.as_dict(),
        "total": total.as_dict(),
        "per_site": per_site,
    }
    write_json(out, result)
    return result
