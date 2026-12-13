"""Find the tunnel interface: the one with a link route for the tunnel subnet (tunnelnet).

Reads the kernel routing table (`/proc/net/route`) instead of shelling out to `ip`, so the lookup
is a pure function that unit tests can feed canned text.
"""

from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

ROUTE_TABLE = Path("/proc/net/route")


class IfaceNotFound(RuntimeError):
    pass


def _hex_le_ipv4(field: str) -> IPv4Address:
    # /proc/net/route prints addresses as little-endian hex: 00004D0A -> 10.77.0.0
    return IPv4Address(bytes.fromhex(field)[::-1])


def iface_for_subnet(subnet: IPv4Network, route_table: str) -> str:
    """Name of the interface whose route destination/mask equals `subnet` exactly."""
    lines = route_table.splitlines()
    for line in lines[1:]:  # skip the header
        cols = line.split()
        if len(cols) < 8:
            continue
        iface, dest, mask = cols[0], cols[1], cols[7]
        try:
            net = IPv4Network(f"{_hex_le_ipv4(dest)}/{_hex_le_ipv4(mask)}")
        except ValueError:
            continue
        if net == subnet:
            return iface
    raise IfaceNotFound(f"no interface has a route for {subnet}")


def detect_tunnel_iface(subnet: IPv4Network, route_table: Path = ROUTE_TABLE) -> str:
    return iface_for_subnet(subnet, route_table.read_text(encoding="ascii"))
