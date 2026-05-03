"""Thin HTTP helper with retries and exponential backoff."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

import requests

logger = logging.getLogger(__name__)


class HTTPError(Exception):
    """Raised after all retries are exhausted."""


# Some exchanges / CDNs block or throttle requests that look like anonymous
# datacenter scripts (empty User-Agent, python-requests default, etc.).
# Sending browser-like headers often avoids "Cloud IP" / WAF false positives.
_DEFAULT_EXCHANGE_HEADERS: Dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}


def _merge_headers(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    merged = dict(_DEFAULT_EXCHANGE_HEADERS)
    if extra:
        merged.update(extra)
    return merged


def get_json(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 15.0,
    max_retries: int = 3,
    backoff_base: float = 1.5,
) -> Any:
    """GET a URL and return the JSON-decoded body.

    Retries transient failures (5xx, 429, network errors) with exponential
    backoff. Raises :class:`HTTPError` once the retry budget is exhausted.

    Default headers mimic a normal browser so cloud WAFs are less likely to
    block GitHub Actions / VPS IPs. Per-call ``headers`` override or extend
    those defaults.
    """
    request_headers = _merge_headers(headers)
    last_exc: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.get(
                url,
                params=params,
                headers=request_headers,
                timeout=timeout,
            )
            if response.status_code == 429:
                retry_after = float(response.headers.get("Retry-After", "2"))
                logger.warning(
                    "Rate limited by %s (attempt %d/%d). Sleeping %.1fs",
                    url,
                    attempt,
                    max_retries,
                    retry_after,
                )
                time.sleep(retry_after)
                continue
            if 500 <= response.status_code < 600:
                raise requests.HTTPError(
                    f"Server error {response.status_code} from {url}: {response.text[:200]}"
                )
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as exc:
            last_exc = exc
            sleep = backoff_base**attempt
            logger.warning(
                "Request to %s failed (attempt %d/%d): %s. Retrying in %.1fs",
                url,
                attempt,
                max_retries,
                exc,
                sleep,
            )
            time.sleep(sleep)

    raise HTTPError(f"All {max_retries} attempts to {url} failed: {last_exc}")
