"""Net-log parsing for the leak check (DATASET.md §6), on synthetic logs in Chromium's format."""

import json
from pathlib import Path

from cipherpeek.collector.leakcheck import (
    ANNOTATION_NAMES,
    annotation_hash,
    load_netlog,
    parse_netlog,
    violations,
)

PROXY = "127.0.0.1:1080"
EVENT_TYPES = [
    "TCP_CONNECT",
    "TCP_CONNECT_ATTEMPT",
    "UDP_CONNECT",
    "UDP_BYTES_SENT",
    "REQUEST_ALIVE",
    "HOST_RESOLVER_SYSTEM_TASK",
    "HOST_RESOLVER_DNS_TASK",
    "HOST_RESOLVER_MANAGER_REQUEST",
    "SOCKET_ALIVE",
    "QUIC_SESSION",
    "SOCKS5_CONNECT",
]
SOURCE_TYPES = [
    "NONE",
    "URL_REQUEST",
    "SOCKET",
    "SOCKS_CONNECT_JOB",
    "UDP_SOCKET",
    "QUIC_SESSION",
    "DNS_TRANSACTION",
    "DNS_OVER_HTTPS",
]


def netlog(*events: tuple[str, str, int, dict]) -> dict:
    et = {n: i for i, n in enumerate(EVENT_TYPES)}
    st = {n: i for i, n in enumerate(SOURCE_TYPES)}
    return {
        "constants": {"logEventTypes": et, "logSourceType": st},
        "events": [
            {"type": et[e], "source": {"id": sid, "type": st[s]}, "phase": 1, "params": p}
            for e, s, sid, p in events
        ],
    }


def req(sid: int, name: str, url: str = "https://x.example/") -> tuple:
    return (
        "REQUEST_ALIVE",
        "URL_REQUEST",
        sid,
        {"traffic_annotation": annotation_hash(name), "url": url},
    )


def test_annotation_hash_matches_chromium() -> None:
    # Values seen in real Chromium 160 net-logs during P3.
    assert annotation_hash("blink_resource_loader") == 101845102
    assert annotation_hash("navigation_url_loader") == 63171670
    assert annotation_hash("favicon_loader") == 112189210
    assert annotation_hash("open_search") == 107267424
    assert annotation_hash("dns_over_https") == 79895226
    assert ANNOTATION_NAMES[79895226] == "dns_over_https"
    assert ANNOTATION_NAMES[109891200] == "reporting"  # seen on two sites in P3


def test_a_clean_visit() -> None:
    log = netlog(
        ("TCP_CONNECT_ATTEMPT", "SOCKET", 1, {"address": PROXY}),
        ("TCP_CONNECT", "SOCKET", 1, {"address_list": [PROXY]}),  # not double counted
        ("SOCKS5_CONNECT", "SOCKET", 1, {}),  # begin + end of one handshake
        ("SOCKS5_CONNECT", "SOCKET", 1, {}),
        ("UDP_CONNECT", "UDP_SOCKET", 3, {"address": "[2001:db8::1]:443"}),  # route probe
        ("HOST_RESOLVER_MANAGER_REQUEST", "NONE", 4, {"host": "https://~notfound"}),
        req(5, "navigation_url_loader"),
        req(6, "blink_resource_loader"),
        req(7, "favicon_loader"),
    )
    c = parse_netlog(log, PROXY)
    assert (c.tcp_connects_proxy, c.tcp_connects_other) == (1, 0)
    assert c.socks_handshakes == 1
    assert c.udp_route_probes == 1 and c.udp_datagrams_sent == 0
    assert c.host_dns_lookups == 0 and c.quic_sessions == 0
    assert c.requests_total == 3 and c.non_page_requests == {}
    assert violations(c, parse_netlog(netlog(), PROXY)) == []


def test_leaks_are_counted_and_flagged() -> None:
    log = netlog(
        ("TCP_CONNECT_ATTEMPT", "SOCKET", 1, {"address": "93.184.215.14:443"}),
        ("UDP_BYTES_SENT", "UDP_SOCKET", 2, {}),
        ("QUIC_SESSION", "QUIC_SESSION", 3, {}),
        ("QUIC_SESSION", "QUIC_SESSION", 3, {}),
        ("HOST_RESOLVER_SYSTEM_TASK", "NONE", 4, {}),
        (
            "REQUEST_ALIVE",
            "DNS_OVER_HTTPS",
            5,
            {"traffic_annotation": annotation_hash("dns_over_https")},
        ),
        req(6, "safe_browsing_v4_update", "https://sb.example/"),
        ("REQUEST_ALIVE", "URL_REQUEST", 7, {"traffic_annotation": 12345}),
    )
    c = parse_netlog(log, PROXY)
    assert c.tcp_connects_other == 1 and c.tcp_connects_proxy == 0
    assert c.udp_datagrams_sent == 1 and c.quic_sessions == 1
    assert c.host_dns_lookups == 2  # one resolver task + one DoH source
    assert c.non_page_requests == {
        "annotation#12345": 1,
        "dns_over_https": 1,
        "safe_browsing_v4_update": 1,
    }
    found = violations(c, c)
    assert any("tcp_connects_other" in v for v in found)
    assert any("idle browser made 3 requests" in v for v in found)
    # Hosts are kept for terminal debugging only; they are not in the serialised counts.
    assert any("sb.example" in k for k in c.debug_hosts)
    assert "sb.example" not in json.dumps(c.as_dict())


def test_no_tunnel_use_or_parser_drift_is_a_violation() -> None:
    empty = parse_netlog(netlog(), PROXY)
    assert any("no SOCKS handshake" in v for v in violations(empty, empty))
    socks_only = parse_netlog(netlog(("SOCKS5_CONNECT", "SOCKET", 1, {})), PROXY)
    assert any("parser" in v for v in violations(socks_only, empty))


def test_truncated_netlog_is_repaired(tmp_path: Path) -> None:
    full = json.dumps(netlog(req(1, "blink_resource_loader")))
    cut = full[: full.rindex("]")] + ","  # crash: no trailer, dangling comma
    p = tmp_path / "x.netlog.json"
    p.write_text(cut)
    assert parse_netlog(load_netlog(p), PROXY).requests_total == 1
