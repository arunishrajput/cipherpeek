"""configs/observer.yaml loads strictly and agrees with configs/tunnel.yaml and deploy/compose.yaml
(the observer may not import the tunnel package, so the tunnel addresses are written twice)."""

import pytest
import yaml
from pydantic import ValidationError

from cipherpeek.capture.config import CaptureConfig
from cipherpeek.common.config import load_yaml
from cipherpeek.common.paths import repo_root
from cipherpeek.observer.config import load_observer_config
from cipherpeek.tunnel.config import load_tunnel_config

TUNNEL = load_tunnel_config()


def capture_cfg() -> CaptureConfig:
    return CaptureConfig.model_validate(load_yaml("observer")["capture"])


def test_capture_section_matches_tunnel_config() -> None:
    cap = capture_cfg()
    assert cap.tunnel_subnet == TUNNEL.network.tunnel_subnet
    assert cap.client_ip == TUNNEL.network.client_ip
    assert cap.exit_ip == TUNNEL.network.exit_ip
    assert cap.tunnel_port == TUNNEL.exit.tunnel_port


def test_capture_section_is_strict() -> None:
    data = load_yaml("observer")["capture"]
    with pytest.raises(ValidationError):
        CaptureConfig.model_validate({**data, "snap_len": 96})  # typo
    with pytest.raises(ValidationError):
        CaptureConfig.model_validate({**data, "exit_ip": "192.0.2.1"})  # off tunnelnet
    without = dict(data)
    del without["snaplen"]
    with pytest.raises(ValidationError):
        CaptureConfig.model_validate(without)


def test_full_config_loads() -> None:
    cfg = load_observer_config()
    assert cfg.service.port == 7002
    assert cfg.capture == capture_cfg()


def test_compose_observer_service_shape() -> None:
    svc = yaml.safe_load((repo_root() / "deploy" / "compose.yaml").read_text())["services"]
    obs = svc["observer"]
    assert obs["network_mode"] == "service:client"  # shares the client netns; no own networks
    assert "networks" not in obs and "ports" not in obs
    assert set(obs["cap_add"]) == {"NET_RAW", "NET_ADMIN"}
    assert obs["read_only"] is True  # no capture file can be persisted anywhere but data/
    mounts = {v["target"]: v for v in obs["volumes"]}
    assert set(mounts) == {"/app/data", "/app/artifacts"}
    assert not mounts["/app/data"].get("read_only", False)
    assert mounts["/app/artifacts"]["read_only"] is True
    port = load_observer_config().service.port
    assert f"127.0.0.1:{port}:{port}" in svc["client"]["ports"]
    assert f"127.0.0.1:{port}/health" in " ".join(obs["healthcheck"]["test"])
