"""Shared HTTP client settings for collection. No personal data in headers."""
import httpx

USER_AGENT = "Mozilla/5.0 (compatible; job-agent/0.1; personal job search)"


def make_client(timeout: float = 30.0) -> httpx.Client:
    return httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout)
