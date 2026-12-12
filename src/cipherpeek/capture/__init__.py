"""Packet capture on the observed tunnel link (tshark source, interface detection).

This is the ONLY package that sees IP addresses, ports or raw tshark output. Its public API
returns `PacketEvent` values carrying only (t, direction, length) (docs/THREAT_MODEL.md).

Import rules: may import `common`. Must not import `tunnel`, `collector` or `console`.
"""
