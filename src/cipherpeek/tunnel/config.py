"""Schema for `configs/tunnel.yaml`. Fields have no defaults: the YAML file is the only source of
tunables, and a missing or misspelled key is an error."""

from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, PositiveInt, model_validator

from cipherpeek.common.config import load_yaml

TLS_MAX_PLAINTEXT = 2**14  # RFC 8446 §5.1: max TLSPlaintext.length
FRAME_HEADER_BYTES = 10  # framing.HEADER_LEN (framing imports this module, so it is repeated here)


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


class Mode1Config(_Strict):
    """Mode 1 naive padding (ARCHITECTURE §6.3). Hashed into its config_id: keep it minimal."""

    buckets: tuple[int, ...] = Field(min_length=1)
    pad_rate_hz: PositiveFloat
    active_window_ms: PositiveInt

    @model_validator(mode="after")
    def _ascending(self) -> "Mode1Config":
        b = self.buckets
        if any(x <= FRAME_HEADER_BYTES for x in b) or list(b) != sorted(set(b)):
            raise ValueError(f"buckets must be strictly ascending and > {FRAME_HEADER_BYTES} B")
        return self


class Mode2LiveConfig(_Strict):
    """Mode 2 in the tunnel (ARCHITECTURE §6.6, ADR-017). The design and the per-point knobs live in
    `configs/mode2.yaml` and `configs/mode2_points.yaml`; the template books in `books_dir`."""

    points: str  # configs/ name (or path) of the operating points file; `primary` = the default
    books_dir: Path  # repo-relative; a point whose book file is missing is not available
    new_load_ms: PositiveInt  # a new page load (a new template) starts only after this much quiet


class ShapingConfig(_Strict):
    control_ack_timeout_s: PositiveFloat
    mode1: Mode1Config
    mode2: Mode2LiveConfig


class TunnelConfig(_Strict):
    network: NetworkConfig
    framing: FramingConfig
    exit: ExitConfig
    client: ClientConfig
    flow: FlowConfig
    keepalive: KeepaliveConfig
    certs: CertsConfig
    shaping: ShapingConfig

    @model_validator(mode="after")
    def _buckets_fit_one_packet(self) -> "TunnelConfig":
        top, limit = self.shaping.mode1.buckets[-1], self.network.max_shaped_frame
        if top > limit:
            raise ValueError(f"the largest Mode 1 bucket ({top} B) exceeds one packet ({limit} B)")
        return self


def load_tunnel_config(path: str | Path | None = None) -> TunnelConfig:
    return TunnelConfig.model_validate(load_yaml(path or "tunnel"))
