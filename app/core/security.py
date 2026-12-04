"""Outbound URL validation: SSRF protection (plan.md §16, CLAUDE.md §13).

Every URL the application fetches must pass `validate_outbound_url` first. Validation
checks the scheme, rejects embedded credentials, applies an optional per-integration host
allowlist, and requires that **every** address the host resolves to is publicly routable.

Residual risk: DNS can change between validation and connection (DNS rebinding). The
HTTP layer must re-validate on every redirect, and integrations should pass a host
allowlist wherever the destination is known in advance.
"""

import ipaddress
import socket
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.core.exceptions import UnsafeURLError

type Resolver = Callable[[str, int], Sequence[str]]

ALLOWED_SCHEMES = frozenset({"https"})
_DEFAULT_HTTPS_PORT = 443


@dataclass(frozen=True, slots=True)
class ValidatedURL:
    """A URL that passed validation, with the public addresses it resolved to."""

    url: str
    host: str
    port: int
    resolved_addresses: tuple[str, ...]


def resolve_host(host: str, port: int) -> list[str]:
    """Resolve a hostname to every IP address the system resolver returns."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"DNS resolution failed for {host!r}: {exc}") from exc
    return [str(info[4][0]) for info in infos]


def _host_allowed(host: str, allowed_hosts: frozenset[str]) -> bool:
    return any(host == allowed or host.endswith(f".{allowed}") for allowed in allowed_hosts)


def _ensure_public(address: str) -> None:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])  # drop IPv6 zone id
    except ValueError as exc:
        raise UnsafeURLError(f"Resolver returned a non-IP value: {address!r}") from exc
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if not ip.is_global or ip.is_multicast:
        raise UnsafeURLError(f"Address {address} is not publicly routable")


def _resolve(host: str, port: int, resolver: Resolver) -> tuple[str, ...]:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        addresses = tuple(resolver(host, port))
    else:
        addresses = (host,)
    if not addresses:
        raise UnsafeURLError(f"Host {host!r} resolved to no addresses")
    return addresses


def validate_outbound_url(
    url: str,
    *,
    allowed_hosts: frozenset[str] | None = None,
    resolver: Resolver = resolve_host,
) -> ValidatedURL:
    """Validate a URL before any outbound request is made.

    Args:
        url: The absolute URL to validate.
        allowed_hosts: If given, the host must equal one of these or be a subdomain of one.
            Entries must be lowercase without a trailing dot.
        resolver: DNS resolver, injectable for tests.

    Raises:
        UnsafeURLError: if any check fails.
    """
    parts = urlsplit(url.strip())
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeURLError(f"Scheme {parts.scheme!r} is not allowed")
    if parts.username is not None or parts.password is not None:
        raise UnsafeURLError("URLs with embedded credentials are not allowed")

    host = (parts.hostname or "").rstrip(".")
    if not host:
        raise UnsafeURLError("URL has no host")
    try:
        port = parts.port or _DEFAULT_HTTPS_PORT
    except ValueError as exc:
        raise UnsafeURLError("URL has an invalid port") from exc

    if allowed_hosts is not None and not _host_allowed(host, allowed_hosts):
        raise UnsafeURLError(f"Host {host!r} is not in the allowlist")

    addresses = _resolve(host, port, resolver)
    for address in addresses:
        _ensure_public(address)
    return ValidatedURL(url=url.strip(), host=host, port=port, resolved_addresses=addresses)
