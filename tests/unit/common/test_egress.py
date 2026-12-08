import ipaddress

import pytest

from framevory.common.egress import EndpointNotAllowedError, address_allowed, check_endpoint


@pytest.mark.parametrize(
    ("address", "private_allowed", "expected"),
    [
        ("93.184.216.34", False, True),
        ("10.1.2.3", False, False),
        ("10.1.2.3", True, True),
        ("127.0.0.1", False, False),
        ("127.0.0.1", True, True),
        ("169.254.169.254", True, False),
        ("169.254.10.1", True, False),
        ("fd00:ec2::254", True, False),
        ("::ffff:10.0.0.1", False, False),
        ("0.0.0.0", True, False),  # noqa: S104
        ("224.0.0.1", True, False),
        ("2606:4700::1111", False, True),
    ],
)
def test_address_policy(address: str, private_allowed: bool, expected: bool) -> None:
    """Metadata, link-local and multicast addresses are never allowed."""
    allowed = address_allowed(ipaddress.ip_address(address), allow_private=private_allowed)
    assert allowed is expected


async def test_private_endpoint_needs_instance_approval() -> None:
    """A private endpoint fails unless the instance allows private endpoints."""
    with pytest.raises(EndpointNotAllowedError):
        await check_endpoint("http://10.0.0.5:9000", allow_private=False)
    await check_endpoint("http://10.0.0.5:9000", allow_private=True)


@pytest.mark.parametrize(
    "url",
    ["ftp://93.184.216.34/", "http://user:pass@93.184.216.34/", "http://169.254.169.254/"],
)
async def test_unsafe_endpoint_urls_are_refused(url: str) -> None:
    """Other schemes, embedded credentials and metadata addresses are refused."""
    with pytest.raises(EndpointNotAllowedError):
        await check_endpoint(url, allow_private=True)
