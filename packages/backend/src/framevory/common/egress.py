import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from framevory.common.errors import InvalidInputError

IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

METADATA_ADDRESSES = frozenset(
    {ipaddress.ip_address("169.254.169.254"), ipaddress.ip_address("fd00:ec2::254")}
)


class EndpointNotAllowedError(InvalidInputError):
    """An outbound endpoint resolves to an address that policy forbids."""

    code = "endpoint_not_allowed"


def address_allowed(address: IpAddress, *, allow_private: bool) -> bool:
    """Allow public addresses; private ones only when the instance admin allows them."""
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address in METADATA_ADDRESSES or address.is_link_local or address.is_multicast:
        return False
    if address.is_unspecified or address.is_reserved:
        return False
    return address.is_global or (allow_private and (address.is_private or address.is_loopback))


async def resolve_allowed(host: str, port: int, *, allow_private: bool) -> list[IpAddress]:
    """Resolve a host and refuse it when any address is not allowed."""
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise EndpointNotAllowedError("The endpoint host cannot be resolved") from exc
    addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    if not addresses or not all(
        address_allowed(address, allow_private=allow_private) for address in addresses
    ):
        raise EndpointNotAllowedError("The endpoint address is not allowed")
    return addresses


async def check_endpoint(url: str, *, allow_private: bool) -> None:
    """Check that an HTTP(S) endpoint URL points only at allowed addresses."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise EndpointNotAllowedError("Use an http or https endpoint URL")
    if parts.username or parts.password:
        raise EndpointNotAllowedError("Do not put credentials in the endpoint URL")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    await resolve_allowed(parts.hostname, port, allow_private=allow_private)
