"""Schema for `configs/tunnel.yaml`. Fields have no defaults: the YAML file is the only source of
tunables, and a missing or misspelled key is an error."""

from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, PositiveInt

from cipherpeek.common.config import load_yaml

TLS_MAX_PLAINTEXT = 2**14  # RFC 8446 §5.1: max TLSPlaintext.length


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NetworkConfig(_Strict):
    tunnel_subnet: IPv4Network
    client_ip: IPv4Address
    exit_ip: IPv4Address
    mtu: PositiveInt
    ip_header_bytes: PositiveInt
    tcp_header_bytes: PositiveInt
    tcp_options_bytes: int = Field(ge=0)
    tls_record_overhead_bytes: PositiveInt

    @property
    def mss(self) -> int:
        return self.mtu - self.ip_header_bytes - self.tcp_header_bytes - self.tcp_options_bytes

    @property
    def max_shaped_frame(self) -> int:
        """Largest frame whose TLS record fits in one TCP segment (ARCHITECTURE §5)."""
        return self.mss - self.tls_record_overhead_bytes


class FramingConfig(_Strict):
    max_frame_bytes: int = Field(gt=0, le=TLS_MAX_PLAINTEXT)


class ExitConfig(_Strict):
    tunnel_port: int = Field(ge=0, le=65535)
    stats_host: str
    stats_port: int = Field(ge=0, le=65535)
    tls_handshake_timeout_s: PositiveFloat
    connect_timeout_s: PositiveFloat
    happy_eyeballs_delay_s: PositiveFloat


class ClientConfig(_Strict):
    socks_host: str
    socks_port: int = Field(ge=0, le=65535)
    control_host: str
    control_port: int = Field(ge=0, le=65535)
    socks_handshake_timeout_s: PositiveFloat
    open_timeout_s: PositiveFloat
    tunnel_wait_s: PositiveFloat
    tunnel_connect_timeout_s: PositiveFloat
    reconnect_initial_s: PositiveFloat
    reconnect_max_s: PositiveFloat


class FlowConfig(_Strict):
    initial_window_bytes: PositiveInt
    window_update_ratio: float = Field(gt=0, le=1)

    @property
    def update_threshold(self) -> int:
        return max(1, int(self.initial_window_bytes * self.window_update_ratio))


class KeepaliveConfig(_Strict):
    idle_s: PositiveInt
    interval_s: PositiveInt
    count: PositiveInt


class CertsConfig(_Strict):
    dir: Path
    common_name: str
    validity_days: PositiveInt


class TunnelConfig(_Strict):
    network: NetworkConfig
    framing: FramingConfig
    exit: ExitConfig
    client: ClientConfig
    flow: FlowConfig
    keepalive: KeepaliveConfig
    certs: CertsConfig


def load_tunnel_config(path: str | Path | None = None) -> TunnelConfig:
    return TunnelConfig.model_validate(load_yaml(path or "tunnel"))
