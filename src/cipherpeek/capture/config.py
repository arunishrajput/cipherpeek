"""Schema for the `capture` section of `configs/observer.yaml`. No defaults in code."""

from ipaddress import IPv4Address, IPv4Network

from pydantic import Field, PositiveFloat, PositiveInt, model_validator

from cipherpeek.common.config import StrictModel

MIN_SNAPLEN = 64  # Ethernet + IPv4 + TCP base headers fit; tcp.len comes from the IP total length


class CaptureConfig(StrictModel):
    tunnel_subnet: IPv4Network
    client_ip: IPv4Address
    exit_ip: IPv4Address
    tunnel_port: int = Field(ge=1, le=65535)
    snaplen: int = Field(ge=MIN_SNAPLEN, le=65535)
    kernel_buffer_mib: PositiveInt
    queue_max_events: PositiveInt
    start_timeout_s: PositiveFloat
    stop_timeout_s: PositiveFloat

    @model_validator(mode="after")
    def _endpoints_on_tunnelnet(self) -> "CaptureConfig":
        for ip in (self.client_ip, self.exit_ip):
            if ip not in self.tunnel_subnet:
                raise ValueError(f"{ip} is not in tunnel_subnet {self.tunnel_subnet}")
        if self.client_ip == self.exit_ip:
            raise ValueError("client_ip and exit_ip must differ")
        return self

    @property
    def bpf(self) -> str:
        """The capture filter: the tunnel connection only (ADR-003)."""
        return f"tcp and host {self.exit_ip} and port {self.tunnel_port}"
