"""configs/collector.yaml + configs/sites.yaml: schema, sync with the tunnel/observer configs,
site-list rules (DATASET.md §12) and the collector version."""

from collections import Counter
from urllib.parse import urlsplit

import pytest
from pydantic import ValidationError

from cipherpeek.collector.config import (
    CollectorConfig,
    Site,
    SitesConfig,
    collector_version,
    load_collector_config,
    load_sites,
)
from cipherpeek.common.config import load_yaml
from cipherpeek.observer.config import load_observer_config
from cipherpeek.tunnel.config import load_tunnel_config

CFG = load_collector_config()
SITES = load_sites()


def test_endpoints_match_tunnel_and_observer_configs() -> None:
    tunnel, observer = load_tunnel_config(), load_observer_config()
    socks = urlsplit(CFG.endpoints.socks_proxy)
    assert socks.scheme == "socks5" and socks.hostname == "127.0.0.1"
    assert socks.port == tunnel.client.socks_port
    assert urlsplit(CFG.endpoints.client_api).port == tunnel.client.control_port
    assert urlsplit(CFG.endpoints.observer_api).port == observer.service.port
    assert urlsplit(CFG.endpoints.exit_api).port == tunnel.exit.stats_port


def test_idle_confirmation_matches_the_observer_drain_margin() -> None:
    assert CFG.visit.idle_confirm_s == load_observer_config().service.tick_lag_s


def test_dwell_bound_outlasts_a_capped_trace() -> None:
    seg = load_observer_config().segmenter
    assert CFG.visit.dwell_max_s > seg.max_trace_s + seg.idle_gap_s


def test_sites_list_shape() -> None:
    monitored, unmonitored = SITES.by_kind("monitored"), SITES.by_kind("unmonitored")
    assert len(monitored) == 12  # FR-C5
    assert len(unmonitored) >= 5  # open-world needs >= 5 site-disjoint groups (EXPERIMENTS §2.3)
    # Look-alike groups of equal size, so Mode 2 anonymity sets split evenly.
    sizes = set(Counter(s.group_hint for s in monitored).values())
    assert len(sizes) == 1, f"monitored group sizes differ: {sizes}"


def test_site_ids_are_labels_not_hosts() -> None:
    for s in (*SITES.sites, *SITES.spares):
        assert "." not in s.id and s.id != s.host


@pytest.mark.parametrize("bad", ["python.org", "Python", "", "a" * 40, "x y"])
def test_site_id_validation(bad: str) -> None:
    with pytest.raises(ValidationError):
        Site(id=bad, url="https://example.org/", kind="monitored", group_hint="g", notes="")


@pytest.mark.parametrize("bad", ["http://example.org/", "https://example.org/?q=1", "example.org"])
def test_site_url_validation(bad: str) -> None:
    with pytest.raises(ValidationError):
        Site(id="ex", url=bad, kind="monitored", group_hint="g", notes="")


def test_duplicate_ids_or_hosts_are_rejected() -> None:
    a = {
        "id": "a",
        "url": "https://www.a.org/",
        "kind": "monitored",
        "group_hint": "g",
        "notes": "",
    }
    with pytest.raises(ValidationError, match="duplicate site ids"):
        SitesConfig.model_validate({"sites": [a], "spares": [{**a, "url": "https://b.org/"}]})
    with pytest.raises(ValidationError, match="duplicate site hosts"):
        SitesConfig.model_validate(
            {"sites": [a], "spares": [{**a, "id": "b", "url": "https://a.org/"}]}
        )


def test_final_host_rule() -> None:
    s = Site(
        id="ex",
        url="https://www.example.org/",
        kind="monitored",
        group_hint="g",
        notes="",
        final_hosts=("other.net",),
    )
    assert s.final_host_ok("https://www.example.org/en/")
    assert s.final_host_ok("https://example.org/")
    assert s.final_host_ok("https://about.example.org/")
    assert s.final_host_ok("https://other.net/x")
    assert not s.final_host_ok("https://example.org.evil.net/")
    assert not s.final_host_ok("https://notexample.org/")
    assert not s.final_host_ok("about:blank")


def test_managed_switches_cannot_be_set_in_args() -> None:
    raw = load_yaml("collector")
    for bad in ("--disable-features=X", "--proxy-server=socks5://x:1", "not-a-flag"):
        raw2 = {**raw, "browser": {**raw["browser"], "args": [*raw["browser"]["args"], bad]}}
        with pytest.raises(ValidationError):
            CollectorConfig.model_validate(raw2)


def test_collector_version_tracks_browser_visit_quality_only() -> None:
    raw = load_yaml("collector")
    base = collector_version(CollectorConfig.model_validate(raw))
    assert base == collector_version(CFG)
    flag = {**raw, "browser": {**raw["browser"], "args": [*raw["browser"]["args"], "--x-new"]}}
    assert collector_version(CollectorConfig.model_validate(flag)) != base
    probe = {**raw, "probe": {"visits": 9}}
    assert collector_version(CollectorConfig.model_validate(probe)) == base
