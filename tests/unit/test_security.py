import socket
from collections.abc import Sequence

import pytest

from app.core.exceptions import UnsafeURLError
from app.core.security import Resolver, resolve_host, validate_outbound_url

pytestmark = pytest.mark.unit

PUBLIC_IP = "93.184.215.14"


def resolver_returning(*addresses: str) -> Resolver:
    def _resolve(host: str, port: int) -> Sequence[str]:
        return list(addresses)

    return _resolve


class TestResolveHost:
    def test_returns_all_addresses(self, monkeypatch: pytest.MonkeyPatch) -> None:
        infos = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, 443)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:2800::1", 443, 0, 0)),
        ]
        monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: infos)
        assert resolve_host("example.com", 443) == [PUBLIC_IP, "2606:2800::1"]

    def test_dns_failure_becomes_unsafe_url_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fail(*args: object, **kwargs: object) -> None:
            raise socket.gaierror("Name or service not known")

        monkeypatch.setattr(socket, "getaddrinfo", fail)
        with pytest.raises(UnsafeURLError, match="DNS resolution failed"):
            resolve_host("does-not-exist.invalid", 443)


def test_rejects_non_ip_resolver_output() -> None:
    with pytest.raises(UnsafeURLError, match="non-IP"):
        validate_outbound_url("https://x.example/", resolver=resolver_returning("not-an-ip"))


def test_accepts_public_https_url() -> None:
    result = validate_outbound_url(
        "https://api.openverse.org/v1/images/?q=rag", resolver=resolver_returning(PUBLIC_IP)
    )
    assert result.host == "api.openverse.org"
    assert result.port == 443
    assert result.resolved_addresses == (PUBLIC_IP,)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/",  # plain http
        "file:///etc/passwd",
        "gopher://example.com/",
        "https://user:pass@example.com/",  # embedded credentials
        "https:///path-only",
        "https://example.com:notaport/",
    ],
)
def test_rejects_malformed_or_disallowed_urls(url: str) -> None:
    with pytest.raises(UnsafeURLError):
        validate_outbound_url(url, resolver=resolver_returning(PUBLIC_IP))


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",  # loopback
        "10.0.0.5",  # private
        "172.16.3.4",
        "192.168.1.1",
        "169.254.169.254",  # cloud metadata (link-local)
        "100.64.0.1",  # carrier-grade NAT
        "0.0.0.0",  # noqa: S104 - the unspecified address is the input under test
        "224.0.0.1",  # multicast
        "::1",
        "fe80::1%eth0",  # IPv6 link-local with zone id
        "fd00::1",  # IPv6 unique local
        "::ffff:127.0.0.1",  # IPv4-mapped loopback
    ],
)
def test_rejects_hosts_resolving_to_non_public_addresses(address: str) -> None:
    with pytest.raises(UnsafeURLError, match="not publicly routable"):
        validate_outbound_url("https://evil.example/", resolver=resolver_returning(address))


def test_rejects_when_any_resolved_address_is_private() -> None:
    # DNS answers mixing public and private records must not slip through.
    resolver = resolver_returning(PUBLIC_IP, "10.0.0.1")
    with pytest.raises(UnsafeURLError):
        validate_outbound_url("https://mixed.example/", resolver=resolver)


@pytest.mark.parametrize("url", ["https://127.0.0.1/", "https://[::1]/", "https://10.1.2.3:8443/"])
def test_rejects_private_ip_literals_without_dns(url: str) -> None:
    def must_not_resolve(host: str, port: int) -> Sequence[str]:
        raise AssertionError("IP literals must not hit DNS")

    with pytest.raises(UnsafeURLError):
        validate_outbound_url(url, resolver=must_not_resolve)


def test_numeric_host_obfuscation_is_caught_via_resolution() -> None:
    # "2130706433" is 127.0.0.1 in decimal; system resolvers translate it.
    with pytest.raises(UnsafeURLError):
        validate_outbound_url("https://2130706433/", resolver=resolver_returning("127.0.0.1"))


def test_rejects_empty_resolution() -> None:
    with pytest.raises(UnsafeURLError, match="no addresses"):
        validate_outbound_url("https://nothing.example/", resolver=resolver_returning())


class TestAllowlist:
    allowed = frozenset({"openverse.org", "api.github.com"})

    @pytest.mark.parametrize(
        "url",
        ["https://openverse.org/x", "https://api.openverse.org/x", "https://API.GitHub.com/x."],
    )
    def test_allows_listed_hosts_and_subdomains(self, url: str) -> None:
        validate_outbound_url(
            url, allowed_hosts=self.allowed, resolver=resolver_returning(PUBLIC_IP)
        )

    @pytest.mark.parametrize(
        "url",
        [
            "https://evilopenverse.org/x",  # suffix without a dot boundary
            "https://openverse.org.evil.example/x",
            "https://github.com/x",  # parent of an allowed subdomain
        ],
    )
    def test_rejects_unlisted_hosts(self, url: str) -> None:
        with pytest.raises(UnsafeURLError, match="allowlist"):
            validate_outbound_url(
                url, allowed_hosts=self.allowed, resolver=resolver_returning(PUBLIC_IP)
            )


def test_trailing_dot_host_is_normalised() -> None:
    result = validate_outbound_url("https://example.com./a", resolver=resolver_returning(PUBLIC_IP))
    assert result.host == "example.com"


def test_error_has_safe_user_message() -> None:
    with pytest.raises(UnsafeURLError) as excinfo:
        validate_outbound_url("https://internal/", resolver=resolver_returning("10.0.0.1"))
    assert excinfo.value.user_message == "The URL is not allowed."
    assert "10.0.0.1" not in excinfo.value.user_message
