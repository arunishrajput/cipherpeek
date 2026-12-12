"""Minimal SOCKS5 server side (RFC 1928): no authentication, CONNECT only.

BIND and UDP ASSOCIATE are refused, which also keeps QUIC (UDP) out of the tunnel. Domain names
are passed through unresolved, so DNS happens at the exit, inside the tunnel.
"""

import asyncio
import ipaddress
from enum import IntEnum

VERSION = 5
METHOD_NO_AUTH = 0x00
METHOD_NONE_ACCEPTABLE = 0xFF


class Cmd(IntEnum):
    CONNECT = 1
    BIND = 2
    UDP_ASSOCIATE = 3


class Atyp(IntEnum):
    IPV4 = 1
    DOMAIN = 3
    IPV6 = 4


class Reply(IntEnum):
    SUCCEEDED = 0
    GENERAL_FAILURE = 1
    NOT_ALLOWED = 2
    NETWORK_UNREACHABLE = 3
    HOST_UNREACHABLE = 4
    CONNECTION_REFUSED = 5
    TTL_EXPIRED = 6
    COMMAND_NOT_SUPPORTED = 7
    ADDRESS_TYPE_NOT_SUPPORTED = 8


class Socks5Error(Exception):
    """The request can't be served. Any reply the client is owed has already been written."""


def reply(writer: asyncio.StreamWriter, code: int) -> None:
    # BND.ADDR/BND.PORT are not meaningful for a tunnel; report 0.0.0.0:0 like most proxies.
    writer.write(bytes([VERSION, code, 0x00, Atyp.IPV4, 0, 0, 0, 0, 0, 0]))


async def read_request(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> tuple[str, int]:
    """Run the method negotiation and read a CONNECT request. Returns (host, port)."""
    ver, nmethods = await reader.readexactly(2)
    if ver != VERSION:
        raise Socks5Error(f"not a SOCKS5 client (version byte {ver})")
    methods = await reader.readexactly(nmethods)
    if METHOD_NO_AUTH not in methods:
        writer.write(bytes([VERSION, METHOD_NONE_ACCEPTABLE]))
        raise Socks5Error("client offers no acceptable auth method")
    writer.write(bytes([VERSION, METHOD_NO_AUTH]))

    ver, cmd, _rsv, atyp = await reader.readexactly(4)
    if ver != VERSION:
        reply(writer, Reply.GENERAL_FAILURE)
        raise Socks5Error(f"bad request version byte {ver}")
    if atyp == Atyp.IPV4:
        host = str(ipaddress.IPv4Address(await reader.readexactly(4)))
    elif atyp == Atyp.IPV6:
        host = str(ipaddress.IPv6Address(await reader.readexactly(16)))
    elif atyp == Atyp.DOMAIN:
        (length,) = await reader.readexactly(1)
        raw = await reader.readexactly(length)
        try:
            host = raw.decode("ascii")
        except UnicodeDecodeError:
            reply(writer, Reply.GENERAL_FAILURE)
            raise Socks5Error("domain name is not ASCII") from None
    else:
        reply(writer, Reply.ADDRESS_TYPE_NOT_SUPPORTED)
        raise Socks5Error(f"unsupported address type {atyp}")
    port = int.from_bytes(await reader.readexactly(2), "big")

    if cmd != Cmd.CONNECT:
        reply(writer, Reply.COMMAND_NOT_SUPPORTED)
        raise Socks5Error(f"unsupported command {cmd}")
    return host, port
