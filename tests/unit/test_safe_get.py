from collections.abc import Callable, Sequence

import httpx
import pytest

from app.core.exceptions import FetchError, ResponseTooLargeError, UnsafeURLError
from app.core.http import safe_get

pytestmark = pytest.mark.unit

PUBLIC = "93.184.215.14"
ALLOWED = frozenset({"feeds.example.com", "cdn.example.com"})


def resolver(mapping: dict[str, str] | None = None) -> Callable[[str, int], Sequence[str]]:
    table = mapping or {}
    return lambda host, port: [table.get(host, PUBLIC)]


def client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def test_fetches_allowed_url_with_params() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=b"<rss/>")

    response = safe_get(
        client(handler),
        "https://feeds.example.com/rss",
        allowed_hosts=ALLOWED,
        params={"q": "agents", "n": 5},
        resolver=resolver(),
    )
    assert response.content == b"<rss/>"
    assert seen == ["https://feeds.example.com/rss?q=agents&n=5"]


def test_follows_redirect_to_allowed_host() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "feeds.example.com":
            return httpx.Response(301, headers={"location": "https://cdn.example.com/feed.xml"})
        return httpx.Response(200, content=b"ok")

    response = safe_get(
        client(handler), "https://feeds.example.com/rss", allowed_hosts=ALLOWED, resolver=resolver()
    )
    assert response.url == "https://cdn.example.com/feed.xml"


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example.org/x",  # not on the allowlist
        "http://cdn.example.com/x",  # downgrade to plain http
        "https://cdn.example.com/internal",  # resolves to a private address (see resolver)
    ],
)
def test_redirect_targets_are_revalidated(location: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": location})

    private_cdn = resolver({"cdn.example.com": "10.0.0.7"} if "internal" in location else None)
    with pytest.raises(UnsafeURLError):
        safe_get(
            client(handler),
            "https://feeds.example.com/",
            allowed_hosts=ALLOWED,
            resolver=private_cdn,
        )


def test_relative_redirect_is_resolved_against_current_url() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old":
            return httpx.Response(308, headers={"location": "/new"})
        return httpx.Response(200, content=b"moved")

    response = safe_get(
        client(handler), "https://feeds.example.com/old", allowed_hosts=ALLOWED, resolver=resolver()
    )
    assert response.url == "https://feeds.example.com/new"


def test_redirect_loop_is_bounded() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(302, headers={"location": "https://feeds.example.com/loop"})

    with pytest.raises(UnsafeURLError, match="Too many redirects"):
        safe_get(
            client(handler),
            "https://feeds.example.com/loop",
            allowed_hosts=ALLOWED,
            max_redirects=2,
            resolver=resolver(),
        )
    assert len(calls) == 3


def test_redirect_without_location_fails() -> None:
    with pytest.raises(FetchError, match="without Location"):
        safe_get(
            client(lambda r: httpx.Response(302)),
            "https://feeds.example.com/",
            allowed_hosts=ALLOWED,
            resolver=resolver(),
        )


def test_declared_oversize_is_rejected_without_reading() -> None:
    handler = lambda r: httpx.Response(200, headers={"content-length": "999999"}, content=b"x")  # noqa: E731
    with pytest.raises(ResponseTooLargeError, match="Declared size"):
        safe_get(
            client(handler),
            "https://feeds.example.com/",
            allowed_hosts=ALLOWED,
            max_bytes=1000,
            resolver=resolver(),
        )


def test_streamed_oversize_is_cut_off() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=httpx.ByteStream(b"y" * 5000))

    with pytest.raises(ResponseTooLargeError, match="exceeds 1000 bytes"):
        safe_get(
            client(handler),
            "https://feeds.example.com/",
            allowed_hosts=ALLOWED,
            max_bytes=1000,
            resolver=resolver(),
        )


def test_http_error_status_raises_fetch_error() -> None:
    with pytest.raises(FetchError, match="HTTP 404"):
        safe_get(
            client(lambda r: httpx.Response(404)),
            "https://feeds.example.com/",
            allowed_hosts=ALLOWED,
            resolver=resolver(),
        )


def test_network_error_is_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow")

    with pytest.raises(FetchError, match="ConnectTimeout"):
        safe_get(
            client(handler),
            "https://feeds.example.com/",
            allowed_hosts=ALLOWED,
            resolver=resolver(),
        )
