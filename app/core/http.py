"""The application's single HTTP client configuration and safe external fetching.

plan.md §16-17: one HTTP client, explicit timeouts, SSRF protection, and size limits on
untrusted content.
"""

import re
from dataclasses import dataclass

import httpx

from app.core.exceptions import (
    FetchError,
    FetchRateLimitedError,
    ResponseTooLargeError,
    UnsafeURLError,
)
from app.core.security import Resolver, resolve_host, validate_outbound_url

USER_AGENT = "linkedin-content-agent/0.1 (+https://github.com/Frogdmonk/LinkedIn-automation)"
CONNECT_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_BYTES = 2_000_000
DEFAULT_MAX_REDIRECTS = 3
_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")
_UNIT_SECONDS = {"h": 3600.0, "m": 60.0, "s": 1.0, "ms": 0.001}


def parse_duration_seconds(value: str | None) -> float | None:
    """Parse provider durations such as '2', '735ms', '1m26.4s' into seconds."""
    if not value:
        return None
    text = value.strip()
    try:
        return float(text)
    except ValueError:
        parts = _DURATION_PART.findall(text)
        if not parts or "".join(n + u for n, u in parts) != text:
            return None
        return sum(float(number) * _UNIT_SECONDS[unit] for number, unit in parts)


def create_http_client(timeout_seconds: float) -> httpx.Client:
    """A pooled client with explicit timeouts. Redirects are never followed implicitly,
    so every redirect target can be re-validated (see `safe_get`)."""
    return httpx.Client(
        timeout=httpx.Timeout(timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS),
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    )


@dataclass(frozen=True, slots=True)
class FetchedResponse:
    url: str
    status_code: int
    headers: httpx.Headers
    content: bytes


def safe_get(
    http: httpx.Client,
    url: str,
    *,
    allowed_hosts: frozenset[str] | None,
    params: dict[str, str | int] | None = None,
    headers: dict[str, str] | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    resolver: Resolver = resolve_host,
) -> FetchedResponse:
    """GET an external resource with SSRF checks on every hop and a hard size cap.

    Raises:
        UnsafeURLError: if the URL or any redirect target fails validation.
        ResponseTooLargeError: if the body exceeds `max_bytes`.
        FetchError: on network failure or an HTTP error status.
    """
    current = url
    query = params
    for _ in range(max_redirects + 1):
        validate_outbound_url(current, allowed_hosts=allowed_hosts, resolver=resolver)
        try:
            with http.stream("GET", current, params=query, headers=headers) as response:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        raise FetchError(f"Redirect without Location from {current}")
                    current = str(response.url.join(location))
                    query = None  # the Location header already carries its own query
                    continue
                if response.status_code == 429:
                    raise FetchRateLimitedError(
                        f"HTTP 429 from {current}",
                        retry_after=parse_duration_seconds(response.headers.get("retry-after")),
                    )
                if response.status_code >= 400:
                    raise FetchError(f"HTTP {response.status_code} from {current}")
                body = _read_limited(response, max_bytes)
                return FetchedResponse(
                    url=str(response.url),
                    status_code=response.status_code,
                    headers=response.headers,
                    content=body,
                )
        except httpx.HTTPError as exc:
            raise FetchError(f"Fetching {current} failed: {type(exc).__name__}") from None
    raise UnsafeURLError(f"Too many redirects starting from {url}")


def _read_limited(response: httpx.Response, max_bytes: int) -> bytes:
    declared = response.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > max_bytes:
        raise ResponseTooLargeError(f"Declared size {declared} exceeds {max_bytes} bytes")
    chunks: list[bytes] = []
    size = 0
    for chunk in response.iter_bytes():
        size += len(chunk)
        if size > max_bytes:
            raise ResponseTooLargeError(f"Response exceeds {max_bytes} bytes")
        chunks.append(chunk)
    return b"".join(chunks)
