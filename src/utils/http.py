"""Thin HTTP helper with retries and exponential backoff."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

import requests

logger = logging.getLogger(__name__)


class HTTPError(Exception):
    """Raised after all retries are exhausted."""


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
    """
    last_exc: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.get(
                url,
                params=params,
                headers=headers,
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
