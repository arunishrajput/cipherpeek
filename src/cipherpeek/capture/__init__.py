"""Packet capture on the observed tunnel link (tshark source, interface detection).

This is the ONLY package that sees IP addresses, ports or raw tshark output. Its public API
returns `PacketEvent` values carrying only (t, direction, length) (docs/THREAT_MODEL.md).

Import rules: may import `common`. Must not import `tunnel`, `collector` or `console`.
"""

from cipherpeek.capture.config import CaptureConfig
from cipherpeek.capture.iface import IfaceNotFound, detect_tunnel_iface
from cipherpeek.capture.tshark import CaptureError, CaptureStats, TsharkSource

__all__ = [
    "CaptureConfig",
    "CaptureError",
    "CaptureStats",
    "IfaceNotFound",
    "TsharkSource",
    "detect_tunnel_iface",
]
