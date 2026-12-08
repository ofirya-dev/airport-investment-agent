"""HTTP access for ingestion: timeouts, retries with backoff, and an on-disk download cache.

Public data portals are occasionally slow or return transient 5xx/429 responses. Ingestion is a
batch job, so it retries patiently; the cache makes re-runs cheap and lets a failed run resume.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)

USER_AGENT = "airport-investment-agent/0.1 (research prototype; public data ingestion)"
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


class FetchError(RuntimeError):
    """A download failed after all retries, or the server returned a non-retryable error."""


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in _RETRYABLE_STATUS
    return isinstance(exc, httpx.TransportError)


def cache_key(url: str, params: Mapping[str, str] | None = None) -> str:
    """Stable file name for a request: a hash of the URL and its sorted query parameters."""
    canonical = url + "?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()))
    return hashlib.sha256(canonical.encode()).hexdigest()[:32]


class Fetcher:
    """Downloads URLs to a cache directory and returns the local path."""

    def __init__(
        self,
        cache_dir: Path,
        *,
        timeout: float = 60.0,
        attempts: int = 4,
        headers: Mapping[str, str] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._cache_dir = cache_dir
        self._attempts = attempts
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(timeout, connect=15.0),
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, **(headers or {})},
        )

    def download(
        self,
        url: str,
        params: Mapping[str, str] | None = None,
        *,
        suffix: str = "",
        use_cache: bool = True,
        headers: Mapping[str, str] | None = None,
        form: Mapping[str, str] | None = None,
    ) -> Path:
        """Return a local file with the response body, downloading it if not cached.

        ``headers`` apply to this request only, so a credential meant for one host is never sent
        to another. ``form`` makes the request a POST of those fields; they are part of the cache
        key except ASP.NET page state (``__VIEWSTATE`` and the like), which changes every visit.
        """
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        stable = {k: v for k, v in (form or {}).items() if not k.startswith("__")}
        target = self._cache_dir / f"{cache_key(url, {**(params or {}), **stable})}{suffix}"
        if use_cache and target.exists():
            logger.debug("cache hit %s", url)
            return target

        @retry(
            retry=retry_if_exception(_is_retryable),
            stop=stop_after_attempt(self._attempts),
            wait=wait_exponential(multiplier=1, min=1, max=30),
            reraise=True,
        )
        def _get() -> bytes:
            if form is not None:
                response = self._client.post(url, params=params, data=form, headers=headers)
            else:
                response = self._client.get(url, params=params, headers=headers)
            response.raise_for_status()
            return response.content

        try:
            body = _get()
        except httpx.HTTPError as exc:
            raise FetchError(f"GET {url} failed: {exc}") from exc

        partial = target.with_name(target.name + ".part")
        partial.write_bytes(body)
        partial.replace(target)  # atomic: a crash never leaves a truncated cache entry
        logger.info("downloaded %s (%d bytes)", url, len(body))
        return target

    def exists(self, url: str) -> bool:
        """Whether a URL currently resolves (HTTP 2xx), without downloading the body."""
        try:
            response = self._client.head(url)
        except httpx.TransportError:
            return False
        return response.is_success

    def last_modified(self, url: str) -> str | None:
        """The day a file last changed, from the server's Last-Modified header (YYYY-MM-DD).

        None when the server does not say or cannot be reached: it is provenance, not data, so a
        refresh never fails over it.
        """
        try:
            response = self._client.head(url)
        except httpx.HTTPError:
            return None
        stamp = response.headers.get("last-modified") if response.is_success else None
        try:
            return parsedate_to_datetime(stamp).date().isoformat() if stamp else None
        except (TypeError, ValueError):
            return None

    def close(self) -> None:
        self._client.close()
