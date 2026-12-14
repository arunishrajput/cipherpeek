"""configs/tunnel.yaml loads strictly, and deploy/compose.yaml agrees with it (Compose can't read
our YAML, so the addresses and ports are written twice)."""

from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from cipherpeek.common.config import load_yaml
from cipherpeek.common.paths import repo_root
from cipherpeek.observer.config import load_observer_config
from cipherpeek.tunnel.config import TunnelConfig, load_tunnel_config

CFG = load_tunnel_config()


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    return yaml.safe_load((repo_root() / "deploy" / "compose.yaml").read_text())


def test_unknown_or_missing_keys_are_errors() -> None:
    data = load_yaml("tunnel")
    data["client"]["sock_port"] = 1  # typo
    with pytest.raises(ValidationError):
        TunnelConfig.model_validate(data)
    data = load_yaml("tunnel")
    del data["flow"]["initial_window_bytes"]
    with pytest.raises(ValidationError):
        TunnelConfig.model_validate(data)


def test_tunnelnet_matches_config(compose: dict[str, Any]) -> None:
    net = compose["networks"]["tunnelnet"]
    assert net["internal"] is True
    assert int(net["driver_opts"]["com.docker.network.driver.mtu"]) == CFG.network.mtu
    assert net["ipam"]["config"][0]["subnet"] == str(CFG.network.tunnel_subnet)
    svc = compose["services"]
    assert svc["client"]["networks"]["tunnelnet"]["ipv4_address"] == str(CFG.network.client_ip)
    assert svc["exit"]["networks"]["tunnelnet"]["ipv4_address"] == str(CFG.network.exit_ip)
    for name in ("client", "exit"):
        assert svc[name]["environment"]["TUNNEL_SUBNET"] == str(CFG.network.tunnel_subnet)
        assert "NET_ADMIN" in svc[name]["cap_add"]
    assert CFG.network.client_ip in CFG.network.tunnel_subnet
    assert CFG.network.exit_ip in CFG.network.tunnel_subnet


def test_only_the_tunnel_ends_are_on_tunnelnet(compose: dict[str, Any]) -> None:
    on_tunnelnet = {
        name for name, svc in compose["services"].items() if "tunnelnet" in svc.get("networks", {})
    }
    assert on_tunnelnet == {"client", "exit"}


def test_published_ports_match_config_and_bind_localhost(compose: dict[str, Any]) -> None:
    def published(service: str) -> set[int]:
        ports = compose["services"][service].get("ports", [])
        assert all(p.startswith("127.0.0.1:") for p in ports), ports
        return {int(p.split(":")[1]) for p in ports}

    observer_port = load_observer_config().service.port  # the observer shares the client netns
    assert published("client") == {CFG.client.socks_port, CFG.client.control_port, observer_port}
    assert published("observer") == set()
    assert published("exit") == {CFG.exit.stats_port}
    assert published("origin") == set()


def test_client_never_mounts_the_exit_key(compose: dict[str, Any]) -> None:
    def targets(service: str) -> set[str]:
        return {v["target"] for v in compose["services"][service]["volumes"]}

    books = "/app/artifacts/mode2"  # P9: the Mode 2 template books, read-only, at both ends
    assert targets("client") == {"/certs/exit.crt", "/certs/exit.fingerprint", books}
    assert targets("exit") == {"/certs/exit.crt", "/certs/exit.key", books}
    for service in ("client", "exit"):
        for v in compose["services"][service]["volumes"]:
            assert v["read_only"] is True
            if v["target"].startswith("/certs/"):
                assert v["bind"]["create_host_path"] is False  # missing certs fail, not mkdir
            else:  # missing books only make Mode 2 unavailable
                assert v["source"] == "../artifacts/mode2"


def test_window_threshold_is_positive() -> None:
    assert 0 < CFG.flow.update_threshold <= CFG.flow.initial_window_bytes
    assert CFG.client.open_timeout_s > CFG.exit.connect_timeout_s
