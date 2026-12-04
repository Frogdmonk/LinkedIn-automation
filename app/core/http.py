"""The application's single HTTP client configuration (plan.md §17: one HTTP client)."""

import httpx

USER_AGENT = "linkedin-content-agent/0.1 (+https://github.com/Frogdmonk/LinkedIn-automation)"
CONNECT_TIMEOUT_SECONDS = 10.0


def create_http_client(timeout_seconds: float) -> httpx.Client:
    """A pooled client with explicit timeouts. Redirects are never followed implicitly,
    so every redirect target can be re-validated by the caller (SSRF, plan.md §16)."""
    return httpx.Client(
        timeout=httpx.Timeout(timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS),
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    )
